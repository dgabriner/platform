# Spec: Work Burst integration and product readiness

- **Requested by:** Danny
- **Owner (builder):** Platform engineering director
- **App:** core
- **Risk tier:** T0
- **Date:** 2026-12-23

## Outcome (one sentence, observable)

The seven product lanes can land on main without colliding migration ids, and each app is judged by a finished user workflow rather than by routes and tables alone.

## Why now

Main is `5a0973d` after PR #5. Brokerage owns revision `0039_brk_brokerage`. The seven product agents each started a schema change and several reused `0039`. Open PRs #6 to #10 are green and waiting for review. Production `/` currently opens brokerage PIN sign-in.

## Scope

- In: migration reservation, merge order, product readiness bar, decisions that need Danny.
- Out: merging PRs, changing production, turning live fetch on, rewriting brokerage auth.

## Allowed paths

- `docs/migrations-reserved.md`
- `docs/specs/work-burst-integration.md`

## Forbidden

- Cross-app imports
- Live API calls in tests
- Self-merge
- Reusing revision `0039`

## Migration plan

1. Keep `0039_brk_brokerage` as the current head. Production and empty databases already depend on it.
2. Assign unique revisions:
   - Commodities: `0040_cmd_procurement`
   - Portfolio: `0041_pf_research_terminal`
   - Real Estate: `0042_re_acquisition_workbench`
   - Opportunities: `0043_opp_engine`
   - Meals: `0044_meal_kitchen`
   - Projects: `0045_pb_os_links` only. Extra projects revisions must be folded into this one file or dropped.
   - World Data: `0046_wd_research_os`
3. While lanes are parallel, each `down_revision` is `0039_brk_brokerage`.
4. Merge one schema lane at a time. After each merge, remaining lanes rebase and set `down_revision` to the new head.
5. Each migration stays additive, has a downgrade, and must upgrade on SQLite and Postgres.
6. `flask db check` and the single-head test must pass on every lane before review.

## Integration sequence

1. Danny reviews and merges Wave 1 PRs #9, then #6, #7, and #8. They share `CHANGELOG.md`, so later branches may need another update from main.
2. Danny reviews PR #10 separately. It is T2 brokerage work and should not block the seven product lanes, but it does change brokerage files those lanes must not touch.
3. Product lanes open PRs only after renumbering, rebase onto current main, and `make check`.
4. Suggested product merge order, after review: Commodities, Portfolio, Real Estate, Opportunities, Meals, Projects, World Data. Any order works if each rebase updates `down_revision`.

## Product readiness

A feature is finished when the intended user can complete the real workflow.

| App | Distinguishing workflow |
|---|---|
| Commodities | Compare a market benchmark with a supplier quote and landed cost, then record the purchase assumption. |
| Portfolio | Reconcile transactions, read return and drawdown, and run one scenario with saved assumptions. Analysis only. |
| Real Estate | Move a property through the pipeline, record sourced dossier facts, and produce a max-offer worksheet. |
| Opportunities | Qualify an opportunity with visible scores and carry it through application and follow-up. |
| Meals | Scale a recipe, cook from kitchen mode, deduct pantry, and shop from the resulting list. |
| Projects | Open Today, act on overdue or blocked work, and see the change on the project timeline. |
| World Data | Review evidence on a thesis, record a competing explanation, and see what changed since the last review. |

Shared rules:
- Unknown stays unknown.
- Example data stays labeled.
- Live fetch stays off until Danny turns it on.
- No app imports another app.
- Brokerage PIN auth stays separate from Platform email login.

## Production findings (2026-12-23)

- `/` and `/brokerage/` show Anonymous Brokerage phone and PIN sign-in, with a green theme and no Platform nav.
- `/homebase` and `/home` still show the copper Platform shell and the eight apps.
- `/login` is the Platform email form.
- `/version` returns `sha: null`.
- Unauthenticated `/home` tiles all say Sign in, so the app name is easy to miss.

## Decisions for Danny

1. Merge PRs #6 to #10 after his review. Recommendation: merge #9 first, then #6, #7, #8. Review #10 on its own because it is brokerage security and messaging.
2. Site root. Recommendation: keep brokerage at `/brokerage/` and restore `/` to the Platform home or `/homebase`. Current `/` behavior is intentional in `brokerage` `site_root=True`, but it hides the rest of Platform. This is a product-direction and auth-boundary change.
3. Paste the reserved migration numbers into the seven running product agents. This director cannot message those agents from this run.

## Acceptance criteria

1. `docs/migrations-reserved.md` lists `0039_brk_brokerage` as on main and reserves `0040` through `0046` for the seven lanes.
2. This spec names the merge sequence, readiness workflows, and Danny decisions.
3. No application code changes in this branch.

## Test plan

- Docs only. `make check` still runs before review.

## Open questions

- Whether `/` should stay on brokerage for the live test site. Recommendation is above. Danny decides.
