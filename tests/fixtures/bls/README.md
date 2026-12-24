# BLS fixtures

Offline responses for `tests/test_bls.py`. They follow the JSON shapes in the BLS Public Data
API docs (https://www.bls.gov/developers/api_signature_v2.htm and
https://www.bls.gov/developers/api_faqs.htm) and were written by hand, because no
BLS_API_KEY existed and the box's public v1 daily threshold was already spent when they were
made. `error_daily_threshold.json` is the message the live v1 API returned then. Values are
illustrative, close to published CPI-U and average hourly earnings, not exact.

- `v1_CUUR0000SA0.json`: v1 single series, no parameters (last three years). October 2025 is
  `-` (not collected), as BLS publishes it.
- `v1_CUUR0000SA0_2025_2026.json`: v1 with startyear/endyear, including the M13 annual average.
- `v2_catalog_CUUR0000SA0.json`: v2 with `catalog=true`; `Results` as a list, as the docs show.
- `v2_CES0500000003_*.json`: three 20-year v2 windows of a series that starts in March 2006
  (the oldest window is empty with "No Data Available" messages).
- `error_*.json`: series does not exist (REQUEST_SUCCEEDED with a message), invalid series
  (REQUEST_NOT_PROCESSED with "Invalid Series"), daily threshold reached, invalid key.

To replace them with real recordings (never commit a key; `registrationkey` is not part of
the saved body):

    curl -s "https://api.bls.gov/publicAPI/v1/timeseries/data/CUUR0000SA0" > v1_CUUR0000SA0.json
    curl -s "https://api.bls.gov/publicAPI/v2/timeseries/data/CUUR0000SA0?catalog=true&registrationkey=$BLS_API_KEY" > v2_catalog_CUUR0000SA0.json

then update the expected values in the tests. The demo seed has its own copy of
`v1_CUUR0000SA0.json` in `platform_app/core/data/fixtures/bls/`; keep the two identical
(`tests/test_bls.py` checks it).

## Retail average prices for commodities

`v1_APU0000701111.json`, `v1_APU0000FS1101.json`, `v1_APU0000709112.json`,
`v1_APU0000708111.json`, `v1_APU0000715211.json`, `v1_APU0000717311.json`, and
`v1_APU000072610.json` are public v1 recordings from 2026-12-23 for flour, butter, milk,
eggs, sugar, coffee, and electricity. Tests replay them and never call BLS. The commodities
demo keeps its own copies under `platform_app/apps/commodities/fixtures/bls/`. October 2025
is `-` with the lapse-in-appropriations footnote; the connector skips that point.
