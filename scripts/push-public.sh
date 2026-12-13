#!/usr/bin/env bash
# scripts/push-public.sh
# Push a branch to the public mirror, auto-injecting a commit that scrubs
# sensitive identifiers from all blobs.
#
# Scrubs with THIS repository's own scrubber (scripts/scrub-public-tree.py,
# scrub.conf). 2026-12-12: it used to call ctdi-dispatch-internal's scrubber
# through a sibling path; that one refuses every address it does not know, so
# the published lists/doh-ip4.txt (1,389 public resolver addresses) could never
# pass, and the DNS repo's own scrub rules were not the ones applied.
#
# Usage:  bash scripts/push-public.sh [branch]   (default: current branch)

set -euo pipefail

branch="${1:-$(git rev-parse --abbrev-ref HEAD)}"
sha=$(git rev-parse "$branch")
remote_url=$(git remote get-url public)
repo_root="$(git rev-parse --show-toplevel)"
scrubber="${repo_root}/scripts/scrub-public-tree.py"
[ -f "$scrubber" ] || { echo "[push-public] REFUSED: ${scrubber} is missing" >&2; exit 1; }

echo "[push-public] branch=${branch} tip=${sha:0:8}"

work_tree=$(git rev-parse "${sha}^{tree}")

echo "[push-public] Scrubbing sensitive identifiers..."
scrubbed_tree=$(python3 "${scrubber}" "${work_tree}")

scrubber_verify() { python3 "${scrubber}" --verify-only "$1"; }
scrubber_verify "${scrubbed_tree}"

# 2026-10-08: parent on the PUBLIC tip, never on ${sha}. Parenting on the
# private commit pushed the raw private history (unscrubbed) to the public
# remote -- the same flaw ctdi-dispatch's push-public.sh fixed 2026-08-31.
# Public-only commits (e.g. the web-UI Contributors file) stay in history;
# keep the private tree in step with them so a publish does not delete them.
# SUPERSEDED: new_commit=$(git commit-tree -S "${scrubbed_tree}" -p "${sha}" ...)
public_parent=$(git ls-remote "$remote_url" "refs/heads/${branch}" | cut -f1)
parent_args=()
if [ -n "$public_parent" ]; then
    git cat-file -e "${public_parent}^{commit}" 2>/dev/null || git fetch -q "$remote_url" "refs/heads/${branch}"
    parent_args=(-p "$public_parent")
    missing=$(git diff --name-only --diff-filter=D "$public_parent" "${scrubbed_tree}" || true)
    # 2026-12-13: a file the private repo retired ON PURPOSE (listed in public-retired.txt, tracked, with the reason)
    # may leave the public mirror; any other public-only file still blocks the publish. First: the old all-of-ts.net
    # MagicDNS forward, removed in the 12-11 repo copy.
    retired_list="${repo_root}/public-retired.txt"
    if [ -n "$missing" ] && [ -f "$retired_list" ]; then
        retired=$(grep -vE '^[[:space:]]*(#|$)' "$retired_list" | cut -d'|' -f1 | sed 's/[[:space:]]*$//' || true)
        allowed=$(printf '%s\n' "$missing" | grep -Fx -f <(printf '%s\n' "$retired") || true)
        [ -n "$allowed" ] && printf '%s\n' "$allowed" | sed 's/^/[push-public] retired on purpose, leaves the public mirror: /'
        missing=$(printf '%s\n' "$missing" | grep -Fvx -f <(printf '%s\n' "$retired") || true)
    fi
    if [ -n "$missing" ]; then
        echo "[push-public] REFUSED: publishing would delete public-only files:" >&2
        echo "$missing" | sed 's/^/  /' >&2
        echo "  bring them into the private repo first (git show <public>:<file>)" >&2
        exit 1
    fi
fi
new_commit=$(git commit-tree -S "${scrubbed_tree}" "${parent_args[@]}" \
    -m "Publish ${sha:0:8} (scrubbed) [auto by push-public.sh]")

git push "$remote_url" "${new_commit}:refs/heads/${branch}"

echo "[push-public] done: public/${branch}: ${sha:0:8} -> ${new_commit:0:8}"
