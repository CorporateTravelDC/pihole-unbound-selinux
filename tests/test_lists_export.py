"""tests/test_lists_export.py -- the lists export (scripts/export-lists.py) and the importer (scripts/import-lists.sh),
against a synthetic gravity.db and nft JSON. Reserved names only. The weekly job: tests/test_lists_export_job.py."""
from __future__ import annotations

import importlib.util
import json
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
EXPORT = REPO / "scripts" / "export-lists.py"
IMPORT = REPO / "scripts" / "import-lists.sh"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


ex = _load("export_lists", EXPORT)
# a real public resolver address for the "kept" case, read from the repo's own tracked list, never typed here
PUBLIC6 = next(ln.split("#")[0].strip() for ln in (REPO / "config/dns-lock/doh_ip6_known.txt").read_text().splitlines()
               if ln.split("#")[0].strip())


def gravity(path: Path, domains, adlists, adlist_type=True) -> Path:
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE domainlist (id INTEGER PRIMARY KEY, type INTEGER, domain TEXT, enabled BOOLEAN, comment TEXT, "
                "date_added INTEGER DEFAULT 1767225600)")
    if adlist_type:
        con.execute("CREATE TABLE adlist (id INTEGER PRIMARY KEY, address TEXT UNIQUE, enabled BOOLEAN, comment TEXT, type INTEGER DEFAULT 0)")
    else:
        con.execute("CREATE TABLE adlist (id INTEGER PRIMARY KEY, address TEXT UNIQUE, enabled BOOLEAN, comment TEXT)")
    con.executemany("INSERT INTO domainlist (type, domain, enabled) VALUES (?, ?, ?)", domains)
    if adlist_type:
        con.executemany("INSERT INTO adlist (address, enabled, type) VALUES (?, ?, ?)", adlists)
    else:
        con.executemany("INSERT INTO adlist (address, enabled) VALUES (?, ?)", [(a, e) for a, e, _ in adlists])
    con.commit()
    con.close()
    return path


def nft(path: Path, elems) -> Path:
    path.write_text(json.dumps({"nftables": [{"metainfo": {}}, {"set": {"family": "inet", "name": "s", "elem": elems}}]}))
    return path


DOMAINS = [
    (1, "ads.example.com", 1), (1, "track.example.net", 1), (1, "Disabled.example.org", 0),
    (1, "printer.home.lan", 1), (1, "nas.tail-example.ts.net", 1), (1, "not a domain", 1),
    (1, "secret.corp.example.test", 1),
    (3, r"(\.|^)telemetry\.example\.com$", 1), (3, r"^(.+\.)?router\.home\.arpa$", 1),
    (0, "allowed.example.org", 1), (2, r"^cdn[0-9]+\.example\.net$", 1),
]
ADLISTS = [
    ("https://lists.example.com/hosts.txt", 1, 0), ("https://lists.example.net/off.txt", 0, 0),
    ("http://192.168.1.10/local.txt", 1, 0), ("https://lists.example.org/x.txt?key=abc", 1, 0),
    ("file:///etc/pihole/local.list", 1, 0), ("https://allow.example.com/allow.txt", 1, 1),
]


@pytest.fixture
def fx(tmp_path):
    g = gravity(tmp_path / "gravity.db", DOMAINS, ADLISTS)
    n4 = nft(tmp_path / "n4.json", ["192.0.2.53", {"prefix": {"addr": "203.0.113.0", "len": 24}}, "10.0.0.53",
                                   "100.64.0.11", {"range": ["198.51.100.1", "198.51.100.2"]}])
    n6 = nft(tmp_path / "n6.json", [PUBLIC6, "fd00::53", "2001:db8::53"])
    exc = tmp_path / "exclude.conf"
    exc.write_text("suffix corp.example.test\nnet 198.51.100.0/24\n")
    return tmp_path, g, n4, n6, exc


def run_export(fx, out, *extra):
    tmp, g, n4, n6, exc = fx
    return ex.main(["--gravity", str(g), "--nft-json4", str(n4), "--nft-json6", str(n6), "--exclude", str(exc),
                    "--out", str(out), "--now", "2026-01-04T07:30Z", *extra])


