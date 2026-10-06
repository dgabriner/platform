# Real Estate Watch (`realestate`)

Watch and plan land and property. Workspace-scoped shortlist with price, acreage and location
as plain columns. PostGIS parcels come later.

## What is here

| Piece | Where |
|---|---|
| Home page | `/realestate/` |
| Detail page (P4.4) | `/realestate/<id>` and `/api/v1/properties/<id>/detail`: fields, deal calculator, map pin, shortlist status, notes |
| Table | `re_properties` plus deal fields (`down_payment_pct`, `loan_rate_pct`, `loan_term_years`) |
| Deal calculator | Price per acre, estimated monthly payment, comparison to shortlist median $/acre, sorted by best value |
| API | `/api/v1/properties` |
| Seed | three fake parcels with deal terms; one marked passed |
| Migration | `0013_re_properties`, `0020_p25_first_feat` |

## First feature (P2.5)

Per-property deal calculator: price per acre, estimated monthly payment from down payment %,
rate and term (defaults 20% / 6.5% / 30y when unset), and percent vs the shortlist median
price per acre. Active shortlist rows (not `passed`) sort by lowest $/acre first.

## Property detail (P4.4)

Each property name on the home page links to `/realestate/<id>`. The page and
`GET /api/v1/properties/<id>/detail` (viewer, token scope `properties:read`) show:

- property fields (address, county, state, price, acreage, coordinates, listing URL);
- deal calculator metrics (price per acre, vs shortlist median, down/rate/term, estimated
  monthly payment) using the same defaults as the home page;
- shortlist status (`passed` is off the shortlist; others are on it);
- a MapLibre pin when latitude and longitude are set (same `property_map` macro and
  localhost-safe empty style as the list page);
- notes from the property row.

Another workspace's property is 404. With the app switched off both routes are 404. No
migration and no change under `platform_app/core/`.

## Next steps

PostGIS parcels, overlays, listing sync.
