# Spec: home hero spacing (ab2-home-hero-spacing)

- **Requested by:** Danny   **Owner (builder):** Grok Build
- **App:** core
- **Risk tier:** T2 (shared `core/` template and CSS)   **Date:** 2026-12-23

## Outcome

The home page shows a clear gap between the hero and the dashboard cards.

## Why now

`core/home.html` places the card grid directly under the hero, and the grid has no top margin.

## Scope

- In: a `home-after-hero` wrapper on the home page, a CSS class for the gap, a test, this spec, and a changelog line.
- Out: the account dashboard, brokerage pages, and the repeated `margin-top: 28px` cleanup.

## Allowed paths

- `platform_app/core/templates/core/home.html`
- `platform_app/core/static/css/app.css`
- `tests/test_ui_home.py`
- `docs/specs/ab2-home-hero-spacing.md`
- `CHANGELOG.md`

## Forbidden

- Brokerage files, migrations, and `tests/test_migration_*.py`
- Inline styles
- Weakening an existing test

## Acceptance criteria

1. Given `/home`, when the page renders, then the hero comes first, then an element with class `home-after-hero`, then the dashboard cards.
2. Given the shared stylesheet, when it is read, then `.home-after-hero` sets `margin-top: 20px`.
3. Given the home page, when the spacer is rendered, then it has no inline `style` attribute.

## Test plan

- `tests/test_ui_home.py::test_home_hero_has_space_before_dashboard_cards`

## Rollout

- Feature flag: none
- Migration: none
