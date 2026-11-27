#!/usr/bin/env bash
# Run post_deploy_check.py from a clean `git archive` of box main, never from the working checkout.
# The report's checker_source row names the main SHA that ran. All arguments pass through.
# Usage: scripts/run_checker_from_main.sh --pin-file /workspace/hello-db-status/health/pin.txt --watch
# Post-deploy runs should also pass --refused-probes=deploy; the hourly watch must not.
set -euo pipefail
REPO="${HELLO_DB_REPO:-/workspace/hello-db}"
PY="${PYTHON:-python3}"
SHA="$(git -C "$REPO" rev-parse --verify 'main^{commit}')"
TMP="$(mktemp -d "${TMPDIR:-/tmp}/pdc-main-XXXXXX")"
trap 'rm -rf "$TMP"' EXIT
git -C "$REPO" archive "$SHA" scripts/post_deploy_check.py scripts/host_lock.py | tar -x -C "$TMP"
rc=0
CHECKER_ARCHIVE_SHA="$SHA" "$PY" "$TMP/scripts/post_deploy_check.py" --repo "$REPO" "$@" || rc=$?
exit "$rc"
