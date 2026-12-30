import io
import json

import pytest

from lead_radar import cli, google, osm
from lead_radar.google import (
    GooglePlace, apply_google, cross_check, load_places, match_record, place_from_api, place_from_mapping,
)
from lead_radar.scoring import Lead


def lead(**kw):
    data = dict(osm_id="node/7", name="Demo Dental", category="dentist",
                gaps=["website", "phone", "opening_hours", "social", "email", "address"])
    data.update(kw)
    return Lead(**data)


def test_file_match_drops_google_website_and_keeps_unknown_email(tmp_path):
    path = tmp_path / "g.json"
    path.write_text(json.dumps({"places": [{
        "osm_id": "node/7", "name": "Demo Dental",
        "website": "https://demodental.example", "phone": "+90 216 111 11 11",
        "rating": 4.1, "review_count": 9,
        "reviews": [{"rating": 1, "text": "No answer", "owner_replied": False}],
    }]}), encoding="utf-8")
    places = load_places(path)
    item = lead()
    apply_google(item, places[0])
    assert item.verification == "google"
    assert "website" not in item.gaps and "phone" not in item.gaps
    assert item.website == "https://demodental.example"
    assert "email" in item.gaps and "email" in item.osm_only_gaps
    assert "opening_hours" in item.gaps and "opening_hours" in item.osm_only_gaps
    assert item.rating == 4.1 and item.review_count == 9
    assert item.low_star_reviews[0]["owner_replied"] is False


def test_known_empty_google_field_stays_a_gap():
    item = lead(gaps=["website", "email"])
    place = place_from_mapping({"name": "Demo Dental", "website": ""})
    apply_google(item, place)
    assert item.gaps == ["website", "email"]
    assert "website" not in item.osm_only_gaps
    assert "email" in item.osm_only_gaps


def test_absent_json_key_stays_unknown():
    place = place_from_mapping({"name": "Demo Dental", "phone": "+90 1"})
    assert "website" not in place.known_fields
    assert "phone" in place.known_fields


def test_csv_header_makes_empty_cell_known(tmp_path):
    path = tmp_path / "g.csv"
    path.write_text("osm_id,name,website,phone\nnode/7,Demo Dental,,+90 216 1\n", encoding="utf-8")
    place = load_places(path)[0]
    assert "website" in place.known_fields and place.values["website"] == ""
    assert "email" not in place.known_fields


def test_ambiguous_name_does_not_match():
    item = lead()
    places = [GooglePlace(name="Demo Dental"), GooglePlace(name="Demo Dental Clinic")]
    assert match_record(item, places) is None


def test_api_payload_treats_missing_website_as_google_gap():
    place = place_from_api({
        "id": "ChIJdemo",
        "displayName": {"text": "Demo Dental"},
        "nationalPhoneNumber": "0216 000 00 00",
        "rating": 3.2,
        "userRatingCount": 4,
        "reviews": [{"rating": 2, "text": {"text": "Nobody answered."}}],
    })
    assert "website" in place.known_fields and place.values["website"] == ""
    assert "email" not in place.known_fields
    item = lead()
    apply_google(item, place)
    assert "website" in item.gaps and "website" not in item.osm_only_gaps
    assert "phone" not in item.gaps
    assert item.low_star_reviews[0]["text"] == "Nobody answered."
    assert "owner_replied" not in item.low_star_reviews[0]


def test_places_api_lookup_is_mocked(tmp_path, monkeypatch):
    seen = {}

    def urlopen(req, timeout=None):
        seen["url"] = req.full_url
        seen["key"] = req.get_header("X-goog-api-key")
        seen["mask"] = req.get_header("X-goog-fieldmask")
        seen["body"] = json.loads(req.data)
        payload = {"places": [{
            "id": "ChIJdemo",
            "displayName": {"text": "Demo Dental"},
            "websiteUri": "https://demodental.example",
            "formattedAddress": "Main St 1",
            "location": {"latitude": 41.02, "longitude": 29.17},
        }]}
        return io.BytesIO(json.dumps(payload).encode())

    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))
    monkeypatch.setattr(google.urllib.request, "urlopen", urlopen)
    item = lead(lat=41.02, lon=29.17)
    place = google.lookup_place(item, "test-key", "Ümraniye")
    assert place.values["website"] == "https://demodental.example"
    assert seen["url"] == google.PLACES_URL
    assert seen["key"] == "test-key"
    assert seen["mask"] and "places.websiteUri" in seen["mask"] and "places.reviews" in seen["mask"]
    assert "Demo Dental" in seen["body"]["textQuery"]


