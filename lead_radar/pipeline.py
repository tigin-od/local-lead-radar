"""CSV-backed lead pipeline with a fixed set of stages."""

from __future__ import annotations

import csv
import os
import re
import tempfile
from datetime import date
from pathlib import Path

from lead_radar.scoring import Lead

STAGES = ("new", "researched", "message_ready", "sent", "replied", "won", "lost")
STALE_DAYS = 14
COLUMNS = [
    "osm_id", "name", "category", "score", "gaps", "stage", "added", "updated",
    "phone", "email", "website", "complaints", "notes", "draft",
    "verification", "osm_gaps", "osm_only_gaps", "google_filled",
    "rating", "review_count", "low_star_reviews", "reviews_sampled",
    "platforms", "platform_urls", "google_maps_uri", "google_place_id",
]
OSM_ID = re.compile(r"^(node|way|relation)/\d+$")


class PipelineError(ValueError):
    pass


def check_stage(stage: str) -> str:
    if stage not in STAGES:
        raise PipelineError(f"unknown stage '{stage}'. Valid stages: {', '.join(STAGES)}")
    return stage


def _escape(value: str) -> str:
    """Stop spreadsheet apps from running OSM text as a formula."""
    return "'" + value if value[:1] in ("=", "+", "-", "@", "\t", "\r", "'") else value


def _unescape(value: str) -> str:
    return value[1:] if value.startswith("'") else value


class Pipeline:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.rows: dict[str, dict[str, str]] = {}
        if self.path.exists():
            with self.path.open(newline="", encoding="utf-8-sig") as fh:
                reader = csv.DictReader(fh)
                missing = {"osm_id", "name", "stage", "updated"} - set(reader.fieldnames or [])
                if missing:
                    raise PipelineError(f"{self.path} is not a pipeline file (missing: {', '.join(sorted(missing))})")
                for raw in reader:
                    row = {c: _unescape(raw.get(c) or "") for c in COLUMNS}
                    if not row["verification"]:
                        row["verification"] = "unverified"
                    check_stage(row["stage"])
                    self.rows[row["osm_id"]] = row

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".leads-", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=COLUMNS)
                writer.writeheader()
                for row in self.rows.values():
                    writer.writerow({c: _escape(row.get(c, "")) for c in COLUMNS})
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def add(self, lead: Lead, today: date | None = None, stage: str = "new") -> bool:
        """Add a lead. Returns False (and keeps the existing row) if the OSM id is known."""
        check_stage(stage)
        if not OSM_ID.match(lead.osm_id):
            raise PipelineError(f"invalid OSM id '{lead.osm_id}' (expected e.g. node/123)")
        if lead.osm_id in self.rows:
            return False
        day = (today or date.today()).isoformat()
        row = dict.fromkeys(COLUMNS, "")
        low = "|".join(
            f"{r.get('rating') or '?'}:{r.get('text', '')}" for r in lead.low_star_reviews if r.get("text")
        )
        row.update(
            osm_id=lead.osm_id, name=lead.name, category=lead.category, score=str(lead.score),
            gaps="|".join(lead.gaps), stage=stage, added=day, updated=day,
            phone=lead.phone, email=lead.email, website=lead.website,
            verification=lead.verification or "unverified",
            osm_gaps="|".join(lead.osm_gaps), osm_only_gaps="|".join(lead.osm_only_gaps),
            google_filled="|".join(lead.google_filled),
            rating="" if lead.rating is None else str(lead.rating),
            review_count="" if lead.review_count is None else str(lead.review_count),
            low_star_reviews=low, reviews_sampled=str(lead.reviews_sampled or ""),
            platforms="|".join(lead.platforms), platform_urls="|".join(lead.platform_urls),
            google_maps_uri=lead.google_maps_uri, google_place_id=lead.google_place_id,
        )
        self.rows[lead.osm_id] = row
        return True

    def get(self, osm_id: str) -> dict[str, str]:
        try:
            return self.rows[osm_id]
        except KeyError:
            raise PipelineError(f"no lead '{osm_id}' in {self.path}") from None

    def update(self, osm_id: str, stage: str | None = None, note: str | None = None,
               today: date | None = None, **fields: str) -> dict[str, str]:
        row = self.get(osm_id)
        if stage is not None:
            check_stage(stage)
            if stage != row["stage"]:
                row["stage"] = stage
                row["updated"] = (today or date.today()).isoformat()
        if note:
            row["notes"] = f"{row['notes']} | {note}" if row["notes"] else note
        row.update(fields)
        return row

    def summary(self, today: date | None = None, stale_days: int = STALE_DAYS) -> dict:
        today = today or date.today()
        counts = dict.fromkeys(STAGES, 0)
        stale, moved, added = [], 0, 0
        for row in self.rows.values():
            counts[row["stage"]] += 1
            age = _age(row["updated"], today)
            added_age = _age(row["added"], today)
            if added_age is not None and 0 <= added_age < 7:
                added += 1
            if age is not None and 0 <= age < 7 and row["stage"] != "new":
                moved += 1
            if row["stage"] == "sent" and age is not None and age > stale_days:
                stale.append({"osm_id": row["osm_id"], "name": row["name"], "days": age})
        stale.sort(key=lambda s: -s["days"])
        return {"total": len(self.rows), "counts": counts, "added_7d": added,
                "moved_7d": moved, "stale": stale}


def _age(value: str, today: date) -> int | None:
    try:
        return (today - date.fromisoformat(value)).days
    except ValueError:
        return None
