"""Print an index of docs/lessons/inbox/*.md (P0.7). Never committed; run `make lessons`."""
import re
import sys
from pathlib import Path

INBOX = Path(__file__).resolve().parent.parent / "docs" / "lessons" / "inbox"
FIELDS = ("Date", "Source", "Observation", "Proposed lesson", "Seen before")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9.\-]*\.md$")
FIELD_RE = re.compile(r"^- \*\*(%s):\*\* (.+)$" % "|".join(re.escape(f) for f in FIELDS), re.M)


def entry_files(inbox: Path = INBOX) -> list[Path]:
    return sorted(p for p in inbox.glob("*.md") if not p.name.startswith("_"))


def parse(path: Path) -> dict:
    """Return the entry's fields; raise ValueError naming what is wrong."""
    if not NAME_RE.match(path.name):
        raise ValueError(f"{path.name}: name must be <task-id>.md in lower case")
    found = dict(FIELD_RE.findall(path.read_text()))
    missing = [f for f in FIELDS if not found.get(f, "").strip()]
    if missing:
        raise ValueError(f"{path.name}: missing {', '.join(missing)}")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", found["Date"].strip()):
        raise ValueError(f"{path.name}: Date must be YYYY-MM-DD")
    return found


def main() -> int:
    rows, errors = [], []
    for p in entry_files():
        try:
            e = parse(p)
            rows.append((e["Date"].strip(), p.stem, e["Proposed lesson"].strip()))
        except ValueError as exc:
            errors.append(str(exc))
    print("| Date | Task | Proposed lesson |\n|---|---|---|")
    for date, task, lesson in sorted(rows, key=lambda r: (r[0], r[1]), reverse=True):
        print(f"| {date} | [{task}](docs/lessons/inbox/{task}.md) | {lesson.replace('|', '/')} |")
    print(f"\n{len(rows)} open lesson(s) in docs/lessons/inbox/")
    for e in errors:
        print(f"ERROR {e}", file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
