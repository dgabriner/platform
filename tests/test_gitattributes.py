"""CHANGELOG.md uses git's built in union merge driver, and only CHANGELOG.md does.

Two reviewed branches that each add a top line to CHANGELOG.md used to conflict with main the
moment either merged, which cost a re-pass and a re-STRICT and moved the SHA Danny approves
(d1-lows and p0-starter-data after p0-jobs-tick, Oct 19, 2026)."""
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ATTRS = ROOT / ".gitattributes"
LINE_A = "- Entry from branch a (branch-a)."
LINE_B = "- Entry from branch b (branch-b)."
BASE = "# Changelog\n\n## Unreleased\n\n- Older entry (base).\n"

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git not installed")


def _rules():
    lines = ATTRS.read_text().splitlines()
    return [line.strip() for line in lines if line.strip() and not line.lstrip().startswith("#")]


def test_union_is_set_for_changelog_only():
    assert _rules() == ["CHANGELOG.md merge=union"]


def _git(repo, *args, check=True):
    return subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=test@local",
                           "-c", "init.defaultBranch=main", "-c", "commit.gpgsign=false", *args],
                          cwd=repo, capture_output=True, text=True, check=check)


def _branch_adds_top_line(repo, branch, line):
    _git(repo, "checkout", "-q", "-b", branch, "main")
    for name in ("CHANGELOG.md", "NOTES.md"):
        (repo / name).write_text(BASE.replace("- Older entry", f"{line}\n- Older entry"))
    _git(repo, "commit", "-q", "-am", f"add {branch} line")


def _repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    shutil.copy(ATTRS, repo / ".gitattributes")
    (repo / "CHANGELOG.md").write_text(BASE)
    (repo / "NOTES.md").write_text(BASE)  # same edits, no union rule: the control
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "base")
    _branch_adds_top_line(repo, "a", LINE_A)
    _branch_adds_top_line(repo, "b", LINE_B)
    _git(repo, "checkout", "-q", "a")
    return repo


def test_two_branches_adding_top_lines_merge_without_conflict(tmp_path):
    repo = _repo(tmp_path)
    assert _git(repo, "check-attr", "merge", "CHANGELOG.md").stdout.strip() == "CHANGELOG.md: merge: union"
    merge = _git(repo, "merge", "--no-ff", "--no-commit", "b", check=False)
    unmerged = _git(repo, "diff", "--name-only", "--diff-filter=U").stdout.split()
    assert "CHANGELOG.md" not in unmerged, merge.stdout + merge.stderr
    text = (repo / "CHANGELOG.md").read_text()
    assert text.count(LINE_A) == 1 and text.count(LINE_B) == 1
    assert text.count("- Older entry (base).") == 1 and text.count("## Unreleased") == 1
    for marker in ("<<<<<<<", "=======", ">>>>>>>"):
        assert marker not in text
    # Control: the same edits in a file without the rule still conflict, so union is scoped.
    assert "NOTES.md" in unmerged


def test_union_scope_matches_only_changelog(tmp_path):
    repo = _repo(tmp_path)
    for name in ("NOTES.md", "docs/CHANGELOG.md.bak", "README.md"):
        out = _git(repo, "check-attr", "merge", name).stdout.strip()
        assert out.endswith("merge: unspecified"), out
