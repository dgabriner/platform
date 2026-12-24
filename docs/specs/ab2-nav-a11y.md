# Spec: nav accessibility (ab2-nav-a11y)

- **Requested by:** Danny   **Owner (builder):** Grok Build
- **App:** core
- **Risk tier:** T2 (shared `core/` templates and JS)   **Date:** 2026-12-23

## Outcome

The phone menu exposes an expanded state when JavaScript runs, still works without JavaScript, and the open nav link is marked `aria-current="page"`.

## Why now

The mobile menu is a hidden checkbox plus a label. `aria-expanded` on that checkbox is not meaningful. Nav links also never set `aria-current`, even though the stylesheet already styles `nav.links a[aria-current="page"]`.

## Choice for the menu

This branch switches the JavaScript path to a `<button aria-expanded aria-controls="site-nav">`. A clearer label alone would still leave the open and closed state unannounced. The checkbox and label stay in the page, and the button stays hidden until `ui.js` runs, so a browser with JavaScript off still opens the menu with the existing checkbox.

## Scope

- In: `base.html`, `_nav.html`, a few lines in `ui.js`, CSS for the button and the no-JS fallback, tests, this spec, and a changelog line.
- Out: brokerage nav, changing every view, rewriting the checkbox CSS open rule.

## Allowed paths

- `platform_app/core/templates/base.html`
- `platform_app/core/templates/_nav.html`
- `platform_app/core/static/css/app.css`
- `platform_app/core/static/js/ui.js`
- `tests/test_ui_home.py`
- `docs/specs/ab2-nav-a11y.md`
- `CHANGELOG.md`

## Forbidden

- Brokerage files, migrations, and `tests/test_migration_*.py`
- Weakening an existing test

## Acceptance criteria

1. Given JavaScript is off, when a phone page loads, then `#nav-toggle` and the Menu label are still present and the checked checkbox still opens `#site-nav`.
2. Given JavaScript runs, when the menu button is shown, then it has `aria-controls="site-nav"` and `aria-expanded` of `false` or `true` to match the open state.
3. Given a signed-in user, when they open `/home`, then only the Home nav link has `aria-current="page"`.
4. Given a signed-in user, when they open `/commodities/`, then only the Commodities nav link has `aria-current="page"`.

## Test plan

- `tests/test_ui_home.py::test_nav_marks_aria_current_on_the_open_page_only`
- `tests/test_ui_home.py::test_mobile_menu_keeps_checkbox_fallback_and_exposes_a_button`

## Rollout

- Feature flag: none
- Migration: none
