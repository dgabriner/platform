# Spec: Portfolio research and risk terminal

- **Requested by:** Danny   **Owner (builder):** cloud agent
- **App:** portfolio
- **Risk tier:** T2   **Date:** 2026-12-23

## Outcome (one sentence, observable)

The portfolio app is an analysis-only research terminal with multiple portfolios and accounts, cash and FX, snapshot versus ledger reconciliation, transparent risk metrics, a macro research view, a scenario lab, and a decision journal.

## Why now

The current app stores holdings, four transaction kinds, C5 returns, and a simple scenario heuristic. It cannot keep cash, transfers, multi-currency books, or a reviewable decision history.

## Scope
- In: portfolios, accounts, cash movements, historical FX, holding snapshots, NAV points, benchmarks, import preview and adapters, reconciliation, risk metrics with formulas, macro research from stored series, multi-factor scenarios, historical replay when prices exist, a read-only leverage calculator, journal entries, four workflows (Overview, Holdings, Research, Risk Lab), synthetic demo book.
- Out: live trading, Anonymous Brokerage changes, live network fetches, World Data imports, exchange-specific liquidation engines, tax lots beyond average cost, after-tax returns.

## Allowed paths
- `platform_app/apps/portfolio/`
- `migrations/versions/0039_pf_research_terminal.py`
- `tests/test_migration_0024.py`, `tests/test_migration_0038.py`, `tests/test_migration_0039.py`
- `docs/specs/pf-research-terminal.md`, `docs/migrations-reserved.md`
- `platform_app/apps/portfolio/README.md`

## Forbidden
- Cross-app imports, live API calls in tests, dropping or renaming columns, changing C5 return formulas, modifying `platform_app/apps/brokerage/`.

## Data and sources
| Source | Endpoint or file | Limits and budget | License note |
|---|---|---|---|
| Stored series already in the database | none | no network | recorded or example badges |
| Synthetic demo fixtures | `platform_app/apps/portfolio/fixtures/` | tests only | example data |

## Accounting rules
1. `pf_holdings.quantity` is the snapshot quantity. Ledger quantity is replayed from transactions. Reconciliation reports the difference. Neither silently overwrites the other.
2. Existing buy, sell, dividend, and fee math stays. Cash deposits, withdrawals, interest, account fees, and transfers live in `pf_cash_movements`.
3. `holding_id` on `pf_transactions` stays required. Cash does not reuse that table.
4. Missing FX uses the last rate on or before the date. A missing rate leaves the amount unconverted and flags it.
5. Stale prices stay in use and are labeled with the price date. Missing prices fall back to trade price, then cost basis, matching C5.
6. Thesis association uses the existing `thesis_label` text key. Portfolio does not import World Data.

## Acceptance criteria (testable)
1. Given two accounts in one workspace, when cash is deposited, transferred, and withdrawn, then each account cash balance matches the hand-worked fixture to the cent, and the other workspace sees none of those rows.
2. Given a holdings snapshot quantity that differs from the ledger, when reconciliation runs, then both quantities and the difference are shown, and neither value is rewritten.
3. Given EUR cash and a stored EURUSD rate of 1.10, when NAV is computed, then 100 EUR contributes 110.00 USD.
4. Given the risk fixture NAV path 100, 120, 90, 108, 96, when metrics run, then max drawdown is -25.00 percent, and volatility, Sharpe, and Sortino match the fixture README to 4 decimals.
5. Given a brokerage CSV and a crypto CSV fixture, when preview runs, then rows are classified, duplicates are marked, bad rows have line errors, and the database is unchanged until confirm.
6. Given user collateral, debt, and maintenance margin, when the leverage calculator runs, then equity, leverage, and the price drop to maintenance match the hand formula, and the page states that exchange rules are not verified.
7. Overview, Holdings, Research, and Risk Lab pages render for a viewer. Existing C5 return acceptance still matches to the cent.
8. `flask seed` loads a labeled synthetic book covering equity, ETF, bond, cash, crypto, gold, and MXN cash. Analysis only; not advice.

## Test plan
- Unit: cash, FX, reconciliation, risk metrics, leverage, import adapters, scenario factors
- API and pages: workspace isolation, preview does not write, four workflows
- Migration: upgrade, downgrade, upgrade; `flask db check`
- `make check` on the branch

## Rollout
- Feature flag: none; additive schema
- Migration plan: expand only (`0039_pf_research_terminal`)

## Open questions
- None. Snapshot quantity stays on the holding. Cash stays off `pf_transactions`.

## Permission boundary
The assistant may:
- [x] Read repository files
- [x] Propose a plan
- [x] Edit named files (list under Allowed paths)
- [x] Run local checks (`make check`, focused pytest, ruff)
- [ ] Install dependencies (normally unchecked)
- [ ] Use network access (normally unchecked)
- [ ] Touch secrets, production data, deploy, push, or external sends (normally unchecked)

## Verification evidence
- Baseline: portfolio page, C5, and pro tests passed on the worktree before edits.
- Focused tests, `make check`, and STRICT check recorded in the review post.

## AI contract pointer
See `docs/guides/ai-assisted-change-loop.md`.
