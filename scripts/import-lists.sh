#!/usr/bin/env bash
# scripts/import-lists.sh -- import exported lists (lists/, written by scripts/export-lists.py) into your own Pi-hole
# and DNS lock. Opt-in per list, additive only: it never removes or changes an entry you already have.
#
#   import-lists.sh --lists deny-exact,adlists                 dry run: what each list would add (the default)
#   import-lists.sh --lists deny-exact,adlists --commands      the exact commands --apply would run
#   sudo import-lists.sh --lists deny-exact,adlists --apply    add them
#
# A plain install imports NO lists: both sets are opt-in.
# Main lists: deny-exact deny-regex allow-exact allow-regex adlists doh-ip4 doh-ip6, or `main` for those seven
# (see lists/IMPORT.md). `main` never includes the gig-app lists.
#
# Gig-app lists (lists/gig-apps/, opt-in; read lists/gig-apps/README.md first):
#   import-lists.sh --gig-apps all|a,b                 AUDIT ONLY (the default): how often each name was looked up
#   sudo import-lists.sh --gig-apps a --gig-enforce --apply    add them; an entry labelled breaks:* is never added
#     --gig-status corroborated,verified    only entries with these statuses (default: listed)
#     --gig-only-existing a,b               for these platforms, only entries already on this Pi-hole (nothing new)
# Options: --from DIR (default: this repo's lists/), --nft-table NAME (default ctdc_dnslock),
#          --comment TEXT (default "imported: pihole-unbound-selinux lists <generated-at>").
# Env: GRAVITY_DB (default /etc/pihole/gravity.db) is read read-only to find what you already have.
# Every entry is validated line by line; nothing in a list file is sourced or evaluated.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
FROM="$HERE/../lists"
GRAVITY_DB="${GRAVITY_DB:-/etc/pihole/gravity.db}"
NFT_TABLE=ctdc_dnslock
MODE=dry
WANT=""
GIG=""
GIG_ENFORCE=0
GIG_STATUS=""
GIG_ONLY=""
COMMENT=""
FTL_DB="${FTL_DB:-/etc/pihole/pihole-FTL.db}"
die() { echo "import-lists: $*" >&2; exit 1; }

while (( $# )); do
  case "$1" in
    --lists) WANT="${2:-}"; shift 2 ;;
    --gig-apps) GIG="${2:-}"; shift 2 ;;
    --gig-enforce) GIG_ENFORCE=1; shift ;;
    --gig-status) GIG_STATUS="${2:-}"; shift 2 ;;
    --gig-only-existing) GIG_ONLY="${2:-}"; shift 2 ;;
    --from) FROM="${2:-}"; shift 2 ;;
    --nft-table) NFT_TABLE="${2:-}"; shift 2 ;;
    --comment) COMMENT="${2:-}"; shift 2 ;;
    --apply) MODE=apply; shift ;;
    --commands) MODE=commands; shift ;;
    -h|--help) sed -n '2,24p' "$0"; exit 0 ;;
    *) die "unknown option $1 (see --help)" ;;
  esac
done
[[ -n "$WANT" || -n "$GIG" ]] || die "choose the lists to import with --lists (nothing is imported by default)"
[[ "$WANT" != main ]] || WANT=deny-exact,deny-regex,allow-exact,allow-regex,adlists,doh-ip4,doh-ip6
(( GIG_ENFORCE == 0 )) || [[ -n "$GIG" ]] || die "--gig-enforce needs --gig-apps"
GIG_JSON="$FROM/gig-apps/gig-apps.json"
[[ -z "$GIG" || -f "$GIG_JSON" ]] || die "no gig-app lists in $FROM/gig-apps (gig-apps.json missing)"
[[ -f "$FROM/lists.json" ]] || die "no export in $FROM (lists.json missing)"
[[ "$NFT_TABLE" =~ ^[a-z0-9_]{1,32}$ ]] || die "--nft-table: letters, digits and _ only"
[[ "$MODE" != apply ]] || (( EUID == 0 )) || die "--apply needs root (sudo)"
STAMP="$(sed -n 's/^# generated-at: //p' "$FROM/deny-exact.txt" | head -1)"
COMMENT="${COMMENT:-imported: pihole-unbound-selinux lists ${STAMP:-unknown}}"

DOMAIN_RE='^[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?(\.[a-z0-9_]([a-z0-9_-]*[a-z0-9_])?)+$'
REGEX_RE='^[^[:space:]"'"'"'`]{1,255}$'
URL_RE='^https?://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~%/+-]*)?$'
IP4_RE='^[0-9]{1,3}(\.[0-9]{1,3}){3}(/[0-9]{1,2})?$'
IP6_RE='^[0-9a-fA-F:]{2,39}(/[0-9]{1,3})?$'

