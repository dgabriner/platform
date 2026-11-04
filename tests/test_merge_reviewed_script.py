"""scripts/merge_reviewed.sh and scripts/strict_run.sh against a throwaway git repo.

Hermetic: every path comes from HELLO_DB_REPO, STATUS_DIR, PROOF_DIR and WORKTREES_DIR
pointing into tmp_path, and git reads no global or system config.
"""
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MERGE = ROOT / "scripts" / "merge_reviewed.sh"
STRICT = ROOT / "scripts" / "strict_run.sh"
BRANCH = "feat/x"
SAFE = "feat__x"


PREFLIGHT_OK = "print('{name} preflight ok')\n"
PREFLIGHT_BAD = "import sys\nprint('docs/lessons/inbox/x.md: line 3 is not a field')\nsys.exit(1)\n"


class Box:
    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.repo = tmp / "repo"
        self.status = tmp / "status"
        self.proof = self.status / "proof"
        self.reviews = self.proof / "reviews"
        self.wts = tmp / "worktrees"
        self.results = self.proof / "merge-results.log"
        gitcfg = tmp / "gitconfig"
        gitcfg.write_text("[user]\n\tname = Test\n\temail = test@local\n[init]\n\tdefaultBranch = main\n")
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith("GIT_") and k not in ("ENV_FILE", "STRICT", "MAKEFLAGS", "MFLAGS")}
        self.env.update(GIT_CONFIG_GLOBAL=str(gitcfg), GIT_CONFIG_NOSYSTEM="1",
                        HELLO_DB_REPO=str(self.repo), STATUS_DIR=str(self.status),
                        PROOF_DIR=str(self.proof), WORKTREES_DIR=str(self.wts),
                        STRICT_PY=sys.executable)
        for d in (self.repo, self.reviews, self.wts):
            d.mkdir(parents=True)
        self.git("init", "-q")
        (self.repo / ".gitignore").write_text(".venv/\n.env.*\n")
        (self.repo / "app.txt").write_text("one\ntwo\nthree\n")
        (self.repo / "Makefile").write_text(
            "check:\n\t@echo \"check ENV_FILE=$$ENV_FILE STRICT=$$STRICT PG_IN_CHECK=$(PG_IN_CHECK)\"\n"
            "check-pg:\n\t@echo \"check-pg ENV_FILE=$$ENV_FILE STRICT=$$STRICT\"; echo \"pytest on Postgres (.env.postgres)\"\n")
        # Stand-ins for the two preflight gates; strict_run.sh runs them with STRICT_PY.
        (self.repo / "scripts").mkdir()
        (self.repo / "scripts" / "lessons_index.py").write_text(PREFLIGHT_OK.format(name="lessons"))
        (self.repo / ".cursor" / "hooks").mkdir(parents=True)
        (self.repo / ".cursor" / "hooks" / "test_guard.py").write_text(PREFLIGHT_OK.format(name="hooks"))
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.wt = self.wts / "feat-x"
        self.git("worktree", "add", "-q", "-b", BRANCH, str(self.wt), "main")
        self.link(self.wt)
        (self.wt / "feature.txt").write_text("feature\n")
        self.git("add", "feature.txt", cwd=self.wt)
        self.git("commit", "-qm", "add feature", cwd=self.wt)

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, env=self.env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def link(self, wt):
        (wt / ".venv").symlink_to(self.repo / ".venv")
        (wt / ".env.postgres").symlink_to(self.repo / ".env.postgres")

    def tip(self, ref=BRANCH):
        return self.git("rev-parse", ref)

    def write_pass(self, sha, first_line=None):
        (self.reviews / f"{SAFE}@{sha}.pass").write_text(f"{first_line or sha}\nroom 3:01 PM PT\n")

    def write_log(self, kind, sha, last="exit 0 end 2026-10-08T15:00:00-07:00", branch=BRANCH):
        cmd = "STRICT=1 make check PG_IN_CHECK=0" if kind == "sqlite" else "ENV_FILE=.env.postgres STRICT=1 make check-pg"
        (self.proof / f"{SAFE}-strict-{kind}.log").write_text(
            f"branch {branch} tip {sha} start 2026-10-08T14:00:00-07:00\ncmd: {cmd}\n"
            f"waiting on this: test\n{'pytest on Postgres (.env.postgres)' + chr(10) if kind == 'pg' else ''}"
            f"... 12 passed\n{last}\n")

    def evidence(self, sha=None):
        sha = sha or self.tip()
        self.write_pass(sha)
        self.write_log("sqlite", sha)
        self.write_log("pg", sha)
        return sha

    def strict_checkout(self, sha):
        path = self.wts / f"strict-{sha[:7]}"
        self.git("worktree", "add", "-q", "--detach", str(path), sha)
        self.link(path)
        return path

    def run(self, script, *args):
        return subprocess.run(["bash", str(script), *args], cwd=self.tmp, env=self.env,
                              capture_output=True, text=True, timeout=60)

    def merge(self, *args):
        return self.run(MERGE, *args, BRANCH)

    def results_lines(self):
        return self.results.read_text().splitlines() if self.results.exists() else []


