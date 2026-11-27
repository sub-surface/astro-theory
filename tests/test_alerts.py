import json

from celestrium import alerts

RSS = b"""<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>
<item><title>ATel #99999: Brightening of T CrB</title><link>https://example.org/1</link>
<description>T Coronae Borealis rose 0.3 mag</description></item>
<item><title>Unrelated comet note</title><link>https://example.org/2</link><description>comet</description></item>
</channel></rss>"""

ATOM = b"""<?xml version="1.0"?><feed xmlns="http://www.w3.org/2005/Atom"><entry><title>A kinematic dipole in
Quaia</title><link href="https://example.org/3"/><summary>number count dipole</summary></entry></feed>"""


def test_parse_and_score():
    items = alerts.parse_feed(RSS, "atel") + alerts.parse_feed(ATOM, "arxiv")
    assert len(items) == 3
    s = {i.link: alerts.score(i).score for i in items}
    assert s["https://example.org/1"] >= 5 and s["https://example.org/2"] == 0 and s["https://example.org/3"] >= 3


def test_run_dedupes_and_writes_digest(tmp_path):
    reg = [{"id": "atel", "protocol": "rss", "url": "x", "auth": "none", "cadence_h": 1}]
    fetcher = lambda s: alerts.parse_feed(RSS, s["id"])
    r1 = alerts.run(registry=reg, state_dir=tmp_path, fetcher=fetcher, now=1e9)
    assert r1["kept"] == 1 and r1["act"] == 1
    r2 = alerts.run(registry=reg, state_dir=tmp_path, fetcher=fetcher, now=1e9 + 7200)
    assert r2["kept"] == 0                       # already seen
    assert "T CrB" in (tmp_path / f"digest-{r1['day']}.md").read_text(encoding="utf-8")


def test_failures_are_recorded_not_raised(tmp_path):
    def boom(s):
        raise ConnectionError("offline")
    r = alerts.run(registry=[{"id": "x", "protocol": "rss", "url": "x", "auth": "none"}], state_dir=tmp_path,
                   fetcher=boom, now=1e9)
    assert r["status"]["x"].startswith("fail")


def test_json_source():
    obj = {"hits": {"hits": [{"id": 5, "title": "CMS open data: dimuon 2016", "date": "2026"}]}}
    items = alerts.parse_json(obj, "cern", {"items": "hits.hits", "title": "title", "date": "date",
                                            "link_template": "https://opendata.cern.ch/record/{id}"})
    assert items[0].link.endswith("/5") and alerts.score(items[0]).score >= 1


def test_registry_is_valid_json_if_present():
    if alerts.REGISTRY.exists():
        assert isinstance(json.loads(alerts.REGISTRY.read_text(encoding="utf-8"))["sources"], list)
