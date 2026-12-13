"""tests/test_lists_export_job.py -- the weekly lists job (scripts/lists-export-job.py): gates, staging against a
repository's HEAD, the prepared patch + relay (sha256-pinned, superseded when stale), the gig-app merge, the nudge,
and the narrow push's preflight. Throwaway git repositories in tmp only; reserved names only."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import time
from pathlib import Path

import pytest

from test_lists_export import REPO, fx, gravity, run_export  # noqa: F401  (fx is a fixture)

spec = importlib.util.spec_from_file_location("lists_export_job", REPO / "scripts" / "lists-export-job.py")
job = importlib.util.module_from_spec(spec)
spec.loader.exec_module(job)

TEMPLATE = """#!/usr/bin/env bash
# @RELAY@ (short name @SHORT@, latest @SHORT_LATEST@) prepared @AT@, base @BASE@
ME="$(readlink -f "${BASH_SOURCE[0]}")"
[[ -e "$ME.SUPERSEDED" ]] && { cat "$ME.SUPERSEDED"; exit 1; }
cd @REPO@ && printf '%s  %s\\n' @SHA@ @PATCH@ | sha256sum -c - && echo land @NAME@ @TESTS@ @MSG@
"""
FAKE_GIGL = '''import json, sys
from pathlib import Path
HERE = Path(__file__).resolve().parent.parent
if sys.argv[1] == "build":
    plats = {}
    for f in sorted((HERE / "data").glob("*.json")):
        plats[f.stem] = sorted(e["domain"] for e in json.loads(f.read_text())["entries"])
    (HERE / "gig-apps.json").write_text(json.dumps({"platforms": plats}, indent=1) + "\\n")
'''
ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
       "GIT_COMMITTER_EMAIL": "t@example.com"}


def sh(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "commit.gpgsign=false", "-C", str(repo), *args], check=True,
                          capture_output=True, text=True, env=ENV).stdout


def make_repo(path: Path, files: dict[str, str]) -> Path:
    path.mkdir(parents=True)
    sh(path, "init", "-q", "-b", "main")
    for n, t in files.items():
        (path / n).parent.mkdir(parents=True, exist_ok=True)
        (path / n).write_text(t)
    sh(path, "add", "-A")
    sh(path, "commit", "-q", "-m", "base")
    return path


def conf(tmp: Path, fx, **kw) -> dict:
    repo = tmp / "dnsrepo"
    if not repo.exists():
        make_repo(repo, {"README.md": "dns\n", "lists/.keep": ""})
    tdir = tmp / "templates"
    tdir.mkdir(exist_ok=True)
    for name in ("dns", "ctdi"):
        (tdir / f"relay-{name}.template").write_text(TEMPLATE)
    c = dict(job.DEFAULTS, REPO=str(repo), STAGING=str(tmp / "staging"), GRAVITY_DB=str(fx[1]), NFT_JSON4=str(fx[2]),
             NFT_JSON6=str(fx[3]), EXCLUDE=str(fx[4]), HANDOFF_DIR=str(tmp / "handoff"),
             PREP_RELAY_DIR=str(tmp / "relays"), PREP_TEMPLATE_DIR=str(tdir),
             PREP_RUN_CMD="bash {dir}/warm {short}")
    c.update(kw)
    return c


def notes(tmp: Path) -> list[Path]:
    d = tmp / "handoff" / "dns-lists-export"
    return sorted(d.iterdir()) if d.is_dir() else []


def relays(tmp: Path) -> list[str]:
    d = tmp / "relays"
    return sorted(p.name for p in d.iterdir()) if d.is_dir() else []


def land(repo: Path, patch: str) -> None:
    sh(repo, "apply", patch)
    sh(repo, "add", "-A")
    sh(repo, "commit", "-q", "-m", "landed")


def test_no_change_means_no_files_and_no_nudge(fx):
    tmp = fx[0]
    c = conf(tmp, fx)
    repo = Path(c["REPO"])
    run_export(fx, repo / "lists")
    sh(repo, "add", "-A")
    sh(repo, "commit", "-q", "-m", "lists")
    assert job.run(c) == 0
    assert relays(tmp) == [] and notes(tmp) == []
    assert json.loads((tmp / "staging/state.json").read_text())["last_result"] == "no change in any target; no nudge"


def test_change_prepares_a_pinned_patch_and_relay_then_stays_quiet(fx):
    tmp = fx[0]
    c = conf(tmp, fx)
    assert job.run(c) == 0
    got = relays(tmp)
    stem = [n for n in got if n.endswith(".patch")][0][:-6]
    assert f"relay-{stem}.sh" in got and "rlists-dns" in got and f"rlists-dns-{stem[len('dns-lists-'):]}" in got
    patch = tmp / "relays" / f"{stem}.patch"
    relay = (tmp / "relays" / f"relay-{stem}.sh").read_text()
    sha = __import__("hashlib").sha256(patch.read_bytes()).hexdigest()
    assert sha in relay and str(patch) in relay and "@" not in relay.replace("t@example", "")
    assert os.readlink(tmp / "relays" / "rlists-dns") == str(tmp / "relays" / f"relay-{stem}.sh")
    # the patch touches only the list files and applies to HEAD
    paths = [ln.split()[2][2:] for ln in patch.read_text().splitlines() if ln.startswith("diff --git")]
    assert paths and all(p.startswith("lists/") for p in paths)
    sh(Path(c["REPO"]), "apply", "--check", str(patch))
    r = subprocess.run(["bash", str(tmp / "relays" / "rlists-dns")], capture_output=True, text=True)
    assert r.returncode == 0 and ": OK" in r.stdout
    n = notes(tmp)
    assert len(n) == 1 and "bash " + str(tmp / "relays") + "/warm rlists-dns" in n[0].read_text()
    assert "ads.example.com" not in n[0].read_text()
    # same export again: the prepared relay is current; nothing new, no second nudge
    assert job.run(c) == 0 and relays(tmp) == got and len(notes(tmp)) == 1


def test_a_stale_unrun_relay_is_superseded_and_recut_on_the_new_head(fx):
    tmp = fx[0]
    c = conf(tmp, fx)
    repo = Path(c["REPO"])
    job.run(c)
    first = json.loads((tmp / "staging/state.json").read_text())["prepared"]["dns"]
    (repo / "README.md").write_text("dns, moved on\n")
    sh(repo, "commit", "-q", "-am", "unrelated")
    assert job.run(c) == 0
    second = json.loads((tmp / "staging/state.json").read_text())["prepared"]["dns"]
    assert second["relay"] != first["relay"] and second["base"] != first["base"]
    marker = Path(first["relay"] + ".SUPERSEDED")
    assert marker.is_file() and Path(second["relay"]).name in marker.read_text()
    assert Path(first["relay"]).is_file() and Path(first["patch"]).is_file()          # kept, not deleted
    r = subprocess.run(["bash", first["relay"]], capture_output=True, text=True)
    assert r.returncode == 1 and "superseded" in r.stdout
    assert len(notes(tmp)) == 2


def test_a_landed_relay_is_not_marked_superseded(fx):
    tmp = fx[0]
    c = conf(tmp, fx)
    repo = Path(c["REPO"])
    job.run(c)
    first = json.loads((tmp / "staging/state.json").read_text())["prepared"]["dns"]
    land(repo, first["patch"])
    assert job.run(c) == 0 and json.loads((tmp / "staging/state.json").read_text())["last_result"].startswith("no change")
    import sqlite3
    con = sqlite3.connect(fx[1])
    con.execute("INSERT INTO domainlist (type, domain, enabled) VALUES (1, 'later.example.com', 1)")
    con.commit()
    con.close()
    assert job.run(c) == 0
    assert not Path(first["relay"] + ".SUPERSEDED").exists()


def test_the_second_target_gets_main_lists_only_and_its_own_relay(fx):
    tmp = fx[0]
    ctdi = make_repo(tmp / "ctdi", {"README.md": "ctdi\n", "config/pihole/lists/.keep": ""})
    c = conf(tmp, fx, PREP_CTDI_REPO=str(ctdi))
    assert job.run(c) == 0
    st = json.loads((tmp / "staging/state.json").read_text())["prepared"]
    assert set(st) == {"dns", "ctdi"} and os.readlink(tmp / "relays" / "rlists") == st["ctdi"]["relay"]
    paths = [ln.split()[2][2:] for ln in Path(st["ctdi"]["patch"]).read_text().splitlines() if ln.startswith("diff --git")]
    assert paths and all(p.startswith("config/pihole/lists/") and "gig-apps" not in p for p in paths)
    t = notes(tmp)[0].read_text()
    assert "warm rlists-dns" in t and "warm rlists`" in t


def test_own_gig_observations_are_merged_with_the_subtree_tool(tmp_path, monkeypatch, fx):
    import hashlib
    monkeypatch.setattr(job, "HERE", REPO / "scripts")
    tmp = fx[0]
    data = {"platform": "examplevendor", "entries": [
        {"domain": "seen.examplevendor.example", "match": "exact", "status": "verified",
         "evidence": [{"type": "own-observation", "maintainer": True, "app": "Example Driver, version unknown",
                       "method": "watch"}]}]}
    repo = make_repo(tmp / "dnsrepo", {"README.md": "dns\n",
                                       "lists/gig-apps/data/examplevendor.json": json.dumps(data, indent=2) + "\n",
                                       "lists/gig-apps/tools/gigl.py": FAKE_GIGL,
                                       "lists/gig-apps/gig-apps.json": "{}\n"})
    g = gravity(tmp / "gig.db", [(1, "seen.examplevendor.example", 1), (1, "new.examplevendor.example", 1),
                                 (0, "allowed.examplevendor.example", 1), (1, "ads.example.com", 1)], [])
    vendor = hashlib.sha256(b"examplevendor").hexdigest()
    fn = REPO / "scripts" / "forbidden_names.py"
    # the exporter runs as a subprocess: give it the reserved vendor word through a copy of the engine
    eng = tmp / "engine"
    eng.mkdir()
    for f in ("export-lists.py", "lists-export-job.py"):
        (eng / f).write_text((REPO / "scripts" / f).read_text())
    (eng / "forbidden_names.py").write_text(fn.read_text().replace('VENDOR_TOKENS = frozenset({',
                                                                     f'VENDOR_TOKENS = frozenset({{\n    "{vendor}",'))
    (eng / "doh_list.py").write_text((REPO / "config/dns-lock/doh_list.py").read_text())
    (eng / "doh_ip6_known.txt").write_text((REPO / "config/dns-lock/doh_ip6_known.txt").read_text())
    monkeypatch.setattr(job, "HERE", eng)
    c = conf(tmp, fx, REPO=str(repo), GRAVITY_DB=str(g))
    assert job.run(c) == 0
    st = json.loads((tmp / "staging/state.json").read_text())["prepared"]["dns"]
    patch = Path(st["patch"]).read_text()
    assert "lists/gig-apps/data/examplevendor.json" in patch and "lists/gig-apps/gig-apps.json" in patch
    sh(repo, "apply", st["patch"])
    merged = json.loads((repo / "lists/gig-apps/data/examplevendor.json").read_text())["entries"]
    assert [e["domain"] for e in merged] == ["seen.examplevendor.example", "new.examplevendor.example"]
    new = merged[1]
    assert new["status"] == "verified" and new["breakage"] == "unknown"
    assert new["evidence"][0]["type"] == "own-observation" and new["evidence"][0]["app"] == "Example Driver, version unknown"
    assert merged[0] == data["entries"][0]                                                    # untouched
    assert "allowed.examplevendor.example" not in patch                                       # allow entries never become blocks
    assert "examplevendor" not in (repo / "lists/deny-exact.txt").read_text()
    assert json.loads((repo / "lists/gig-apps/gig-apps.json").read_text())["platforms"]["examplevendor"] == [
        "new.examplevendor.example", "seen.examplevendor.example"]


def test_push_mode_unprovisioned_prepares_the_relay_and_says_why(fx):
    tmp = fx[0]
    c = conf(tmp, fx, MODE="push")
    assert job.run(c) == 0
    t = notes(tmp)[0].read_text()
    assert "narrow push refused" in t and "not provisioned" in t and "rlists-dns" in t


def test_job_skips_on_a_metered_uplink(fx):
    tmp = fx[0]
    route = tmp / "route"
    route.write_text("Iface\tDestination\tGateway\tFlags\tRefCnt\tUse\tMetric\tMask\n"
                     "wlan9\t00000000\t0100A8C0\t0003\t0\t0\t600\t00000000\n"
                     "usb9\t00000000\t0100A8C0\t0003\t0\t0\t100\t00000000\n")
    c = conf(tmp, fx, METERED_IFACES="usb9", PROC_ROUTE=str(route))
    assert job.run(c) == 0 and notes(tmp) == [] and relays(tmp) == []
    c["METERED_IFACES"] = "wlan9"
    assert job.run(c) == 0 and len(notes(tmp)) == 1


def test_load_gate_follows_the_baseline_and_skips_when_high(fx):
    tmp = fx[0]
    stf, la = tmp / "baseline.json", tmp / "loadavg"
    stf.write_text(json.dumps({"median_24h": 20.0, "updated_at": time.time()}))
    c = conf(tmp, fx, LOAD_BASELINE_STATE=str(stf), LOAD_GATE_DEFAULT="10", LOAD_GATE_HEADROOM="6",
             LOAD_GATE_CAP="30", LOADAVG=str(la), LOAD_WAIT_MIN="0")
    assert job.load_gate(c) == 26.0
    stf.write_text(json.dumps({"median_24h": 20.0, "updated_at": time.time() - 99999}))
    assert job.load_gate(c) == 10.0                            # stale baseline: the default
    la.write_text("12.0 1 1 1/1 1\n")
    assert job.run(c) == 0 and notes(tmp) == []
    la.write_text("3.0 1 1 1/1 1\n")
    assert job.run(c) == 0 and len(notes(tmp)) == 1


@pytest.mark.parametrize("row,files,why", [
    (" M README.md", {}, "outside the list files"),
    ("?? lists/extra.txt", {"lists/extra.txt": "x\n"}, "outside the list files"),
    ("?? lists/gig-apps/tools/gigl.py", {"lists/gig-apps/tools/gigl.py": "x\n"}, "outside the list files"),
    (" M lists/deny-exact.txt", {"lists/deny-exact.txt": "printer.home.lan\n"}, "exclusion check"),
    (" M lists/doh-ip4.txt", {"lists/doh-ip4.txt": "10.0.0.53\n"}, "exclusion check"),
    (" M lists/adlists.txt", {"lists/adlists.txt": "http://192.168.1.10/l.txt\n"}, "exclusion check"),
    (" M lists/allow-exact.txt", {"lists/allow-exact.txt": "a" * 3000}, "over 1 KB"),
    (" D lists/deny-regex.txt", {}, "removed"),
])
def test_push_preflight_refuses(tmp_path, fx, row, files, why):
    for p, t in files.items():
        (tmp_path / p).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / p).write_text(t)
    c = dict(job.DEFAULTS, EXCLUDE=str(fx[4]), PUSH_MAX_FILE_KB="1")
    with pytest.raises(job.Refused, match=why):
        job.check_push(tmp_path, [row], c)


def test_push_preflight_accepts_list_files_and_gig_data(tmp_path, fx):
    (tmp_path / "lists/gig-apps/data").mkdir(parents=True)
    (tmp_path / "lists" / "deny-exact.txt").write_text("# deny-exact.txt\nads.example.com\n")
    (tmp_path / "lists" / "lists.json").write_text("{}")
    (tmp_path / "lists/gig-apps/data/examplevendor.json").write_text("{}")
    c = dict(job.DEFAULTS, EXCLUDE=str(fx[4]))
    job.check_push(tmp_path, [" M lists/deny-exact.txt", " M lists/lists.json",
                              " M lists/gig-apps/data/examplevendor.json"], c)


def test_job_config_is_parsed_not_sourced(tmp_path):
    p = tmp_path / "export.conf"
    p.write_text("MODE=nudge\nREPO=/x\n")
    assert job.load_conf(p)["REPO"] == "/x"
    p.write_text("MODE=nudge\n$(touch /tmp/x)=1\n")
    with pytest.raises(SystemExit):
        job.load_conf(p)
    p.write_text("MODE=sometimes\n")
    with pytest.raises(SystemExit):
        job.load_conf(p)


def test_template_values_are_checked(tmp_path):
    with pytest.raises(job.Refused, match="unsafe"):
        job.render("@REPO@", {"REPO": "/x; reboot"})
    with pytest.raises(job.Refused, match="placeholder"):
        job.render("@NOPE@", {"REPO": "/x"})
    assert job.render("m=@MSG@", {"MSG": "it's"}) == "m='it'\"'\"'s'"


def test_units_run_the_root_owned_copy_weekly_after_the_lock_refresh():
    svc = (REPO / "config/lists-export/corporatetraveldc-dns-lists-export.service").read_text()
    tmr = (REPO / "config/lists-export/corporatetraveldc-dns-lists-export.timer").read_text()
    assert "ExecStart=/usr/bin/python3 /usr/local/libexec/pihole-lists-export/lists-export-job.py run" in svc
    assert "After=network-online.target corporatetraveldc-dnslock-refresh.service" in svc
    assert "OnCalendar=Sun *-*-* 07:30:00 UTC" in tmr and "Persistent=true" in tmr