@pytest.fixture
def box(tmp_path):
    return Box(tmp_path)


def assert_refused(box, r, reason):
    main_before = box.tip("main")
    assert r.returncode == 1, r.stdout + r.stderr
    assert reason in r.stderr
    assert box.tip("main") == main_before
    line = box.results_lines()[-1]
    assert f" {BRANCH} " in line and " REFUSED " in line and reason in line


def test_merges_and_cleans_up_when_everything_matches(box):
    main_before = box.tip("main")
    sha = box.evidence()
    strict = box.strict_checkout(sha)
    r = box.merge()
    assert r.returncode == 0, r.stdout + r.stderr
    new_main = box.tip("main")
    assert box.git("rev-parse", "main^1") == main_before
    assert box.git("rev-parse", "main^2") == sha
    assert box.git("log", "-1", "--format=%s", "main") == (
        f"Merge {BRANCH} (reviewed: pass @ {sha[:7]}; auto-merged by merge_reviewed.sh)")
    assert not box.wt.exists() and not strict.exists()
    assert box.git("branch", "--list", BRANCH) == ""
    assert (box.repo / ".venv").exists() is False  # symlink removal never followed the link
    [line] = box.results_lines()
    assert line.split()[1:4] == [BRANCH, sha, "MERGED"]
    assert f"main {new_main}" in line
    assert f"worktree {box.wt} removed" in line
    assert "branch deleted" in line
    assert f"strict checkout {strict} removed" in line


def test_refused_without_pass_file(box):
    box.write_log("sqlite", box.tip())
    box.write_log("pg", box.tip())
    assert_refused(box, box.merge(), "no Reviewer pass file")


def test_refused_when_commit_lands_after_review(box):
    box.evidence()
    (box.wt / "late.txt").write_text("late\n")
    box.git("add", "late.txt", cwd=box.wt)
    box.git("commit", "-qm", "late change", cwd=box.wt)
    assert_refused(box, box.merge(), "commit after review")


def test_refused_when_pass_file_sha_is_not_the_tip(box):
    sha = box.evidence()
    box.write_pass(sha, first_line=box.tip("main"))
    assert_refused(box, box.merge(), "not the tip")


def test_refused_when_a_log_does_not_end_in_exit_0(box):
    sha = box.evidence()
    box.write_log("pg", sha, last="FAILED tests/test_x.py::test_y")
    assert_refused(box, box.merge(), "pg log does not end in 'exit 0 end'")
    box.write_log("pg", sha, last="exit 1 end 2026-10-08T15:00:00-07:00")
    assert_refused(box, box.merge(), "pg log does not end in 'exit 0 end'")


