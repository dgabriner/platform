# Spec: copper form focus ring (ab2-copper-focus-ring)

- **Requested by:** Danny   **Owner (builder):** Grok Build
- **App:** core
- **Risk tier:** T2 (shared `core/` CSS)   **Date:** 2026-12-23

## Outcome

Focused form fields show a copper ring that matches the site accent, instead of the leftover green ring.

## Why now

The shared palette moved to copper. The focus shadow in `app.css` still used the old green `rgba(29, 78, 69, .18)`.

## Scope

- In: the form focus shadow in `platform_app/core/static/css/app.css`, this spec, a changelog line, and a CSS test.
- Out: brokerage styles, other focus rules, changing the ring alpha, cache-buster query changes.

## Allowed paths

- `platform_app/core/static/css/app.css`
- `tests/test_ui_home.py`
- `docs/specs/ab2-copper-focus-ring.md`
- `CHANGELOG.md`
- `docs/lessons/inbox/ab2-copper-focus-ring.md`

## Forbidden

- Brokerage files, migrations, and `tests/test_migration_*.py`
- Weakening an existing test

## Acceptance criteria

1. Given the shared stylesheet, when a field is focused, then the focus shadow is `0 0 0 3px rgba(154, 74, 36, .18)`.
2. Given the shared stylesheet, when it is read, then `rgba(29, 78, 69, .18)` is absent and `--accent` remains `#9a4a24`.
3. Given a focused field, when the border is drawn, then `border-color` stays `var(--accent)`.

## Contrast check

`--accent` `#9a4a24` is `rgb(154, 74, 36)`, the same copper as the new ring. There is no separate copper rgba token, so the ring uses those channels at the existing `.18` alpha.

Solid copper on white is about 6.2:1. The 3px ring at 18 percent alpha blends to about 1.3:1 against white and against the cream page background. That ring alone is below the 3:1 non-text contrast target. The focused border uses solid `var(--accent)`, which is the part that meets contrast. The alpha stays `.18` because this change only swaps the leftover green for the same copper at the same strength.

## Test plan

- `tests/test_ui_home.py::test_form_focus_ring_uses_copper_accent`

## Rollout

- Feature flag: none
- Migration: none
