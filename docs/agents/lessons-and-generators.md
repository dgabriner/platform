# Where knowledge goes, and generators (moved from AGENTS.md)

Read when filing a lesson or adding a model, app, connector, page or job. Moved verbatim from AGENTS.md on 2026-10-13.

## Where knowledge goes
- One-off observation: the retro lines in the review post.
- Possible lesson: add one file, `docs/lessons/inbox/<task-id>.md` (copy `_TEMPLATE.md`; see `docs/lessons/INBOX.md`). Never add entries to `INBOX.md` itself, and never edit this file or `.cursor/rules/` directly to add a lesson.
- The weekly curator promotes lessons into a rule, a check, or a generator by its own reviewed change, and records it in `docs/lessons/LESSONS.md`.

## Generators (use them instead of hand-writing structure)
Today: `flask new-feature` (model, migration, API, admin view, tests). Also `flask new-app` and `flask new-feature --app`; walkthrough in `docs/guides/how-to-add-an-app.md`. Planned: `flask new-connector`, `flask new-series-job`, `flask new-alert-kind`, `flask new-page`.
