"""Cross-check OSM leads against Google place data. Unknown stays unknown."""

from __future__ import annotations

import csv
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from lead_radar.osm import USER_AGENT, _cached
from lead_radar.platforms import match_platforms, names_close
from lead_radar.scoring import GOOGLE_FIELDS, Lead
from lead_radar.textutil import clean

PLACES_URL = "https://places.googleapis.com/v1/places:searchText"
# websiteUri / phone / hours / rating bill Enterprise; reviews bill Atmosphere.
FIELD_MASK = ",".join((
    "places.id", "places.displayName", "places.formattedAddress", "places.location",
    "places.googleMapsUri", "places.websiteUri", "places.nationalPhoneNumber",
    "places.internationalPhoneNumber", "places.regularOpeningHours",
    "places.rating", "places.userRatingCount", "places.reviews",
))
API_KNOWN = set(GOOGLE_FIELDS)
LOW_STAR = 3
CACHE_PREFIX = "google:"


class GoogleError(RuntimeError):
    pass


def api_key() -> str:
    return (os.environ.get("GOOGLE_PLACES_API_KEY") or "").strip()


@dataclass
class GooglePlace:
    name: str = ""
    osm_id: str = ""
    place_id: str = ""
    maps_uri: str = ""
    lat: float | None = None
    lon: float | None = None
    values: dict[str, str] = field(default_factory=dict)
    known_fields: set[str] = field(default_factory=set)
    rating: float | None = None
    review_count: int | None = None
    reviews: list[dict] = field(default_factory=list)
    extra_urls: list[str] = field(default_factory=list)


def _digits(value: str) -> str:
    return "".join(ch for ch in value if ch.isdigit())


def _as_float(value) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _as_int(value) -> int | None:
    if value in (None, ""):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _review_text(item) -> str:
    if isinstance(item, str):
        return clean(item)
    if not isinstance(item, dict):
        return ""
    for key in ("text", "originalText"):
        block = item.get(key)
        if isinstance(block, dict) and block.get("text"):
            return clean(str(block["text"]))
        if isinstance(block, str) and block.strip():
            return clean(block)
    return clean(str(item.get("comment") or ""))


def parse_reviews(raw) -> list[dict]:
    """Keep rating and text. owner_replied is copied only when the source provides it."""
    if raw in (None, ""):
        return []
    if isinstance(raw, str):
        items = []
        for part in raw.split("|"):
            part = part.strip()
            if not part:
                continue
            rating, _, text = part.partition(":")
            items.append({"rating": rating.strip(), "text": text.strip() or part})
        raw = items
    reviews = []
    for item in raw:
        if isinstance(item, str):
            reviews.append({"rating": None, "text": clean(item)})
            continue
        if not isinstance(item, dict):
            continue
        rating = _as_int(item.get("rating"))
        review = {"rating": rating, "text": _review_text(item)}
        if "owner_replied" in item:
            review["owner_replied"] = bool(item["owner_replied"])
        reviews.append(review)
    return reviews


def _hours_value(raw) -> str:
    if raw in (None, "", [], {}):
        return ""
    if isinstance(raw, str):
        return clean(raw)
    if isinstance(raw, dict):
        days = raw.get("weekdayDescriptions") or raw.get("weekday_text") or []
        if days:
            return clean("; ".join(str(d) for d in days))
        if raw.get("periods") or raw.get("openNow") is not None:
            return "listed"
    return ""


def _display_name(raw) -> str:
    if isinstance(raw, dict):
        return clean(str(raw.get("text") or ""))
    return clean(str(raw or ""))


