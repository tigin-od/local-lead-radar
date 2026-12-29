"""Score how incomplete a business listing is."""

from __future__ import annotations

from dataclasses import dataclass, field

# gap -> (weight, OSM tags that fill it). Weights add up to 100.
GAPS: dict[str, tuple[int, tuple[str, ...]]] = {
    "website": (35, ("website", "contact:website", "url")),
    "phone": (20, ("phone", "contact:phone", "mobile", "contact:mobile", "contact:whatsapp")),
    "opening_hours": (20, ("opening_hours",)),
    "social": (10, (
        "contact:instagram", "contact:facebook", "contact:twitter", "contact:x",
        "contact:tiktok", "contact:linkedin", "contact:youtube", "instagram", "facebook",
    )),
    "email": (10, ("email", "contact:email")),
    "address": (5, ("addr:street", "addr:full", "addr:place", "addr:housenumber")),
}


def tag_value(tags: dict[str, str], gap: str) -> str:
    for key in GAPS[gap][1]:
        value = (tags.get(key) or "").strip()
        if value:
            return value
    return ""


def find_gaps(tags: dict[str, str]) -> list[str]:
    return [gap for gap in GAPS if not tag_value(tags, gap)]


def gap_score(gaps: list[str]) -> int:
    """0 = complete listing, 100 = every tracked field is missing."""
    return sum(GAPS[gap][0] for gap in set(gaps))


def is_chain(tags: dict[str, str]) -> bool:
    return bool(tags.get("brand") or tags.get("brand:wikidata"))


@dataclass
class Lead:
    osm_id: str
    name: str
    category: str
    gaps: list[str] = field(default_factory=list)
    phone: str = ""
    email: str = ""
    website: str = ""

    @property
    def score(self) -> int:
        return gap_score(self.gaps)

    @property
    def osm_url(self) -> str:
        return f"https://www.openstreetmap.org/{self.osm_id}"


def rank(leads: list[Lead]) -> list[Lead]:
    """Highest gap score first. On ties, reachable leads (with a phone) come first."""
    return sorted(leads, key=lambda l: (-l.score, "phone" in l.gaps, l.name.casefold(), l.osm_id))
