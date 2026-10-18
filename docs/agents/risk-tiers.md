# Risk tiers short form (moved from AGENTS.md)

Read when writing the tier in a review post; full table in docs/governance/RISK_TIERS.md. Moved verbatim from AGENTS.md on 2026-10-13.

## Risk tiers (short form, full table in docs/governance/RISK_TIERS.md)
- T0 docs, tests, fixtures, lessons: merge after green `make check` + Reviewer pass.
- T1 app code inside one app behind a flag, no schema or dependency change: merge after `make check` + Reviewer pass.
- T2 additive migration, new dependency, new connector, `core/` change, test-change, rule change in this file: merge after STRICT `make check` + Reviewer pass. Danny reviews only when he asks (his rule, Oct 7).
- T3 auth, roles, tokens, destructive migration, secrets, deploy, outbound sends, paid plans: Danny approves with a checklist and rollback plan.
- T4 spend money, delete real data or backups, rotate credentials, disable checks or hooks, push or force-push: agents never do these.
