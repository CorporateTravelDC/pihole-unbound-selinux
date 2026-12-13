#!/usr/bin/env python3
"""scripts/lists-export-job.py -- the weekly lists export: nudge (default) or narrow push (off until provisioned).

Run by corporatetraveldc-dns-lists-export.timer (config/lists-export/), as root, from the root-owned copy in
/usr/local/libexec/pihole-lists-export (installed by `install`; root never runs a group-writable checkout).

  run       export the live lists into STAGING and compare them with what each target repository's HEAD holds:
              the DNS repo's lists/ (with its own gig-app observations merged into lists/gig-apps/data by that
              subtree's tool) and, when configured, a second repository's copy (PREP_CTDI_*: main lists only).
              For each target that differs:
              MODE=nudge  prepare the commit without making it: a sha256-pinned patch of just the changed files
                          against the live HEAD, and a dated relay (from the template in PREP_TEMPLATE_DIR) that lands
                          it through the operator's guarded land, with a stable short-name symlink to the newest. An
                          older prepared relay that never ran is marked superseded (never deleted); a patch that no
                          longer applies is re-cut on the current HEAD. Then ONE nudge (ntfy + a short note in
                          HANDOFF_DIR) with the counts and the exact command. No change, no files, no nudge.
                          Nothing is signed, committed or pushed by this path.
              MODE=push   the DNS repo only: commit ONLY lists/ in the dedicated clone, signed with the list-signing
                          identity, and push with the repo's deploy key; any refusal falls back to the prepared relay.
                          Every other target is always prepare + nudge (a signed manifest is the operator's alone).
  install   copy the engine to /usr/local/libexec/pihole-lists-export, install the units, create the config from
            the example when absent, enable the timer (root)
  status    the config in force, the last run and the last nudge or push

Gates on every run: never on a metered uplink (METERED_IFACES), and never while the load is at or above the gate
(LOAD_BASELINE_STATE: the box's measured baseline; it waits up to LOAD_WAIT_MIN, then skips to the next week).

Config: /etc/pihole-lists-export/export.conf (LISTS_EXPORT_CONF overrides), KEY=VALUE, parsed as text, never sourced.
See config/lists-export/export.conf.example and lists/README.md.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIBEXEC = Path("/usr/local/libexec/pihole-lists-export")
CONF = Path(os.environ.get("LISTS_EXPORT_CONF", "/etc/pihole-lists-export/export.conf"))
LISTS = ("deny-exact", "deny-regex", "allow-exact", "allow-regex", "adlists", "doh-ip4", "doh-ip6")
LIST_FILES = {f"{n}.txt" for n in LISTS} | {"lists.json", "CHANGES.md"}
DEFAULTS = {
    "MODE": "nudge", "REPO": "", "STAGING": "/var/lib/pihole-lists-export", "GRAVITY_DB": "/etc/pihole/gravity.db",
    "NFT_TABLE": "ctdc_dnslock", "NFT_JSON4": "", "NFT_JSON6": "", "EXCLUDE": "/etc/pihole-lists-export/exclude.conf",
    "METERED_IFACES": "", "PROC_ROUTE": "/proc/net/route", "LOADAVG": "/proc/loadavg",
    "LOAD_BASELINE_STATE": "", "LOAD_GATE_DEFAULT": "", "LOAD_GATE_HEADROOM": "", "LOAD_GATE_CAP": "",
    "LOAD_BASELINE_STALE_S": "7200", "LOAD_WAIT_MIN": "60",
    "NTFY_URL": "", "NTFY_TOPIC": "", "NTFY_TOKEN_FILE": "", "NTFY_PRIORITY": "3",
    "HANDOFF_DIR": "", "HANDOFF_NAME": "dns-lists-export", "RELAY_CMD": "",
    "PUSH_USER": "", "PUSH_CLONE": "", "PUSH_BRANCH": "main", "PUSH_DEPLOY_KEY": "", "PUSH_GNUPGHOME": "",
    "PUSH_SIGNING_KEY": "", "PUSH_AUTHOR_NAME": "", "PUSH_AUTHOR_EMAIL": "", "PUSH_MAX_FILE_KB": "4096",
    "LEDGER_DIR": "", "GIG_META": "",
    "PREP_RELAY_DIR": "", "PREP_TEMPLATE_DIR": "/etc/pihole-lists-export", "PREP_RUN_CMD": "bash {dir}/{short}",
    "PREP_DNS_SHORT": "rlists-dns", "PREP_DNS_TESTS": "tests/test_lists_files.py tests/test_repo_hygiene.py",
    "PREP_CTDI_REPO": "", "PREP_CTDI_SUBDIR": "config/pihole/lists", "PREP_CTDI_SHORT": "rlists",
    "PREP_CTDI_TESTS": "tests/scripts/test_pihole_lists.py",
}
KEY_RE = re.compile(r"^[A-Z0-9_]+$")


class Refused(Exception):
    pass


def log(msg: str) -> None:
    print(f"lists-export: {msg}", flush=True)


def load_conf(path: Path = CONF) -> dict[str, str]:
    c = dict(DEFAULTS)
    if path.is_file():
        for n, line in enumerate(path.read_text().splitlines(), 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            k, eq, v = line.partition("=")
            k = k.strip()
            if not eq or not KEY_RE.match(k) or k not in DEFAULTS:
                raise SystemExit(f"lists-export: {path} line {n}: unknown or malformed setting")
            c[k] = v.strip()
    if c["MODE"] not in ("nudge", "push"):
        raise SystemExit("lists-export: MODE is nudge or push")
    return c


# ---------------------------------------------------------------------------------------------------------- gates
def metered(c: dict) -> str | None:
    ifaces = set(c["METERED_IFACES"].replace(",", " ").split())
    if not ifaces:
        return None
    try:
        rows = [r.split() for r in Path(c["PROC_ROUTE"]).read_text().splitlines()[1:]]
    except OSError:
        return None
    default = sorted((int(r[6]), r[0]) for r in rows if len(r) > 7 and r[1] == "00000000")
    return default[0][1] if default and default[0][1] in ifaces else None


def load_gate(c: dict) -> float | None:
    """max(DEFAULT, median_24h + HEADROOM), never above CAP; DEFAULT when the baseline is missing or stale."""
    if not c["LOAD_BASELINE_STATE"] or not c["LOAD_GATE_DEFAULT"]:
        return None
    default = float(c["LOAD_GATE_DEFAULT"])
    headroom = float(c["LOAD_GATE_HEADROOM"] or 0)
    cap = float(c["LOAD_GATE_CAP"] or default)
    try:
        st = json.loads(Path(c["LOAD_BASELINE_STATE"]).read_text())
        fresh = time.time() - float(st["updated_at"]) <= float(c["LOAD_BASELINE_STALE_S"])
        med = st.get("median_24h")
        bar = max(default, float(med) + headroom) if fresh and med is not None else default
    except (OSError, ValueError, KeyError, TypeError):
        bar = default
    return min(bar, cap)


def load1(c: dict) -> float:
    return float(Path(c["LOADAVG"]).read_text().split()[0])


def wait_for_load(c: dict, sleep=time.sleep) -> bool:
    gate = load_gate(c)
    if gate is None:
        return True
    deadline = time.time() + 60 * float(c["LOAD_WAIT_MIN"])
    while True:
        now = load1(c)
        if now < gate:
            return True
        if time.time() >= deadline:
            log(f"load {now:.1f} stayed at or above the gate {gate:.1f}; skipped until the next run")
            return False
        sleep(300)


# --------------------------------------------------------------------------------------------------------- export
def export(c: dict, previous: Path, out: Path) -> dict:
    if out.exists():
        shutil.rmtree(out)
    cmd = [sys.executable, str(HERE / "export-lists.py"), "--gravity", c["GRAVITY_DB"], "--out", str(out),
           "--exclude", c["EXCLUDE"], "--previous", str(previous)]
    if c["REPO"]:
        cmd += ["--gig-data", str(Path(c["REPO"]) / "lists" / "gig-apps" / "data")]
    if c["GIG_META"]:
        cmd += ["--gig-meta", c["GIG_META"]]
    if c["NFT_JSON4"] or c["NFT_JSON6"]:
        cmd += ["--nft-json4", c["NFT_JSON4"], "--nft-json6", c["NFT_JSON6"]]
    else:
        cmd += ["--nft-table", c["NFT_TABLE"]]
    r = subprocess.run(cmd, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if r.returncode != 0:
        tail = (r.stderr or r.stdout).strip().splitlines()
        raise Refused(tail[-1] if tail else "export failed")
    return json.loads((out / "lists.json").read_text())


def _sections(doc: dict | None) -> dict[str, list[str]]:
    if not doc:
        return {}
    return {"deny-exact": doc["deny"]["exact"], "deny-regex": doc["deny"]["regex"], "allow-exact": doc["allow"]["exact"],
            "allow-regex": doc["allow"]["regex"], "adlists": doc["adlists"]["block"], "doh-ip4": doc["doh"]["ip4"],
            "doh-ip6": doc["doh"]["ip6"]}


def counts(old_doc: dict | None, new_doc: dict) -> dict[str, tuple[int, int, int]]:
    old, cur = _sections(old_doc), _sections(new_doc)
    out = {}
    for n in LISTS:
        a, b = set(old.get(n, [])), set(cur[n])
        out[n] = (len(b), len(b - a), len(a - b))
    return out


# ------------------------------------------------------------------------------------------- reading a repo's HEAD
def owner_of(repo: Path) -> str | None:
    """Root reads a repository as its owner, never as root (a repo's config could otherwise run code as root)."""
    if os.geteuid() != 0:
        return None
    import pwd
    return pwd.getpwuid(repo.stat().st_uid).pw_name


def git(repo: Path, *args: str, check: bool = True, data: bytes | None = None) -> subprocess.CompletedProcess:
    base = ["git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=", "-c", f"safe.directory={repo}",
            "-C", str(repo), *args]
    who = owner_of(repo)
    cmd = ["runuser", "-u", who, "--"] + base if who else base
    r = subprocess.run(cmd, capture_output=True, input=data, stdin=None if data is not None else subprocess.DEVNULL)
    if check and r.returncode != 0:
        raise Refused(f"git {args[0]} in {repo.name}: {r.stderr.decode(errors='replace').strip()[-200:]}")
    return r


def head_files(repo: Path, subdir: str) -> tuple[str, dict[str, bytes]]:
    head = git(repo, "rev-parse", "HEAD").stdout.decode().strip()
    names = git(repo, "ls-tree", "-r", "-z", "--name-only", "HEAD", "--", subdir).stdout.decode().split("\0")
    files = {}
    for n in names:
        if n:
            files[n[len(subdir) + 1:]] = git(repo, "show", f"HEAD:{n}").stdout
    return head, files


# ---------------------------------------------------------------------------------------------- staging a target
def _list_key(files: dict[str, bytes]) -> str:
    """What a list set says, without its stamps: generated-at lines, lists.json's generated_at, CHANGES.md."""
    h = hashlib.sha256()
    for name in sorted(files):
        if name == "CHANGES.md":
            continue
        body = files[name]
        if name == "lists.json":
            try:
                d = json.loads(body)
                d.pop("generated_at", None)
                body = json.dumps(d, sort_keys=True).encode()
            except ValueError:
                pass
        elif name in LIST_FILES:
            body = b"\n".join(ln for ln in body.split(b"\n") if not ln.startswith(b"# generated-at"))
        h.update(name.encode() + b"\0" + body + b"\0")
    return h.hexdigest()


def merge_gig(data_files: dict[str, bytes], obs: dict[str, list[dict]], today: str) -> tuple[dict[str, bytes], int]:
    """Add this network's own gig-app observations to the gig-app data (lists/gig-apps/data/<platform>.json), in that
    subtree's schema: a new deny entry is a maintainer's own observation (status verified, breakage unknown). Entries
    already there are left exactly as they are; allow entries are never added as blocks."""
    out, added = dict(data_files), 0
    for slug, entries in sorted(obs.items()):
        name = f"data/{slug}.json"
        if name not in out:
            continue  # a platform the gig-app data does not carry: never invented here
        doc = json.loads(out[name])
        have = {(e.get("domain"), e.get("match", "exact")) for e in doc.get("entries", [])}
        app = next((ev.get("app") for e in doc.get("entries", []) for ev in e.get("evidence", [])
                    if ev.get("type") == "own-observation" and ev.get("app")), f"{slug} app, version unknown")
        new = []
        for o in entries:
            if not o["list"].startswith("deny-") or (o["domain"], o["match"]) in have:
                continue
            first = o.get("first_seen") or today
            new.append({
                "domain": o["domain"], "match": o["match"], "platform": slug, "category": "unknown",
                "breakage": "unknown", "status": "verified", "first_seen": first, "last_confirmed": today,
                "notes": "On the maintainer's own Pi-hole denylist (weekly export)"
                         + (f"; found by the DNS watch ({o['discovery']})" if o.get("discovery") else "") + ".",
                "evidence": [{"type": "own-observation", "maintainer": True, "date": first, "app": app,
                              "method": "Pi-hole denylist on the maintainer's own resolver (weekly export)"}]})
        if new:
            doc["entries"] = doc.get("entries", []) + new
            out[name] = (json.dumps(doc, indent=2) + "\n").encode()
            added += len(new)
    return out, added


def build_gig(gig_files: dict[str, bytes], repo: Path) -> dict[str, bytes]:
    """Rebuild the gig-app subtree with its own tool (tools/gigl.py validate + build) in a scratch copy."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        root = Path(td) / "gig-apps"
        for n, b in gig_files.items():
            (root / n).parent.mkdir(parents=True, exist_ok=True)
            (root / n).write_bytes(b)
        tool = root / "tools" / "gigl.py"
        if not tool.is_file():
            raise Refused("the gig-app subtree has no tools/gigl.py")
        who = owner_of(repo)
        if who:
            subprocess.run(["chown", "-R", who, td], check=True)
        cmd = [sys.executable, str(tool), "build"]
        r = subprocess.run((["runuser", "-u", who, "--"] if who else []) + cmd, capture_output=True, text=True,
                           stdin=subprocess.DEVNULL, cwd=td)
        if r.returncode != 0:
            raise Refused(f"gigl.py build refused: {(r.stdout + r.stderr).strip().splitlines()[-1:]}")
        return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*")
                if p.is_file() and "__pycache__" not in p.parts}


def stage(c: dict, target: dict, out: Path) -> dict:
    """The target's subdir as HEAD has it, and as it should be after this export."""
    repo = Path(target["repo"])
    head, old = head_files(repo, target["subdir"])
    new = dict(old)
    for n in LIST_FILES:
        new[n] = (out / n).read_bytes()
    gig_added = 0
    if target.get("gig"):
        gig_old = {k[len("gig-apps/"):]: v for k, v in old.items() if k.startswith("gig-apps/")}
        obs_f = out / "gig-observations.json"
        obs = json.loads(obs_f.read_text()) if obs_f.is_file() else {}
        if gig_old and obs:
            merged, gig_added = merge_gig(gig_old, obs, dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d"))
            if gig_added:
                for k, v in build_gig(merged, repo).items():
                    new[f"gig-apps/{k}"] = v
    lists_old = {k: v for k, v in old.items() if k in LIST_FILES}
    lists_new = {k: v for k, v in new.items() if k in LIST_FILES}
    changed_lists = _list_key(lists_old) != _list_key(lists_new)
    if not changed_lists:  # nothing but stamps: keep HEAD's copies so the patch carries no stamp-only change
        for k in LIST_FILES:
            if k in old:
                new[k] = old[k]
    old_doc = json.loads(old["lists.json"]) if "lists.json" in old else None
    return {"head": head, "old": old, "new": new, "changed": changed_lists or gig_added > 0, "gig_added": gig_added,
            "counts": counts(old_doc, json.loads(new["lists.json"]))}


def make_patch(subdir: str, old: dict[str, bytes], new: dict[str, bytes]) -> str:
    """A git-style patch of SUBDIR from OLD to NEW (text files; new files get /dev/null). Deterministic."""
    import difflib
    parts = []
    for name in sorted(set(old) | set(new)):
        a, b = old.get(name), new.get(name)
        if a == b:
            continue
        path = f"{subdir}/{name}"
        if b is None:
            raise Refused(f"the export would delete {path}")
        al = [] if a is None else a.decode().splitlines(keepends=True)
        bl = b.decode().splitlines(keepends=True)
        hdr = [f"diff --git a/{path} b/{path}\n"]
        if a is None:
            hdr.append("new file mode 100644\n")
        body = list(difflib.unified_diff(al, bl, "/dev/null" if a is None else f"a/{path}", f"b/{path}", n=3))
        for i, ln in enumerate(body):
            if not ln.endswith("\n"):
                body[i] = ln + "\n\\ No newline at end of file\n"
        parts.append("".join(hdr + body))
    return "".join(parts)


# ---------------------------------------------------------------------------------------------- prepared relays
SAFE = re.compile(r"^[A-Za-z0-9._/:+@-]+$")


def render(template: str, values: dict[str, str]) -> str:
    import shlex
    out = template
    for k, v in values.items():
        if k in ("MSG", "TESTS"):  # free text: one shell-quoted word
            out = out.replace(f"@{k}@", shlex.quote(v))
        else:
            if not SAFE.match(v):
                raise Refused(f"unsafe value for @{k}@ in the relay template")
            out = out.replace(f"@{k}@", v)
    if re.search(r"@[A-Z_]+@", out):
        raise Refused("the relay template has a placeholder this job does not fill")
    return out


def prepare(c: dict, target: dict, st: dict, state: dict) -> dict | None:
    """Write (or keep) a sha256-pinned patch and a dated relay for TARGET; mark an unrun older one superseded."""
    rdir = Path(c["PREP_RELAY_DIR"])
    tmpl = Path(c["PREP_TEMPLATE_DIR"]) / f"relay-{target['name']}.template"
    if not tmpl.is_file():
        raise Refused(f"no relay template {tmpl}")
    patch = make_patch(target["subdir"], st["old"], st["new"])
    sha = hashlib.sha256(patch.encode()).hexdigest()
    prev = (state.setdefault("prepared", {})).get(target["name"])
    if prev and prev.get("sha") == sha and prev.get("base") == st["head"] and Path(prev["relay"]).is_file() \
            and not Path(prev["relay"] + ".SUPERSEDED").exists():
        return {**prev, "new": False}
    day = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d")
    stem, n = f"{target['file_prefix']}-{day}", 1
    while (rdir / f"{stem}.patch").exists() or (rdir / f"relay-{stem}.sh").exists():
        n += 1
        stem = f"{target['file_prefix']}-{day}-{n}"
    short = f"{target['short']}-{stem[len(target['file_prefix']) + 1:]}"
    pfile, rfile = rdir / f"{stem}.patch", rdir / f"relay-{stem}.sh"
    cnt = ", ".join(f"{k} {t} (+{a} -{r})" for k, (t, a, r) in st["counts"].items() if a or r) or "stamps only"
    gig = f"; gig-app data: {st['gig_added']} new own observation(s)" if st["gig_added"] else ""
    msg = (f"DNS lists: weekly export into {target['subdir']}/ ({cnt}{gig}). Prepared by the weekly lists export "
           f"(no signing, no commit, no push by the job); landed by the operator's guarded relay. Tests: {target['tests']}.")
    body = render(tmpl.read_text(), {
        "SHORT": short, "SHORT_LATEST": target["short"], "NAME": f"lists-{target['name']}-{stem[len(target['file_prefix']) + 1:]}",
        "REPO": str(target["repo"]), "PATCH": str(pfile), "SHA": sha, "BASE": st["head"], "TESTS": target["tests"],
        "RELAY": str(rfile), "AT": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "MSG": msg})
    rdir.mkdir(parents=True, exist_ok=True)
    pfile.write_text(patch)
    rfile.write_text(body)
    for link in (rdir / short, rdir / target["short"]):
        if link.is_symlink() or link.exists():
            link.unlink()
        link.symlink_to(rfile)
    if prev and Path(prev["relay"]).is_file():
        landed = git(Path(target["repo"]), "apply", "-R", "--check", "--cached", prev["patch"], check=False).returncode == 0
        if not landed:
            Path(prev["relay"] + ".SUPERSEDED").write_text(
                f"superseded {dt.datetime.now(dt.timezone.utc).strftime('%Y-%m-%dT%H:%MZ')} by {rfile} "
                f"(short name {short}; base re-cut on {st['head'][:12]}). Run: {c['PREP_RUN_CMD'].format(short=target['short'], dir=rdir)}\n")
    rec = {"relay": str(rfile), "patch": str(pfile), "sha": sha, "base": st["head"], "short": short, "new": True}
    state["prepared"][target["name"]] = {k: v for k, v in rec.items() if k != "new"}
    return rec


# ---------------------------------------------------------------------------------------------------------- nudge
def nudge(c: dict, stamp: str, lines: list[str], reason: str = "") -> None:
    text = "\n".join([f"The weekly DNS lists export found changes ({stamp})."] + lines
                     + ([f"Refused or skipped: {reason}"] if reason else []))
    log(text.replace("\n", " | "))
    if c["NTFY_URL"] and c["NTFY_TOPIC"]:
        req = urllib.request.Request(f"{c['NTFY_URL'].rstrip('/')}/{c['NTFY_TOPIC']}", data=text.encode()[:3500],
                                     headers={"Title": "DNS lists changed", "Priority": c["NTFY_PRIORITY"]})
        tf = Path(c["NTFY_TOKEN_FILE"]) if c["NTFY_TOKEN_FILE"] else None
        if tf and tf.is_file():
            req.add_header("Authorization", f"Bearer {tf.read_text().strip()}")
        try:
            urllib.request.urlopen(req, timeout=10).close()
        except OSError as e:
            log(f"ntfy push failed (the handoff note still stands): {type(e).__name__}")
    if c["HANDOFF_DIR"]:
        d = Path(c["HANDOFF_DIR"]) / c["HANDOFF_NAME"]
        d.mkdir(parents=True, exist_ok=True)
        day = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        f, n = d / f"lists-export-{day}.md", 1
        while f.exists():
            n += 1
            f = d / f"lists-export-{day}-{n}.md"
        f.write_text(
            f"# DNS lists export: changes waiting ({stamp})\n\n" + "\n".join(f"- {ln.strip()}" for ln in text.splitlines()[1:])
            + "\n\nCounts only; the entries are in the prepared patch on the box.\n")


def describe(target: dict, st: dict) -> list[str]:
    out = [f"{target['label']}: " + (", ".join(f"{k} +{a} -{r}" for k, (_, a, r) in st["counts"].items() if a or r)
                                     or "list stamps unchanged")]
    if st["gig_added"]:
        out[-1] += f"; gig-app data +{st['gig_added']} own observation(s)"
    return out


# ----------------------------------------------------------------------------------------------------------- push
def check_push(clone: Path, porcelain: list[str], c: dict) -> None:
    """Refuse anything but the list files and the gig-app subtree under lists/, oversize files, and any entry the
    export would have left out (deployment names, local names, private addresses)."""
    if not porcelain:
        raise Refused("nothing to commit")
    cap = int(c["PUSH_MAX_FILE_KB"]) * 1024
    sys.path.insert(0, str(HERE))
    import importlib.util
    import forbidden_names
    spec = importlib.util.spec_from_file_location("export_lists", HERE / "export-lists.py")
    ex_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ex_mod)
    ex = ex_mod.Excluder(Path(c["EXCLUDE"]))
    for row in porcelain:
        path = row[3:].strip().strip('"')
        top = path.startswith("lists/") and "/" not in path[6:] and Path(path).name in LIST_FILES
        gig = path.startswith(forbidden_names.GIG_SUBTREE) and re.fullmatch(
            r"lists/gig-apps/(data/[a-z0-9-]+\.json|[a-z0-9-]+\.txt|gig-apps\.json)", path)
        if " -> " in path or not (top or gig):
            raise Refused(f"a change outside the list files: {path}")
        f = clone / path
        if not f.is_file():
            raise Refused(f"a list file was removed: {path}")
        if f.stat().st_size > cap:
            raise Refused(f"{path} is over {c['PUSH_MAX_FILE_KB']} KB")
        if gig:
            if forbidden_names.hits(f.read_text(), forbidden_names.DEPLOYMENT_TOKENS):
                raise Refused(f"{path} carries a deployment name")
            continue
        if not path.endswith(".txt"):
            continue
        kind = Path(path).stem
        for ln in f.read_text().splitlines():
            if not ln or ln.startswith("#"):
                continue
            bad = ex.addr(ln) if kind.startswith("doh-") else (ex.url(ln) if kind == "adlists" else ex.text(ln))
            if bad or forbidden_names.hits(ln):
                raise Refused(f"{path} carries an entry the exclusion check refuses")


def as_user(c: dict, *cmd: str, env: dict | None = None, check: bool = True) -> subprocess.CompletedProcess:
    full = ["runuser", "-u", c["PUSH_USER"], "--", "env"] + [f"{k}={v}" for k, v in (env or {}).items()] + list(cmd)
    r = subprocess.run(full, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    if check and r.returncode != 0:
        raise Refused(f"{cmd[0]} {cmd[1] if len(cmd) > 1 else ''} failed: {(r.stderr or r.stdout).strip()[-200:]}")
    return r


def push(c: dict, st: dict) -> dict:
    need = ("PUSH_USER", "PUSH_CLONE", "PUSH_DEPLOY_KEY", "PUSH_GNUPGHOME", "PUSH_SIGNING_KEY", "PUSH_AUTHOR_NAME",
            "PUSH_AUTHOR_EMAIL")
    missing = [k for k in need if not c[k]]
    if missing:
        raise Refused(f"the narrow push is not provisioned ({', '.join(missing)} unset)")
    clone = Path(c["PUSH_CLONE"])
    ssh = f"ssh -i {c['PUSH_DEPLOY_KEY']} -o IdentitiesOnly=yes -o BatchMode=yes"
    env = {"GIT_SSH_COMMAND": ssh, "GNUPGHOME": c["PUSH_GNUPGHOME"], "HOME": str(clone.parent)}
    g = ["git", "-c", "core.hooksPath=/dev/null", "-C", str(clone)]
    as_user(c, *g, "fetch", "-q", "origin", c["PUSH_BRANCH"], env=env)
    as_user(c, *g, "checkout", "-q", "-B", c["PUSH_BRANCH"], f"origin/{c['PUSH_BRANCH']}", env=env)
    as_user(c, *g, "reset", "-q", "--hard", f"origin/{c['PUSH_BRANCH']}", env=env)
    if as_user(c, *g, "rev-parse", "HEAD").stdout.strip() != st["head"]:
        raise Refused("the remote moved since the export was staged; next run re-stages")
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        for name, body in st["new"].items():
            if st["old"].get(name) != body:
                src = Path(td) / name.replace("/", "__")
                src.write_bytes(body)
                os.chmod(src, 0o644)
                os.chmod(td, 0o755)
                as_user(c, "install", "-D", "-m", "0644", str(src), str(clone / "lists" / name))
    porcelain = as_user(c, *g, "status", "--porcelain", "--untracked-files=all").stdout.splitlines()
    try:
        check_push(clone, porcelain, c)
        as_user(c, sys.executable, str(clone / "scripts" / "scrub-public-tree.py"), "--verify-dir", str(clone))
        as_user(c, sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", str(clone / "tests" / "test_repo_hygiene.py"),
                str(clone / "tests" / "test_lists_files.py"))
    except Refused:
        as_user(c, *g, "checkout", "-q", "--", "lists", check=False)
        as_user(c, *g, "clean", "-q", "-fd", "--", "lists", check=False)
        raise
    doc = json.loads(st["new"]["lists.json"])
    msg = f"lists: weekly export {doc['generated_at']} (automated narrow push, lists/ only)"
    ident = ["-c", f"user.name={c['PUSH_AUTHOR_NAME']}", "-c", f"user.email={c['PUSH_AUTHOR_EMAIL']}",
             "-c", f"user.signingkey={c['PUSH_SIGNING_KEY']}"]
    as_user(c, *g, *ident, "add", "--", "lists", env=env)
    as_user(c, *g, *ident, "commit", "-q", "-S", "-m", msg, env=env)
    commit = as_user(c, *g, "rev-parse", "HEAD").stdout.strip()
    as_user(c, *g, "push", "-q", "origin", f"HEAD:refs/heads/{c['PUSH_BRANCH']}", env=env)
    receipt = {"at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "commit": commit,
               "generated_at": doc["generated_at"], "counts": doc["counts"],
               "sha256": {n: hashlib.sha256(b).hexdigest() for n, b in sorted(st["new"].items())
                          if st["old"].get(n) != b}}
    if c["LEDGER_DIR"]:
        Path(c["LEDGER_DIR"]).mkdir(parents=True, exist_ok=True)
        with open(Path(c["LEDGER_DIR"]) / "dns-lists-push-receipts.jsonl", "a") as fh:
            fh.write(json.dumps(receipt, sort_keys=True) + "\n")
    if c["HANDOFF_DIR"]:
        d = Path(c["HANDOFF_DIR"]) / c["HANDOFF_NAME"]
        d.mkdir(parents=True, exist_ok=True)
        (d / f"lists-push-{receipt['at'][:19].replace(':', '').replace('-', '')}Z.md").write_text(
            f"# DNS lists pushed ({doc['generated_at']})\n\n- commit `{commit[:12]}` (lists/ only, signed by the "
            f"list-signing identity)\n" + "".join(f"- {n}: `{h[:16]}`\n" for n, h in receipt["sha256"].items()))
    log(f"pushed {commit[:12]} (lists/ only)")
    return receipt


# ------------------------------------------------------------------------------------------------------------ run
def targets(c: dict) -> list[dict]:
    out = []
    if c["REPO"]:
        out.append({"name": "dns", "label": "DNS repo", "repo": c["REPO"], "subdir": "lists", "gig": True,
                    "short": c["PREP_DNS_SHORT"], "file_prefix": "dns-lists", "tests": c["PREP_DNS_TESTS"]})
    if c["PREP_CTDI_REPO"]:
        out.append({"name": "ctdi", "label": "CTDI", "repo": c["PREP_CTDI_REPO"], "subdir": c["PREP_CTDI_SUBDIR"],
                    "gig": False, "short": c["PREP_CTDI_SHORT"], "file_prefix": "ctdi-lists",
                    "tests": c["PREP_CTDI_TESTS"]})
    return out


def run(c: dict) -> int:
    staging = Path(c["STAGING"])
    staging.mkdir(parents=True, exist_ok=True)
    state_f = staging / "state.json"
    state = json.loads(state_f.read_text()) if state_f.is_file() else {}
    up = metered(c)
    if up:
        log(f"the uplink is metered ({up}); skipped until the next run")
        return 0
    if not wait_for_load(c):
        return 0
    state["last_run"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
    out = staging / "export"
    previous = Path(c["REPO"]) / "lists" if c["REPO"] else staging / "none"

    def save(result: str) -> None:
        state["last_result"] = result
        state_f.write_text(json.dumps(state, indent=1))
        log(result)

    try:
        doc = export(c, previous, out)
    except Refused as e:
        save(f"export refused: {e}")
        nudge(c, state["last_run"], [], f"the export itself refused: {e}")
        return 1
    lines, reasons, prepared_new = [], [], False
    for t in targets(c):
        try:
            st = stage(c, t, out)
        except Refused as e:
            reasons.append(f"{t['label']}: {e}")
            continue
        if not st["changed"]:
            continue
        lines += describe(t, st)
        if t["name"] == "dns" and c["MODE"] == "push":
            try:
                rec = push(c, st)
                lines.append(f"DNS repo: pushed {rec['commit'][:12]} (lists/ only, list-signing identity)")
                prepared_new = True
                continue
            except Refused as e:
                reasons.append(f"narrow push refused, so a relay is prepared instead: {e}")
        if not c["PREP_RELAY_DIR"]:
            lines.append(f"{t['label']}: {c['RELAY_CMD'] or 'land it with your own relay'}")
            key = f"nudged-{t['name']}"
            h = hashlib.sha256(json.dumps(st["counts"]).encode() + st["head"].encode()).hexdigest()
            prepared_new |= state.get(key) != h
            state[key] = h
            continue
        try:
            rec = prepare(c, t, st, state)
        except Refused as e:
            reasons.append(f"{t['label']}: relay not prepared: {e}")
            continue
        prepared_new |= rec["new"]
        lines.append(f"{t['label']}: run `{c['PREP_RUN_CMD'].format(short=t['short'], dir=c['PREP_RELAY_DIR'])}` "
                     f"(prepared {Path(rec['relay']).name}, patch sha256 {rec['sha'][:16]}, base {rec['base'][:12]})")
    if not lines and not reasons:
        save("no change in any target; no nudge")
        return 0
    if prepared_new or reasons:
        nudge(c, doc["generated_at"], lines, "; ".join(reasons))
        save("nudged" + (f" ({'; '.join(reasons)})" if reasons else ""))
    else:
        save("changed; the prepared relays are current, already nudged")
    return 0


def install(c: dict) -> int:
    if os.geteuid() != 0:
        raise SystemExit("lists-export: install needs root (sudo)")
    repo = HERE.parent
    LIBEXEC.mkdir(parents=True, exist_ok=True)
    for src in (repo / "scripts" / "export-lists.py", repo / "scripts" / "forbidden_names.py",
                repo / "scripts" / "lists-export-job.py", repo / "config" / "dns-lock" / "doh_list.py",
                repo / "config" / "dns-lock" / "doh_ip6_known.txt"):
        shutil.copy2(src, LIBEXEC / src.name)
        os.chown(LIBEXEC / src.name, 0, 0)
        os.chmod(LIBEXEC / src.name, 0o755 if src.suffix == ".py" else 0o644)
    # export-lists.py finds doh_list beside itself here (in the repo it is in config/dns-lock)
    for unit in ("corporatetraveldc-dns-lists-export.service", "corporatetraveldc-dns-lists-export.timer"):
        shutil.copy2(repo / "config" / "lists-export" / unit, Path("/etc/systemd/system") / unit)
        os.chmod(Path("/etc/systemd/system") / unit, 0o644)
    CONF.parent.mkdir(parents=True, exist_ok=True)
    if not CONF.exists():
        shutil.copy2(repo / "config" / "lists-export" / "export.conf.example", CONF)
        os.chmod(CONF, 0o640)
    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "enable", "--now", "corporatetraveldc-dns-lists-export.timer"], check=True)
    log(f"installed to {LIBEXEC}; config {CONF}; timer enabled")
    return 0


def status(c: dict) -> int:
    st = Path(c["STAGING"]) / "state.json"
    print(f"mode {c['MODE']}; repo {c['REPO'] or '-'}; staging {c['STAGING']}")
    print(json.dumps(json.loads(st.read_text()), indent=1) if st.is_file() else "no run yet")
    return 0


def main(argv: list[str]) -> int:
    if not argv or argv[0] not in ("run", "install", "status"):
        print(__doc__, file=sys.stderr)
        return 2
    c = load_conf()
    return {"run": run, "install": install, "status": status}[argv[0]](c)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