def place_from_mapping(raw: dict, known: set[str] | None = None) -> GooglePlace:
    """Build a place record. A field is known only when the source actually provided it."""
    aliases = {
        "website": ("website", "websiteUri", "website_uri"),
        "phone": ("phone", "nationalPhoneNumber", "internationalPhoneNumber", "national_phone"),
        "opening_hours": ("opening_hours", "regularOpeningHours", "hours"),
        "address": ("address", "formattedAddress", "formatted_address"),
        "email": ("email",),
        "social": ("social", "instagram", "facebook"),
    }
    values, known_fields = {}, set()
    source_keys = set(raw)
    for gap, keys in aliases.items():
        present = [k for k in keys if k in source_keys]
        if known is not None:
            if gap not in known:
                continue
            known_fields.add(gap)
            values[gap] = clean(str(raw.get(present[0], "") if present else ""))
            continue
        if not present:
            continue
        known_fields.add(gap)
        key = present[0]
        values[gap] = _hours_value(raw.get(key)) if gap == "opening_hours" else clean(str(raw.get(key) or ""))
    loc = raw.get("location") if isinstance(raw.get("location"), dict) else {}
    extra = []
    for key in ("website", "websiteUri", "platform_url", "platforms"):
        val = raw.get(key)
        if isinstance(val, str) and val.strip():
            extra.append(val.strip())
        elif isinstance(val, list):
            extra.extend(str(v).strip() for v in val if str(v).strip())
    rating = raw.get("rating")
    count = raw.get("review_count", raw.get("userRatingCount", raw.get("user_ratings_total")))
    reviews_raw = raw["reviews"] if "reviews" in raw else raw.get("low_star_reviews")
    return GooglePlace(
        name=_display_name(raw.get("displayName") or raw.get("name")),
        osm_id=clean(str(raw.get("osm_id") or "")),
        place_id=clean(str(raw.get("place_id") or raw.get("id") or "")),
        maps_uri=clean(str(raw.get("google_maps_uri") or raw.get("googleMapsUri") or "")),
        lat=_as_float(raw.get("lat", loc.get("latitude"))),
        lon=_as_float(raw.get("lon", loc.get("longitude"))),
        values=values,
        known_fields=known_fields,
        rating=_as_float(rating) if rating not in (None, "") else None,
        review_count=_as_int(count),
        reviews=parse_reviews(reviews_raw) if reviews_raw not in (None, "") or "reviews" in raw else [],
        extra_urls=extra,
    )


def place_from_api(raw: dict) -> GooglePlace:
    """Places API (New): requested fields that are absent mean Google did not list them."""
    mapped = {
        "id": raw.get("id", ""),
        "displayName": raw.get("displayName"),
        "formattedAddress": raw.get("formattedAddress", ""),
        "location": raw.get("location") or {},
        "googleMapsUri": raw.get("googleMapsUri", ""),
        "websiteUri": raw.get("websiteUri", ""),
        "nationalPhoneNumber": raw.get("nationalPhoneNumber") or raw.get("internationalPhoneNumber") or "",
        "regularOpeningHours": raw.get("regularOpeningHours") or {},
        "rating": raw.get("rating"),
        "userRatingCount": raw.get("userRatingCount"),
        "reviews": raw.get("reviews") or [],
    }
    place = place_from_mapping(mapped, known=API_KNOWN)
    # Email and social are not in the Places payload; leave them unknown.
    if "rating" not in raw:
        place.rating = None
    if "userRatingCount" not in raw:
        place.review_count = None
    if "reviews" not in raw:
        place.reviews = []
    return place


def load_places(path: str | Path) -> list[GooglePlace]:
    path = Path(path)
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".csv":
        reader = csv.DictReader(text.splitlines())
        headers = set(reader.fieldnames or [])
        known = set()
        header_map = {
            "website": "website", "phone": "phone", "opening_hours": "opening_hours",
            "address": "address", "email": "email", "social": "social",
        }
        for header, gap in header_map.items():
            if header in headers:
                known.add(gap)
        return [place_from_mapping(row, known=known) for row in reader]
    data = json.loads(text)
    if isinstance(data, dict):
        rows = data.get("places") or data.get("results") or []
    elif isinstance(data, list):
        rows = data
    else:
        raise GoogleError(f"{path} must contain a JSON list or an object with a 'places' list")
    places = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        if "displayName" in row or "websiteUri" in row or "nationalPhoneNumber" in row:
            place = place_from_api(row)
            if row.get("osm_id"):
                place.osm_id = clean(str(row["osm_id"]))
            places.append(place)
        else:
            places.append(place_from_mapping(row))
    return places


def match_record(lead: Lead, places: list[GooglePlace]) -> GooglePlace | None:
    by_id = [p for p in places if p.osm_id and p.osm_id == lead.osm_id]
    if len(by_id) == 1:
        return by_id[0]
    if len(by_id) > 1:
        return None
    named = [p for p in places if p.name and names_close(lead.name, p.name)]
    if lead.phone:
        phone_hits = [p for p in named if _digits(p.values.get("phone", ""))[-7:] == _digits(lead.phone)[-7:]
                      and len(_digits(lead.phone)) >= 7]
        if len(phone_hits) == 1:
            return phone_hits[0]
    if len(named) == 1:
        return named[0]
    return None


def pick_api_match(lead: Lead, payload: dict) -> GooglePlace | None:
    candidates = [place_from_api(item) for item in payload.get("places") or [] if isinstance(item, dict)]
    named = [p for p in candidates if names_close(lead.name, p.name)]
    if lead.lat is not None and lead.lon is not None:
        nearby = []
        for place in named:
            if place.lat is None or place.lon is None:
                nearby.append(place)
                continue
            if abs(place.lat - lead.lat) <= 0.02 and abs(place.lon - lead.lon) <= 0.02:
                nearby.append(place)
        named = nearby or named
    return named[0] if named else None


