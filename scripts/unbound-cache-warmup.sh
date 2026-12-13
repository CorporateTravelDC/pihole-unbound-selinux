#!/bin/bash
# scripts/unbound-cache-warmup.sh
# Pre-populates Unbound's cache right after boot so the first real client
# queries (nginx vhosts, cloudflared, chrony, tailscaled) don't pay for a
# cold recursive walk from the root. Queries Unbound directly on 127.0.0.1
# :5335, bypassing Pi-hole -- Pi-hole's own cache miss is sub-ms local
# regardless; the slow part is Unbound's recursion, which this avoids.
#
# Run by systemd/unbound-cache-warmup.service, after the anchor-refresh
# unit's restart (see that unit for why: it restarts Unbound once early in
# boot, which would otherwise wipe anything warmed before it).
#
# ASCII output only

set -uo pipefail

RESOLVER="127.0.0.1"
PORT="5335"

# The names to warm come from a list file, not from this script: LIST (default /etc/unbound-cache-warmup.domains),
# one name per line, # for comments. Without it, the example list in this repo is used
# (config/unbound-cache-warmup.domains.example); copy it to /etc and put your own services' names in.
LIST="${UNBOUND_WARMUP_LIST:-/etc/unbound-cache-warmup.domains}"
[[ -r "$LIST" ]] || LIST="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)/config/unbound-cache-warmup.domains.example"
[[ -r "$LIST" ]] || { echo "[SKIP] unbound-cache-warmup: no list ($LIST)"; exit 0; }
DOMAINS=()
while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%%#*}"
    line="${line//[[:space:]]/}"
    [[ "$line" =~ ^[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?$ ]] && DOMAINS+=("$line")
done < "$LIST"

for d in "${DOMAINS[@]}"; do
    dig @"${RESOLVER}" -p "${PORT}" "${d}" A +short +time=3 +tries=1 >/dev/null 2>&1
done

echo "[OK] unbound-cache-warmup: queried ${#DOMAINS[@]} domains"
