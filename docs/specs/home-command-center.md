# Spec: Home command center

- **Requested by:** Danny
- **Owner (builder):** Platform engineering director
- **App:** core
- **Risk tier:** T1
- **Date:** 2026-12-23

## Outcome (one sentence, observable)

A signed-out visitor can tell what each app is for, and a signed-in user opening `/home` sees the next actions for this workspace before the app cards.

## Why now

Unauthenticated `/home` cards use the metric "Sign in", so the app purpose is easy to miss. `/homebase` lists apps, but signed-out visitors get no open action because those nav items require login. The product lanes are adding real workflows, and the home page should point at that work.

## Scope

- In: signed-out card copy, a signed-in brief on `/home`, signed-out open links on `/homebase`, stylesheet cache key.
- Out: changing `/` away from brokerage, new migrations, app workflow changes, live fetch, outbound sends.

## Allowed paths

- `docs/specs/home-command-center.md`
- `platform_app/core/home_cards.py`
- `platform_app/core/home_view.py`
- `platform_app/core/web.py`
- `platform_app/core/templates/core/home.html`
- `platform_app/core/templates/core/index.html`
- `platform_app/core/templates/core/_home_brief.html`
- `platform_app/core/templates/core/_home_cards.html`
- `platform_app/core/templates/base.html`
- `platform_app/core/static/css/app.css`
- `tests/test_ui_home.py`
- `CHANGELOG.md`

## Forbidden

- Cross-app imports
- Live API calls in tests
- Weakening existing assertions without a `test-change` mark

## Acceptance criteria

1. Given a signed-out visitor, when they open `/home`, then the portfolio card shows the portfolio description and still contains "Sign in".
2. Given a signed-in user, when they open `/home`, then the page shows `data-home-brief` with links to the inbox and alerts, and no signed-in card tells the user to sign in.
3. Given a signed-out visitor, when they open `/homebase`, then each listed app has a sign-in link that returns to that app after login.
4. Existing home dashboard tests still pass, including example badges and the failing `home_summary` guard.

## Test plan

- Unit and page tests in `tests/test_ui_home.py`
- `make check`

## Rollout

- No feature flag. No migration.

## Open questions

- None. Site root stays a separate Danny decision.
