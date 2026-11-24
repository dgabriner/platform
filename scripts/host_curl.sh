#!/usr/bin/env bash
# curl through the box-wide host lock (scripts/host_lock.py). Use it for every curl from this box to
# platform, bakery or staging .sourflour.org: they share one IP that DreamHost throttles as a whole.
# Usage: scripts/host_curl.sh -sS -o /dev/null https://bakery.sourflour.org/
# Exit: curl's own code, 75 skipped (host quiet window open, nothing sent), 76 lock busy, 2 usage.
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
exec "${PYTHON:-python3}" "$DIR/host_lock.py" curl "$@"