def test_refused_when_a_log_tested_another_tip_or_is_missing(box):
    sha = box.evidence()
    box.write_log("sqlite", box.tip("main"))
    assert_refused(box, box.merge(), f"sqlite log tested {box.tip('main')[:7]}, tip is {sha[:7]}")
    (box.proof / f"{SAFE}-strict-sqlite.log").unlink()
    assert_refused(box, box.merge(), "missing STRICT log")


def test_refused_while_hold_file_is_set(box):
    box.evidence()
    (box.status / "HOLD_MERGES").write_text("Prime: Origin sync of a65f29c in progress\n")
    assert_refused(box, box.merge(), "HOLD_MERGES is set: Prime: Origin sync of a65f29c")


def test_refused_when_main_checkout_is_dirty(box):
    box.evidence()
    (box.repo / "app.txt").write_text("edited on main\n")
    assert_refused(box, box.merge(), "main checkout has uncommitted changes")


def test_refused_when_merge_would_conflict(box):
    box.evidence()
    (box.repo / "feature.txt").write_text("main's own feature\n")
    box.git("add", "feature.txt")
    box.git("commit", "-qm", "conflicting change on main")
    assert_refused(box, box.merge(), "merge into main conflicts")


def test_refused_for_backup_and_eval_branches(box):
    box.git("branch", "backup/old", "main")
    r = box.run(MERGE, "backup/old")
    assert r.returncode == 1 and "never merged" in r.stderr


def test_dry_run_checks_everything_but_changes_nothing(box):
    main_before = box.tip("main")
    sha = box.evidence()
    r = box.merge("--dry-run")
    assert r.returncode == 0, r.stdout + r.stderr
    assert f"would run: git -C {box.repo} merge --no-ff" in r.stdout
    assert box.tip("main") == main_before and box.wt.exists() and box.tip() == sha
    assert box.results_lines() == []
    (box.status / "HOLD_MERGES").write_text("sync\n")
    r = box.merge("--dry-run")
    assert r.returncode == 1 and "HOLD_MERGES" in r.stderr
    assert box.results_lines() == []


def test_cleanup_skips_dirty_or_busy_worktrees(box):
    sha = box.evidence()
    strict = box.strict_checkout(sha)
    (box.wt / "notes.txt").write_text("untracked work\n")
    sleeper = subprocess.Popen(["sleep", "30"], cwd=strict)
    try:
        r = box.merge()
    finally:
        sleeper.kill()
        sleeper.wait()
    assert r.returncode == 0, r.stdout + r.stderr
    assert box.git("rev-parse", "main^2") == sha
    line = box.results_lines()[-1]
    assert " MERGED " in line
    assert "kept (not clean: ?? notes.txt)" in line
    assert "branch kept (still checked out)" in line
    assert f"pid {sleeper.pid} has it as cwd" in line
    assert box.wt.exists() and (box.wt / ".venv").is_symlink() and strict.exists()


def test_strict_run_writes_checkable_logs_and_merges(box):
    sha = box.tip()
    box.write_pass(sha)
    r = box.run(STRICT, BRANCH, "--merge")
    assert r.returncode == 0, r.stdout + r.stderr
    for kind, expect in (("sqlite", "check ENV_FILE= STRICT=1 PG_IN_CHECK=0"),
                         ("pg", "check-pg ENV_FILE=.env.postgres STRICT=1")):
        lines = (box.proof / f"{SAFE}-strict-{kind}.log").read_text().splitlines()
        assert lines[0].startswith(f"branch {BRANCH} tip {sha} start 20")
        assert lines[1].startswith("cmd: ") and "STRICT=1 make check" in lines[1]
        assert lines[2] == "waiting on this: merge_reviewed.sh auto-merge on exit 0"
        assert expect in lines
        assert lines[-1].startswith("exit 0 end 20")
    assert box.git("rev-parse", "main^2") == sha
    assert not (box.wts / f"strict-{sha[:7]}").exists()
    [line] = box.results_lines()  # merge_reviewed's own line only, no STRICT duplicate
    assert " MERGED " in line and "STRICT-ONLY" not in line


