"""tests/test_lists_licences.py -- selective GPL (operator 2026-12-12): lists/doh-ip4.txt (from HaGeZi's GPL-3.0
ips/doh.txt) carries its GPL notice, the full licence text and the credit; the repository stays MIT."""
from __future__ import annotations

import hashlib
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
L = REPO / "lists"
GPL3_SHA256 = "8ceb4b9ee5adedde47b31e975c1d90c73ad27b6b165a1dcd80c7c545eb65b903"   # the FSF's gpl-3.0.txt


def test_full_gpl_text_is_shipped_unchanged():
    assert hashlib.sha256((L / "LICENSE-GPL-3.0.txt").read_bytes()).hexdigest() == GPL3_SHA256


def test_notice_names_the_file_source_licence_and_modification():
    n = (L / "NOTICE-doh-ip4.md").read_text()
    for must in ("doh-ip4.txt", "https://github.com/hagezi/dns-blocklists", "ips/doh.txt", "GPL-3.0",
                 "LICENSE-GPL-3.0.txt", "Modification notice", "generated-at"):
        assert must in n, must


def test_readmes_and_credits_point_at_the_notice_and_repo_stays_mit():
    assert (REPO / "LICENSE").read_text().startswith("MIT License")
    assert "NOTICE-doh-ip4.md" in (REPO / "README.md").read_text()
    assert "NOTICE-doh-ip4.md" in (L / "README.md").read_text()
    c = (REPO / "Contributors").read_text()
    assert "@hagezi" in c and "https://github.com/hagezi/dns-blocklists" in c
