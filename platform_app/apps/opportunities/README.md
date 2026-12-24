# Opportunities

Discover, qualify and pursue grants, loans, contracts, equipment, consulting and career opportunities.

## What is here

- Home page: `/opportunities/` (signed-in viewers and up). Nav entry "Opportunities".
- Deadlines in the next 30 days (today through day 30, inclusive), and rows grouped by type. Legacy types grant, loan, business and land stay. New types cover agricultural grants, financing, incentives, contracts, consulting, employment, partnerships, real estate, equipment, acquisitions, tax incentives and research funding.
- Dashboard sections: actionable rows, newly discovered rows, grant funding, loans, applications in progress, missing eligibility, follow-ups, history, and saved views for agricultural funding, bakery expansion, technology consulting, career development and equipment procurement.
- Qualification scores each criterion or marks it unknown, explains the result, and lists questions. Probability of success is used only when a person entered it.
- Application workbench on the detail page: lifecycle status, requirements, checklists, documents, budgets, drafts, communications notes and follow-ups. Nothing is submitted.
- Profiles at `/opportunities/profiles` keep confirmed facts separate from estimates. Sensitive values are hidden from viewers.
- Approved material at `/opportunities/materials` can be copied into a draft. Copying never submits.
- Source registry at `/opportunities/sources`. Demo sources read offline fixtures. Live fetch stays off unless `CONNECTOR_ALLOW_NETWORK` is true.
- Research findings at `/opportunities/findings` stay pending until a member reviews them. Applying an accepted finding is a separate human action.
- CSV import for members: 256 KiB and 500 rows. A file over a cap is refused. A bad line is reported and skipped. Re-import updates the same name in this workspace.
- Tables use the `opp_` prefix and are workspace scoped. API `/api/v1/opportunities` (`opportunities:read`, `opportunities:write`). Writes require member. Every HTML POST includes a CSRF token.
- Seed rows and fixture files are fake. Their links use `https://meta.example/`.

## Next steps

- Generated create/edit/delete forms also live at `/opportunities/opportunities/`.
- Live source fetch and optional AI stay off by default.
