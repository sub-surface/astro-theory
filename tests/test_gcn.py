"""Hermetic tests for the GCN notice parser (no network, no Kafka)."""
import json

from celestrium import gcn
from celestrium.alerts import ACT, score

T = [("T CrB", 239.8757, 25.9202)]


def test_mock_lvk_superevents_dropped_real_kept():
    mock = {"superevent_id": "MS261130abc", "alert_type": "PRELIMINARY", "event": {"significant": True}}
    assert gcn.parse_message("igwn.gwalert", json.dumps(mock).encode(), T) is None
    real = {"superevent_id": "S270115a", "alert_type": "PRELIMINARY",
            "event": {"significant": True, "far": 1e-10, "classification": {"BNS": 0.9, "BBH": 0.0, "NSBH": 0.05,
                                                                             "Terrestrial": 0.05}}}
    it = score(gcn.parse_message("igwn.gwalert", json.dumps(real).encode(), T))
    assert it.score >= ACT and "S270115a" in it.title and it.link.endswith("/S270115a/")


def test_supernova_neutrino_alert_always_acts():
    it = score(gcn.parse_message("gcn.notices.superk.sn_alert", json.dumps({"id": ["x"]}).encode(), T))
    assert it.score >= 10


def test_position_match_needs_small_error_circle():
    near = {"id": ["EP1"], "ra": 239.88, "dec": 25.92, "ra_dec_error": 0.05}
    it = score(gcn.parse_message("gcn.notices.einstein_probe.wxt.alert", json.dumps(near).encode(), T))
    assert it.score >= ACT and "T CrB" in it.title
    wide = dict(near, ra_dec_error=5.0)       # a 5-degree circle says nothing about T CrB
    it = score(gcn.parse_message("gcn.notices.einstein_probe.wxt.alert", json.dumps(wide).encode(), T))
    assert it.score < ACT


def test_voevent_parsed_safely():
    xml = (b'<?xml version="1.0"?><voe:VOEvent xmlns:voe="http://www.ivoa.net/xml/VOEvent/v2.0" role="observation" '
           b'ivorn="ivo://nasa.gsfc.gcn/Fermi#GBM_Fin_Pos_1"><WhereWhen><ObsDataLocation><ObservationLocation>'
           b'<AstroCoords><Time><TimeInstant><ISOTime>2026-11-30T01:02:03</ISOTime></TimeInstant></Time>'
           b'<Position2D><Value2><C1>239.88</C1><C2>25.92</C2></Value2><Error2Radius>0.5</Error2Radius>'
           b'</Position2D></AstroCoords></ObservationLocation></ObsDataLocation></WhereWhen></voe:VOEvent>')
    it = score(gcn.parse_message("gcn.classic.voevent.FERMI_GBM_FIN_POS", xml, T))
    assert it is not None and "T CrB" in it.title and it.score >= ACT
    test = xml.replace(b'role="observation"', b'role="test"')
    assert gcn.parse_message("gcn.classic.voevent.FERMI_GBM_FIN_POS", test, T) is None


def test_lasair_item_flags_eruption_sized_brightening():
    from celestrium import lasair
    o = {"diaObjectId": 1, "ra": 1.0, "decl": -2.0, "glat": 5.0, "latest_psfFlux": 1.5e6, "nDiaSources": 3,
         "lastDiaSourceMjdTai": 61374.2, "tns_name": None}
    it = score(lasair._item(o, "targets", "V745 Sco (nova)"))
    assert it.score >= ACT and "V745 Sco" in it.title and "#61374.20" in it.link   # new detection -> new uid
    faint = score(lasair._item(dict(o, latest_psfFlux=2e4), "targets", "V745 Sco (nova)"))
    assert faint.score < ACT
