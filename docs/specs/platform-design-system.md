# Spec: Platform design system and information architecture

- **Requested by:** Danny   **Owner (builder):** Grok Build
- **App:** core (shared tokens, shell, macros) plus each enabled app home
- **Risk tier:** T0 (this branch is docs only). Later implementation of shared CSS, nav, or macros is T2. Auth, `ENABLED_APPS`, or deploy changes stay T3.
- **Date:** 2026-12-23

## Outcome (one sentence, observable)

A reviewer can open this spec and judge whether a Hello DB page keeps the copper identity, shows work first, and meets the type, spacing, table, form, chart, state, focus, keyboard, and mobile rules, without copying Linear, Stripe, Bloomberg, TradingView, Notion, or Apple.

## Why now

Copper `#9a4a24` is already the site accent. Wave 1 work is on main. PRs #6, #7, #8, and #9 are closed. Their commits landed through PR #10. Current main is `8e1f0b8` after PR #11.

| Landed change | What main has now |
|---|---|
| Copper form focus ring (from #6) | Form `:focus` uses `rgba(154, 74, 36, .18)` with the copper border |
| Nav current link and phone menu (from #7) | Open nav links set `aria-current="page"`. With JavaScript, a Menu button sets `aria-expanded` |
| Home hero spacing (from #8) | `/home` wraps the cards in `.home-after-hero` with `margin-top: 20px` |
| Upgrade plan (from #9) | `docs/specs/ab2-upgrade-plan.md` is on main |

PR #13 (`cursor/home-command-center-3721`, "Show app purpose and next actions on home") is in review. It already starts the `/home` command center: signed-out cards show app purpose, signed-in home has a Start here brief, and the stylesheet cache key is `home-brief`. This spec does not fight that PR. Later home work builds on whatever lands from #13.

This branch writes the design and information-architecture contract. It stays docs only. Shared CSS, nav templates, and brokerage CSS stay untouched here.

## Scope

- In: this spec, the current token inventory, target qualities, component rules, shell IA, later shared macros, a per-app readiness checklist, and the implementation sequence after this spec is reviewed.
- Out (non-goals): a visual rewrite, edits to `platform_app/core/static/css/app.css`, nav templates, or brokerage CSS, a brokerage teal-or-copper decision (S8 in `docs/specs/ab2-upgrade-plan.md`), live fetch, auth changes, new dependencies, screenshots in git.

## Allowed paths (this branch)

- `docs/specs/platform-design-system.md`
- `CHANGELOG.md`

## Forbidden

- Cross-app imports, live API calls in tests, edits to shared CSS, nav templates, or `platform_app/apps/brokerage/static/brk.css`
- Replacing copper `#9a4a24`
- Mixing brokerage PIN sign-in with platform email login
- En dashes or em dashes

## Current inventory (main at `8e1f0b8`)

Tokens live in `platform_app/core/static/css/app.css`. Pages that use the platform shell extend `platform_app/core/templates/base.html`. Shared macros live in `platform_app/core/templates/macros/`.

### Color and surface

| Token | Value | Role today |
|---|---|---|
| `--bg` | `#f3f1ec` | Page ground |
| `--surface` | `#fffcf8` | Cards, hero, badges |
| `--surface-2` | `#f7f4ee` | Chart wrap, empty cards |
| `--ink` | `#1c2430` | Body text |
| `--muted` | `#5c6770` | Secondary text, labels |
| `--line` | `#e3ddd3` | Borders |
| `--accent` | `#9a4a24` | Copper identity, links, primary buttons, header |
| `--accent-dark` | `#6f3418` | Hover, current nav |
| `--accent-soft` | `#f6e6dc` | Soft copper fill |
| `--danger` | `#8d2f2f` | Errors, delete |
| `--danger-dark` | `#6d2222` | Delete hover |
| `--ok` | `#1d4e45` | Success |
| `--warn` | `#8a5a12` | Example badge, warnings |
| `--shadow` | two-layer ink shadow | Cards and hero |
| `--radius` | `14px` | Cards, header, hero |
| `--tap` | `44px` | Minimum control height |
| `--font` | Segoe UI, system-ui, ... | Body |

Legacy bakery aliases (`--cream`, `--crust`, `--cocoa`, `--flour`, `--butter`, `--berry`, `--sage`) still point at the tokens above. New CSS uses the semantic names.

Form `:focus` already uses a copper ring `rgba(154, 74, 36, .18)` and a copper border. `:focus-visible` uses copper. The 18 percent ring alone is still low contrast, so the solid border stays.

### Type and layout today

- Body: `16px` / `1.5`
- Hero `h1`: `clamp(28px, 4vw, 40px)`
- Card `h2`: `18px`. Card `h3`: `16px`
- Table: `14px`. Table header: `12px` uppercase
- Home card metric: `22px` with tabular numbers
- Wrap: `min(1120px, 100%)`, padding `20px 16px 56px` (phone `12px`)
- Phone breakpoint: `800px` for nav, `760px` for `.pro-split`
- Header: copper bar, wrapping pill links, Menu under `800px`. Checkbox Menu stays the no-script path. With JavaScript, a button exposes `aria-expanded`. Current links set `aria-current="page"`
- Home on main: hero, `.home-after-hero` gap, then a grid of equal app cards (`min-height: 132px`). Stylesheet cache key is still `copper-header`
- PR #13, in review: signed-out cards name app purpose, signed-in `/home` adds a Start here brief, cache key `home-brief`. Do not duplicate or reverse that work on this branch
- Repeated inline `margin-top: 28px` on app cards (upgrade plan S5: 107 hits in 47 files)

### Shared macros today

- `macros/forms.html`: `csrf_field()`, `field()`, `actions()`, `write_only()`
- `macros/tables.html`: `empty_state()`, `row_actions()`, `export_link()`
- `macros/charts.html`: `series_chart()`, `line_chart()`
- `macros/maps.html`: `property_map()` with a table fallback
- `macros/provenance.html`: `provenance_badge()`, `updated_at()`

### Two shells

- Platform shell: email and password at `/login`, copper header, workspace search, watchlists, alerts, inbox.
- Brokerage shell: `brokerage/layout.html` and `brk.css`. Phone plus PIN. Teal `#0f3d3e` / `#1f8a70`. Bottom tabs. Own macros. Does not extend `base.html`.

Keep those shells separate in look and in auth. A PIN session may open other apps as a viewer. It does not become a platform email login, and `/login` does not accept a PIN.

## 1. Identity: keep copper

Copper `#9a4a24` stays the platform accent. `--accent-dark` `#6f3418` and `--accent-soft` `#f6e6dc` stay with it. The header bar stays copper. Primary buttons stay copper. Links stay copper.

Do not introduce a second platform accent. Do not restyle the platform toward brokerage teal. Do not replace the warm paper ground (`--bg`, `--surface`) with a cool gray SaaS theme.

Success green (`--ok`) and danger red (`--danger`) stay status colors. They are not brand colors. Example and recorded badges keep the existing warn treatment and `data_badge()`.

Brokerage palette choice (teal stay vs copper move) remains Danny's S8 decision. This spec does not make that choice and does not edit brokerage CSS.

## 2. Target qualities (references, not copies)

Take the working qualities. Do not copy layouts, type, color, or chrome from these products.

| Reference | Take | Leave behind |
|---|---|---|
| Linear | Quiet chrome, one current place, keyboard reach, compact lists | Their dark theme, issue-tracker IA, command palette clone |
| Stripe | Precise forms, labels that stay visible, errors next to the field, restrained color | Marketing pages, gradient heroes, illustration |
| Bloomberg | Numbers first, dense tables, aligned columns, as-of time on the figure | Terminal cosplay, black-and-amber theme, ticker crawl |
| TradingView | Chart as a working surface, last value and change beside the series, readable axes | Social feed, drawing-tool chrome, dark chart default |
| Notion | Calm empty states, one primary action, readable body copy | Block-editor chrome, oversized page titles, decorative covers |
| Apple | 44px targets, visible focus, reduced motion, system fonts, safe areas | iOS visual mimicry, large title bars, frosted glass |

Hello DB is a workbench for one person's apps. The page should answer: where am I, what changed, what needs a decision, and what can I do next.

## 3. Foundations and components

Later CSS work adds tokens. It does not invent a new palette. Values below are the contract. Implementation may round to the nearest existing value when a Wave 1 rule already landed.

### 3.1 Type scale

Keep the system font stack. Do not add a webfont or a CDN.

| Step | Size / line | Use |
|---|---|---|
| Page title | `22px` / `1.25`, weight 700 | App home and detail `h1`. Replaces the `28px` to `40px` hero |
| Section | `16px` / `1.3`, weight 700 | Card and panel `h2` |
| Subsection | `14px` / `1.3`, weight 650 | `h3` inside a panel |
| Body | `15px` / `1.45` | Default reading text. `16px` stays acceptable until the type pass |
| Table | `13px` / `1.35` | Dense data. Header `11px` or `12px`, not louder than the cells |
| Meta | `12px` / `1.35` | As-of, source, helper |
| Metric | `20px` / `1.2`, tabular nums | One key figure on a summary row |

Rules:

- One `h1` per page. It names the place, not a slogan.
- App homes drop the long marketing sentence under the title. One short line is enough when the table below already explains the page.
- Numbers that compare use `font-variant-numeric: tabular-nums`.
- Do not set body text below `13px`. Meta may be `12px`.

### 3.2 Spacing

Use a 4px base. Prefer these steps: `4, 8, 12, 16, 24, 32`.

| Token (later) | Value | Use |
|---|---|---|
| `--space-1` | `4px` | Icon-to-label, badge gap |
| `--space-2` | `8px` | Inline control gap, table cell vertical on dense rows |
| `--space-3` | `12px` | Stack inside a panel |
| `--space-4` | `16px` | Panel padding, gap between related panels |
| `--space-5` | `24px` | Gap between page sections |
| `--space-6` | `32px` | Rare. Page end only |

Replace inline `margin-top: 28px` with one stack class (upgrade plan S5). `.home-after-hero { margin-top: 20px; }` is already on main as the home exception until the spacing pass lands. After that pass, home uses `--space-5`. If PR #13 lands first, keep its Start here brief and apply the same gap under that brief.

Panel padding: `16px` desktop, `12px` phone. Hero padding drops from `28px` to `16px`.

Radius may stay `14px` on the header. Working panels may use `10px` so tables feel tighter. Do not mix more than two radii on one page.

### 3.3 Page structure

Every platform page:

1. Shell (header, skip link, current nav)
2. Page title row: `h1`, optional as-of or badge, optional primary action
3. The work: table, chart, form, or inbox list
4. Secondary panels only when they change a decision

App homes lead with the working table or list. Create forms sit in a compact bar or a disclosure, not as the first full card under a hero. API scope lists move to `/docs` or a footer link. They do not occupy a home column.

`.grid` of equal cards is for true peers (two short forms). It is not the default home layout.

### 3.4 Tables

Tables are the default for comparable rows.

- Use `table.data` inside `.table-scroll`. The page itself does not scroll sideways at `390px`.
- Numeric columns align right. Text columns align left. Header alignment matches the cells.
- Show units in the header (`Price USD`, `Acres`), not repeated in every cell when the unit is shared.
- Row click target is the name link. Do not make the whole row a link if the row also has Edit and Delete.
- Keep `row_actions()` for member writes. Viewer rows omit those controls.
- Empty tables use `empty_state()`, not a blank `<tbody>`.
- Sticky header is allowed on long lists once spacing work starts. It must not cover focus rings.
- Status uses text or the existing `.role` / `.badge` label. Color alone is not the status.
- Example and recorded rows keep `data-meta` and `data_badge()`.

Phone: keep horizontal scroll inside the table wrap. The meals week grid may keep its stacked day layout.

### 3.5 Forms

Use `csrf_field()`, `field()`, and `actions()`. Do not hand-build a second form kit in an app.

- Labels stay visible. Placeholder text is an example, not the label.
- Required fields keep the `*` marker.
- Errors sit with the field and in a summary at the top of the form when more than one field fails. The summary links to the field.
- Inline create bars (`.inline-form`) are for short adds. Long notes use a stacked form on the edit page.
- Primary action is one copper button. Cancel is `.btn-ghost`. Delete is `.btn-danger` and keeps `hx-confirm`.
- Viewer pages show `write_only()` and hide write controls.
- Number inputs keep `step` and go through `parse_finite()` on the server.
- Focus: copper border plus the copper ring already on main. The ring alone is not enough contrast. Keep the solid border.
- Do not remove `:focus-visible` outlines on buttons and links.

### 3.6 Charts and maps

Use `series_chart()`, `line_chart()`, and `property_map()`. Do not paste one-off ECharts or MapLibre markup into an app.

- Chart title, last value, change, units, and provenance sit above or beside the plot.
- Loading uses `.state-loading`. Failure uses `.state-error` with a retry hint. Empty series say that no observations are stored.
- Axes stay readable at `390px`. Height `240px` to `280px` is enough on a home. Detail pages may go to `320px`.
- Do not rely on color alone to tell series apart. Use names in the legend.
- Maps keep the table fallback when the style URL is empty. The table is the source of truth.
- Fixture and demo series keep the Example badge. Recorded series show source and date. Live series show no badge.

### 3.7 Empty, loading, and error states

Use the existing `.state`, `.state-empty`, `.state-loading`, and `.state-error` classes.

| State | Copy rule | Action |
|---|---|---|
| Empty | Name the missing noun and the next step | One primary action when the viewer can write |
| Loading | Say what is loading | Keep layout height so the page does not jump |
| Error | Say what failed and what to try | Retry or back link. Use `role="alert"` for flashes that report failure |
| Forbidden | Say the role cannot do this | Link home or to the read-only view |

`empty_state()` stays the table default. Chart macros keep their own loading and error lines. HTMX swaps keep a visible status. Do not leave a blank panel.

Flash messages stay in `base.html` with `role="status"` or `role="alert"`.

### 3.8 Focus and keyboard

- Every interactive control is reachable by Tab in visual order.
- Focus is visible on the copper header and on paper surfaces. Header controls use a light ring. Page controls use copper.
- Main already sets `aria-current="page"` on the open nav link and, with JavaScript, a Menu button with `aria-expanded`. Keep the checkbox Menu as the no-script path.
- Add a skip link to `#content` in the shell pass. `base.html` already has `main#content`.
- Search in the header keeps a visible label (`aria-label` today). The results page keeps a real `<label>`.
- Do not trap focus in the phone menu. Escape should close the scripted menu. Main does not bind Escape yet.
- Dialogs are rare. Prefer a page or a `<details>` disclosure.
- Honor `prefers-reduced-motion: reduce`: no decorative transition on cards or charts.

### 3.9 Mobile

Keep the rules already checked by `docs/specs/ui-professional-mobile.md`:

- `390px` wide: no page-level sideways scroll
- Nav links sit behind Menu when closed
- Controls at least `44px` tall (`--tap`)
- Tables scroll inside their wrap

Also:

- Page title stays on one or two lines. It does not use the `40px` hero size.
- Primary action stays visible without opening a second card.
- Phone header search may stay full width inside the open menu.
- Safe-area padding applies if a later shell pins a bar to the bottom. The platform shell does not add a bottom tab bar. Brokerage keeps its own tabs.

## 4. What to stop doing

Stop these patterns on platform pages:

- Generic card grids as the home for an app. A home is a work list, a table, or a chart with a short title.
- Oversized headings. The `clamp(28px, 4vw, 40px)` hero is a landing-page size. Working pages use the page-title step.
- Decorative icons. No icon font, no emoji bullets, no icon-only meaning. Brokerage tab glyphs stay inside the brokerage shell.
- Wasted space. Drop `min-height: 132px` on summary tiles once home becomes a command center. Drop stacked heroes plus empty intros. Drop API cards on app homes.
- Inline spacing (`style="margin-top:28px"`) as the layout system.
- Marketing copy under every `h1` ("Watch commodity prices that matter").
- Equal visual weight for every app on `/home`. The inbox, alerts, and the figures that changed today come first.
- A second empty-state dialect in each app (`<p class="small">No ... yet</p>` next to `empty_state()`).
- One-off chart, map, or form markup.
- Treating brokerage PIN screens as a theme of `/login`.

## 5. Platform shell and information architecture

### 5.1 Places

| Place | Route | Job |
|---|---|---|
| Command center | `/home` | What changed, what is unread, which app to open |
| App home | each app `/` or app prefix | The working list for that app |
| Search | `/search` plus header field | Find a row in this workspace |
| Inbox | inbox route already in nav | Unread notifications, each linked to its source |
| Watchlists and alerts | existing core pages | Rules and lists that feed the inbox |
| Account | dashboard, settings, team | Identity and workspace, not daily work |
| Brokerage | `/brokerage/` | Separate phone PIN product |

`/homebase` stays the core landing when brokerage owns `/`. The command center remains `/home`.

### 5.2 Command center

`/home` becomes a command center. PR #13 is the first step and is in review: signed-out cards name what each app is for, and signed-in home starts with a Start here brief of inbox, alerts, and apps that still need a first open. Later work extends that brief. It does not replace it with a second home layout.

Target shape after #13 lands:

1. Title row: workspace name, as-of if a figure has one
2. Start here / attention strip: unread inbox, firing alerts, items due soon. Each item links to the source
3. App rows or compact tiles: name, purpose or metric, one detail, Example badge when needed
4. Empty apps stay reachable and look quieter (`.is-empty` already exists)

Signed-out `/home` keeps a short sign-in prompt to platform `/login`. It does not offer brokerage PIN fields.

The account dashboard may keep the same cards. It does not become a second home.

### 5.3 App switcher

The copper header cannot keep growing a pill for every enabled app.

Later shell work:

- Left: brand, current app name, app switcher
- Center or next: search
- Right: inbox, workspace, account

The switcher lists enabled apps from the registry, marks the current app, and stays usable at `390px` inside Menu. Home, Watchlists, Alerts, and Inbox stay core destinations. API docs and Admin stay secondary.

Until that pass lands, the current-link mark already on main is the required nav improvement. The switcher is a later small branch. It does not edit brokerage CSS.

### 5.4 Search

Header search stays a GET form to the results page. Minimum query length stays 2.

Results group by app, show the type label, and link to the row. Empty and too-short states stay explicit. Search does not become a client-only overlay in the first implementation pass.

### 5.5 Inbox

Inbox is a list of decisions, not a second hero. Unread rows stay bold. Each row keeps Open and Mark read. The nav badge stays the unread count.

Brokerage Messages and deal rooms stay inside the brokerage shell. They do not merge into the platform inbox.

### 5.6 Auth separation

| | Platform | Brokerage |
|---|---|---|
| Sign-in | Email and password at `/login` | Phone and PIN at `/brokerage/login` |
| Invite | Workspace invite, never owner | Manager QR or broker share link |
| Look | Copper platform shell | Brokerage layout and `brk.css` |
| Session use | Workspace role | PIN member. Other apps open view only |

Do not put PIN fields on `/login`. Do not put email and password fields on the brokerage sign-in page. Do not restyle one to look like the other as a shortcut. Explore tiles may link from brokerage home into platform apps. The way back stays the Brokerage nav link.

## 6. Shared components worth adding later

Add these after this spec is reviewed, and only as extensions of the existing macros. One component per branch. If PR #13 is still open, do not add a second home brief or a second home cache-key change.

| Component | Extends | Purpose |
|---|---|---|
| `page_header(title, meta, action)` | new macro in `macros/` | Replaces the marketing hero on working pages |
| `stack` / section spacing class | CSS plus generator templates | Replaces inline `margin-top: 28px` |
| `data_table` | `tables.html` | Scroll wrap, empty state, optional export |
| `field_error` | `forms.html` | Error text tied to the field id |
| `chart_panel` | `charts.html` plus `provenance.html` | Title, last value, badge, loading, error |
| `status_badge` | existing `.badge` / `.role` | One status treatment |
| `attention_strip` | home templates | Inbox, alerts, due soon |
| `app_switcher` | `_nav.html` | Enabled apps, current marked |
| `skip_link` | `base.html` | Jump to `#content` |
| `filter_bar` | `forms.html` | GET filters already used by Real Estate, Land, World Data |

Do not add a component library, a CSS framework, or a JS bundle. HTMX, ECharts, and MapLibre stay the only vendor pieces.

Brokerage keeps `brokerage/_macros.html`. Platform macros do not import brokerage macros. Brokerage macros do not import platform app macros.

## 7. Readiness checklist (per app)

A reviewer applies this list to one app home and one detail page. Mark each line pass or fail. A fail names the file.

Identity and shell

- [ ] Page extends `base.html`, except brokerage pages, which extend `brokerage/layout.html`
- [ ] Copper `#9a4a24` is still the platform accent on this page
- [ ] Current nav item is marked with `aria-current="page"`
- [ ] Brokerage PIN pages are not mixed into this app's templates

Hierarchy and space

- [ ] One `h1` that names the place
- [ ] The working table, list, or chart appears before create forms and API notes
- [ ] No marketing hero sentence that repeats the title
- [ ] No decorative icons
- [ ] Section gaps use a class, not a new inline margin, once the spacing pass has landed for that file

Data display

- [ ] Comparable rows use `table.data` and `.table-scroll`
- [ ] Numbers that compare use tabular figures
- [ ] Example or recorded rows show the badge and `data-meta` where required
- [ ] Charts and maps use the shared macros
- [ ] Empty, loading, and error states use `.state` or `empty_state()`

Forms and roles

- [ ] Forms use `csrf_field()` and shared field macros, or the brokerage macros on brokerage pages
- [ ] Viewer cannot see write controls. `write_only()` appears where writes would be
- [ ] Errors are visible next to the failure

Access and phone

- [ ] Focus is visible on the first Tab stop and on the primary button
- [ ] At `390px` the page does not scroll sideways
- [ ] Tap targets are at least `44px`
- [ ] Search, inbox, and the app home remain reachable from the shell

Pass rule: every line passes, or the review post lists the fails and the follow-up branch. If PR #13 is still in review, judge `/home` against main plus the #13 brief, and do not fail an app page for missing that brief.

## 8. Implementation sequence after this spec is reviewed

Wave 1 is already on main. Implementation no longer waits on PRs #6 through #9. After this spec is reviewed, start one small branch at a time. Do not edit brokerage CSS. Read `docs/specs/ab2-upgrade-plan.md` before later style work. S8 stays Danny's decision.

If PR #13 is still open, do not start a competing `/home` rewrite. Token, spacing, table, form, and chart branches can proceed without touching the home brief.

Order:

1. **Review this spec.** Re-read `app.css`, `base.html`, `_nav.html`, and `/home` on current main. If #13 has merged, treat its Start here brief and `home-brief` cache key as the home baseline.
2. **Token and type pass (T2).** Add type and space tokens. Lower hero `h1` to the page-title step. Keep copper. CSS tests pin `#9a4a24` and the new title size. Do not restyle brokerage.
3. **Spacing pass (T1 or T2).** One stack class. Replace inline `margin-top: 28px` in generators first, then apps, in small branches (upgrade plan S5).
4. **Page header macro (T2).** `page_header` on core search, inbox, and one reference app (demo or commodities). App homes lose the marketing hero.
5. **Table and form pass (T2).** Numeric alignment, `data_table`, `field_error`. Keep existing table tests green.
6. **Chart panel (T2).** Provenance, last value, loading, and error on `series_chart`. No new chart library.
7. **Command center follow-up (T2).** After #13 lands, extend the Start here brief with quieter empty apps and compact metrics if those gaps remain. Keep Example badges and existing home card tests, or mark a `test-change` if a selector must move.
8. **App switcher and skip link (T2).** Current-link and menu state are already on main. Phone Menu still works with no script.
9. **Per-app readiness.** One app per branch, checklist in the review post. Commodities and portfolio first (numbers), then real estate, opportunities, projects, meals, world data, land, demo.
10. **Brokerage follow-ups.** Brokerage CSS stays out of these branches. S6 tap targets, S7 focus-visible, and S9 split CSS wait for their own brokerage branches. S8 waits for Danny.

Each code branch stays under about 300 changed lines when it can, runs `make check`, and does not mix a refactor with a behavior change.

## Acceptance criteria (this docs branch)

1. `docs/specs/platform-design-system.md` exists and keeps copper `#9a4a24` as the platform identity.
2. The spec names Linear, Stripe, Bloomberg, TradingView, Notion, and Apple as quality references, not as layouts to copy.
3. The spec covers type, spacing, tables, forms, charts, empty/loading/error states, focus, keyboard, and mobile.
4. The spec lists the patterns to stop: generic card grids, oversized headings, decorative icons, wasted space.
5. The spec describes the command center, app switcher, search, and inbox, and keeps brokerage PIN auth visually and technically separate from platform email login.
6. The spec lists later shared components that extend the existing macros.
7. The spec includes a readiness checklist a reviewer can apply to each app.
8. The spec records that Wave 1 is on main, notes PR #13 as the in-review home command center start, and sequences later implementation as one small branch at a time after this spec is reviewed, without editing brokerage CSS.
9. This branch does not edit `app.css`, nav templates, or brokerage CSS.
10. The spec and commit message contain no en dashes or em dashes.

## Test plan

- Docs only. No behavior change.
- `make check` on the branch.
- Reviewer applies section 7 later, after implementation branches exist.

## Rollout

- Feature flag: none
- Migration: none
- This pull request is not merged by its author

## Open questions

1. S8 (brokerage teal or copper) stays with Danny. This spec does not answer it.
2. Body size `15px` versus keeping `16px` can be decided in the type pass. The page-title step is not open: working pages do not keep the `40px` hero.

## Permission boundary

The assistant may:

- [x] Read repository files
- [x] Propose a plan
- [x] Edit named files (this spec and the changelog)
- [x] Run local checks (`make check`, focused pytest, ruff)
- [x] Install dependencies needed to run `make check`
- [x] Use network access to fetch `origin/main` and read pull request titles
- [x] Push this branch and open a pull request (requested by the task)
- [ ] Touch secrets, production data, deploy, outbound sends, or merge

## Verification evidence

- Baseline: `origin/main` `8e1f0b8`. Docs only. No CSS, nav, or brokerage files in the diff.
- Re-read on that tip: form focus ring is copper, nav marks `aria-current="page"`, `/home` uses `.home-after-hero`.
- `VENV=.venv/bin make check` on this branch: ruff passed, finite-check ok, binary-size ok, hooks-test 113/113, SQLite pytest 100%, Postgres pytest 100% on Postgres 16 with PostGIS (Postgres 17 packages were not available on this box), `flask db check` reported no new upgrade operations.
- secrets: gitleaks ran and reported 2 findings, both in `platform_app/apps/brokerage/tests/test_messages.py` on commits already on main. Those lines are fixture `client_token` values in a brokerage test. This branch does not edit that file. `make check` therefore exited 1 on the secrets gate.
- No gate was skipped.

## AI contract pointer

Task spec template: `docs/specs/TASK_SPEC_TEMPLATE.md`. Prior UI pass: `docs/specs/ui-professional-mobile.md`. Wave plan: `docs/specs/ab2-upgrade-plan.md`.
