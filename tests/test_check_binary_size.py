"""scripts/check_binary_size.py: binary and docs-image limits, git ls-files scope, size-capped baseline."""
import importlib.util
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("check_binary_size", REPO / "scripts" / "check_binary_size.py")
cb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cb)


def _write(root, rel, data):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


@pytest.fixture
def repo(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    return tmp_path


def _track(repo, *rels):
    subprocess.run(["git", "-C", str(repo), "add", "--", *rels], check=True)


def _gate(repo, *extra):
    return cb.main(["--root", str(repo), "--baseline", str(repo / "base.txt"), *extra])


BIN = b"\0\1\2\3" * (cb.BINARY_LIMIT // 4)  # exactly the limit


def test_binary_over_limit_fails_and_at_limit_passes(repo, capsys):
    _write(repo, "data/ok.bin", BIN)
    _write(repo, "data/big.bin", BIN + b"\0")
    _track(repo, "data/ok.bin", "data/big.bin")
    assert _gate(repo) == 1
    out = capsys.readouterr().out
    assert "data/big.bin: binary" in out and "ok.bin" not in out


def test_large_text_file_is_not_binary(repo):
    _write(repo, "static/vendor.min.js", b"x" * (cb.BINARY_LIMIT + 10))
    _track(repo, "static/vendor.min.js")
    assert _gate(repo) == 0


def test_untracked_files_are_ignored(repo):
    _write(repo, "data/big.bin", BIN + b"\0")
    assert _gate(repo) == 0


@pytest.mark.parametrize("name", ["a.png", "b.JPG", "c.jpeg", "d.gif", "e.webp"])
def test_docs_images_over_200_kib_fail(repo, name):
    _write(repo, f"docs/img/{name}", b"\x89PNG\0" + b"x" * cb.DOCS_IMAGE_LIMIT)
    _track(repo, f"docs/img/{name}")
    assert _gate(repo) == 1


def test_images_outside_docs_and_small_docs_images_pass(repo):
    _write(repo, "screenshots/home.png", b"\x89PNG\0" + b"x" * (cb.DOCS_IMAGE_LIMIT * 2))
    _write(repo, "docs/img/small.png", b"\x89PNG\0" + b"x" * 1000)
    _write(repo, "docs/notes.txt", b"x" * (cb.DOCS_IMAGE_LIMIT * 2))
    _track(repo, "screenshots/home.png", "docs/img/small.png", "docs/notes.txt")
    assert _gate(repo) == 0


def test_baseline_exempts_up_to_recorded_size_and_reports_stale(repo, capsys):
    _write(repo, "docs/big.png", b"\0" * (cb.DOCS_IMAGE_LIMIT + 100))
    _track(repo, "docs/big.png")
    assert _gate(repo) == 1
    assert _gate(repo, "--write-baseline") == 0
    assert f"docs/big.png\tdocs-image\t{cb.DOCS_IMAGE_LIMIT + 100}" in (repo / "base.txt").read_text()
    assert _gate(repo) == 0
    _write(repo, "docs/big.png", b"\0" * (cb.DOCS_IMAGE_LIMIT + 101))  # grew past its cap
    assert _gate(repo) == 1
    _write(repo, "docs/big.png", b"\0" * 10)  # fixed
    capsys.readouterr()
    assert _gate(repo) == 0
    assert "no longer needed" in capsys.readouterr().out


def test_deleted_tracked_file_is_skipped(repo):
    _write(repo, "data/gone.bin", BIN + b"\0")
    _track(repo, "data/gone.bin")
    (repo / "data/gone.bin").unlink()
    assert _gate(repo) == 0


def test_repo_tree_passes_with_its_baseline():
    assert cb.main(["--root", str(REPO)]) == 0
