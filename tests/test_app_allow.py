"""tests/test_app_allow.py -- the app allow profile parses the example file and refuses unsafe rules (no root)."""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
PROFILE = REPO / "config" / "pihole" / "profiles" / "app-allow"


def rules(d: Path, app: str):
    return subprocess.run(["bash", str(d / "apply.sh"), "rules", app], capture_output=True, text=True)


def test_example_file_parses():
    r = rules(PROFILE, "example")
    assert r.returncode == 0, r.stderr
    assert r.stdout.splitlines() == ["exact api.example.test", "wild media.example.test",
                                     r"regex ^(.+\.)?example-cdn\.example\.net$", "allowed api.example.test",
                                     "blocked ads.example.org"]


def test_only_the_example_ships():
    assert sorted(p.name for p in PROFILE.glob("*.allow")) == ["example.allow"]


@pytest.mark.parametrize("line,err", [("regex ^(.+\\.)?other\\.example\\.net$", "must name the app"),
                                      ("exact Not_A_Domain", "not a domain"), ("open every thing", "KIND VALUE"),
                                      ("sudo x.example.test", "unknown kind")])
def test_unsafe_rules_are_refused(tmp_path, line, err):
    d = tmp_path / "app-allow"
    shutil.copytree(PROFILE, d)
    (d / "demo.allow").write_text(line + "\n")
    r = rules(d, "demo")
    assert r.returncode != 0 and err in r.stderr


def test_app_name_is_checked(tmp_path):
    r = rules(PROFILE, "../../etc")
    assert r.returncode != 0 and "app name" in r.stderr