def body(p: Path) -> list[str]:
    return [ln for ln in p.read_text().splitlines() if not ln.startswith("#")]


def test_export_reads_each_list_and_leaves_out_local_private_and_excluded(fx):
    out = fx[0] / "out"
    assert run_export(fx, out) == 0
    assert body(out / "deny-exact.txt") == ["ads.example.com", "track.example.net"]
    assert body(out / "deny-regex.txt") == [r"(\.|^)telemetry\.example\.com$"]
    assert body(out / "allow-exact.txt") == ["allowed.example.org"]
    assert body(out / "allow-regex.txt") == [r"^cdn[0-9]+\.example\.net$"]
    assert body(out / "adlists.txt") == ["https://lists.example.com/hosts.txt"]
    # documentation ranges are not global addresses, so they are left out like private ones
    assert body(out / "doh-ip4.txt") == []
    assert body(out / "doh-ip6.txt") == [PUBLIC6]
    doc = json.loads((out / "lists.json").read_text())
    assert doc["adlists"]["allow"] == ["https://allow.example.com/allow.txt"]
    assert doc["generated_at"] == "2026-01-04T07:30Z"
    assert doc["excluded_counts"]["deny-exact"] == 4 and doc["excluded_counts"]["deny-regex"] == 1
    # the output names no excluded entry anywhere, counts only
    text = "".join(p.read_text() for p in out.rglob("*") if p.is_file())
    for gone in ("printer.home.lan", "ts.net", "secret.corp", "router", "192.168.1.10", "key=abc", "file://"):
        assert gone not in text


def test_export_without_adlist_type_column(tmp_path, fx):
    g = gravity(tmp_path / "old.db", DOMAINS, ADLISTS, adlist_type=False)
    out = tmp_path / "o"
    assert ex.main(["--gravity", str(g), "--out", str(out), "--exclude", str(fx[4]), "--now", "x"]) == 0
    assert "https://allow.example.com/allow.txt" in body(out / "adlists.txt")


def _tokens(monkeypatch):
    # hashed vendor and deployment tokens built from reserved words, so no real name appears in this test
    import hashlib
    monkeypatch.setattr(ex.forbidden_names, "VENDOR_TOKENS",
                        ex.forbidden_names.VENDOR_TOKENS | {hashlib.sha256(b"examplevendor").hexdigest(),
                                                            hashlib.sha256(b"othervendor").hexdigest()})
    monkeypatch.setattr(ex.forbidden_names, "DEPLOYMENT_TOKENS",
                        ex.forbidden_names.DEPLOYMENT_TOKENS | {hashlib.sha256(b"myhouse").hexdigest()})


