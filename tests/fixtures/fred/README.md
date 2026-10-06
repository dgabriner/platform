# FRED fixtures

Offline responses for `tests/test_fred.py`. They follow the documented JSON shapes of
`fred/series` and `fred/series/observations` (https://fred.stlouisfed.org/docs/api/fred/)
and were written by hand from those docs, because no FRED_API_KEY existed when they were
made. Values are illustrative, not real market data.

To replace them with real recordings once a key exists (never commit the key; the
`api_key` is not part of the saved body):

    curl -s "https://api.stlouisfed.org/fred/series?series_id=DGS10&file_type=json&api_key=$FRED_API_KEY" > series_DGS10.json
    curl -s "https://api.stlouisfed.org/fred/series/observations?series_id=DGS10&file_type=json&observation_start=2026-09-25&api_key=$FRED_API_KEY" > observations_DGS10.json

then update the expected values in the tests.
