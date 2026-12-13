#!/usr/bin/env bash
# scripts/run-tests.sh -- this repository's tests, gently (nice 19, idle I/O): every test, or the files named.
#   bash scripts/run-tests.sh                      everything under tests/ (and lists/gig-apps/tools/ when present)
#   bash scripts/run-tests.sh tests/test_lists_files.py
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
targets=("$@")
if (( ${#targets[@]} == 0 )); then
  targets=(tests)
  [[ -d lists/gig-apps/tools ]] && targets+=(lists/gig-apps/tools)
fi
exec nice -n 19 ionice -c 3 python3 -m pytest -q -p no:cacheprovider "${targets[@]}"
