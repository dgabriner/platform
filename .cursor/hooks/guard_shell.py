#!/usr/bin/env python3
"""Cursor beforeShellExecution hook.

Reads {"command": ..., "cwd": ...} as JSON on stdin and prints
{"permission": "allow" | "ask" | "deny"} (plus a reason on ask or deny).
The command is split into words with shlex, one shell segment at a time
(split on ; && || | and newlines), so flag order and spacing do not matter.
`bash -c` and `sh -c` arguments are checked too.
"""
import json
import os
import re
import shlex
import sys

SEPARATORS = {";", "&&", "||", "|", "&", "\n", "(", ")"}
WRAPPERS = {"sudo", "env", "command", "nohup", "time", "exec"}
RM_DANGER_TARGETS = {
    "/", "/*", "~", "~/", "~/*",
    "$HOME", "$HOME/", "$HOME/*", "${HOME}", "${HOME}/", "${HOME}/*",
}
PROTECTED_TREES = {"/workspace/hello-db", "/workspace/worktrees", "/home/box/agent-data"}
SQL_DENY = re.compile(r"\bdrop\s+(database|schema)\b", re.IGNORECASE)


def segments(cmd):
    lex = shlex.shlex(cmd.replace("\n", " ; "), posix=True, punctuation_chars=";&|()")
    lex.whitespace_split = True
    seg = []
    try:
        for tok in lex:
            if tok in SEPARATORS:
                if seg:
                    yield seg
                seg = []
            else:
                seg.append(tok)
    except ValueError:  # unbalanced quotes: fall back to plain split
        seg = cmd.split()
    if seg:
        yield seg


def strip_wrappers(words):
    i = 0
    while i < len(words) and (words[i] in WRAPPERS or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[i])):
        i += 1
    return words[i:]


def short_flags(word):
    return set(word[1:]) if word.startswith("-") and not word.startswith("--") else set()


def check_git(args):
    if not args:
        return None
    sub = args[0]
    rest = args[1:]
    if "--no-verify" in rest:
        return ("deny", "git --no-verify skips hooks")
    if sub == "reset" and "--hard" in rest:
        return ("deny", "git reset --hard discards work")
    if sub == "push":
        for w in rest:
            if w.startswith("--force") or "f" in short_flags(w):
                return ("deny", "force push is never allowed")
            if w.startswith("+") or re.match(r"^[^-].*:\+", w):
                return ("deny", "a + refspec is a force push")
            if w == "--mirror" or w == "--delete" or "d" in short_flags(w):
                return ("deny", "push --mirror or --delete rewrites the remote")
        return ("ask", "any push needs Danny's OK")
    return None


def dangerous_rm_target(t, cwd=None):
    if t in RM_DANGER_TARGETS:
        return True
    raw = t.rstrip("*")
    if raw.startswith(("~", "$HOME", "${HOME}")):
        bare = raw.rstrip("/")
    else:
        if not raw.startswith("/") and cwd:
            raw = os.path.join(cwd, raw)
        bare = os.path.normpath(raw) if raw else raw
        if bare.startswith("//"):
            bare = "/" + bare.lstrip("/")
    if bare in ("", "~", "$HOME", "${HOME}"):
        return True
    if bare.startswith("/"):
        parts = [p for p in bare.split("/") if p]
        if len(parts) <= 1:  # any top-level folder such as /workspace or /home
            return True
        if parts[0] == "home" and len(parts) == 2:  # a home directory such as /home/box
            return True
        if bare in PROTECTED_TREES:
            return True
    return False


def check_rm(args, cwd=None):
    flags = set()
    targets = []
    for w in args:
        if w == "--no-preserve-root":
            return ("deny", "rm --no-preserve-root")
        if w in ("--recursive",):
            flags.add("r")
        elif w == "--force":
            flags.add("f")
        elif w.startswith("-") and not w.startswith("--"):
            flags |= {c.lower() for c in w[1:]}
        else:
            targets.append(w)
    if "r" in flags and "f" in flags:
        for t in targets:
            if dangerous_rm_target(t, cwd):
                return ("deny", f"rm -rf on {t}")
    return None


def check_words(words, depth=0, cwd=None):
    words = strip_wrappers(words)
    if not words:
        return None
    prog = os.path.basename(words[0])
    args = words[1:]
    if prog in ("bash", "sh", "zsh") and "-c" in args and depth < 3:
        i = args.index("-c")
        if i + 1 < len(args):
            return check_command(args[i + 1], depth + 1, cwd)
    if prog == "eval" and depth < 3:
        return check_command(" ".join(args), depth + 1, cwd)
    if prog == "git":
        while args and args[0] in ("-C", "-c") and len(args) > 1:
            args = args[2:]
        return check_git(args)
    if prog == "rm":
        return check_rm(args, cwd)
    if prog in ("pip", "pip3", "uv") and "install" in args:
        return ("ask", "new dependency")
    if prog == "python" or prog.startswith("python3"):
        if args[:2] == ["-m", "pip"] and "install" in args:
            return ("ask", "new dependency")
    if prog == "flask" and "downgrade" in args:
        return ("ask", "migration downgrade")
    if prog in ("curl", "wget", "render", "fly", "flyctl", "dropdb"):
        return ("ask", f"{prog} reaches outside or deletes data")
    return None


def check_command(cmd, depth=0, cwd=None):
    if SQL_DENY.search(cmd):
        return ("deny", "DROP DATABASE or DROP SCHEMA")
    worst = None
    for seg in segments(cmd):
        verdict = check_words(seg, depth, cwd)
        if verdict and verdict[0] == "deny":
            return verdict
        if verdict and worst is None:
            worst = verdict
    return worst


def decide(cmd, cwd=None):
    if os.path.exists("AGENTS_PAUSED"):
        return {"permission": "deny", "userMessage": "AGENTS_PAUSED is set"}
    verdict = check_command(cmd, cwd=cwd)
    if verdict is None:
        return {"permission": "allow"}
    perm, why = verdict
    return {"permission": perm, "userMessage": why, "agentMessage": f"Blocked by guard-shell: {why}"}


def main():
    try:
        data = json.load(sys.stdin)
        cmd = data.get("command", "")
        cwd = data.get("cwd") or os.getcwd()
    except (ValueError, AttributeError):
        print(json.dumps({"permission": "ask", "userMessage": "hook could not parse input"}))
        return
    print(json.dumps(decide(cmd, cwd)))


if __name__ == "__main__":
    main()
