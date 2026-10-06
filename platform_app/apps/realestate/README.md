# Real Estate Watch (`realestate`)

Watch and plan land and property. Workspace-scoped shortlist with price, acreage and location
as plain columns. PostGIS parcels come later.

## What is here

| Piece | Where |
|---|---|
| Home page | `/realestate/` |
| Table | `re_properties` plus deal fields (`down_payment_pct`, `loan_rate_pct`, `loan_term_years`) |
| Deal calculator | Price per acre, estimated monthly payment, comparison to shortlist median $/acre, sorted by best value |
| API | `/api/v1/properties` |
| Seed | three fake parcels with deal terms; one marked passed |
| Migration | `0013_re_properties`, `0020_p25_first_feat` |

## First feature (P2.5)

Per-property deal calculator: price per acre, estimated monthly payment from down payment %,
rate and term (defaults 20% / 6.5% / 30y when unset), and percent vs the shortlist median
price per acre. Active shortlist rows (not `passed`) sort by lowest $/acre first.

## Next steps

PostGIS parcels, overlays, listing sync.
