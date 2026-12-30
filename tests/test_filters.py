from lead_radar import osm
from lead_radar.platforms import match_platforms, platform_for_url
from lead_radar.scoring import Lead
from lead_radar.textutil import fold


def el(i, **tags):
    return {"type": "node", "id": i, "tags": tags}


def test_fold_matches_ascii_and_turkish():
    assert fold("Ümraniye 4 Nolu Sağlık Hizmetleri") == fold("Umraniye 4 Nolu Saglik Hizmetleri")


def test_umraniye_public_health_station_is_filtered():
    data = {"elements": [
        el(8148780692, name="Ümraniye 4 Nolu Sağlık Hizmetleri İstasyonu", amenity="clinic",
           healthcare="clinic", phone="+90 216 5262000"),
        el(8, name="Umraniye 4 Nolu Saglik Hizmetleri Istasyonu", amenity="clinic"),
        el(9, name="Ümraniye Diş Polikliniği", amenity="clinic"),
        el(10, name="Özel Ümraniye Hastanesi", amenity="clinic"),
        el(11, name="City Clinic", amenity="clinic", **{"operator:type": "government"}),
        el(12, name="Park ASM", amenity="clinic"),
        el(13, name="4 Nolu ASM", amenity="clinic"),
        el(14, name="Aile Sagligi Merkezi No 2", amenity="clinic"),
        el(15, name="Kadikoy Devlet Hastanesi", amenity="clinic"),
        el(16, name="Umraniye Belediyesi Klinik", amenity="clinic"),
        el(17, name="Public Care", amenity="clinic", ownership="public"),
    ]}
    leads = osm.to_leads(data, ["clinic"])
    assert [l.osm_id for l in leads] == ["node/9", "node/10"]


def test_platform_urls():
    assert platform_for_url("https://www.doktorsitesi.com/aslihan-dasdemir/fizyoterapi/istanbul") == "doktorsitesi"
    assert platform_for_url("https://example.com") == ""
    lead = Lead("node/1", "Fzt. Aslıhan", "physiotherapist", ["website"],
                website="https://www.doktorsitesi.com/aslihan-dasdemir/fizyoterapi/istanbul")
    match_platforms(lead)
    assert lead.platforms == ["doktorsitesi"]
