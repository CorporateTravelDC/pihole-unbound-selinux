#!/usr/bin/env python3
"""scripts/scrub-public-tree.py -- this repo's own public-mirror scrubber (no sibling repo needed).

The tracked tree carries no deployment values: stand-ins only (100.64.0.x tailnet addresses, example.com names, the
RFC 5737 and 2001:db8:: documentation ranges). This scrubber is the second line: it replaces any deployment value the
installer lists in its own untracked file, then verifies the output and refuses anything that looks like a leak.

  scrub-public-tree.py TREE_SHA            print the scrubbed tree's sha (substitutions applied, verified)
  scrub-public-tree.py --verify-only TREE  verify a tree; exit 1 and name file:line for every finding
  scrub-public-tree.py --verify-dir DIR    verify a directory (a staged checkout, the lists export)

Deployment values: SCRUB_CONF (default /etc/pihole-unbound-selinux/scrub.conf, never tracked), lines of
    literal REAL_VALUE => STAND_IN        replaced in every file before verifying
    forbid REAL_VALUE                     never allowed in the output (an address, a hostname, a user name)
    secrets /path/to/KEY=VALUE.env        every value of 8+ characters in that file is forbidden in the output
The file is parsed as text; nothing in it is sourced or evaluated.

Verified on every file (the layer that matters: it does not depend on anyone remembering a substitution):
  - tailnet (CGNAT 100.64.0.0/10) addresses other than the synthetic stand-ins and 100.100.100.100;
  - Tailscale node names (tail<hex>.ts.net) and auth keys (tskey-), private key blocks;
  - e-mail addresses outside the reserved example domains;
  - the vendor names in scripts/forbidden_names.py (hashed), outside the opt-in lists/gig-apps/ subtree;
  - everything SCRUB_CONF forbids.
"""
from __future__ import annotations

import ipaddress
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import forbidden_names  # noqa: E402

SCRUB_CONF = Path(os.environ.get("SCRUB_CONF", "/etc/pihole-unbound-selinux/scrub.conf"))
CGNAT = ipaddress.ip_network("100.64.0.0/10")
ALLOWED_CGNAT = {"100.64.0.0", "100.64.0.1", "100.64.0.5", "100.64.0.11", "100.64.0.12", "100.64.0.13", "100.100.100.100"}
EMAIL_OK = re.compile(r"@(example\.(com|net|org)|[a-z0-9.-]+\.(example|test|invalid))$", re.I)
PATTERNS = [
    (re.compile(r"\btail[0-9a-f]{6}\.ts\.net\b"), "a Tailscale tailnet name"),
    (re.compile(r"\btskey-[A-Za-z0-9-]+"), "a Tailscale auth key"),
    (re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"), "a private key block"),
]
IPV4 = re.compile(r"(?<![0-9.])(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})(?![0-9.])")
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z][A-Za-z0-9-]*(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
SKIP_SUFFIXES = (".pp", ".png", ".jpg", ".gz", ".mod")


def load_conf(path: Path = SCRUB_CONF) -> tuple[list[tuple[bytes, bytes]], list[bytes]]:
    subs: list[tuple[bytes, bytes]] = []
    forbid: list[bytes] = []
    if not path.is_file():
        return subs, forbid
    for n, line in enumerate(path.read_text().splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        kind, _, rest = line.partition(" ")
        rest = rest.strip()
        if kind == "literal" and " => " in rest:
            a, b = rest.split(" => ", 1)
            subs.append((a.encode(), b.encode()))
            forbid.append(a.encode())
        elif kind == "forbid" and rest:
            forbid.append(rest.encode())
        elif kind == "secrets" and rest:
            p = Path(rest)
            if p.is_file():
                for sl in p.read_text(errors="replace").splitlines():
                    k, eq, v = sl.partition("=")
                    if eq and not k.strip().startswith("#") and len(v.strip()) >= 8:
                        forbid.append(v.strip().encode())
        else:
            raise SystemExit(f"scrub: {path} line {n}: expected 'literal A => B', 'forbid X' or 'secrets FILE'")
    return subs, forbid


def findings(name: str, data: bytes, forbid: list[bytes]) -> list[str]:
    out = []
    for value in forbid:
        if value and value in data:
            out.append(f"{name}: a value SCRUB_CONF forbids")
    if name.endswith(SKIP_SUFFIXES) or b"\0" in data[:4096]:
        return out
    text = data.decode("utf-8", errors="replace")
    for n, line in enumerate(text.splitlines(), 1):
        for rx, what in PATTERNS:
            if rx.search(line):
                out.append(f"{name}:{n}: {what}")
        for m in IPV4.finditer(line):
            try:
                ip = ipaddress.ip_address(m.group(1))
            except ValueError:
                continue
            if ip in CGNAT and str(ip) not in ALLOWED_CGNAT:
                out.append(f"{name}:{n}: a tailnet address other than the synthetic stand-ins")
        for m in EMAIL.finditer(line):
            if not EMAIL_OK.search(m.group(0)) and not m.group(0).endswith("@users.noreply.github.com"):
                out.append(f"{name}:{n}: an e-mail address outside the example domains")
        if forbidden_names.hits(line) and not name.startswith(forbidden_names.GIG_SUBTREE):
            out.append(f"{name}:{n}: a vendor name (scripts/forbidden_names.py)")
    return out


def git(*args: str, env=None, data: bytes | None = None) -> bytes:
    return subprocess.run(["git", *args], check=True, capture_output=True, env=env, input=data).stdout


def tree_files(tree: str):
    for row in git("ls-tree", "-r", "-z", tree).split(b"\0"):
        if not row:
            continue
        meta, path = row.split(b"\t", 1)
        mode, typ, sha = meta.split()
        if typ == b"blob":
            yield mode.decode(), sha.decode(), path.decode()


def verify_tree(tree: str, forbid: list[bytes]) -> list[str]:
    out = []
    for _mode, sha, path in tree_files(tree):
        out += findings(path, git("cat-file", "blob", sha), forbid)
    return out


def verify_dir(root: Path, forbid: list[bytes]) -> list[str]:
    out = []
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        if p.is_file() and not rel.startswith(".git/") and "__pycache__" not in rel and ".pytest_cache" not in rel:
            out += findings(rel, p.read_bytes(), forbid)
    return out


def scrub(tree: str, subs, forbid) -> str:
    with tempfile.TemporaryDirectory() as td:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(td) / "index"))
        git("read-tree", tree, env=env)
        for mode, sha, path in tree_files(tree):
            data = git("cat-file", "blob", sha)
            new = data
            for a, b in subs:
                new = new.replace(a, b)
            if new != data:
                nsha = git("hash-object", "-w", "--stdin", data=new).decode().strip()
                git("update-index", "--cacheinfo", f"{mode},{nsha},{path}", env=env)
        return git("write-tree", env=env).decode().strip()


def main(argv: list[str]) -> int:
    subs, forbid = load_conf()
    if len(argv) == 2 and argv[0] == "--verify-only":
        bad = verify_tree(argv[1], forbid)
    elif len(argv) == 2 and argv[0] == "--verify-dir":
        bad = verify_dir(Path(argv[1]), forbid)
    elif len(argv) == 1 and not argv[0].startswith("-"):
        new = scrub(argv[0], subs, forbid)
        bad = verify_tree(new, forbid)
        if not bad:
            print(new)
            return 0
    else:
        print(__doc__, file=sys.stderr)
        return 2
    for b in bad:
        print(f"scrub: REFUSED {b}", file=sys.stderr)
    if not bad:
        print("scrub: verified, nothing found", file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