def lookup_place(lead: Lead, key: str, area: str = "") -> GooglePlace | None:
    query = " ".join(part for part in (lead.name, area) if part).strip()
    body: dict = {"textQuery": query, "pageSize": 3}
    if lead.lat is not None and lead.lon is not None:
        body["locationBias"] = {"circle": {"center": {"latitude": lead.lat, "longitude": lead.lon}, "radius": 1500.0}}
    cache_key = CACHE_PREFIX + json.dumps({"q": query, "lat": lead.lat, "lon": lead.lon, "mask": FIELD_MASK}, sort_keys=True)

    def fetch():
        req = urllib.request.Request(
            PLACES_URL, data=json.dumps(body).encode(), method="POST",
            headers={
                "Content-Type": "application/json",
                "X-Goog-Api-Key": key,
                "X-Goog-FieldMask": FIELD_MASK,
                "User-Agent": USER_AGENT,
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:200]
            raise GoogleError(f"Google Places API returned HTTP {exc.code}: {detail}") from None
        except (OSError, ValueError) as exc:
            raise GoogleError(f"Google Places API request failed: {exc}") from exc

    payload = _cached(cache_key, fetch)
    return pick_api_match(lead, payload)


def apply_google(lead: Lead, place: GooglePlace) -> Lead:
    """Drop a gap only when Google listed that field. Do not invent missing values."""
    lead.osm_gaps = list(lead.osm_gaps or lead.gaps)
    filled = []
    remaining = []
    osm_only = []
    for gap in lead.osm_gaps:
        if gap in place.known_fields and place.values.get(gap):
            filled.append(gap)
            if gap == "phone" and not lead.phone:
                lead.phone = place.values[gap]
            elif gap == "website" and not lead.website:
                lead.website = place.values[gap]
            elif gap == "email" and not lead.email:
                lead.email = place.values[gap]
            continue
        remaining.append(gap)
        if gap not in place.known_fields:
            osm_only.append(gap)
    lead.gaps = remaining
    lead.google_filled = filled
    lead.osm_only_gaps = osm_only
    lead.verification = "google"
    lead.google_place_id = place.place_id
    lead.google_maps_uri = place.maps_uri
    if place.rating is not None:
        lead.rating = place.rating
    if place.review_count is not None:
        lead.review_count = place.review_count
    lead.reviews_sampled = len(place.reviews)
    lead.low_star_reviews = [r for r in place.reviews if r.get("rating") is not None and r["rating"] <= LOW_STAR]
    match_platforms(lead, place.extra_urls)
    return lead


def mark_unverified(lead: Lead) -> Lead:
    lead.verification = "unverified"
    lead.osm_gaps = list(lead.osm_gaps or lead.gaps)
    lead.osm_only_gaps = list(lead.gaps)
    lead.google_filled = []
    return lead


def cross_check(
    leads: list[Lead],
    *,
    records: list[GooglePlace] | None = None,
    key: str = "",
    area: str = "",
    limit: int = 25,
    lookup=None,
    pause: float = 0.0,
) -> dict:
    """Match file records first, then optional API lookups. Failed lookups stay unverified."""
    records = records or []
    lookup = lookup or lookup_place
    stats = {"file_matches": 0, "api_lookups": 0, "api_matches": 0, "unverified": 0, "api_errors": 0}
    api_budget = None if limit == 0 else max(0, limit)
    for lead in leads:
        place = match_record(lead, records) if records else None
        if place:
            apply_google(lead, place)
            stats["file_matches"] += 1
            continue
        can_call = bool(key) and (api_budget is None or stats["api_lookups"] < api_budget)
        if can_call:
            try:
                place = lookup(lead, key, area)
                stats["api_lookups"] += 1
                if pause:
                    time.sleep(pause)
            except GoogleError:
                stats["api_errors"] += 1
                stats["api_lookups"] += 1
                place = None
            if place:
                apply_google(lead, place)
                stats["api_matches"] += 1
                continue
        mark_unverified(lead)
        stats["unverified"] += 1
    return stats


def low_star_summary(lead: Lead) -> str:
    if lead.rating is None and lead.review_count is None and not lead.low_star_reviews:
        return ""
    parts = []
    if lead.rating is not None:
        parts.append(f"{lead.rating:g}")
    if lead.review_count is not None:
        parts.append(f"{lead.review_count} reviews")
    if lead.reviews_sampled:
        parts.append(f"{len(lead.low_star_reviews)} low-star in {lead.reviews_sampled} sampled")
    return ", ".join(parts)
