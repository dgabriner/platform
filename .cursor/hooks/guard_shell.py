#!/usr/bin/env python3
"""Cursor beforeShellExecution hook.

Reads {"command": ..., "cwd": ...} as JSON on stdin and prints
{"permission": "allow" | "ask" | "deny"} (plus a reason on ask or deny).
The command is split into words with shlex, one shell segment at a time
(split on ; && || | and newlines), so flag order and spacing do not matter.
`bash -c` and `sh -c` arguments are checked too.
`~`, `$HOME` and `${HOME}` are expanded before rm targets are normalized, and a
`cd <dir>` (or `pushd <dir>`) in an earlier segment moves the cwd used for later
relative rm targets. After a `cd` the hook cannot follow (`cd -`, `cd $VAR`), a
relative `rm -rf` asks instead of allowing.
`pkill`, `killall`, `killall5`, `fuser -k`, `xargs kill` and `kill` on anything but a PID are
denied (P1.20, P1.21):
the box is shared, so a name pattern can stop another agent's `make check`.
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


UNKNOWN_CWD = "<unknown>"
HOME_PREFIX = re.compile(r"^(~|\$HOME|\$\{HOME\})(?=/|$)")


def home_dir():
    return os.environ.get("HOME") or os.path.expanduser("~") or "/root"


def expand_home(path):
    """Replace a leading ~, $HOME or ${HOME} with the real home directory."""
    return HOME_PREFIX.sub(lambda _m: home_dir(), path, count=1)


def resolve(path, cwd):
    """Absolute, normalized form of path, or None if it cannot be known."""
    path = expand_home(path)
    if not path.startswith("/"):
        if not cwd or cwd == UNKNOWN_CWD:
            return None
        path = os.path.join(cwd, path)
    bare = os.path.normpath(path)
    if bare.startswith("//"):
        bare = "/" + bare.lstrip("/")
    return bare


def next_cwd(words, cwd):
    """The cwd after a `cd` or `pushd` segment."""
    args = [w for w in words[1:] if w != "--"]
    if not args:
        return home_dir()
    target = args[0]
    if target == "-" or "$" in expand_home(target) or "`" in target:
        return UNKNOWN_CWD
    return resolve(target, cwd) or UNKNOWN_CWD


def dangerous_rm_target(t, cwd=None):
    if t in RM_DANGER_TARGETS:
        return True
    raw = t.rstrip("*")
    if not raw:
        return True
    bare = resolve(raw, cwd)
    if bare is None:  # relative target after a cd the hook could not follow
        return None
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
        unsure = None
        for t in targets:
            danger = dangerous_rm_target(t, cwd)
            if danger:
                return ("deny", f"rm -rf on {t}")
            if danger is None and unsure is None:
                unsure = ("ask", f"rm -rf on {t} after a cd the hook cannot follow")
        return unsure
    return None


KILL_BY_NAME = ("deny", "{} matches by name and can stop other agents' runs on the shared box; "
                         "kill only the PID your own run printed")
PID_VAR = re.compile(r"^\$(\{?[A-Za-z_][A-Za-z0-9_]*\}?|!|\$)$")


def check_kill(args):
    """`kill` may only target numeric PIDs (negative for a process group), %jobs or a $VAR."""
    if args[:1] in (["-l"], ["-L"]):
        return None
    after_dd = skip = False
    for i, w in enumerate(args):
        if skip:
            skip = False
            continue
        if not after_dd and w == "--":
            after_dd = True
            continue
        if not after_dd and w in ("-s", "-n"):
            skip = True
            continue
        if not after_dd and i == 0 and w.startswith("-"):
            continue  # signal such as -9 or -TERM
        if w == "-1":
            return ("deny", "kill -1 signals every process you own, including other agents' runs")
        if re.fullmatch(r"-?\d+", w) or w.startswith("%") or PID_VAR.match(w):
            continue
        return (KILL_BY_NAME[0], KILL_BY_NAME[1].format(f"kill {w}"))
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
    if prog in ("pkill", "killall", "killall5"):
        return (KILL_BY_NAME[0], KILL_BY_NAME[1].format(prog))
    if prog == "fuser" and any(w == "-k" or (w.startswith("-") and not w.startswith("--") and "k" in w[1:])
                               or w == "--kill" for w in args):
        return ("deny", "fuser -k kills whatever holds a port or file, which may be another agent's run; "
                        "kill only the PID your own run printed")
    if prog == "kill":
        return check_kill(args)
    if prog == "xargs" and any(os.path.basename(w) in ("kill", "pkill", "killall") for w in args):
        return (KILL_BY_NAME[0], KILL_BY_NAME[1].format("xargs kill"))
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
        words = strip_wrappers(seg)
        if words and words[0] in ("cd", "pushd"):
            cwd = next_cwd(words, cwd)
            continue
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
