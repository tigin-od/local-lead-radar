"""Fetch businesses from OpenStreetMap through Nominatim and the Overpass API."""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from lead_radar import __version__
from lead_radar.platforms import match_platforms
from lead_radar.scoring import Lead, find_gaps, is_chain, tag_value
from lead_radar.textutil import clean, fold

USER_AGENT = f"local-lead-radar/{__version__} (+https://github.com/tigin-od/local-lead-radar)"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
OVERPASS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
)
CACHE_TTL = 24 * 3600
MAX_BBOX_DEG2 = 0.5  # refuse country-sized boxes to stay polite to public servers

# category -> list of (key, value) alternatives
CATEGORIES: dict[str, list[tuple[str, str]]] = {
    "restaurant": [("amenity", "restaurant")],
    "cafe": [("amenity", "cafe")],
    "dentist": [("amenity", "dentist"), ("healthcare", "dentist")],
    "clinic": [("amenity", "clinic"), ("healthcare", "clinic")],
    "veterinary": [("amenity", "veterinary")],
    "car_repair": [("shop", "car_repair")],
    "beauty": [("shop", "beauty")],
    "hairdresser": [("shop", "hairdresser")],
    "physiotherapist": [("healthcare", "physiotherapist")],
    "bakery": [("shop", "bakery")],
    "gym": [("leisure", "fitness_centre")],
}
DEFAULT_CATEGORIES = [
    "restaurant", "cafe", "dentist", "clinic", "veterinary", "car_repair", "beauty", "physiotherapist",
]


class OsmError(RuntimeError):
    pass


def _cache_dir() -> Path:
    base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return Path(base) / "local-lead-radar"


def _cached(key: str, fetch):
    path = _cache_dir() / (hashlib.sha256(key.encode()).hexdigest() + ".json")
    try:
        if time.time() - path.stat().st_mtime < CACHE_TTL:
            return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        pass
    data = fetch()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
    except OSError:
        pass
    return data


def _get_json(url: str, data: bytes | None = None, timeout: int = 90):
    req = urllib.request.Request(url, data=data, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_bbox(text: str) -> tuple[float, float, float, float]:
    try:
        south, west, north, east = (float(p) for p in text.split(","))
    except ValueError:
        raise OsmError("bbox must be 'south,west,north,east'") from None
    if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
        raise OsmError("bbox is out of range or reversed (expected south,west,north,east)")
    if (north - south) * (east - west) > MAX_BBOX_DEG2:
        raise OsmError("bbox is too large; query a district or a small city")
    return south, west, north, east


def resolve_area(place: str) -> tuple[int, str]:
    """Return (overpass area id, display name) for a place name."""
    url = NOMINATIM + "?" + urllib.parse.urlencode({"q": place, "format": "jsonv2", "limit": 5})
    try:
        results = _cached(url, lambda: _get_json(url, timeout=30))
    except (OSError, ValueError) as exc:
        raise OsmError(f"could not look up '{place}': {exc}") from exc
    for hit in results:
        kind, osm_id = hit.get("osm_type"), int(hit.get("osm_id", 0))
        if kind == "relation":
            return 3600000000 + osm_id, hit.get("display_name", place)
        if kind == "way":
            return 2400000000 + osm_id, hit.get("display_name", place)
    raise OsmError(f"no boundary found for '{place}'; try a more specific name or use --bbox")


def build_query(categories: list[str], area_id: int | None = None, bbox=None) -> str:
    if area_id is not None:
        head, scope = f"area(id:{int(area_id)})->.a;", "(area.a)"
    elif bbox is not None:
        head, scope = "", "(" + ",".join(f"{v:.6f}" for v in bbox) + ")"
    else:
        raise OsmError("an area or a bbox is required")
    parts = []
    for cat in categories:
        if cat not in CATEGORIES:
            raise OsmError(f"unknown category '{cat}'. Choose from: {', '.join(CATEGORIES)}")
        parts += [f'nwr["{k}"="{v}"]["name"]{scope};' for k, v in CATEGORIES[cat]]
    return f"[out:json][timeout:60];{head}({''.join(parts)});out tags center;"


def fetch(query: str) -> dict:
    def run():
        custom = os.environ.get("LEAD_RADAR_OVERPASS_URL")
        endpoints = (custom,) if custom else OVERPASS
        body = urllib.parse.urlencode({"data": query}).encode()
        errors = []
        for endpoint in endpoints:
            try:
                data = _get_json(endpoint, body)
            except (OSError, ValueError) as exc:
                errors.append(f"{endpoint}: {exc}")
                continue
            if "error" in str(data.get("remark", "")).lower():
                errors.append(f"{endpoint}: {data['remark']}")
                continue
            return data
        raise OsmError("Overpass request failed. " + "; ".join(errors))

    return _cached(query, run)


def _category(tags: dict[str, str], categories: list[str]) -> str | None:
    for cat in categories:
        if any(tags.get(k) == v for k, v in CATEGORIES[cat]):
            return cat
    return None


# Public bodies are rarely prospects for a freelancer.
PUBLIC_OPERATORS = {"government", "public", "governmental", "municipality", "state"}
PUBLIC_OWNERSHIP = {"public", "government", "governmental", "state", "municipal", "municipality"}
# Folded ASCII phrases. "saglik hizmetleri" catches Ümraniye 4 Nolu Sağlık Hizmetleri İstasyonu.
PUBLIC_WORDS = (
    "aile sagligi merkezi", "aile saglik merkezi", "saglik bakanligi", "belediyesi",
    "saglik hizmetleri", "devlet hastanesi", "saglik ocagi", "toplum sagligi",
    "ilce saglik", "saglik mudurlugu", "saglikli hayat merkezi", "verem savas",
    "ana cocuk sagligi", "kamu hastane", "kaymakamligi", "valiligi", "112 acil",
)
_ASM = re.compile(r"\b(?:\d+\s*)?(?:nolu\s*)?asm\b")


def is_public(tags: dict[str, str]) -> bool:
    if fold(tags.get("operator:type", "")) in PUBLIC_OPERATORS:
        return True
    if fold(tags.get("ownership", "")) in PUBLIC_OWNERSHIP:
        return True
    text = fold(f"{tags.get('name', '')} {tags.get('operator', '')} {tags.get('official_name', '')}")
    # Private clinics often use "özel" in the name; keep those unless a public tag is set.
    if "ozel" in text.split():
        return False
    if any(word in text for word in PUBLIC_WORDS):
        return True
    return bool(_ASM.search(text))


def to_leads(data: dict, categories: list[str], include_chains: bool = False) -> list[Lead]:
    leads: dict[str, Lead] = {}
    for el in data.get("elements", []):
        tags = el.get("tags") or {}
        name = clean(tags.get("name") or "")
        cat = _category(tags, categories)
        # Skip placeholder names such as "17" and mistagged transit stops.
        if not cat or not any(ch.isalpha() for ch in name) or "public_transport" in tags:
            continue
        if is_public(tags) or (is_chain(tags) and not include_chains):
            continue
        osm_id = f"{el['type']}/{el['id']}"
        lat = el.get("lat", (el.get("center") or {}).get("lat"))
        lon = el.get("lon", (el.get("center") or {}).get("lon"))
        lead = Lead(
            osm_id=osm_id, name=name, category=cat, gaps=find_gaps(tags),
            phone=clean(tag_value(tags, "phone")), email=clean(tag_value(tags, "email")),
            website=clean(tag_value(tags, "website")),
            lat=float(lat) if lat is not None else None,
            lon=float(lon) if lon is not None else None,
        )
        match_platforms(lead)
        leads[osm_id] = lead
    return list(leads.values())
