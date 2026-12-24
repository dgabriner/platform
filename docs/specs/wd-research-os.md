# Spec wd-research-os: World Data research operating system

- **Requested by:** Danny   **Owner (builder):** Cloud agent
- **App:** worlddata
- **Risk tier:** T2   **Date:** 2026-12-23

## Outcome (one sentence, observable)

World Data becomes a thesis-first research system: evidence is reviewed before it is treated as accepted, theses keep version and confidence history, a no-look-ahead workbench compares series, and the home board shows signal (reviews due, pending evidence, open questions) rather than a news feed.

## Why now

The app already stores theses, claims, falsifiers, series links, evidence, related-thesis edges, and a news inbox. It does not yet distinguish observed facts from reported claims, keep thesis history, score forecasts, or give a research workbench. Live connectors and metered AI stay off.

## Scope

- In:
  - Program map for later slices (graph entities beyond related theses, live connector catalogs, interchangeable AI providers).
  - Evidence review: epistemic kind, source name, publication date, credibility, review status. News attach creates pending reported claims for human review.
  - Thesis confidence, next review date, immutable version snapshots, confidence history.
  - Research questions, hypotheses, competing explanations, and gaps.
  - Intelligence dashboard on `/worlddata/` covering the twelve overview domains, due reviews, pending evidence, open questions, and recent news.
  - Related-thesis graph at `/worlddata/graph/` using existing edges. Hypothesized links stay labeled as such.
  - Time-series workbench at `/worlddata/lab/` with as-of dating, rebase, percent change, YoY, MoM, moving average, rolling correlation, and lag correlation.
  - Forecast records with probability, horizon, invalidation, resolution, and Brier score for resolved binary forecasts.
  - Deterministic research jobs with manifests, budgets, human approval, and prompt-injection wrapping. No provider calls.
  - Daily and weekly briefing pages with citations back to theses and evidence. Markdown export.
  - Demo seed adds USD/MXN and agricultural commodity research projects. Starter data stays the original four theses.
  - News inbox: text filter, topic clusters, suggested theses. Attach still requires a person.
- Out (non-goals):
  - Live network fetch, new paid connectors, `core/ai` provider calls, outbound sends.
  - Automatic promotion of articles to accepted facts.
  - Claiming that correlation is causation.
  - General entity graph for countries, companies, and commodities (later slice; related theses first).

## Allowed paths

- `platform_app/apps/worlddata/`
- `platform_app/core/data/fake_seed.py` (demo MXN and BTC example series only)
- `migrations/versions/0046_wd_research_os.py`
- `docs/specs/wd-research-os.md`, `docs/migrations-reserved.md`, `docs/agents/status.md`
- `platform_app/apps/worlddata/README.md`, `CHANGELOG.md`
- `tests/test_migration_0024.py`, `tests/test_migration_0038.py`, `tests/test_migration_0046.py`
- World Data tests listed in the test plan

## Forbidden

- Cross-app imports, live API calls in tests, hard-coded personal preferences
- Bare `float()` on user or fetched numbers
- `|safe` on fetched or user text
- Inline scripts
- Turning `CONNECTOR_ALLOW_NETWORK` or any AI flag on by default

## Data and sources

| Source | Endpoint or file | Limits and budget | License note |
|---|---|---|---|
| Existing FRED catalog | definitions only | live fetch off | public FRED |
| Fake demo series | `core/data/fake_seed.py` | `flask seed` / demo only | example data |
| RSS fixtures | `apps/worlddata/fixtures/` | offline | fixture |

## Acceptance criteria (testable)

1. Given a news attach, when a member attaches an item, then evidence is stored as `reported_claim` with `review_status=pending`, and the review queue lists it until a member accepts or rejects it.
2. Given a thesis edit that changes title, summary, status, signal, or confidence, when the member saves, then a new thesis version row stores the previous snapshot and the confidence history is readable on the thesis page.
3. Given two series and an as-of date, when the workbench runs YoY or correlation, then observations after the as-of date are excluded.
4. Given seeded demo data, when a viewer opens `/worlddata/`, then the dashboard shows domain coverage, theses due for review, pending evidence, and open research questions.
5. Given related-thesis edges, when a viewer opens `/worlddata/graph/`, then each edge is listed with its role and a hypothesized versus recorded label.
6. Given a resolved binary forecast with probability p and outcome 1 or 0, when calibration runs, then the Brier score equals `(p - outcome)^2`.
7. Given a research job, when a member creates it, then the stored manifest is deterministic JSON, provider is `none`, and untrusted source text is wrapped as data.
8. Given `flask starter-data`, when it runs on an empty database, then only the original four theses load.
9. Live fetch and AI provider calls stay off unless an explicit flag is set. Tests never call the network.

## Test plan

- Unit: workbench transforms, Brier score, news clustering, thesis matching, manifest wrap, look-ahead guard
- API: evidence review fields, forecast create, workspace isolation
- Pages: dashboard, review queue, lab, graph, briefing, research jobs
- Migration: 0046 upgrade/downgrade, child rows on `wd_theses` survive
- Existing World Data tests keep their assertions except documented `test-change` updates for seed counts and Alembic head

## Rollout

- Feature flag: none for pages (read paths). `WORLDDATA_AI_ENABLED` default unset/false. Research jobs never call a provider in this slice.
- Migration plan: additive 0046 on `0040_cmd_procurement`. New columns nullable or with defaults. No drops.

## Open questions

None. Correlation is labeled as correlation. News remains untrusted until review.

## Permission boundary

The assistant may:
- [x] Read repository files
- [x] Propose a plan
- [x] Edit named files (list under Allowed paths)
- [x] Run local checks (`make check`, focused pytest, ruff)
- [x] Install dependencies (normally unchecked)
- [ ] Use network access (normally unchecked)
- [ ] Touch secrets, production data, deploy, push, or external sends (normally unchecked)

## Verification evidence

- Baseline: World Data pytest on SQLite passed before edits
- Focused tests and `make check` recorded on the pull request

## Later slices (not this change)

1. General knowledge graph entities (country, industry, company, commodity) after related theses.
2. Additional connector catalogs through core connectors, still network-off by default.
3. `core/ai` providers behind shared interfaces, token budgets, and human approval.
4. Geographic workbench comparisons where series carry geography.
