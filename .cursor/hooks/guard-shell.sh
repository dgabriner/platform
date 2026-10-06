#!/usr/bin/env bash
# Cursor beforeShellExecution hook: deny dangerous commands, ask for risky ones.
# Input: JSON on stdin with "command" and "cwd". Output: {"permission": "allow" | "deny" | "ask"}.
input="$(cat)"
cmd="$(printf '%s' "$input" | python3 -c 'import sys,json; print(json.load(sys.stdin).get("command",""))')"
if [ -f AGENTS_PAUSED ]; then echo '{"permission":"deny","userMessage":"AGENTS_PAUSED is set"}'; exit 0; fi
case "$cmd" in
  *"push --force"*|*"push -f"*|*"reset --hard"*|*"--no-verify"*|*"DROP DATABASE"*|*"rm -rf /"*)
    echo '{"permission":"deny"}' ;;
  *"git push"*|*"flask db downgrade"*|*"pip install"*|*"curl "*|*"render "*|*"fly "*)
    echo '{"permission":"ask"}' ;;
  *) echo '{"permission":"allow"}' ;;
esac
