#!/usr/bin/env python3
"""scripts/import-lists-adlist.py -- add adlist subscriptions to gravity.db (used by scripts/import-lists.sh --apply).

  import-lists-adlist.py GRAVITY_DB COMMENT URL...

Inserts each URL that is not already there (enabled, with COMMENT); never changes or removes a row. Run
`pihole -g` afterwards (import-lists.sh does) so gravity downloads the new lists.
"""
import re
import sqlite3
import sys

URL_RE = re.compile(r"^https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~%/+-]*)?$")


def main(argv):
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    db, comment, urls = argv[0], argv[1], argv[2:]
    for u in urls:
        if not URL_RE.match(u):
            print(f"import-lists-adlist: not a plain http(s) URL: {u[:80]}", file=sys.stderr)
            return 1
    con = sqlite3.connect(db)
    try:
        have = {r[0] for r in con.execute("SELECT address FROM adlist")}
        new = [u for u in dict.fromkeys(urls) if u not in have]
        con.executemany("INSERT INTO adlist (address, enabled, comment) VALUES (?, 1, ?)", [(u, comment) for u in new])
        con.commit()
    finally:
        con.close()
    print(f"   adlists: {len(new)} added, {len(urls) - len(new)} already there")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
