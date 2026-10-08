# Risk tiers and autonomy levels

| Tier | Examples | Who may do it | Gate before merge | Gate before production | Danny's time |
|---|---|---|---|---|---|
| **T0 Low** | Docs, comments, tests that only add assertions, fixtures, lessons inbox, ADR drafts | Any agent | Green `make check` + Reviewer pass | Ships with next deploy | None (appears in weekly digest) |
| **T1 Contained** | App code inside one `apps/<x>` behind a flag; templates; new generator output; refactor with no behavior change | Coder bot, Cursor CLI, cloud agents (Auto or Grok) | Green `make check` + Platform Reviewer pass, no blocking findings | Staging soak (one day) then normal deploy | None (digest) |
| **T2 Shared or structural** | Additive migration; new dependency; new connector or new free API; any `core/` change; `test-change` label; generator template change; rule changes in AGENTS.md | Coder bot proposes | T1 gates (STRICT `make check` + Reviewer pass); Danny only when he asks (his rule, Oct 7) | Staging + migration dry run on a copy | About 2 to 5 minutes each |
| **T3 Sensitive** | Auth, roles, tokens, CSRF, permission checks; destructive or data-rewriting migration; secrets and env changes; production deploy containing T2 or T3; enabling outbound SMS/email to real people; paid API plan or budget increase; production data fix | Coder bot proposes; Danny or Handoff bot executes after approval | T2 gates + security checklist + rollback plan written | Danny says "ship" explicitly; backup taken first | About 5 to 15 minutes each |
| **T4 Human only** | Spending money, deleting production data or backups, rotating or revealing credentials, sending messages on Danny's behalf, force-push or history rewrite on `main`, disabling `make check`, branch protection, or hooks; any push until Danny enables it | Danny only | Not applicable | Not applicable | As needed |

Rules:
1. When unsure, choose the higher tier.
2. A PR takes the highest tier of anything it touches.
3. Autonomy is earned per tier: if a tier has zero escaped defects and a stable change fail rate for four weeks, the curator may propose relaxing one gate (Danny approves the change).
4. Any escaped defect in a tier tightens its gate again until a retro closes the root cause.
5. Kill switches: `AGENTS_PAUSED` file in repo root (hooks and bots stop), `ENABLED_APPS`, per-connector `*_ENABLED`, per-budget hard caps.
