"""tests/test_replay_analytics_list.py -- lists/replay-analytics (operator 2026-12-12): the opt-in replay/analytics
SDK list is well-formed, agrees with its JSON, carries no gig-platform vendor or deployment name, and stays out of the
main lists."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
D = REPO / "lists" / "replay-analytics"
sys.path.insert(0, str(REPO / "scripts"))
import forbidden_names  # noqa: E402

DOMAIN_RE = re.compile(r"^[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?)+$")


def entries() -> list[str]:
    return [ln for ln in (D / "replay-analytics.txt").read_text().splitlines() if ln and not ln.startswith("#")]


def test_header_count_and_json_agree():
    t = (D / "replay-analytics.txt").read_text()
    j = json.loads((D / "replay-analytics.json").read_text())
    assert t.startswith("# replay-analytics.txt -- ") and f"# entries: {len(entries())}" in t
    assert [e["domain"] for e in j["entries"]] == entries()
    assert j["default_install"] is False and j["license"].startswith("CC0")
    cats = {"session-replay", "rum", "experiment", "engagement", "analytics"}
    for e in j["entries"]:
        assert e["category"] in cats and e["status"] == "listed" and isinstance(e["answered_lookups_30d"], int)


def test_entries_are_valid_unique_and_publishable():
    es = entries()
    assert len(es) == len(set(es))
    for e in es:
        assert DOMAIN_RE.match(e), e
        assert not forbidden_names.hits(e), f"{e}: a gig-platform vendor name (those belong in lists/gig-apps/ only)"
        assert not forbidden_names.hits(e, forbidden_names.DEPLOYMENT_TOKENS), f"{e}: a deployment name"


def test_opt_in_entries_stay_out_of_the_main_lists():
    main = set((REPO / "lists" / "deny-exact.txt").read_text().splitlines())
    assert not set(entries()) & main
    assert "replay-analytics" not in json.dumps(json.loads((REPO / "lists" / "lists.json").read_text()))
