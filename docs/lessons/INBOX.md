# Lessons inbox

Entries live one per file in `docs/lessons/inbox/`, so parallel branches never edit the same file (P0.7). Do not add entries here.

- **Add a lesson:** copy `inbox/_TEMPLATE.md` to `inbox/<task-id>.md`, where the task id is your branch name (for example `p2.9-bls-connector.md`). A second lesson from the same task adds your role as a suffix, like `<task-id>-reviewer.md`, never a number, because two branches could both pick `-2`. Fill in all five fields, each on one line: the index only reads one line per field, so `make lessons` rejects wrapped or extra lines.
- **See them all:** `make lessons` prints an index (date, task, proposed lesson), newest first. The index is never committed.
- **Curate:** the weekly curator promotes a lesson into a rule, check, or generator by its own reviewed change, records it in `LESSONS.md`, and deletes the inbox file in that same change.
