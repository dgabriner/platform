# Spec: commodity data accuracy, units, and lineage

- **Requested by:** Danny
- **Owner (builder):** cloud agent
- **App:** commodities
- **Risk tier:** T2
- **Date:** 2026-12-23

## Outcome

Every commodities price on the dashboard shows its basis (example, retail, wholesale, futures, farm, proxy, supplier), unit, currency, frequency, source, as-of date, and a reliability note. A Pink Sheet stand-in is never shown as the input's own price.

## Scope

- In: lineage fields, unit conversion helpers, authentic BLS retail definitions, recorded BLS fixtures, dashboard freshness and reliability, source evaluation notes.
- Out: turning live fetch on, new paid connectors, EIA diesel refresh (needs `EIA_API_KEY`), inventing yeast or salt series ids.

## Acceptance

1. Given a placeholder catalog name, when the detail or dashboard row is rendered, then the page says the Pink Sheet key is a stand-in and does not call that number the input's price.
2. Given two prices in lb and kg, when they are normalized to USD/lb, then the kg price uses 0.45359237 kg per lb and the formula is stored on the result.
3. Given a dozen-egg price, when a pound conversion is requested, then the helper refuses unless an explicit egg-weight assumption is supplied.
4. Given recorded BLS fixtures, when demo seed runs, then flour, butter, milk, eggs, retail sugar, retail coffee, and electricity series exist with observations and an example or recorded badge. Tests never call BLS.
5. Non-finite user numbers are refused with `parse_finite()`.

## Data sources

See `docs/commodities-sources.md`.
