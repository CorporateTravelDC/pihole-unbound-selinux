"""tests/test_lists_files.py -- the exported lists in lists/ are well-formed, agree with lists.json, and carry no
vendor, deployment, local or private entry (scripts/export-lists.py's rules, checked on what is committed)."""
from __future__ import annotations

import ipaddress
import json
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
LISTS_DIR = REPO / "lists"
sys.path.insert(0, str(REPO / "scripts"))
import forbidden_names  # noqa: E402

NAMES = ("deny-exact", "deny-regex", "allow-exact", "allow-regex", "adlists", "doh-ip4", "doh-ip6")
DOMAIN_RE = re.compile(r"^[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?)+$")
REGEX_RE = re.compile(r"^[^\s\"'`]{1,255}$")
URL_RE = re.compile(r"^https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~%/+-]*)?$")
LOCAL = ("ts.net", "local", "lan", "home.arpa", "internal", "localdomain", "localhost", "arpa")


def body(name: str) -> list[str]:
    return [ln for ln in (LISTS_DIR / f"{name}.txt").read_text().splitlines() if ln and not ln.startswith("#")]


def test_every_list_file_is_present_with_its_header():
    for n in NAMES:
        t = (LISTS_DIR / f"{n}.txt").read_text()
        assert t.startswith(f"# {n}.txt -- ") and "# generated-at: " in t and "# entries: " in t
    assert (LISTS_DIR / "lists.json").is_file() and (LISTS_DIR / "CHANGES.md").is_file()


def test_lists_json_agrees_with_the_text_files():
    d = json.loads((LISTS_DIR / "lists.json").read_text())
    sec = {"deny-exact": d["deny"]["exact"], "deny-regex": d["deny"]["regex"], "allow-exact": d["allow"]["exact"],
           "allow-regex": d["allow"]["regex"], "adlists": d["adlists"]["block"], "doh-ip4": d["doh"]["ip4"],
           "doh-ip6": d["doh"]["ip6"]}
    for n in NAMES:
        assert body(n) == sec[n], n
        assert d["counts"][n] == len(sec[n])
        assert f"# entries: {len(sec[n])}" in (LISTS_DIR / f"{n}.txt").read_text()


@pytest.mark.parametrize("name", NAMES)
def test_entries_are_valid_and_publishable(name):
    for e in body(name):
        assert not forbidden_names.hits(e), f"{name}: a vendor name (those belong in lists/gig-apps/ only)"
        assert not forbidden_names.hits(e, forbidden_names.DEPLOYMENT_TOKENS), f"{name}: a deployment name"
        if name.endswith("exact"):
            assert DOMAIN_RE.match(e) and not any(e == s or e.endswith("." + s) for s in LOCAL), f"{name}: {e}"
        elif name.endswith("regex"):
            assert REGEX_RE.match(e)
        elif name == "adlists":
            assert URL_RE.match(e)
        else:
            net = ipaddress.ip_network(e, strict=False)
            assert net.is_global and net.version == int(name[-1]), f"{name}: {e}"
