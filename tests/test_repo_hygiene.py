"""tests/test_repo_hygiene.py -- this repository carries mechanics, not anyone's deployment.

Fails on: a gig-platform vendor name anywhere outside lists/gig-apps/ (scripts/forbidden_names.py, hashed); a tailnet
address other than the synthetic stand-ins, a Tailscale node name or auth key, a private key block, an e-mail address
outside the example domains (scripts/scrub-public-tree.py's verify, run on the working tree); and a SYNCED.json that
does not match the copied files (scripts/check-sync.py)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import forbidden_names  # noqa: E402

SKIP_DIRS = {".git", "__pycache__", ".pytest_cache"}


def tracked_files():
    for p in sorted(REPO.rglob("*")):
        rel = p.relative_to(REPO).as_posix()
        if p.is_file() and not SKIP_DIRS & set(p.relative_to(REPO).parts) and not rel.endswith((".pp", ".png", ".mod")):
            yield rel, p


def test_vendor_names_only_in_the_gig_app_subtree():
    bad = []
    for rel, p in tracked_files():
        if rel.startswith(forbidden_names.GIG_SUBTREE):
            continue
        for n, line in enumerate(p.read_text(errors="replace").splitlines(), 1):
            if forbidden_names.hits(line):
                bad.append(f"{rel}:{n}")
    assert not bad, f"vendor names outside {forbidden_names.GIG_SUBTREE}: {bad}"


def test_the_check_itself_works():
    import hashlib
    probe = "examplevendor"
    fake = frozenset({hashlib.sha256(probe.encode()).hexdigest()})
    assert forbidden_names.hits(r"(\.|^)api\.examplevendor\.example$", fake) == {probe}
    assert forbidden_names.hits("https://cdn.example.net/examplevendor-sdk.js", fake) == {probe}
    assert not forbidden_names.hits("examplevendors.example", fake)


def test_scrubber_verify_passes_on_the_tree():
    r = subprocess.run([sys.executable, str(REPO / "scripts" / "scrub-public-tree.py"), "--verify-dir", str(REPO)],
                       capture_output=True, text=True, env={"SCRUB_CONF": "/nonexistent", "PATH": "/usr/bin:/bin"})
    assert r.returncode == 0, r.stderr


def test_synced_files_match_their_manifest():
    r = subprocess.run([sys.executable, str(REPO / "scripts" / "check-sync.py")], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
