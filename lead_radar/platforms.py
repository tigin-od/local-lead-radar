"""Detect booking or profile pages on known platforms from URLs already on the lead.

This does not crawl Doktorsitesi or any other site. A missing match does not mean
the business has no profile elsewhere.
"""

from __future__ import annotations

from urllib.parse import urlparse

from lead_radar.scoring import Lead
from lead_radar.textutil import fold

# host suffix -> platform id. Keep the list short and documented.
PLATFORMS: dict[str, str] = {
    "doktorsitesi.com": "doktorsitesi",
    "eniyihekim.com": "eniyihekim",
    "doktorbul.com": "doktorbul",
    "booksy.com": "booksy",
}


def platform_for_url(url: str) -> str:
    host = (urlparse(url if "://" in url else "https://" + url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    for suffix, name in PLATFORMS.items():
        if host == suffix or host.endswith("." + suffix):
            return name
    return ""


def urls_from_lead(lead: Lead, extra: list[str] | None = None) -> list[str]:
    found = []
    for value in (lead.website, *(extra or []), *lead.platform_urls):
        text = (value or "").strip()
        if text and text not in found:
            found.append(text)
    return found


def match_platforms(lead: Lead, extra_urls: list[str] | None = None) -> Lead:
    names, urls = [], []
    for url in urls_from_lead(lead, extra_urls):
        name = platform_for_url(url)
        if name and name not in names:
            names.append(name)
            urls.append(url)
    lead.platforms = names
    lead.platform_urls = urls
    return lead


def platform_pitch(lead_or_row) -> str:
    """Short hint for outreach when a profile page is already known."""
    if isinstance(lead_or_row, Lead):
        names = lead_or_row.platforms
        gaps = lead_or_row.gaps
    else:
        names = [p for p in (lead_or_row.get("platforms") or "").split("|") if p]
        gaps = [g for g in (lead_or_row.get("gaps") or "").split("|") if g]
    if "doktorsitesi" in names and "website" in gaps:
        return "link the existing Doktorsitesi profile on the map listing"
    if names and "website" in gaps:
        return "link the existing " + names[0] + " profile on the map listing"
    return ""


def names_close(a: str, b: str) -> bool:
    fa, fb = fold(a), fold(b)
    if not fa or not fb:
        return False
    if fa == fb or fa in fb or fb in fa:
        return True
    ta, tb = set(fa.split()), set(fb.split())
    inter = len(ta & tb)
    return inter >= 2 and inter / len(ta | tb) >= 0.6
