"""Command-line interface."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from lead_radar import __version__, google, osm, outreach
from lead_radar.pipeline import STAGES, STALE_DAYS, Pipeline, PipelineError
from lead_radar.scoring import GAPS, Lead, rank


def _split(value: str | None) -> list[str]:
    return [p.strip() for p in (value or "").split(",") if p.strip()]


def _table(headers: list[str], rows: list[list[str]]) -> str:
    widths = [max(len(str(r[i])) for r in [headers, *rows]) for i in range(len(headers))]
    widths[:-1] = [min(34, w) for w in widths[:-1]]

    def fmt(r):
        cells = [str(c) if len(str(c)) <= w else str(c)[: w - 1] + "…" for c, w in zip(r, widths)]
        return "  ".join(c.ljust(w) for c, w in zip(cells, widths)).rstrip()

    return "\n".join([fmt(headers), fmt(["-" * w for w in widths]), *map(fmt, rows)])


def _positive(value: str) -> int:
    n = int(value)
    if n < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return n


def _with_fallback(args, grok_fn, offline_fn, *a, **kw):
    if not args.offline and outreach.grok_enabled():
        try:
            return grok_fn(*a, **kw), "grok"
        except outreach.GrokError as exc:
            print(f"warning: {exc}; using offline fallback", file=sys.stderr)
    return offline_fn(*a, **kw), "offline"


def _gap_cell(lead: Lead) -> str:
    return ",".join(lead.gap_label(g) for g in lead.gaps) or "-"


def _rating_cell(lead: Lead) -> str:
    if lead.rating is None and lead.review_count is None:
        return "-"
    rating = f"{lead.rating:g}" if lead.rating is not None else "?"
    count = str(lead.review_count) if lead.review_count is not None else "?"
    extra = f" {len(lead.low_star_reviews)} low-star/{lead.reviews_sampled}" if lead.reviews_sampled else ""
    return f"{rating}/{count}{extra}"


def cmd_scan(args, pipe: Pipeline) -> None:
    cats = _split(args.categories) or osm.DEFAULT_CATEGORIES
    for cat in cats:
        if cat not in osm.CATEGORIES:
            raise osm.OsmError(f"unknown category '{cat}'. Choose from: {', '.join(osm.CATEGORIES)}")
    if args.missing and args.missing not in GAPS:
        raise osm.OsmError(f"unknown gap '{args.missing}'. Choose from: {', '.join(GAPS)}")
    if args.google_limit < 0:
        raise osm.OsmError("--google-limit must be 0 or greater")
    if args.bbox:
        bbox = osm.parse_bbox(args.bbox)
        query, where = osm.build_query(cats, bbox=bbox), args.bbox
    else:
        area_id, where = osm.resolve_area(args.area)
        query = osm.build_query(cats, area_id=area_id)
    found = osm.to_leads(osm.fetch(query), cats, include_chains=args.include_chains)
    records = google.load_places(args.google_data) if args.google_data else []
    key = "" if args.no_google else google.api_key()
    ranked = rank(found)
    stats = google.cross_check(
        ranked, records=records, key=key, area=where, limit=args.google_limit,
        pause=0.05 if key else 0.0,
    )
    leads = [l for l in rank(found)
             if l.score >= args.min_score
             and (not args.missing or args.missing in l.gaps)
             and (not args.reachable or l.phone or l.email)
             and (not args.verified_only or l.verification == "google")]
    shown = leads[: args.limit]
    added = None
    if args.save:
        added = sum(pipe.add(l) for l in shown)
        pipe.save()
    notes = []
    if not records and not key:
        notes.append("Gaps are OSM-only (unverified). Pass --google-data or set GOOGLE_PLACES_API_KEY to cross-check Google.")
    elif stats["unverified"]:
        notes.append(f"{stats['unverified']} lead(s) stayed unverified; their gaps are OSM-only.")
    if stats["api_errors"]:
        notes.append(f"{stats['api_errors']} Google lookup(s) failed; those leads stayed unverified.")
    if key and args.google_limit and stats["api_lookups"] >= args.google_limit and stats["unverified"]:
        notes.append(f"Google API lookups capped at --google-limit {args.google_limit}. Use 0 for no cap.")
    if args.json:
        print(json.dumps({
            "area": where, "found": len(found), "matched": len(leads), "added": added,
            "google": stats,
            "leads": [{
                "osm_id": l.osm_id, "name": l.name, "category": l.category, "score": l.score,
                "gaps": l.gaps, "osm_only_gaps": l.osm_only_gaps, "google_filled": l.google_filled,
                "verification": l.verification, "rating": l.rating, "review_count": l.review_count,
                "low_star_reviews": l.low_star_reviews, "reviews_sampled": l.reviews_sampled,
                "platforms": l.platforms, "platform_urls": l.platform_urls,
                "url": l.osm_url, "google_maps_uri": l.google_maps_uri,
            } for l in shown],
        }, ensure_ascii=False, indent=2))
        return
    print(f"{where}\n{len(found)} businesses found, {len(leads)} match, showing {len(shown)}\n")
    if shown:
        print(_table(
            ["SCORE", "OSM ID", "CATEGORY", "NAME", "VERIFY", "RATING", "PLATFORM", "GAPS"],
            [[str(l.score), l.osm_id, l.category, l.name, l.verification, _rating_cell(l),
              ",".join(l.platforms) or "-", _gap_cell(l)] for l in shown],
        ))
        if any(l.osm_only_gaps for l in shown):
            print("\n* gap is OSM-only; Google did not confirm it.")
        for lead in shown:
            if lead.low_star_reviews:
                sample = lead.low_star_reviews[0]
                replied = sample.get("owner_replied")
                reply = "" if replied is None else (" owner replied" if replied else " no owner reply in source")
                print(f"  {lead.osm_id} low-star sample: [{sample.get('rating')}] {sample.get('text', '')[:80]}{reply}")
    for note in notes:
        print(note)
    if added is not None:
        print(f"\nAdded {added} new lead(s) to {pipe.path} ({len(shown) - added} already tracked).")
    print("\nData © OpenStreetMap contributors (ODbL)")
    if any(l.verification == "google" for l in shown):
        print("Google place data used for verification. Unknown fields were left unknown.")


def cmd_add(args, pipe: Pipeline) -> None:
    gaps = _split(args.gaps)
    bad = [g for g in gaps if g not in GAPS]
    if bad:
        raise PipelineError(f"unknown gap(s): {', '.join(bad)}. Choose from: {', '.join(GAPS)}")
    if not pipe.add(Lead(args.osm_id, args.name, args.category, gaps), stage=args.stage):
        raise PipelineError(f"'{args.osm_id}' is already in the pipeline")
    pipe.save()
    print(f"Added {args.osm_id} ({args.name}) at stage '{args.stage}'.")


def cmd_update(args, pipe: Pipeline) -> None:
    if not args.stage and not args.note:
        raise PipelineError("give a stage and/or --note")
    row = pipe.update(args.osm_id, stage=args.stage, note=args.note)
    pipe.save()
    print(f"{row['osm_id']} ({row['name']}): {row['stage']} since {row['updated']}")


def cmd_list(args, pipe: Pipeline) -> None:
    rows = [r for r in pipe.rows.values() if not args.stage or r["stage"] == args.stage]
    if not rows:
        print("No leads.")
        return
    rows.sort(key=lambda r: (STAGES.index(r["stage"]), -int(r["score"] or 0) if r["score"].isdigit() else 0))
    print(_table(["STAGE", "SCORE", "OSM ID", "NAME", "UPDATED"],
                 [[r["stage"], r["score"], r["osm_id"], r["name"], r["updated"]] for r in rows]))


def cmd_reviews(args, pipe: Pipeline) -> None:
    if args.lead:
        pipe.get(args.lead)
    text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text(encoding="utf-8")
    reviews = outreach.parse_reviews(text)
    if not reviews:
        raise PipelineError("no 1-3 star reviews found in the input")
    clusters, source = _with_fallback(args, outreach.cluster_grok, outreach.cluster_offline, reviews, lang=args.lang)
    print(f"{len(reviews)} review(s) analysed ({source})")
    for c in clusters:
        print(f"  {c['count']:>2}x  {c['theme']}  e.g. \"{c['example']}\"")
    if not clusters:
        print("  No recurring themes recognised.")
    if args.lead and clusters:
        row = pipe.get(args.lead)
        pipe.update(args.lead, stage="researched" if row["stage"] == "new" else None,
                    complaints="|".join(c["theme"] for c in clusters[:3]))
        pipe.save()
        print(f"Saved top themes to {args.lead}.")


def cmd_draft(args, pipe: Pipeline) -> None:
    row = pipe.get(args.osm_id)
    draft, source = _with_fallback(args, outreach.draft_grok, outreach.draft_offline, row,
                                   offer=args.offer, sender=args.sender, lang=args.lang)
    stage = "message_ready" if row["stage"] in ("new", "researched") else None
    pipe.update(args.osm_id, stage=stage, draft=draft)
    pipe.save()
    print(f"--- DRAFT ({source}) - not sent ---\n{draft}")


def cmd_summary(args, pipe: Pipeline) -> None:
    s = pipe.summary(stale_days=args.stale_days)
    if args.json:
        print(json.dumps(s, ensure_ascii=False, indent=2))
        return
    print(f"Pipeline summary: {s['total']} lead(s)")
    for stage, n in s["counts"].items():
        print(f"  {stage:<14}{n:>4}  {'#' * min(n, 40)}".rstrip())
    print(f"Last 7 days: {s['added_7d']} added, {s['moved_7d']} moved forward")
    print(f"Stale in 'sent' (> {args.stale_days} days): {len(s['stale'])}")
    for item in s["stale"]:
        print(f"  {item['days']:>3}d  {item['osm_id']}  {item['name']}")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="lead-radar", description="Find local businesses with incomplete "
                                "map listings and track them through a pipeline.")
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--db", default=os.environ.get("LEAD_RADAR_DB", "leads.csv"), help="pipeline CSV (default: leads.csv)")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="find and rank businesses")
    where = s.add_mutually_exclusive_group(required=True)
    where.add_argument("area", nargs="?", help='district or city, e.g. "Ümraniye, Istanbul"')
    where.add_argument("--bbox", help="south,west,north,east")
    s.add_argument("-c", "--categories", help="comma-separated: " + ",".join(osm.CATEGORIES))
    s.add_argument("-n", "--limit", type=_positive, default=20)
    s.add_argument("--min-score", type=int, default=1, help="minimum gap score 0-100")
    s.add_argument("--missing", help="only leads missing this field, e.g. website")
    s.add_argument("--reachable", action="store_true", help="only leads with a phone or email")
    s.add_argument("--include-chains", action="store_true", help="keep branded chain businesses")
    s.add_argument("--save", action="store_true", help="add the shown leads to the pipeline")
    s.add_argument("--json", action="store_true")
    s.add_argument("--google-data", help="JSON or CSV of Google place records for offline cross-check")
    s.add_argument("--google-limit", type=int, default=25,
                   help="max Google Places API lookups when a key is set (0 = no cap, default 25)")
    s.add_argument("--no-google", action="store_true", help="skip the Google Places API even if a key is set")
    s.add_argument("--verified-only", action="store_true", help="only show leads matched to a Google place")
    s.set_defaults(func=cmd_scan)

    s = sub.add_parser("add", help="add one lead by hand")
    s.add_argument("osm_id")
    s.add_argument("name")
    s.add_argument("--category", default="other")
    s.add_argument("--gaps", help="comma-separated: " + ",".join(GAPS))
    s.add_argument("--stage", default="new", choices=STAGES)
    s.set_defaults(func=cmd_add)

    s = sub.add_parser("update", help="move a lead to another stage or add a note")
    s.add_argument("osm_id")
    s.add_argument("stage", nargs="?", choices=STAGES)
    s.add_argument("--note")
    s.set_defaults(func=cmd_update)

    s = sub.add_parser("list", help="list tracked leads")
    s.add_argument("--stage", choices=STAGES)
    s.set_defaults(func=cmd_list)

    def ai_flags(s):
        s.add_argument("--lang", choices=("en", "tr"), default="en")
        s.add_argument("--offline", action="store_true", help="never call Grok, even with a key")

    s = sub.add_parser("reviews", help="cluster 1-3 star reviews into complaint themes")
    s.add_argument("file", help="text file, one review per line, or - for stdin")
    s.add_argument("--lead", help="OSM id to attach the themes to")
    ai_flags(s)
    s.set_defaults(func=cmd_reviews)

    s = sub.add_parser("draft", help="write an outreach draft (never sends)")
    s.add_argument("osm_id")
    s.add_argument("--offer", default="", help="what you offer")
    s.add_argument("--from", dest="sender", default="", help="your name")
    ai_flags(s)
    s.set_defaults(func=cmd_draft)

    s = sub.add_parser("summary", help="weekly pipeline summary")
    s.add_argument("--stale-days", type=_positive, default=STALE_DAYS)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_summary)
    return p


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    # argparse would read a negative latitude as an option.
    for i in range(len(argv) - 1):
        if argv[i] == "--bbox" and argv[i + 1].startswith("-"):
            argv[i:i + 2] = ["--bbox=" + argv[i + 1]]
            break
    args = build_parser().parse_args(argv)
    try:
        args.func(args, Pipeline(args.db))
    except (osm.OsmError, google.GoogleError, PipelineError, OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130
    return 0