def test_failed_lookup_stays_unverified():
    item = lead()

    def boom(*_a, **_k):
        raise google.GoogleError("nope")

    stats = cross_check([item], key="x", lookup=boom)
    assert item.verification == "unverified"
    assert item.osm_only_gaps == item.gaps
    assert stats["api_errors"] == 1


def test_scan_google_data_cli(tmp_path, monkeypatch, capsys):
    data = {"elements": [{"type": "node", "id": 7, "tags": {"name": "Demo Dental", "amenity": "dentist"}}]}
    monkeypatch.setattr(osm, "fetch", lambda q: data)
    google_file = tmp_path / "g.json"
    google_file.write_text(json.dumps({"places": [{
        "osm_id": "node/7", "name": "Demo Dental",
        "website": "https://www.doktorsitesi.com/demo-dental",
        "rating": 3.8, "review_count": 11,
        "reviews": [{"rating": 2, "text": "Called twice and nobody answered."}],
    }]}), encoding="utf-8")
    rc = cli.main(["--db", str(tmp_path / "leads.csv"), "scan", "--bbox", "41,29,41.1,29.1",
                   "-c", "dentist", "--google-data", str(google_file), "--save"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "google" in out and "doktorsitesi" in out
    gap_row = [line for line in out.splitlines() if "node/7" in line][0]
    assert "website" not in gap_row
    assert "3.8/11" in out
    assert "Called twice" in out
    row = (tmp_path / "leads.csv").read_text(encoding="utf-8")
    assert "google" in row and "doktorsitesi" in row


def test_unverified_scan_says_osm_only(tmp_path, monkeypatch, capsys):
    data = {"elements": [{"type": "node", "id": 7, "tags": {"name": "Demo Dental", "amenity": "dentist"}}]}
    monkeypatch.setattr(osm, "fetch", lambda q: data)
    assert cli.main(["--db", str(tmp_path / "leads.csv"), "scan", "--bbox", "41,29,41.1,29.1", "-c", "dentist"]) == 0
    out = capsys.readouterr().out
    assert "OSM-only" in out and "unverified" in out
    assert "website*" in out


def test_missing_website_filter_uses_google_fill(tmp_path, monkeypatch, capsys):
    data = {"elements": [{"type": "node", "id": 7, "tags": {"name": "Demo Dental", "amenity": "dentist"}}]}
    monkeypatch.setattr(osm, "fetch", lambda q: data)
    google_file = tmp_path / "g.json"
    google_file.write_text(json.dumps({"places": [{
        "osm_id": "node/7", "website": "https://demodental.example",
    }]}), encoding="utf-8")
    assert cli.main(["--db", str(tmp_path / "leads.csv"), "scan", "--bbox", "41,29,41.1,29.1",
                     "-c", "dentist", "--missing", "website", "--google-data", str(google_file)]) == 0
    out = capsys.readouterr().out
    assert "0 match" in out
    assert "Demo Dental" not in out


def test_scan_places_api_mocked(tmp_path, monkeypatch, capsys):
    data = {"elements": [{"type": "node", "id": 7, "lat": 41.02, "lon": 29.17,
                          "tags": {"name": "Demo Dental", "amenity": "dentist"}}]}
    monkeypatch.setattr(osm, "fetch", lambda q: data)
    monkeypatch.setenv("GOOGLE_PLACES_API_KEY", "test-key")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache"))

    def urlopen(req, timeout=None):
        payload = {"places": [{
            "id": "ChIJdemo",
            "displayName": {"text": "Demo Dental"},
            "websiteUri": "https://demodental.example",
            "nationalPhoneNumber": "0216 000 00 00",
            "formattedAddress": "Main St 1",
            "regularOpeningHours": {"weekdayDescriptions": ["Monday: 09:00-18:00"]},
            "rating": 4.0,
            "userRatingCount": 8,
            "reviews": [{"rating": 1, "originalText": {"text": "Nobody answered the phone."}}],
            "location": {"latitude": 41.02, "longitude": 29.17},
        }]}
        return io.BytesIO(json.dumps(payload).encode())

    monkeypatch.setattr(google.urllib.request, "urlopen", urlopen)
    assert cli.main(["--db", str(tmp_path / "leads.csv"), "scan", "--bbox", "41,29,41.1,29.1",
                     "-c", "dentist", "--google-limit", "5"]) == 0
    out = capsys.readouterr().out
    assert "google" in out
    gap_row = [line for line in out.splitlines() if "node/7" in line][0]
    assert "website" not in gap_row
    assert "Nobody answered" in out
    assert "4/8" in out or "4.0/8" in out