def test_strict_run_stops_after_failing_sqlite_and_never_merges(box):
    (box.wt / "Makefile").write_text("check:\n\t@echo boom; exit 3\n")
    box.git("commit", "-qam", "break check", cwd=box.wt)
    sha = box.tip()
    box.write_pass(sha)
    main_before = box.tip("main")
    r = box.run(STRICT, BRANCH, "--merge", "--waiting", "Prime sync")
    assert r.returncode != 0
    sqlite = (box.proof / f"{SAFE}-strict-sqlite.log").read_text().splitlines()
    pg = (box.proof / f"{SAFE}-strict-pg.log").read_text().splitlines()
    assert sqlite[2] == "waiting on this: Prime sync" and "boom" in sqlite
    assert sqlite[-1].startswith("exit 2 end ")  # make reports 2 when a recipe fails
    assert pg[3].startswith("not run: the SQLite STRICT run failed")
    assert not pg[-1].startswith("exit 0 ")
    assert box.tip("main") == main_before
    [line] = box.results_lines()  # exactly one line, the STRICT failure (no merge was tried)
    assert line.endswith(f" {BRANCH} {sha} STRICT-ONLY FAILED sqlite rc=2")


FAIL_ALWAYS = "check:\n\t@echo boom; exit 3\n"
FAIL_ON_PG = "check:\n\t@echo sqlite ok\ncheck-pg:\n\t@echo pg boom; exit 3\n"


def break_main(box, makefile):
    (box.repo / "Makefile").write_text(makefile)
    box.git("commit", "-qam", "break check on main")
    return box.tip("main")


def hold_lines(box):
    hold = box.status / "HOLD_MERGES"
    return hold.read_text().splitlines() if hold.exists() else None


def test_red_main_sqlite_writes_hold_with_sha_and_log(box):
    sha = break_main(box, FAIL_ALWAYS)
    r = box.run(STRICT, "main")
    assert r.returncode != 0
    log = box.proof / f"main-{sha[:7]}-strict-sqlite.log"
    [line] = hold_lines(box)
    assert line.startswith(f"red main {sha}: {log}, 20")
    assert line.endswith("; clear by hand after fix")
    assert "wrote merge hold" in r.stderr
    # merge_reviewed.sh now refuses on the red main reason
    box.evidence()
    assert_refused(box, box.merge(), f"HOLD_MERGES is set: red main {sha}")


def test_red_main_pg_writes_hold_naming_the_pg_log(box):
    sha = break_main(box, FAIL_ON_PG)
    r = box.run(STRICT, "main")
    assert r.returncode != 0
    sqlite = (box.proof / f"main-{sha[:7]}-strict-sqlite.log").read_text().splitlines()
    assert sqlite[-1].startswith("exit 0 end ")
    [line] = hold_lines(box)
    assert line.startswith(f"red main {sha}: {box.proof / f'main-{sha[:7]}-strict-pg.log'}, ")


def test_red_main_appends_to_an_existing_hold(box):
    sha = break_main(box, FAIL_ALWAYS)
    prime = "Origin sync of a65f29c by Prime"
    (box.status / "HOLD_MERGES").write_text(prime)  # no trailing newline on purpose
    r = box.run(STRICT, "main")
    assert r.returncode != 0
    lines = hold_lines(box)
    assert lines[0] == prime
    assert len(lines) == 2 and lines[1].startswith(f"red main {sha}: ")


def test_green_main_writes_no_hold(box):
    sha = box.tip("main")
    r = box.run(STRICT, "main")
    assert r.returncode == 0, r.stdout + r.stderr
    assert (box.proof / f"main-{sha[:7]}-strict-pg.log").read_text().splitlines()[-1].startswith("exit 0 end ")
    assert hold_lines(box) is None


