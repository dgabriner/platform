#!/usr/bin/env bash
# Cursor beforeShellExecution hook. Logic and tests: guard_shell.py, guard-cases.tsv, `make hooks-test`.
exec python3 "$(dirname "$0")/guard_shell.py"