def test_gig_entries_are_routed_to_own_observations_never_the_defaults(tmp_path, monkeypatch, fx):
    _tokens(monkeypatch)
    plats = tmp_path / "data"
    plats.mkdir()
    (plats / "examplevendor.json").write_text(json.dumps({"platform": "examplevendor", "entries": [
        {"domain": "seen.examplevendor.example", "match": "exact"},
        {"domain": "sdk.shared-service.example", "match": "exact"}]}))
    meta = tmp_path / "meta.json"
    meta.write_text(json.dumps({"api.examplevendor.example": {"discovered": "2026-01-02", "kind": "novel-in-burst"}}))
    g = gravity(tmp_path / "v.db", [
        (1, "api.examplevendor.example", 1), (3, r"(\.|^)examplevendor\.example$", 1),
        (0, "maps.examplevendor.example", 1),
        (1, "cdn.othervendor.example", 1),                    # a vendor with no platform entry: left out
        (1, "sdk.shared-service.example", 1),                 # one of the platform's own entries: routed
        (1, "other.shared-service.example", 1),               # same third-party domain, not vendor-named: default
        (1, "nas.myhouse.example.com", 1),                    # a deployment name: left out everywhere
        (1, "ok.example.com", 1)], [])
    out = tmp_path / "o"
    assert ex.main(["--gravity", str(g), "--out", str(out), "--exclude", str(fx[4]), "--now", "x",
                    "--gig-data", str(plats), "--gig-meta", str(meta)]) == 0
    assert body(out / "deny-exact.txt") == ["ok.example.com", "other.shared-service.example"]
    assert body(out / "deny-regex.txt") == [] and body(out / "allow-exact.txt") == []
    obs = json.loads((out / "gig-observations.json").read_text())["examplevendor"]
    got = {(e["list"], e["domain"]): e for e in obs}
    assert set(got) == {("deny-exact", "api.examplevendor.example"), ("deny-regex", r"(\.|^)examplevendor\.example$"),
                        ("allow-exact", "maps.examplevendor.example"), ("deny-exact", "sdk.shared-service.example")}
    assert got[("deny-regex", r"(\.|^)examplevendor\.example$")]["match"] == "regex"
    assert got[("deny-exact", "api.examplevendor.example")]["first_seen"] == "2026-01-02"
    assert got[("deny-exact", "api.examplevendor.example")]["discovery"] == "novel-in-burst"
    assert got[("allow-exact", "maps.examplevendor.example")]["first_seen"] == "2026-01-01"   # date_added
    everything = "".join(p.read_text() for p in out.rglob("*") if p.is_file())
    assert "othervendor" not in everything and "myhouse" not in everything


def test_without_a_platform_file_vendor_entries_are_left_out(tmp_path, monkeypatch, fx):
    _tokens(monkeypatch)
    g = gravity(tmp_path / "v.db", [(1, "api.examplevendor.example", 1), (1, "ok.example.com", 1)], [])
    out = tmp_path / "o"
    assert ex.main(["--gravity", str(g), "--out", str(out), "--exclude", str(fx[4]), "--now", "x",
                    "--gig-data", str(tmp_path / "none")]) == 0
    assert body(out / "deny-exact.txt") == ["ok.example.com"]
    assert json.loads((out / "gig-observations.json").read_text()) == {}


def test_rerun_with_no_change_is_byte_identical_and_drift_is_listed(fx):
    tmp = fx[0]
    a, b = tmp / "a", tmp / "b"
    run_export(fx, a)
    tmp_g = fx[1]
    assert ex.main(["--gravity", str(tmp_g), "--nft-json4", str(fx[2]), "--nft-json6", str(fx[3]), "--exclude",
                    str(fx[4]), "--out", str(b), "--previous", str(a), "--now", "2026-01-11T07:30Z"]) == 0
    for f in a.rglob("*"):
        if f.is_file() and f.name != "CHANGES.md":
            assert f.read_bytes() == (b / f.relative_to(a)).read_bytes(), f.name
    con = sqlite3.connect(tmp_g)
    con.execute("INSERT INTO domainlist (type, domain, enabled) VALUES (1, 'new.example.com', 1)")
    con.execute("DELETE FROM domainlist WHERE domain = 'track.example.net'")
    con.commit()
    con.close()
    c = tmp / "c"
    assert ex.main(["--gravity", str(tmp_g), "--nft-json4", str(fx[2]), "--nft-json6", str(fx[3]), "--exclude",
                    str(fx[4]), "--out", str(c), "--previous", str(a), "--now", "2026-01-11T07:30Z"]) == 0
    ch = (c / "CHANGES.md").read_text()
    assert "**deny-exact**: 2 entries, +1 -1" in ch and "added `new.example.com`" in ch and "removed `track.example.net`" in ch
    assert json.loads((c / "lists.json").read_text())["generated_at"] == "2026-01-11T07:30Z"


def test_a_big_shrink_is_refused(tmp_path, fx):
    prev = tmp_path / "prev"
    g = gravity(tmp_path / "big.db", [(1, f"d{i}.example.com", 1) for i in range(20)], [])
    assert ex.main(["--gravity", str(g), "--out", str(prev), "--exclude", str(fx[4]), "--now", "x"]) == 0
    g2 = gravity(tmp_path / "small.db", [(1, "d1.example.com", 1)], [])
    with pytest.raises(SystemExit, match="shrank"):
        ex.main(["--gravity", str(g2), "--out", str(tmp_path / "n"), "--previous", str(prev), "--exclude", str(fx[4])])
    assert ex.main(["--gravity", str(g2), "--out", str(tmp_path / "n"), "--previous", str(prev), "--exclude",
                    str(fx[4]), "--allow-shrink"]) == 0


