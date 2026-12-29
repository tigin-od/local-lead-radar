import pytest

from lead_radar import osm
from lead_radar.scoring import GAPS, Lead, find_gaps, gap_score, rank

COMPLETE = {"website": "https://example.com", "contact:phone": "+00 000", "opening_hours": "24/7",
            "contact:instagram": "example", "email": "hi@example.com", "addr:street": "Main St"}


def test_weights_sum_to_100():
    assert sum(w for w, _ in GAPS.values()) == 100


def test_empty_and_complete():
    assert gap_score(find_gaps({})) == 100
    assert find_gaps(COMPLETE) == []
    assert gap_score([]) == 0


def test_blank_value_counts_as_missing():
    assert find_gaps({**COMPLETE, "website": "  "}) == ["website"]
    assert gap_score(["website", "website"]) == 35


def test_rank_order():
    a = Lead("node/1", "A", "cafe", ["phone"])
    b = Lead("node/2", "B", "cafe", ["opening_hours"])
    c = Lead("node/3", "C", "cafe", ["website"])
    assert [l.name for l in rank([a, b, c])] == ["C", "B", "A"]


def el(i, **tags):
    return {"type": "node", "id": i, "tags": tags}


def test_to_leads_filters_and_dedupes():
    data = {"elements": [
        el(1, name="Corner Cafe", amenity="cafe"),
        el(1, name="Corner Cafe", amenity="cafe"),
        el(2, name="Big Chain", amenity="cafe", brand="Big Chain"),
        el(3, name="17", amenity="cafe"),
        el(4, name="City Clinic", amenity="clinic", **{"operator:type": "government"}),
        el(5, name="Smile", healthcare="dentist"),
        el(6, amenity="cafe"),
    ]}
    leads = osm.to_leads(data, ["cafe", "clinic", "dentist"])
    assert [(l.osm_id, l.category) for l in leads] == [("node/1", "cafe"), ("node/5", "dentist")]
    assert len(osm.to_leads(data, ["cafe"], include_chains=True)) == 2
    assert osm.to_leads({}, ["cafe"]) == []


def test_query_and_bbox():
    q = osm.build_query(["dentist"], area_id=3600000001)
    assert "area(id:3600000001)" in q and '"healthcare"="dentist"' in q
    assert "(41.000000,29.000000,41.100000,29.100000)" in osm.build_query(
        ["cafe"], bbox=osm.parse_bbox("41,29,41.1,29.1"))
    for bad in ("1,2,3", "a,b,c,d", "10,0,5,1", "0,0,20,20", "nan,0,1,1"):
        with pytest.raises(osm.OsmError):
            osm.parse_bbox(bad)
    with pytest.raises(osm.OsmError):
        osm.build_query(['cafe"];out;'], area_id=1)
