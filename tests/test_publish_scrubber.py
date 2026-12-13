"""tests/test_publish_scrubber.py -- the public-mirror publish script scrubs with THIS repository's scrubber
(operator 2026-12-12). It used to call ctdi-dispatch-internal's scrubber through a sibling path, whose verify refuses
the published lists/doh-ip4.txt resolver addresses, so the DNS repo's mirror could not be published."""
from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "push-public.sh"


def test_publish_uses_this_repos_scrubber():
    t = SCRIPT.read_text()
    m = re.search(r'^scrubber="([^"]+)"', t, re.M)
    assert m and m.group(1) == "${repo_root}/scripts/scrub-public-tree.py"
    assert "ctdi-dispatch-internal" not in m.group(1)
    assert (REPO / "scripts" / "scrub-public-tree.py").is_file()


def test_publish_still_verifies_and_parents_on_the_public_tip():
    t = SCRIPT.read_text()
    assert '--verify-only "$1"' in t and "scrubber_verify \"${scrubbed_tree}\"" in t
    assert 'parent_args=(-p "$public_parent")' in t
