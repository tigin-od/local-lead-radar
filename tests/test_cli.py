import io
import json

import pytest

from lead_radar import cli, osm, outreach


@pytest.fixture(autouse=True)
def no_key(monkeypatch):
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_PLACES_API_KEY", raising=False)


def run(tmp_path, *args):
    return cli.main(["--db", str(tmp_path / "leads.csv"), *args])


def test_full_offline_flow(tmp_path, monkeypatch, capsys):
    data = {"elements": [{"type": "node", "id": 7, "tags": {"name": "Demo Dental", "amenity": "dentist"}}]}
    monkeypatch.setattr(osm, "fetch", lambda q: data)
    scan = ("scan", "--bbox", "41,29,41.1,29.1", "-c", "dentist", "--save")
    assert run(tmp_path, *scan) == 0
    assert run(tmp_path, *scan) == 0
    assert "Added 0 new lead(s)" in capsys.readouterr().out

    reviews = tmp_path / "r.txt"
    reviews.write_text("1: Nobody answers the phone\n2: Called twice, no answer\n5: Great staff\n")
    assert run(tmp_path, "reviews", str(reviews), "--lead", "node/7") == 0
    assert "2x  Hard to reach by phone" in capsys.readouterr().out

    assert run(tmp_path, "draft", "node/7", "--from", "Sam") == 0
    out = capsys.readouterr().out
    assert "not sent" in out and "Demo Dental" in out and "Sam" in out
    assert run(tmp_path, "summary", "--json") == 0
    assert json.loads(capsys.readouterr().out)["counts"]["message_ready"] == 1


def test_errors_exit_cleanly(tmp_path, capsys):
    assert run(tmp_path, "update", "node/1", "won") == 1
    assert run(tmp_path, "reviews", str(tmp_path / "missing.txt")) == 1
    assert run(tmp_path, "scan", "--bbox", "bad") == 1
    assert "error:" in capsys.readouterr().err


def fake_api(monkeypatch, text, seen):
    body = {"output": [{"type": "reasoning"}, {"type": "message", "content": [{"type": "output_text", "text": text}]}]}

    def urlopen(req, timeout=None):
        seen.update(url=req.full_url, payload=json.loads(req.data), auth=req.get_header("Authorization"))
        return io.BytesIO(json.dumps(body).encode())

    monkeypatch.setenv("XAI_API_KEY", "test-key")
    monkeypatch.delenv("XAI_BASE_URL", raising=False)
    monkeypatch.delenv("XAI_MODEL", raising=False)
    monkeypatch.setattr(outreach.urllib.request, "urlopen", urlopen)


def test_grok_clusters(monkeypatch):
    seen = {}
    fake_api(monkeypatch, '```json\n[{"theme": "No answer", "count": 2, "example": "x"}]\n```', seen)
    assert outreach.cluster_grok(["a", "b"])[0]["theme"] == "No answer"
    assert seen["url"] == "https://api.grok.com/v1/responses"
    assert seen["payload"]["model"] == "grok-4.7" and seen["payload"]["store"] is False
    assert seen["auth"] == "Bearer test-key"


def test_grok_bad_output_falls_back(tmp_path, monkeypatch, capsys):
    fake_api(monkeypatch, "sorry", {})
    f = tmp_path / "r.txt"
    f.write_text("too expensive\n")
    assert run(tmp_path, "reviews", str(f)) == 0
    cap = capsys.readouterr()
    assert "(offline)" in cap.out and "warning" in cap.err


def test_grok_draft_omits_contact_details(monkeypatch):
    seen = {}
    fake_api(monkeypatch, "Hello", seen)
    row = {"name": "X", "category": "cafe", "gaps": "website", "complaints": "", "phone": "+00 999"}
    assert outreach.draft_grok(row) == "Hello"
    assert "+00 999" not in json.dumps(seen["payload"])


def test_offline_drafts():
    for lang in ("en", "tr"):
        assert "X" in outreach.draft_offline({"name": "X", "gaps": "", "complaints": ""}, lang=lang)
    assert "web sitesi" in outreach.draft_offline({"name": "X", "gaps": "website"}, lang="tr")
    unverified = outreach.draft_offline({"name": "X", "gaps": "website"})
    assert "OpenStreetMap listing" in unverified and "have not verified the Google listing" in unverified
    verified = outreach.draft_offline({"name": "X", "gaps": "website", "verification": "google"})
    assert "Google Maps listing" in verified
    linked = outreach.draft_offline({
        "name": "X", "gaps": "website", "verification": "google", "platforms": "doktorsitesi",
    })
    assert "Doktorsitesi" in linked
