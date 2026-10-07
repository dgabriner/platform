# docs/

| Path | What it is |
|---|---|
| `guides/how-to-add-an-app.md` | Step by step: new app shell, first resource, checks, handoff |
| `branching.md` | Branch, worktree, commit, merge, and eight-field rules (from P1.6) |
| `search.md` | Nav search across each enabled app's main table: page, API, scope, LIKE escaping (P3.5) |
| `governance/RISK_TIERS.md` | Risk tiers T0 to T4 and who may do what |
| `specs/TASK_SPEC_TEMPLATE.md` | Copy to `specs/NNNN-<slug>.md` before building |
| `adr/0000-template.md` | Copy to `adr/NNNN-<slug>.md` for an architecture decision |
| `retros/RETRO_TEMPLATE.md` | Blameless retro for a task, incident, or week |
| `digests/WEEKLY_DIGEST_TEMPLATE.md` | Weekly digest for Danny (via Prime) |
| `deploy.md` | Render staging deploy (C6, T3): Blueprint, checklist, rollback plan, env vars and secrets, cost, what stays off |
| `export.md` | CSV export of each app's main table: routes, roles, columns, formula escaping (P3.3) |
| `lessons/INBOX.md` | How the lessons inbox works. Entries are one file each in `lessons/inbox/<task-id>.md`; `make lessons` prints the index |
| `lessons/LESSONS.md` | Curated lessons, each with where it is enforced |

Promotion ladder for a lesson: inbox, then rule (`.cursor/rules/`), then check (`make check` or a test), then generator. A lesson with no enforcement point after 60 days gets reviewed for removal.