def test_red_branch_run_writes_no_hold(box):
    (box.wt / "Makefile").write_text(FAIL_ALWAYS)
    box.git("commit", "-qam", "break check", cwd=box.wt)
    r = box.run(STRICT, BRANCH)
    assert r.returncode != 0
    assert hold_lines(box) is None
    (box.wt / "Makefile").write_text(FAIL_ON_PG)
    box.git("commit", "-qam", "break pg only", cwd=box.wt)
    r = box.run(STRICT, BRANCH)
    assert r.returncode != 0
    assert hold_lines(box) is None


def test_defaults_are_the_real_absolute_paths():
    text = MERGE.read_text()
    assert 'REPO="${HELLO_DB_REPO:-/workspace/hello-db}"' in text
    assert 'STATUS_DIR="${STATUS_DIR:-/workspace/hello-db-status}"' in text
    assert 'PROOF_DIR="${PROOF_DIR:-$STATUS_DIR/proof}"' in text
    assert 'RESULTS_LOG="${RESULTS_LOG:-$PROOF_DIR/merge-results.log}"' in text


# Preflight (lessons index and hooks test) and the one results line per run.

ISO = r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d"


def break_preflight(box, which, cwd=None):
    path = {"lessons": "scripts/lessons_index.py", "hooks": ".cursor/hooks/test_guard.py"}[which]
    root = cwd or box.wt
    (root / path).write_text(PREFLIGHT_BAD)
    box.git("commit", "-qam", f"break {which}", cwd=root)


@pytest.mark.parametrize("which", ["lessons", "hooks"])
def test_failing_preflight_stops_in_seconds_and_skips_both_long_runs(box, which):
    import re
    # A Makefile that would leave a marker (and take a while) if the long runs ever started.
    marker = box.tmp / "make-ran"
    (box.wt / "Makefile").write_text(f"check:\n\t@touch {marker}; sleep 20\n")
    box.git("commit", "-qam", "slow check", cwd=box.wt)
    break_preflight(box, which)
    sha = box.tip()
    box.write_pass(sha)
    main_before = box.tip("main")
    started = time.monotonic()
    r = box.run(STRICT, BRANCH, "--merge")
    assert time.monotonic() - started < 15
    assert r.returncode == 1, r.stdout + r.stderr
    assert not marker.exists()
    assert "preflight FAILED" in r.stderr and "line 3 is not a field" in r.stderr
    pre = (box.proof / f"{SAFE}-strict-preflight.log").read_text().splitlines()
    assert pre[0].startswith(f"branch {BRANCH} tip {sha} start 20")
    assert any("line 3 is not a field" in ln for ln in pre) and pre[-1].startswith("exit 1 end 20")
    for kind in ("sqlite", "pg"):
        lines = (box.proof / f"{SAFE}-strict-{kind}.log").read_text().splitlines()
        assert lines[3].startswith("not run: preflight failed (exit 1)")
        assert lines[-1].startswith("exit 1 end ")
    assert box.tip("main") == main_before
    [line] = box.results_lines()
    assert re.fullmatch(rf"{ISO} {BRANCH} {sha} STRICT-ONLY FAILED preflight", line), line
    # merge_reviewed.sh still refuses on these logs
    assert box.merge().returncode == 1


def test_lessons_preflight_runs_before_hooks(box):
    break_preflight(box, "lessons")
    (box.wt / ".cursor" / "hooks" / "test_guard.py").write_text(
        f"open({str(box.tmp / 'hooks-ran')!r}, 'w').close()\n")
    box.git("commit", "-qam", "hooks marker", cwd=box.wt)
    r = box.run(STRICT, BRANCH)
    assert r.returncode == 1
    assert not (box.tmp / "hooks-ran").exists()


def test_preflight_missing_gate_file_fails_closed(box):
    box.git("rm", "-q", ".cursor/hooks/test_guard.py", cwd=box.wt)
    box.git("commit", "-qm", "drop hooks test", cwd=box.wt)
    r = box.run(STRICT, BRANCH)
    assert r.returncode != 0
    assert box.results_lines()[-1].endswith("STRICT-ONLY FAILED preflight")


