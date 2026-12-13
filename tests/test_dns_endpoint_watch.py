"""tests/test_dns_endpoint_watch.py -- scripts/dns-endpoint-watch.py on a synthetic Pi-hole (reserved names only)."""
from __future__ import annotations

import importlib.util
import json
import sqlite3
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("dew", REPO / "scripts" / "dns-endpoint-watch.py")
dew = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dew)
EXAMPLE = REPO / "config" / "dns-endpoint-watch" / "watch.example.json"


def setup(tmp: Path, deny=("telemetry.app.example", "ads.app.example")):
    g = sqlite3.connect(tmp / "gravity.db")
    g.execute("CREATE TABLE domainlist (type INTEGER, domain TEXT, enabled BOOLEAN)")
    g.executemany("INSERT INTO domainlist VALUES (1, ?, 1)", [(d,) for d in deny])
    g.commit()
    g.close()
    f = sqlite3.connect(tmp / "ftl.db")
    f.execute("CREATE TABLE queries (timestamp INTEGER, domain TEXT, client TEXT, status INTEGER)")
    f.commit()
    f.close()
    raw = json.loads(EXAMPLE.read_text())
    raw.update(pihole_db=str(tmp / "ftl.db"), gravity_db=str(tmp / "gravity.db"), state_file=str(tmp / "s" / "state.json"))
    p = tmp / "watch.json"
    p.write_text(json.dumps(raw))
    return dew.load_config(p)


def add(tmp: Path, rows):
    f = sqlite3.connect(tmp / "ftl.db")
    f.executemany("INSERT INTO queries VALUES (?, ?, ?, ?)", rows)
    f.commit()
    f.close()


class Rec:
    def __init__(self):
        self.sent = []

    def __call__(self, c, title, msg, prio):
        self.sent.append((title, msg, prio))


C = "192.0.2.10"


def test_example_config_is_valid_and_uses_reserved_names_only():
    c = dew.load_config(EXAMPLE)
    names = [n for k in dew.LIST_KEYS for n in c[k]] + [c["watched_suffix"]]
    assert names and all(n.endswith((".example", ".example.net", ".example.org", ".example.com")) or n == "app.example"
                         for n in names)
    assert c["client_ip"].startswith("192.0.2.")


def test_the_code_names_no_app():
    src = (REPO / "scripts" / "dns-endpoint-watch.py").read_text()
    for k in dew.LIST_KEYS:
        assert dew.DEFAULTS[k] == []
    assert ".com\"" not in src and "KNOWN_BLOCKED" not in src


@pytest.mark.parametrize("patch,err", [({"client_ip": "nope"}, "client_ip"), ({"watched_suffix": "x"}, "watched_suffix"),
                                       ({"marker_domains": "a.example"}, "a list"), ({"extra": 1}, "unknown"),
                                       ({"known_blocked": ["$(x)"]}, "not domain names")])
def test_bad_config_is_refused(tmp_path, patch, err):
    raw = json.loads(EXAMPLE.read_text())
    raw.update(patch)
    p = tmp_path / "w.json"
    p.write_text(json.dumps(raw))
    with pytest.raises(dew.ConfigError, match=err):
        dew.load_config(p)


def test_denylist_gap_alerts_once_and_operator_allowed_is_never_demanded(tmp_path):
    c = setup(tmp_path, deny=("telemetry.app.example",))
    rec = Rec()
    r = dew.run(c, now=1000, chain_fn=lambda n: [], notify_fn=rec)
    assert r["gaps"] == ["ads.app.example"] and len(rec.sent) == 1 and rec.sent[0][2] == 5
    dew.run(c, now=1100, chain_fn=lambda n: [], notify_fn=rec)
    assert len(rec.sent) == 1
    c["operator_allowed"].append("ads.app.example")
    assert dew.run(c, now=1200, chain_fn=lambda n: [], notify_fn=rec)["gaps"] == []


def test_first_run_learns_then_bursts_classify(tmp_path):
    c = setup(tmp_path)
    rec = Rec()
    add(tmp_path, [(100, "config.app.example", C, 2), (101, "api.app.example", C, 2)])
    dew.run(c, now=200, notify_fn=rec)
    assert rec.sent == []                                         # learning pass
    t0 = 100 + 30 * 60                                            # a marker after 30 min of silence: a burst
    add(tmp_path, [
        (t0, "config.app.example", C, 2),
        (t0 + 5, "api.app.example", C, 2),                        # seen before, standard chain
        (t0 + 6, "new.app.example", C, 2),                        # first seen, in the burst
        (t0 + 7, "odd.app.example", C, 2),                        # chain leaves the known targets
        (t0 + 8, "maps.app.example", C, 2),                       # operator-allowed
        (t0 + 9, "telemetry.app.example", C, 5),                  # blocked: counted
        (t0 + 10, "elsewhere.example.org", "192.0.2.99", 2),      # another device: ignored
        (t0 + 4000, "later.example.com", C, 2),                   # outside any burst
    ])
    chains = {"api.app.example": ["a.cdn.example.net"], "odd.app.example": ["x.unknown.example"],
              "new.app.example": ["n.edge.example.org"]}
    r = dew.run(c, now=t0 + 4001, chain_fn=lambda n: chains.get(n, []), notify_fn=rec)
    assert r["nonstandard"] == ["odd.app.example"]
    assert set(r["novel_in_burst"]) == {"new.app.example", "odd.app.example", "maps.app.example"}
    assert r["novel_elsewhere"] == ["later.example.com"] and r["allowed_seen"] == ["maps.app.example"]
    assert [p for _, _, p in rec.sent] == [5, 4]
    st = json.loads(Path(c["state_file"]).read_text())
    assert st["blocked_hits"]["telemetry.app.example"]["count"] == 1
    rec.sent.clear()
    assert dew.run(c, now=t0 + 4100, chain_fn=lambda n: [], notify_fn=rec)["novel_in_burst"] == [] and rec.sent == []


def test_no_marker_gap_means_no_burst(tmp_path):
    c = setup(tmp_path)
    add(tmp_path, [(100, "config.app.example", C, 2)])
    dew.run(c, now=200, notify_fn=Rec())
    add(tmp_path, [(160, "config.app.example", C, 2), (165, "fresh.app.example", C, 2)])
    r = dew.run(c, now=300, chain_fn=lambda n: [], notify_fn=Rec())
    assert r["novel_in_burst"] == [] and r["novel_elsewhere"] == ["fresh.app.example"]
