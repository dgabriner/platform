# Commodity source evaluation

Prices are not interchangeable. A Pink Sheet wheat futures-style export price, a BLS retail average, a USDA farm price, an EIA retail diesel price, and a supplier invoice answer different questions. The Commodities pages keep the basis on the row.

Live fetch stays off unless Danny sets `CONNECTOR_ALLOW_NETWORK=true`. Tests replay fixtures only.

## Already wired

| Input | Preferred source now | Basis | Frequency | Notes |
|---|---|---|---|---|
| Wheat, corn, rice, soy, oils, sugar world, cocoa, coffee arabica, cotton | World Bank Pink Sheet | wholesale / international benchmark | monthly | Keyless. Already in `pinksheet.SERIES`. |
| US natural gas, Brent, WTI | Pink Sheet; FRED daily when a key exists | wholesale spot | monthly or daily | FRED needs `FRED_API_KEY`. |
| Fertilizers DAP, urea, TSP, potassium chloride | Pink Sheet | wholesale | monthly | Real Pink Sheet columns. Not table salt. |
| Corn farm price | USDA NASS price received | farm | monthly | Needs `USDA_NASS_API_KEY`. Query already in starter data. |
| Gasoline retail | EIA `PET.EMM_EPM0_PTE_NUS_DPG.W` | retail | weekly | Needs `EIA_API_KEY`. |

## Authentic replacements for former stand-ins

These BLS average-price ids come from the published CPI average-price catalog (`download.bls.gov/pub/time.series/ap/ap.series`). They are **retail city averages**, not bakery wholesale invoices.

| Input | Series | Unit | Basis |
|---|---|---|---|
| Flour, white, all purpose | `APU0000701111` | USD/lb | retail |
| Butter, stick | `APU0000FS1101` | USD/lb | retail |
| Milk, fresh, whole | `APU0000709112` | USD/gal | retail |
| Eggs, grade A, large | `APU0000708111` | USD/dozen | retail |
| Sugar, white | `APU0000715211` | USD/lb | retail |
| Coffee, ground roast | `APU0000717311` | USD/lb | retail |
| Electricity | `APU000072610` | USD/kWh | retail |

Recorded v1 fixtures live in `tests/fixtures/bls/` and `platform_app/apps/commodities/fixtures/bls/`. The public v1 window in those files is the last three years, including a missing October 2025 point.

## Still not authentic

| Input | Why the old Pink Sheet key was wrong | Next honest source |
|---|---|---|
| Flour | Wheat is an input to flour, not flour. | BLS retail flour above, plus supplier quotes for bakery flour. |
| Butter, milk, eggs | Palm oil, soybean oil, and soybeans are not dairy or eggs. | BLS retail series above. USDA dairy reports need a later connector. |
| Diesel | `DIESEL_US` is fixture-only and absent from the live Pink Sheet workbook. | EIA weekly US No 2 diesel retail `PET.EMD_EPD2D_PTE_NUS_DPG.W` (retail, not wholesale rack). |
| Lumber | Iron ore is unrelated. | PPI lumber needs a verified BLS id and fixture before it is wired. |
| Yeast, salt | Maize and potassium chloride are unrelated. | No free official series is wired. Use supplier quotes. |
| Cooking oils, wholesale | Pink Sheet palm, soybean, and rapeseed oils are wholesale benchmarks. | Keep them labeled wholesale. Retail oil needs its own series. |

## Unit and currency rules

- Stored observations keep the source unit.
- Display conversion uses the factors in `platform_app/apps/commodities/units.py`.
- Currency conversion is not applied. Non-USD quotes stay in their currency and are excluded from USD comparisons.
- Bushel conversions use standard US weights (wheat and soy 60 lb, corn 56 lb) and say so.
- Milk gallons and egg dozens do not convert to pounds unless the user supplies a density or egg weight.
