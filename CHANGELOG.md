# Changelog

## 0.2.0 — 2026-12-30

Leads are checked more carefully before outreach.

- Optional Google cross-check. Set `GOOGLE_PLACES_API_KEY` to look up Places API (New), or pass `--google-data` with a JSON/CSV file. A field listed on Google is no longer counted as a gap. Unknown stays unknown.
- Each lead now has a verification status: `google` or `unverified`. Scan output marks OSM-only gaps with `*`.
- Rating, review count, and low-star reviews are shown when the Google source provides them. Places API (New) does not say whether the owner replied.
- Platform matching from URLs already on the lead or in the import file, including Doktorsitesi. The tool does not crawl those sites.
- Tighter public-institution filter, including names such as `Sağlık Hizmetleri`, ASCII spellings, `Devlet Hastanesi`, `Belediyesi`, ASM, and `operator:type` / `ownership` tags. Verified against OSM node `8148780692` (`Ümraniye 4 Nolu Sağlık Hizmetleri İstasyonu`).
- Pipeline CSV stores the new verification, review, and platform fields. Older CSV files still load.

## 0.1.0 — 2026-12-29

- First release: OpenStreetMap scan, gap score, CSV pipeline, offline review themes, and optional Grok drafts.
