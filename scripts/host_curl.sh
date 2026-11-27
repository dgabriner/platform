#!/usr/bin/env bash
# curl through the box-wide host lock (scripts/host_lock.py). Use it for every curl from this box to
# platform, bakery, staging, todo, www or the apex of sourflour.org, or victoriasf.com: they share one IP that DreamHost throttles as a whole.
# Every call adds one line to host-lock/callers.jsonl (set HOST_LOCK_CALLER=<tag> to name yourself).
# Put --lock-wait SECONDS first to bound how long this call waits for the lock (default 120).
# Usage: scripts/host_curl.sh [--lock-wait SECONDS] -sS -o /dev/null https://bakery.sourflour.org/
# Exit: curl's own code (codes under 100, including 77 for a bad CA cert), 110 skipped (host quiet window open, nothing sent), 111 lock busy, 124 curl timed out, 113 lock dir unusable, 127 curl not found or could not be executed, 2 usage.
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "${PYTHON:-python3}" "$DIR/host_lock.py" curl "$@"