def test_bad_exclude_line_is_refused(tmp_path, fx):
    bad = tmp_path / "bad.conf"
    bad.write_text("everything\n")
    with pytest.raises(SystemExit, match="line 1"):
        ex.main(["--gravity", str(fx[1]), "--out", str(tmp_path / "o"), "--exclude", str(bad)])


# ------------------------------------------------------------------------------------------------------ importer
def test_import_needs_an_explicit_list_and_dry_runs_by_default(fx):
    out = fx[0] / "out"
    run_export(fx, out)
    r = subprocess.run(["bash", str(IMPORT), "--from", str(out)], capture_output=True, text=True)
    assert r.returncode != 0 and "--lists" in r.stderr
    g = gravity(fx[0] / "mine.db", [(1, "ads.example.com", 1), (1, "mine.example.org", 1)], [])
    r = subprocess.run(["bash", str(IMPORT), "--from", str(out), "--lists", "deny-exact,adlists"],
                       capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "GRAVITY_DB": str(g)})
    assert r.returncode == 0, r.stderr
    assert "deny-exact: 2 in the export, 1 not on this system yet" in r.stdout
    assert "+ track.example.net" in r.stdout and "+ ads.example.com" not in r.stdout
    assert "nothing changed" in r.stdout


def test_import_commands_are_additive_and_quoted(fx):
    out = fx[0] / "out"
    run_export(fx, out)
    g = gravity(fx[0] / "mine.db", [], [])
    r = subprocess.run(["bash", str(IMPORT), "--from", str(out), "--lists",
                        "deny-exact,deny-regex,allow-exact,allow-regex,adlists,doh-ip6", "--commands"],
                       capture_output=True, text=True, env={"PATH": "/usr/bin:/bin", "GRAVITY_DB": str(g)})
    assert r.returncode == 0, r.stderr
    cmds = [ln for ln in r.stdout.splitlines() if ln.startswith(("pihole", "python3", "nft"))]
    assert any(c.startswith("pihole deny --comment") and "ads.example.com" in c for c in cmds)
    assert any(c.startswith("pihole --regex --comment") for c in cmds)
    assert any(c.startswith("pihole allow --comment") for c in cmds)
    assert any(c.startswith("pihole --allow-regex --comment") for c in cmds)
    assert any("import-lists-adlist.py" in c for c in cmds) and "pihole -g" in cmds
    assert any(c.startswith("nft add element inet ctdc_dnslock doh_ip6") for c in cmds)
    assert not any(w in r.stdout for w in (" remove", " delete", "DELETE", "--delmode", " -d "))


def test_import_refuses_an_invalid_entry(fx):
    out = fx[0] / "out"
    run_export(fx, out)
    with open(out / "deny-exact.txt", "a") as fh:
        fh.write("$(reboot)\n")
    r = subprocess.run(["bash", str(IMPORT), "--from", str(out), "--lists", "deny-exact"], capture_output=True, text=True)
    assert r.returncode != 0 and "not a valid deny-exact entry" in r.stderr


def test_adlist_helper_only_adds(tmp_path):
    g = gravity(tmp_path / "g.db", [], [("https://lists.example.com/a.txt", 1, 0)])
    r = subprocess.run([sys.executable, str(REPO / "scripts/import-lists-adlist.py"), str(g), "imported",
                        "https://lists.example.com/a.txt", "https://lists.example.net/b.txt"], capture_output=True, text=True)
    assert r.returncode == 0 and "1 added, 1 already there" in r.stdout
    con = sqlite3.connect(g)
    assert sorted(x[0] for x in con.execute("SELECT address FROM adlist")) == [
        "https://lists.example.com/a.txt", "https://lists.example.net/b.txt"]