def test_green_strict_only_run_logs_one_pass_line(box):
    import re
    sha = box.tip()
    r = box.run(STRICT, BRANCH)
    assert r.returncode == 0, r.stdout + r.stderr
    [line] = box.results_lines()
    assert re.fullmatch(rf"{ISO} {BRANCH} {sha} STRICT-ONLY PASS", line), line
    pre = (box.proof / f"{SAFE}-strict-preflight.log").read_text().splitlines()
    assert "lessons preflight ok" in pre and "hooks preflight ok" in pre
    assert pre[-1].startswith("exit 0 end ")


def test_pg_failure_logs_its_rc(box):
    (box.wt / "Makefile").write_text(FAIL_ON_PG)
    box.git("commit", "-qam", "break pg only", cwd=box.wt)
    sha = box.tip()
    r = box.run(STRICT, BRANCH)
    assert r.returncode == 2
    [line] = box.results_lines()
    assert line.endswith(f" {BRANCH} {sha} STRICT-ONLY FAILED pg rc=2")


def test_merge_refused_after_green_strict_writes_only_merge_reviewed_line(box):
    sha = box.tip()  # no pass file: merge_reviewed.sh refuses
    r = box.run(STRICT, BRANCH, "--merge")
    assert r.returncode == 1
    [line] = box.results_lines()
    assert f" {BRANCH} {sha} REFUSED " in line and "STRICT-ONLY" not in line


def test_main_runs_log_results_and_preflight_failure_holds_main(box):
    sha = box.tip("main")
    assert box.run(STRICT, "main").returncode == 0
    assert box.results_lines()[-1].endswith(f" main {sha} STRICT-ONLY PASS")
    break_preflight(box, "lessons", cwd=box.repo)
    red = box.tip("main")
    r = box.run(STRICT, "main")
    assert r.returncode == 1
    assert box.results_lines()[-1].endswith(f" main {red} STRICT-ONLY FAILED preflight")
    [hold] = hold_lines(box)
    assert hold.startswith(f"red main {red}: {box.proof / f'main-{red[:7]}-strict-preflight.log'}, ")


def test_setup_refusal_after_the_tip_is_known_still_logs_one_line(box):
    sha = box.tip()
    (box.wts / f"strict-{sha[:7]}").mkdir()  # in the way, not a worktree
    r = box.run(STRICT, BRANCH)
    assert r.returncode == 2 and "not touching it" in r.stderr
    [line] = box.results_lines()
    assert line.endswith(f" {BRANCH} {sha} STRICT-ONLY FAILED setup")


def test_results_log_and_timestamp_match_merge_reviewed():
    text = STRICT.read_text()
    assert 'RESULTS_LOG="${RESULTS_LOG:-$PROOF_DIR/merge-results.log}"' in text
    assert '$(date -Iseconds) $BRANCH $TIP STRICT-ONLY' in text
    assert "make hooks-test" not in text.split("set -uo pipefail", 1)[1]  # called directly, not via make


OLD_STYLE = ("check:\n\t@echo \"old check ENV_FILE=$$ENV_FILE\"; "
             "test \"$$ENV_FILE\" != .env.postgres || echo \"pytest on Postgres (.env.postgres)\"; "
             "test \"$$ENV_FILE\" != .env.postgres || test -z \"$(BREAK_PG)\"\n")


@pytest.mark.parametrize("broken", [False, True])
def test_old_branch_without_check_pg_takes_fallback(box, broken):
    mk = OLD_STYLE.replace("$(BREAK_PG)", "x" if broken else "")
    (box.wt / "Makefile").write_text(mk)
    box.git("commit", "-qam", "old-style Makefile", cwd=box.wt)
    r = box.run(STRICT, BRANCH)
    pg = (box.proof / f"{SAFE}-strict-pg.log").read_text().splitlines()
    assert "make check (path: fallback" in pg[1] and "ENV_FILE=.env.postgres" in pg[1] and "STRICT=1" in pg[1]
    assert "old check ENV_FILE=.env.postgres" in pg
    if broken:
        assert r.returncode != 0 and not pg[-1].startswith("exit 0 ")
        assert box.results_lines()[-1].endswith("STRICT-ONLY FAILED pg rc=2")
    else:
        assert r.returncode == 0, r.stdout + r.stderr
        assert pg[-1].startswith("exit 0 ")


