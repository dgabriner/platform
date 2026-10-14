# Opportunities

Track grants, loans, business leads and land leads alongside Real Estate Watch.

## What is here

- Home page: `/opportunities/` (signed-in viewers and up). Nav entry "Opportunities", next to Real Estate.
- Deadlines in the next 30 days (today through day 30, inclusive), and rows grouped by type (grant, loan, business, land).
- Each row has a type, a source URL (stored, never fetched), an amount range, a deadline, a status (new, researching, applying, passed, won), notes, and an owner area (SF/LV, SF State, Farm, Personal).
- CSV import for members: 256 KiB and 500 rows. A file over a cap is refused. A bad line is reported and skipped. Re-import updates the same name in this workspace.
- Dashboard card from `home_summary`: upcoming count and totals by type.
- Table `opp_opportunities`, workspace scoped. API `/api/v1/opportunities` (`opportunities:read`, `opportunities:write`). Writes require member. Every HTML POST includes a CSRF token.
- Seed rows and the sample CSV are fixtures. Their links use `https://meta.example/` and their notes say `meta.example`.

## Next steps

- Generated create/edit/delete forms also live at `/opportunities/opportunities/`.
