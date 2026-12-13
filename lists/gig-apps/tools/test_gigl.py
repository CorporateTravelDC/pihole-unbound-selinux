"""Tests for lists/gig-apps/tools/gigl.py. Synthetic names only (example.com / .test / .invalid); no real platform,
account, device or location data. Run: python3 -m pytest -q lists/gig-apps/tools/test_gigl.py"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("gigl", HERE / "gigl.py")
g = importlib.util.module_from_spec(spec); spec.loader.exec_module(g)


def entry(**kw):
    e = {"domain": "telemetry.example.com", "match": "exact", "platform": "demo", "category": "telemetry",
         "breakage": "unknown", "status": "proposed", "first_seen": "2026-01-01", "last_confirmed": "2026-01-02",
         "notes": "synthetic", "evidence": [{"type": "contributor-report", "reporter": "contrib-a", "date": "2026-01-01",
                                              "app": "Demo Driver 1.0", "method": "query log while online"}]}
    e.update(kw)
    return e


def test_a_clean_proposed_entry_passes():
    assert g.entry_problems("demo", entry()) == []


def test_no_evidence_no_entry():
    assert any("evidence" in p for p in g.entry_problems("demo", entry(evidence=[])))


def test_status_cannot_exceed_its_evidence():
    probs = g.entry_problems("demo", entry(status="verified"))
    assert any("not supported" in p for p in probs)


def test_two_independent_reporters_corroborate_and_two_reproductions_verify():
    ev = [{"type": "contributor-report", "reporter": r, "date": "2026-01-01", "app": "Demo 1.0", "method": "log",
           "reproduced": True} for r in ("contrib-a", "contrib-b")]
    assert g.supported_tier(entry(evidence=ev)) == "verified"
    ev1 = [dict(ev[0], reproduced=False), dict(ev[1], reproduced=False)]
    assert g.supported_tier(entry(evidence=ev1)) == "corroborated"


def test_one_public_citation_corroborates():
    ev = [{"type": "public-source", "date": "2026-01-01", "url": "https://example.com/list.txt", "license": "CC0-1.0",
           "app": "Demo", "method": "published list"}]
    assert g.supported_tier(entry(evidence=ev)) == "corroborated"


def test_maintainer_observation_verifies_and_listing_needs_a_maintainer_and_no_breakage():
    ev = [{"type": "own-observation", "maintainer": True, "reporter": "operator", "date": "2026-01-01",
           "app": "Demo 1.0", "method": "own resolver log"}]
    e = entry(evidence=ev, listed_by="operator", listed_on="2026-02-01")
    assert g.supported_tier(e) == "listed"
    assert g.supported_tier(dict(e, breakage="breaks:offers")) == "verified"     # breaks:* is never listed
    assert g.supported_tier(entry(evidence=ev)) == "verified"                     # verified until a maintainer lists it


def test_delisted_needs_a_reason():
    assert any("delisted_reason" in p for p in g.entry_problems("demo", entry(status="delisted")))
    assert not any("delisted_reason" in p for p in g.entry_problems("demo", entry(status="delisted", delisted_reason="breaks offers")))


def test_privacy_scrub_refuses_personal_data():
    bad = {
        "email": "seen by operator@example.com",
        "phone": "call 202-555-0100 for logs",
        "coords": "at 12.3456, -65.4321",
        "address": "near 1600 Example Avenue",
        "uuid": "device 00000000-0000-0000-0000-000000000001",
        "token": "x" * 0 + "a1b2c3d4e5f60718293a4b5c6d7e8f90a1b2c3d4",
        "account": "driver_id: 12345",
        "ip": "phone at 192.0.2.10",
    }
    for label, text in bad.items():
        assert g.scrub_problems("demo", {"notes": text}), label


def test_dns_records_may_hold_public_addresses_only():
    ok = {"evidence": [{"type": "dns-record", "records": ["8.8.8.8"]}]}
    bad = {"evidence": [{"type": "dns-record", "records": ["10.0.0.5"]}]}
    assert g.scrub_problems("demo", ok) == []
    assert g.scrub_problems("demo", bad)


def test_duplicates_across_platforms_are_refused():
    data = {"demo": [entry()], "other": [entry(platform="other")]}
    assert any("duplicate" in p for p in g.validate(data))


def test_build_writes_audit_first_files_and_enforce_list_only_from_listed():
    ev = [{"type": "own-observation", "maintainer": True, "reporter": "operator", "date": "2026-01-01",
           "app": "Demo 1.0", "method": "own resolver log"}]
    data = {"demo": [entry(),
                     entry(domain="metrics.example.com", status="listed", evidence=ev, listed_by="operator", listed_on="2026-02-01"),
                     entry(domain=r"(^|\.)ads\.example\.test$", match="regex"),
                     entry(domain="gone.example.com", status="delisted", delisted_reason="breaks offers")]}
    files = g.build(data, when="2026-01-01T00:00Z")
    txt = files["demo.txt"]
    assert "DEFAULT USE IS AUDIT" in txt and "# [deny-exact]" in txt and "# [deny-regex]" in txt
    assert "gone.example.com" not in txt                                         # delisted entries are not shipped
    doc = json.loads(files["gig-apps.json"])
    assert doc["default_mode"] == "audit"
    assert doc["platforms"]["demo"]["enforce_eligible"] == ["metrics.example.com"]
    assert "platform=demo" in files["gig-apps-combined.txt"]


def test_the_shipped_data_validates():
    assert g.validate(g.load()) == []


def test_only_the_configured_maintainer_may_list():
    ev = [{"type": "own-observation", "maintainer": True, "reporter": "operator", "date": "2026-01-01",
           "app": "Demo 1.0", "method": "own resolver log"}]
    e = entry(evidence=ev, status="listed", listed_by="someone-else", listed_on="2026-02-01")
    assert any("listed_by must be the maintainer" in p for p in g.entry_problems("demo", e))
    assert g.supported_tier(e) == "verified"


def test_a_contributor_claiming_maintainer_does_not_verify():
    ev = [{"type": "own-observation", "maintainer": True, "reporter": "contrib-a", "date": "2026-01-01",
           "app": "Demo 1.0", "method": "log"}]
    assert g.supported_tier(entry(evidence=ev)) == "proposed"           # one contributor alone, maintainer flag ignored