entries() {   # LIST -> validated entries, one per line ("gig:LIST" = the chosen gig-app lists' LIST entries)
  local name="$1" re f="$FROM/$1.txt" n=0 line
  if [[ "$name" == gig:* ]]; then
    python3 "$HERE/import-lists-gig.py" plan "$GIG_JSON" "$GIG" --status "${GIG_STATUS:-listed}" --only-existing "$GIG_ONLY" \
      --gravity "$GRAVITY_DB" | awk -F'\t' -v l="${name#gig:}" '$1 == l {print $2}'
    return "${PIPESTATUS[0]}"
  fi
  case "$name" in
    deny-exact|allow-exact) re="$DOMAIN_RE" ;;
    deny-regex|allow-regex) re="$REGEX_RE" ;;
    adlists) re="$URL_RE" ;;
    doh-ip4) re="$IP4_RE" ;;
    doh-ip6) re="$IP6_RE" ;;
    *) die "unknown list $name" ;;
  esac
  [[ -f "$f" ]] || die "missing $f"
  while IFS= read -r line || [[ -n "$line" ]]; do
    n=$((n + 1))
    [[ -z "$line" || "$line" == \#* ]] && continue
    [[ "$line" =~ $re ]] || die "$f line $n: not a valid $name entry"
    echo "$line"
  done < "$f"
}

have() {   # LIST -> what this Pi-hole already has (empty, with a note, when gravity.db cannot be read)
  local typ
  case "${1#gig:}" in
    allow-exact) typ=0 ;; deny-exact) typ=1 ;; allow-regex) typ=2 ;; deny-regex) typ=3 ;;
    adlists) [[ -r "$GRAVITY_DB" ]] && sqlite3 -readonly "$GRAVITY_DB" "SELECT address FROM adlist;" 2>/dev/null; return 0 ;;
    doh-ip4|doh-ip6) command -v nft >/dev/null && nft -j list set inet "$NFT_TABLE" "doh_ip${1#doh-ip}" 2>/dev/null \
                       | python3 "$HERE/../config/dns-lock/doh_list.py" from-nft-json "${1#doh-ip}" 2>/dev/null; return 0 ;;
  esac
  [[ -r "$GRAVITY_DB" ]] && sqlite3 -readonly "$GRAVITY_DB" "SELECT domain FROM domainlist WHERE type = $typ;" 2>/dev/null
  return 0
}

declare -a CMDS=()
plan() {   # LIST -> prints the dry run, queues the commands
  local name="$1" add total
  entries "$name" >/dev/null || exit 1   # validate in this shell, so a bad line stops the whole import
  total="$(entries "$name" | grep -c . || true)"
  add="$(comm -23 <(entries "$name" | sort -u) <(have "$name" | sort -u))"
  local n; n="$(grep -c . <<< "$add" || true)"
  [[ -r "$GRAVITY_DB" || "$name" == doh-* ]] || echo "   ($GRAVITY_DB not readable: counting every entry as new)"
  echo "   $name: $total in the export, $n not on this system yet"
  [[ "$MODE" == dry ]] && { head -20 <<< "$add" | sed '/^$/d; s/^/      + /'; (( n > 20 )) && echo "      ... and $((n - 20)) more"; }
  (( n > 0 )) || return 0
  local -a items; mapfile -t items <<< "$add"
  local i chunk
  for (( i = 0; i < ${#items[@]}; i += 100 )); do
    chunk=("${items[@]:i:100}")
    case "${name#gig:}" in
      deny-exact)  CMDS+=("$(printf '%q ' pihole deny --comment "$COMMENT" "${chunk[@]}")") ;;
      allow-exact) CMDS+=("$(printf '%q ' pihole allow --comment "$COMMENT" "${chunk[@]}")") ;;
      deny-regex)  CMDS+=("$(printf '%q ' pihole --regex --comment "$COMMENT" "${chunk[@]}")") ;;
      allow-regex) CMDS+=("$(printf '%q ' pihole --allow-regex --comment "$COMMENT" "${chunk[@]}")") ;;
      adlists)     CMDS+=("$(printf '%q ' python3 "$HERE/import-lists-adlist.py" "$GRAVITY_DB" "$COMMENT" "${chunk[@]}")") ;;
      doh-ip4|doh-ip6)
        CMDS+=("$(printf '%q ' nft add element inet "$NFT_TABLE" "doh_ip${name#doh-ip}" "{ $(IFS=,; echo "${chunk[*]}") }")") ;;
    esac
  done
  [[ "$name" == adlists ]] && CMDS+=("pihole -g")
  return 0
}

echo "import-lists: from $FROM (generated-at ${STAMP:-unknown}), mode $MODE"
IFS=, read -r -a LISTS_WANTED <<< "$WANT"
for l in "${LISTS_WANTED[@]}"; do [[ -n "$l" ]] && plan "$l"; done
if [[ -n "$GIG" ]]; then
  echo "   gig-app lists ($GIG): read lists/gig-apps/README.md first; entries labelled breaks:* are never added"
  if (( GIG_ENFORCE )); then
    COMMENT="${COMMENT/lists/gig-app lists}"
    for l in deny-exact deny-regex; do plan "gig:$l"; done
  else
    python3 "$HERE/import-lists-gig.py" audit "$GIG_JSON" "$GIG" --ftl "$FTL_DB" --days "${AUDIT_DAYS:-7}" || exit 1
    echo "   gig-app lists: audit only, nothing queued (--gig-enforce to import, after the README's checks)"
  fi
fi
case "$MODE" in
  dry) echo "dry run: nothing changed. --commands shows the commands; sudo ... --apply runs them." ;;
  commands) printf '%s\n' "${CMDS[@]}" ;;
  apply)
    for c in "${CMDS[@]}"; do
      echo "   + ${c:0:160}"
      eval "$c" </dev/null   # every word was quoted with printf %q above
    done
    echo "imported. DNS lock sets: a --refresh of config/dns-lock re-renders doh_ip4/doh_ip6 from its own sources; see lists/IMPORT.md." ;;
esac
