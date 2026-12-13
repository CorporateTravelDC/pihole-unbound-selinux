#!/usr/bin/env python3
"""scripts/check-sync.py -- the files copied from the source repository still match SYNCED.json.

SYNCED.json is written by the source repository's dns-repo-sync.py: the source revision and the sha256 of every copied
file as written here. A file edited here instead of at the source shows up as drift; change it at the source and
re-sync, or take it out of the sync list there first.

  check-sync.py            exit 1 and name every drifted or missing file
"""
import hashlib
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def main() -> int:
    m = json.loads((REPO / "SYNCED.json").read_text())
    bad = []
    for rel, sha in sorted(m["files"].items()):
        p = REPO / rel
        if not p.is_file():
            bad.append(f"missing {rel}")
        elif hashlib.sha256(p.read_bytes()).hexdigest() != sha:
            bad.append(f"drift {rel}")
    for b in bad:
        print(f"check-sync: {b}")
    print(f"check-sync: {len(m['files'])} synced files from {m.get('source_rev', '?')}, {len(bad)} problem(s)")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
