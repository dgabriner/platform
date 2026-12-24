# Spec: Work Burst integration and product readiness

- **Requested by:** Danny
- **Owner (builder):** Platform engineering director
- **App:** core
- **Risk tier:** T0
- **Date:** 2026-12-23

## Outcome (one sentence, observable)

The seven product lanes can land on main without colliding migration ids, and each app is judged by a finished user workflow rather than by routes and tables alone.

## Why now

Main is `8e1f0b8` after PR #11. Brokerage owns revision `0039_brk_brokerage`. Wave 1 and brokerage PRs #6 through #11 are merged or closed. Commodities opened PR #12 with revision `0039_cmd_procurement`, which cannot land on this head. The other six product lanes are still finishing. Production `/` currently opens brokerage PIN sign-in.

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
7. A lane that also drops main behavior, such as `flask starter-data --workspace`, must restore that behavior before review.

## Integration sequence

1. Wave 1 and brokerage PRs #6 through #11 are already on main or closed after their commits landed.
2. Commodities PR #12 stays unmerged until it rebases onto `8e1f0b8`, renumbers to `0040_cmd_procurement`, and restores workspace starter-data.
3. Other product lanes open PRs only after renumbering, rebase onto current main, and `make check`.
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

1. Site root. Recommendation: keep brokerage at `/brokerage/` and restore `/` to the Platform home or `/homebase`. Current `/` behavior is intentional in `brokerage` `site_root=True`, but it hides the rest of Platform. This is a product-direction and auth-boundary change.
2. Paste the reserved migration numbers into the six product agents that are still running. Commodities already opened PR #12 and needs the same renumber before review.
3. Review the rebased commodities desk only after `0040_cmd_procurement` is the single head and `make check` has been rerun.

## Acceptance criteria

1. `docs/migrations-reserved.md` lists `0039_brk_brokerage` as on main and reserves `0040` through `0046` for the seven lanes.
2. This spec names the merge sequence, readiness workflows, and Danny decisions.
3. No application code changes in this branch.

## Test plan

- Docs only. `make check` still runs before review.

## Open questions

- Whether `/` should stay on brokerage for the live test site. Recommendation is above. Danny decides.
