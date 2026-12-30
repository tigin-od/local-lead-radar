from datetime import date

import pytest

from lead_radar.pipeline import STAGES, Pipeline, PipelineError
from lead_radar.scoring import Lead

D = date(2026, 12, 1)


def make(tmp_path):
    p = Pipeline(tmp_path / "leads.csv")
    p.add(Lead("node/1", "Çınar Kafe", "cafe", ["website"], phone="+00 111"), today=D)
    return p


def test_dedupe_keeps_progress(tmp_path):
    p = make(tmp_path)
    p.update("node/1", "sent", today=D)
    assert p.add(Lead("node/1", "Renamed", "cafe")) is False
    assert p.get("node/1")["stage"] == "sent"


def test_roundtrip_and_formula_guard(tmp_path):
    p = make(tmp_path)
    p.add(Lead("way/2", "=HYPERLINK(1)", "cafe"), today=D)
    p.save()
    assert "'=HYPERLINK(1)" in p.path.read_text(encoding="utf-8")
    assert Pipeline(p.path).rows == p.rows


def test_rejects_bad_input(tmp_path):
    p = make(tmp_path)
    with pytest.raises(PipelineError):
        p.update("node/1", "maybe")
    with pytest.raises(PipelineError):
        p.update("node/9", "won")
    with pytest.raises(PipelineError):
        p.add(Lead("123", "X", "cafe"))
    (tmp_path / "other.csv").write_text("a,b\n1,2\n")
    with pytest.raises(PipelineError):
        Pipeline(tmp_path / "other.csv")


def test_summary_and_stale(tmp_path):
    p = make(tmp_path)
    p.add(Lead("node/2", "Two", "cafe"), today=date(2026, 12, 18))
    p.add(Lead("node/3", "Three", "cafe"), today=D)
    p.update("node/1", "sent", today=D)
    p.update("node/3", "sent", today=date(2026, 12, 6))  # exactly 14 days: not stale
    p.update("node/2", "replied", today=date(2026, 12, 19))
    s = p.summary(today=date(2026, 12, 20))
    assert list(s["counts"]) == list(STAGES)
    assert (s["total"], s["counts"]["sent"], s["added_7d"], s["moved_7d"]) == (3, 2, 1, 1)
    assert s["stale"] == [{"osm_id": "node/1", "name": "Çınar Kafe", "days": 19}]


def test_old_csv_without_verification_columns_loads(tmp_path):
    path = tmp_path / "old.csv"
    path.write_text(
        "osm_id,name,category,score,gaps,stage,added,updated,phone,email,website,complaints,notes,draft\n"
        "node/1,Cafe,cafe,35,website,new,2026-12-01,2026-12-01,,,,,,\n",
        encoding="utf-8",
    )
    row = Pipeline(path).get("node/1")
    assert row["verification"] == "unverified"
    assert row["platforms"] == ""


def test_note_does_not_reset_age(tmp_path):
    p = make(tmp_path)
    p.update("node/1", "sent", today=D)
    p.update("node/1", "sent", note="called", today=date(2026, 12, 10))
    assert p.get("node/1")["updated"] == "2026-12-01"
    assert p.get("node/1")["notes"] == "called"
