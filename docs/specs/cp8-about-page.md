# cp8: About Counterparty (what is built, what it cost, how to build what comes next)

Branch `cp8-about` (worktree `.claude/worktrees/cp8-about`, from `origin/main` 8243d04). Risk tier: **T1** (a new read-only page for members, two links to it, content data; no model, migration or security change).

## Why

Danny, 2026-12-24: "Writeup this in the about me section for Counterparty, let's get this to truly explain the detail and full capacity we've developed, and the costing and approaches of future AI led development. Please get this all to Live."

The Account page (`/brokerage/me`) is the member's "about me" page. It gets a short About section that links to a full page, `/brokerage/about`, which carries the detail.

## Decisions

1. **Members only.** The page sits behind `member_required` like every other brokerage page. Signed-out visitors go to sign-in; non-members see the usual members-only page.
2. **Content is data.** Figures, capabilities, cost rows, estimates and the roadmap live in `platform_app/apps/brokerage/about.py`, so tests can check that the parts add up to the totals the page states.
3. **Measured and estimated are labelled.** Every section says whether its figures were measured (token counts from the build sessions' logs, code counted on main) or estimated (other models, prompting styles, traditional delivery, the roadmap). The method section says how.
4. **No personal data.** No names, emails, phone numbers or account details; the builder is "the product owner". The brand name comes from `cp_brand()`.
5. **Figures are dated.** They describe the build through the calm design upgrade (PR #40, live 2026-12-24 15:28 Pacific). Work after that, this page included, is not in them.

## Acceptance criteria

- [ ] `/brokerage/about` returns 200 for any member, 302 to sign-in when signed out, and the members-only page for a signed-in non-member.
- [ ] The page states what Counterparty is, every capability area that is built, the measured build figures, the measured cost by phase and by kind of token, the traditional estimate, the model and prompting ranges, the future playbook and roadmap estimates, and the method, each labelled Measured or Estimate.
- [ ] Cost rows add up to the stated total; shares add up to 100 percent; estimate ranges are low to high.
- [ ] The Account page has an About section linking to the page; the search dialog and the rail footer link to it too.
- [ ] No en or em dashes, no inline `<svg>`, no inline script, no personal data; nothing scrolls sideways at 360 px; both themes pass contrast.
- [ ] The brokerage suite and the platform tests pass with no edited expectations; CI is green on SQLite and Postgres; the page is live.
