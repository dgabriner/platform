#!/usr/bin/env bash
# Cursor afterFileEdit hook: append an audit line (notification only, cannot block).
# The log folder ignores itself so it never lands in a commit.
input="$(cat)"
path="$(printf '%s' "$input" | python3 -c 'import sys,json; print(json.load(sys.stdin).get("file_path",""))')"
mkdir -p .agent-log
[ -f .agent-log/.gitignore ] || printf '*\n' > .agent-log/.gitignore
printf '%s\t%s\n' "$(date -Is)" "$path" >> .agent-log/edits.tsv
echo '{}'