def test_new_branch_takes_check_pg_path(box):
    r = box.run(STRICT, BRANCH)
    assert r.returncode == 0, r.stdout + r.stderr
    pg = (box.proof / f"{SAFE}-strict-pg.log").read_text().splitlines()
    assert "make check-pg (path: check-pg target)" in pg[1]


def test_pg_log_without_suite_line_is_refused(box):
    main_before = box.tip("main")
    sha = box.tip()
    box.evidence(sha)
    log = box.proof / f"{SAFE}-strict-pg.log"
    log.write_text(log.read_text().replace("pytest on Postgres (.env.postgres)\n", ""))
    r = box.run(MERGE, BRANCH)
    assert r.returncode != 0
    assert "no 'pytest on Postgres' line" in r.stderr
    assert box.tip("main") == main_before


def test_phony_only_check_pg_takes_fallback(box):
    mk = ".PHONY: check-pg\n" + OLD_STYLE.replace("$(BREAK_PG)", "")
    (box.wt / "Makefile").write_text(mk)
    box.git("commit", "-qam", "phony-only check-pg", cwd=box.wt)
    r = box.run(STRICT, BRANCH)
    assert r.returncode == 0, r.stdout + r.stderr
    pg = (box.proof / f"{SAFE}-strict-pg.log").read_text().splitlines()
    assert "(path: fallback" in pg[1] and "old check ENV_FILE=.env.postgres" in pg


def test_probe_never_flakes_on_real_makefile(box, tmp_path):
    real = (Path(__file__).resolve().parent.parent / "Makefile").read_text()
    (box.wt / "Makefile").write_text(real)
    box.git("commit", "-qam", "real Makefile", cwd=box.wt)
    probe = STRICT.read_text()
    start = probe.index("PG_DB=$(")
    body = probe[start:probe.index("  PG_ARGS=(check-pg)")] + "  echo HIT\nelse\n  echo MISS\nfi\n"
    script = tmp_path / "probe.sh"
    script.write_text("set -uo pipefail\nCHECKOUT=\"$1\"\n" + body)
    for _ in range(50):
        r = subprocess.run(["bash", str(script), str(box.wt)], capture_output=True, text=True)
        assert r.stdout.strip() == "HIT", r.stdout + r.stderr


def test_probe_make_failure_takes_fallback_and_logs_rc(box):
    # A real check-pg recipe, but the probe goal gets a missing prerequisite, so make -p exits 2.
    mk = (OLD_STYLE.replace("$(BREAK_PG)", "")
          + "check-pg:\n\t@echo should-not-run\n.strict-run-probe: no-such-prereq\n")
    (box.wt / "Makefile").write_text(mk)
    box.git("commit", "-qam", "probe fails", cwd=box.wt)
    r = box.run(STRICT, BRANCH)
    assert r.returncode == 0, r.stdout + r.stderr
    pg = (box.proof / f"{SAFE}-strict-pg.log").read_text().splitlines()
    assert "(path: fallback" in pg[1], pg[1]
    m = re.search(r"probe rc=(\d+)\)", pg[1])
    assert m and m.group(1) != "0", pg[1]
    assert "should-not-run" not in pg


def test_pg_suite_line_must_start_the_line(box):
    main_before = box.tip("main")
    sha = box.tip()
    box.evidence(sha)
    log = box.proof / f"{SAFE}-strict-pg.log"
    log.write_text(log.read_text().replace("pytest on Postgres (.env.postgres)\n",
                                           "note: pytest on Postgres skipped\n"))
    r = box.run(MERGE, BRANCH)
    assert r.returncode != 0
    assert "no 'pytest on Postgres' line" in r.stderr
    assert box.tip("main") == main_before
