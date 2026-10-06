"""P0.7: lessons are one file per entry, so parallel branches never collide in INBOX.md."""
import re
from pathlib import Path

import pytest

import scripts.lessons_index as li

ROOT = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("path", li.entry_files(), ids=lambda p: p.name)
def test_every_inbox_entry_is_well_formed(path):
    li.parse(path)  # raises with the file name and what is missing


def test_inbox_md_holds_no_entries():
    text = (ROOT / "docs" / "lessons" / "INBOX.md").read_text()
    assert not re.search(r"\*\*Date:\*\* \d{4}-\d{2}-\d{2}", text), (
        "Add lessons as docs/lessons/inbox/<task-id>.md, not in INBOX.md")


def test_parse_rejects_missing_field_and_bad_name(tmp_path):
    bad = tmp_path / "p9.9-demo.md"
    bad.write_text("- **Date:** 2026-10-06\n- **Source:** x\n- **Observation:** y\n")
    with pytest.raises(ValueError, match="missing Proposed lesson, Seen before"):
        li.parse(bad)
    upper = tmp_path / "P9.9-Demo.md"
    upper.write_text((ROOT / "docs/lessons/inbox/_TEMPLATE.md").read_text())
    with pytest.raises(ValueError, match="lower case"):
        li.parse(upper)


def test_index_lists_every_entry(capsys):
    assert li.main() == 0
    out = capsys.readouterr().out
    for p in li.entry_files():
        assert f"[{p.stem}]" in out
    assert "_TEMPLATE" not in out
