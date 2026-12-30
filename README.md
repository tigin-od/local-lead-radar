<p align="center">
  <img src="docs/banner.svg" alt="Local Lead Radar: find incomplete local listings, rank the gaps, track outreach." width="100%">
</p>

# Local Lead Radar

Find local businesses with incomplete map listings, rank them, and track your outreach in a plain CSV file.

A small command-line tool for web designers and marketing freelancers. It uses OpenStreetMap, needs no API key for the OSM scan, and has zero runtime dependencies. An optional Google cross-check can confirm gaps before you call anyone. Grok can optionally analyse reviews and write outreach drafts.

[![CI](https://github.com/tigin-od/local-lead-radar/actions/workflows/ci.yml/badge.svg)](https://github.com/tigin-od/local-lead-radar/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776AB.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

> Türkçe: OpenStreetMap'te eksik kaydı olan yerel işletmeleri bulur, puanlar ve satış takibini tek bir CSV dosyasında tutar.

## Quick start

Requires Python 3.10 or newer.

```bash
pipx install git+https://github.com/tigin-od/local-lead-radar.git

# Scan a district for reachable businesses with no website listed, and save the top 5
lead-radar scan "Ümraniye, Istanbul" --missing website --reachable -n 5 --save

# Track progress
lead-radar summary
```

You can also run it from a clone without installing: `python3 -m lead_radar --help`.

## Contents

- [The problem](#the-problem)
- [Features](#features)
- [Demo](#demo)
- [Install](#install)
- [Usage](#usage)
- [Sample output](#sample-output)
- [How scoring works](#how-scoring-works)
- [Google cross-check](#google-cross-check)
- [Pipeline](#pipeline)
- [Grok integration](#grok-integration)
- [Built with Grok Bot](#built-with-grok-bot)
- [Limitations](#limitations)
- [Responsible use](#responsible-use)
- [Development](#development)
- [License](#license)

## The problem

Freelancers who sell websites, online booking or listing clean-up to local businesses spend hours clicking through maps and then lose track of who they contacted. Local Lead Radar turns that into three steps: **scan** a district, **research** the promising leads, **follow up** before they go cold.

## Features

- **OpenStreetMap needs no API key.** Searches Nominatim and the Overpass API, by place name or bounding box.
- **Optional Google cross-check.** A field listed on Google is not counted as a gap. Use Places API (New) with `GOOGLE_PLACES_API_KEY`, or import a JSON/CSV file.
- **Gap score from 0 to 100.** Each missing field adds weight, and the least complete listings come first. Unverified gaps are marked OSM-only.
- **Useful filters.** Chains, public institutions and placeholder names are skipped. Narrow to one missing field or to leads you can actually contact.
- **Review and platform signals.** Rating, review count and sampled low-star reviews appear when the Google source provides them. Known booking/profile URLs such as Doktorsitesi are flagged.
- **Pipeline in a CSV.** Seven fixed stages, deduplicated by OSM id, safe to open in a spreadsheet.
- **Weekly summary.** Counts per stage, activity in the last 7 days, and leads stuck in `sent` for more than 14 days.
- **Review themes and drafts.** Works offline with keyword matching and templates, in English or Turkish. Optional Grok integration.
- **Never sends anything.** Drafts stay in your CSV until you decide what to do with them.

## Demo

The recording below is drawn from a live OSM-only scan of Ümraniye, Istanbul on 30 December 2026, then from the offline `reviews`, `draft`, `update` and `summary` commands. Counts, scores, categories and gaps are real. Business names and OSM ids have been replaced. Review text is fictional and comes from [`examples/reviews.txt`](examples/reviews.txt). The recording predates the Google cross-check columns added in 0.2.0.

![Terminal recording of a live scan, review clustering, an unsent draft, and a pipeline summary](docs/terminal-demo.gif)

Still frame of the same scan:

![Terminal output of lead-radar scan with anonymized business names](docs/terminal-scan.png)

## Install

Requires Python 3.10 or newer.

```bash
pipx install git+https://github.com/tigin-od/local-lead-radar.git
```

Or from a clone:

```bash
git clone https://github.com/tigin-od/local-lead-radar.git
cd local-lead-radar
pip install .
```

You can also run it without installing: `python3 -m lead_radar --help`.

## Usage

```bash
# Scan a district for reachable businesses with no website listed, and save the top 5
lead-radar scan "Ümraniye, Istanbul" --missing website --reachable -n 5 --save

# Scan a bounding box (south,west,north,east) for specific categories
lead-radar scan --bbox 52.51,13.40,52.52,13.41 -c dentist,veterinary

# Cross-check against a Google export (no API key)
lead-radar scan "Ümraniye, Istanbul" --google-data examples/google-data.json --verified-only

# Or look up Places API (New) when a key is set
export GOOGLE_PLACES_API_KEY="your_api_key"
lead-radar scan "Ümraniye, Istanbul" --missing website --google-limit 25

# Group negative reviews into themes and attach them to a lead
lead-radar reviews examples/reviews.txt --lead node/1001

# Write a draft (saved to the CSV, never sent)
lead-radar draft node/1001 --offer "online booking and complete map listings" --from Alex

# Track progress
lead-radar update node/1001 sent --note "Emailed the owner"
lead-radar list --stage sent
lead-radar summary
```

Categories: `restaurant`, `cafe`, `dentist`, `clinic`, `veterinary`, `car_repair`, `beauty`, `physiotherapist` (all searched by default), plus `hairdresser`, `bakery` and `gym`.

The pipeline lives in `./leads.csv`. Change it with `--db` or `LEAD_RADAR_DB`. Add `--lang tr` to `reviews` or `draft` for Turkish.

## Sample output

From a live OSM-only scan of Ümraniye, Istanbul in December 2026, before the 0.2.0 verification columns. Counts, scores, categories and gaps are real; business names and OSM ids have been replaced.

```text
Ümraniye, İstanbul, Marmara Bölgesi, Türkiye
191 businesses found, 16 match, showing 5

SCORE  OSM ID     CATEGORY    NAME             GAPS
-----  ---------  ----------  ---------------  ------------------------------------------
80     node/1001  veterinary  Example Vet A    website,opening_hours,social,email,address
80     way/1002   beauty      Example Salon B  website,opening_hours,social,email,address
80     node/1003  restaurant  Example Grill C  website,opening_hours,social,email,address
80     node/1004  restaurant  Example Diner D  website,opening_hours,social,email,address
75     node/1005  veterinary  Example Vet E    website,opening_hours,social,email

Added 5 new lead(s) to leads.csv (0 already tracked).

Data © OpenStreetMap contributors (ODbL)
```

Reviews (fictional, from [`examples/reviews.txt`](examples/reviews.txt)):

```text
5 review(s) analysed (offline)
   2x  Hard to reach by phone  e.g. "Called five times and nobody answered the phone."
   2x  Booking and appointment problems  e.g. "Had to wait 50 minutes past my appointment time."
   1x  Long waiting times  e.g. "Had to wait 50 minutes past my appointment time."
   1x  Wrong hours or listing info  e.g. "The map said open but the place was closed. Wrong opening hours."
   1x  Poor or missing website  e.g. "No website, so I couldn't see the team or book online."
Saved top themes to node/1001.
```

```text
--- DRAFT (offline) - not sent ---
Hi Example Vet A team,

I noticed your OpenStreetMap listing doesn't show a website, opening hours or social media links.

A few customer reviews also mention: hard to reach by phone, booking and appointment problems.

I can help with online booking and complete map listings.

Happy to share a short suggestion if that's useful. If not, I won't follow up.

Best,
Alex
```

An example pipeline after some follow-up:

```text
Pipeline summary: 5 lead(s)
  new              2  ##
  researched       1  #
  message_ready    0
  sent             1  #
  replied          1  #
  won              0
  lost             0
Last 7 days: 5 added, 2 moved forward
Stale in 'sent' (> 14 days): 1
   16d  node/1001  Example Vet A
```

## How scoring works

| Missing field | Points |
| --- | ---: |
| Website | 35 |
| Phone | 20 |
| Opening hours | 20 |
| Social links | 10 |
| Email | 10 |
| Street address | 5 |

**A gap is a hint, not a fact.** OpenStreetMap is volunteer-mapped, so a missing website tag often just means nobody added it. Many places score 100 for that reason. `--missing website --reachable` is usually the best starting filter.

After a Google match, a field listed on Google is removed from the gap list and the score is recalculated. A gap marked with `*` was not confirmed on Google: either the lead is unverified, or Google does not provide that field (email and social links are not in Places API results). `--verified-only` hides unmatched leads.

## Google cross-check

Without a key or `--google-data`, every lead stays `unverified` and the CLI says the gaps are OSM-only.

```bash
# Offline import. Match by osm_id, or by a unique business name.
lead-radar scan "Ümraniye, Istanbul" --google-data places.json
lead-radar scan "Ümraniye, Istanbul" --google-data places.csv
```

JSON records may use simple keys (`osm_id`, `name`, `website`, `phone`, `opening_hours`, `address`, `email`, `social`, `rating`, `review_count`, `reviews`) or a Places API (New) shaped object (`displayName`, `websiteUri`, `nationalPhoneNumber`, …). A key that is absent stays unknown. An empty value on a present key means that source listed nothing for the field.

CSV headers decide which fields are known. If the `website` column exists, an empty cell means the file recorded no website. If the column is missing, website stays unknown.

When `GOOGLE_PLACES_API_KEY` is set, scan looks up unmatched leads with Text Search (New). `--google-limit` caps those lookups (default 25; `0` means no cap). `--no-google` skips the API. Lookups that fail or do not match a similar name stay unverified. The tool does not invent a website, phone, or review.

Fixture output from [`examples/google-data.json`](examples/google-data.json) (not a live Google scan):

```text
SCORE  OSM ID  CATEGORY  NAME         VERIFY  RATING               PLATFORM  GAPS
-----  ------  --------  -----------  ------  -------------------  --------  -------------------------------------
45     node/7  dentist   Demo Dental  google  3.8/11 2 low-star/3  -         opening_hours,social*,email*,address*

* gap is OSM-only; Google did not confirm it.
  node/7 low-star sample: [2] Called twice and nobody answered.
```

Places API (New) can return rating, review count, and up to five reviews. It does not say whether the owner replied, and the five reviews are a relevance sample, not the full review list. If an imported file includes `owner_replied`, that flag is shown; otherwise reply status stays unknown.

Platform matching looks at URLs already on the OSM lead, the Google website, or the import file. Hosts currently recognised: `doktorsitesi.com`, `eniyihekim.com`, `doktorbul.com`, `booksy.com`. A missing match does not mean the business has no profile. If a Doktorsitesi URL is found and the listing still has no website, drafts suggest linking that profile instead of selling a new site.

## Pipeline

```mermaid
flowchart LR
    new --> researched
    researched --> message_ready
    message_ready --> sent
    sent --> replied
    replied --> won
    replied --> lost
    sent -. no reply .-> lost
```

Stages are fixed: `new`, `researched`, `message_ready`, `sent`, `replied`, `won`, `lost`. `reviews --lead` moves a new lead to `researched`, and `draft` moves it to `message_ready`. You set `sent` yourself after sending. Scanning the same area again never duplicates a lead or resets its progress.

## Grok integration

Set an API key from the [Grok Console](https://console.x.ai) to let Grok handle review analysis and drafting:

```bash
export XAI_API_KEY="your_api_key"
lead-radar reviews examples/reviews.txt --lead node/1001
lead-radar draft node/1001 --from Alex
```

| | Offline (default) | With `XAI_API_KEY` |
| --- | --- | --- |
| `reviews` | Keyword matching over 8 themes | Grok groups reviews into recurring complaints |
| `draft` | Fill-in template | Grok writes a short message tailored to the lead |

- Uses the Responses API at `https://api.grok.com/v1/responses` with model `grok-4.7`. Override with `XAI_MODEL` and `XAI_BASE_URL` (for example `https://api.x.ai/v1`).
- Sends only the review text, or the business name, category, gaps, complaint themes and your offer. Phone numbers and email addresses from the CSV are not sent. Requests set `store: false`.
- If the API fails, the tool warns and falls back to the offline version. `--offline` skips Grok entirely.
- The Grok path is covered by mocked tests only. It has not yet been run against the live API.

## Built with Grok Bot

This project started as a one-off research task: I asked my Grok Bot assistant, Kael, to find businesses in Ümraniye with incomplete map listings. That list was useful once and then went stale. I decided what the reusable version should do, and Kael wrote the code and tests, ran it against live OpenStreetMap data, and published this repository. The live run exposed junk results such as shops named "17" and public health centres. A later Ümraniye check found OSM node `8148780692`, `Ümraniye 4 Nolu Sağlık Hizmetleri İstasyonu`, tagged `amenity=clinic` with no `operator:type`; the public-institution filter now excludes that name pattern.

## Limitations

- **A missing tag is not proof.** OpenStreetMap is volunteer-mapped. A gap score is a hint for where to look, not a verified fact about the business. Even a Google-confirmed gap only means that listing omitted the field.
- **Google matching can miss.** Name matching is conservative. An unmatched lead stays unverified. Places API (New) does not return email or social links, so those gaps stay OSM-only after an API lookup.
- **Review replies are usually unknown.** Places API (New) returns at most five reviews and does not include owner replies. Low-star counts in the scan table are from that sample, not from every review.
- **Platform search is URL-only.** The tool does not crawl Doktorsitesi or similar sites. Import or OSM/Google URLs are required for a match.
- **The public filter is name- and tag-based.** It can still miss an untagged institution with an unusual name, and a private clinic that uses a public-sounding name may be skipped.
- **Google Places API (New) is mocked in tests.** This change has not been run against the live Places API.
- **Grok is optional and mocked in tests.** Review clustering and drafting work offline. The Grok path is covered by mocked tests only and has not yet been run against the live API.
- **Nothing is sent.** Drafts stay in the CSV. You decide whether to contact a business.
- **Public map data and reviews you supply.** The tool does not scrape review sites or Google Maps pages.

## Responsible use

- **Public data only.** The tool reads public OpenStreetMap data, optional Google Places API or files you import, and review text you supply. It does not scrape review sites or Google Maps pages.
- **Google Places billing.** API lookups request website, phone, hours, rating and reviews. Those fields are billed by Google at the Places API (New) Enterprise / Atmosphere SKUs. Use `--google-limit` or `--google-data` to control cost.
- **Respect OpenStreetMap.** Results are cached for 24 hours, requests carry an identifying User-Agent, and oversized bounding boxes are refused. Follow the [Nominatim usage policy](https://operations.osmfoundation.org/policies/nominatim/) and the [Overpass API guidance](https://dev.overpass-api.de/overpass-doc/en/preface/commons.html). For heavy or commercial use, point `LEAD_RADAR_OVERPASS_URL` at your own instance.
- **No spam.** Contact a few relevant businesses individually and honour opt-outs.
- **Follow the law.** Sole traders' contact details can be personal data. Comply with KVKK, GDPR and local rules on commercial messages (such as İYS in Türkiye).
- **Attribution.** Map data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), available under the ODbL.

## Development

```bash
pip install -r requirements.txt
pytest
```

Tests run offline and on every push through GitHub Actions. See [CHANGELOG.md](CHANGELOG.md) for release notes.

## License

[MIT](LICENSE) © 2026 Ali Armağan ([tigin-od](https://github.com/tigin-od))