# ---------------------------------------------------------------------------------------------- gig-app import
def gig_export(fx) -> Path:
    out = fx[0] / "out"
    run_export(fx, out)
    (out / "gig-apps").mkdir()
    (out / "gig-apps" / "gig-apps.json").write_text(json.dumps({"default_mode": "audit", "platforms": {
        "examplevendor": {"deny_exact": [
            {"domain": "listed.examplevendor.example", "status": "listed", "breakage": "safe-to-block-tested"},
            {"domain": "verified.examplevendor.example", "status": "verified", "breakage": "unknown"},
            {"domain": "corr.examplevendor.example", "status": "corroborated", "breakage": "unknown"},
            {"domain": "proposed.examplevendor.example", "status": "proposed", "breakage": "unknown"},
            {"domain": "pay.examplevendor.example", "status": "verified", "breakage": "breaks:pay"}],
            "deny_regex": [{"domain": r"(\.|^)trk\.examplevendor\.example$", "status": "verified", "breakage": "unknown"}],
            "enforce_eligible": []},
        "othervendor": {"deny_exact": [{"domain": "x.othervendor.example", "status": "verified", "breakage": "unknown"}],
                        "deny_regex": [], "enforce_eligible": []}}}))
    return out


def imp(out, *args, db=None):
    env = {"PATH": "/usr/bin:/bin", "GRAVITY_DB": str(db or out / "none.db"), "FTL_DB": str(out / "none-ftl.db")}
    return subprocess.run(["bash", str(IMPORT), "--from", str(out), *args], capture_output=True, text=True, env=env)


def test_main_never_includes_the_gig_lists_and_nothing_is_imported_by_default(fx):
    out = gig_export(fx)
    r = imp(out)
    assert r.returncode != 0 and "--lists" in r.stderr
    r = imp(out, "--lists", "main", "--commands")
    assert r.returncode == 0 and "examplevendor" not in r.stdout and "deny-exact:" in r.stdout and "doh-ip6:" in r.stdout


def test_gig_lists_audit_by_default_and_add_nothing(fx):
    out = gig_export(fx)
    r = imp(out, "--gig-apps", "all", "--commands")
    assert r.returncode == 0, r.stderr
    assert "audit only" in r.stdout and "breaks:pay" in r.stdout
    assert not [ln for ln in r.stdout.splitlines() if ln.startswith("pihole")]


def test_gig_enforce_takes_listed_only_by_default_and_never_breaks(fx):
    out = gig_export(fx)
    r = imp(out, "--gig-apps", "examplevendor", "--gig-enforce", "--commands")
    cmds = "\n".join(ln for ln in r.stdout.splitlines() if ln.startswith("pihole"))
    assert r.returncode == 0, r.stderr
    assert "listed.examplevendor.example" in cmds and "verified.examplevendor" not in cmds
    r = imp(out, "--gig-apps", "all", "--gig-enforce", "--gig-status", "corroborated,verified,listed", "--commands")
    cmds = "\n".join(ln for ln in r.stdout.splitlines() if ln.startswith("pihole"))
    for want in ("listed.", "verified.", "corr.", "x.othervendor"):
        assert want in cmds
    assert "proposed." not in cmds and "pay.examplevendor" not in cmds
    assert any(ln.startswith("pihole --regex") and "trk" in ln for ln in r.stdout.splitlines())
    assert "gig-app\\ lists" in cmds or "gig-app lists" in cmds


def test_gig_only_existing_adds_nothing_new_for_that_platform(fx):
    out = gig_export(fx)
    mine = gravity(fx[0] / "mine.db", [(1, "verified.examplevendor.example", 1)], [])
    r = imp(out, "--gig-apps", "all", "--gig-enforce", "--gig-status", "corroborated,verified,listed",
            "--gig-only-existing", "examplevendor", "--commands", db=mine)
    cmds = "\n".join(ln for ln in r.stdout.splitlines() if ln.startswith("pihole"))
    assert r.returncode == 0, r.stderr
    assert "examplevendor" not in cmds and "x.othervendor.example" in cmds
