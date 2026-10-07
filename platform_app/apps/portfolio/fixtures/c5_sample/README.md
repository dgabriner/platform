# C5 sample portfolio (hand-checked)

Made-up tickers and prices (AAA, BBB, CCC). Not real data, not advice. Used by
`tests/test_c5_returns_acceptance.py`, which imports `transactions.csv`, loads `prices.csv`
as stored observations, computes returns as of **2025-12-31** and compares them with
`expected_returns.csv` (percent to 2 decimals, dollars to the cent).

Everything below was worked out by hand from the two CSVs, not by running the app code.

## Prices used

| Date | AAA | BBB | CCC |
|---|---|---|---|
| 2025-01-02 (D0) | 100 | 50 | 20 |
| 2025-04-01 (D1) | 110 | 49 | 25 |
| 2025-07-01 (D2) | 120 | 51 | 22 |
| 2025-10-01 (D3) | 115 | 52 | 24 |
| 2025-12-31 (end) | 130 | 53 (from 2025-12-30, last close on or before) | 30 |

`prices.csv` also has AAA 999 on 2026-01-05, after the end date; it must be ignored.

## Days to the end date (2025 is not a leap year)

Day of year: Jan 2 = 2, Apr 1 = 31+28+31+1 = 91, Jul 1 = 181+1 = 182, Oct 1 = 273+1 = 274,
Dec 31 = 365. So D0 to end = 363 days, D1 = 274, D2 = 183, D3 = 91.

## Shares and cash

* AAA: buy 10 at 100 (1000), buy 5 at 110 (550), sell 3 at 120 (360), fee 5. Shares 12.
* BBB: buy 20 at 50 (1000), dividends 10 + 12 = 22, sell 5 at 52 (260). Shares 15.
* CCC: buy 50 at 22 (1100). Shares 50.

Market value at end: AAA 12 x 130 = 1560, BBB 15 x 53 = 795, CCC 50 x 30 = 1500, total 3855.

## Simple return = gain / bought

gain = market value + proceeds + dividends - bought - fees.

* AAA: 1560 + 360 - 1550 - 5 = 365; 365 / 1550 = 23.548% -> **23.55**
* BBB: 795 + 260 + 22 - 1000 = 77; 77 / 1000 = **7.70**
* CCC: 1500 - 1100 = 400; 400 / 1100 = 36.364% -> **36.36**
* Portfolio: 3855 + 620 + 22 - 3650 - 5 = 842 (= 365 + 77 + 400); 842 / 3650 = 23.068% -> **23.07**

## Time-weighted return

Factor per sub-period = (value before the day's trades + dividends - fees that day) / value
right after the previous transaction day's trades.

* AAA: D1 1100/1000 = 1.1; D2 (15 x 120) / (15 x 110) = 1800/1650; D3 (12 x 115 - 5) / (12 x 120)
  = 1375/1440; end 1560/1380. Product = 1.1 x 1800/1650 = 1.2; 1.2 x 1375/1440 = 1650/1440;
  x 1560/1380 = 2,574,000 / 1,987,200 = 1.295290 -> **29.53**
* BBB: D1 (980 + 10)/1000 = 0.99; D3 (20 x 52 + 12)/980 = 1052/980; end 795/(15 x 52) = 795/780.
  Product = 0.99 x 1052 x 795 / (980 x 780) = 827,976.6 / 764,400 = 1.083172 -> **8.32**
* CCC: 1500/1100 -> **36.36**
* Portfolio values: after D0 = 1000 + 1000 = 2000. D1 before = 1100 + 980 = 2080, +10 dividend,
  factor 2090/2000; after = 1650 + 980 = 2630. D2 before = 1800 + 1020 = 2820, factor 2820/2630;
  after = 1440 + 1020 + 1100 = 3560. D3 before = 1380 + 1040 + 1200 = 3620, +12 - 5 = 3627,
  factor 3627/3560; after = 1380 + 780 + 1200 = 3360. End 3855, factor 3855/3360.
  Product = 1.045 x 1.072243 x 1.018820 x 1.147321 = 1.309762 -> **30.98**

## Money-weighted return (Modified Dietz)

gain / sum(w x CF), CF = +buy cost or -sale proceeds, w = days to end / days in the period.

* AAA (period 363 days from D0): 1000 + 550 x 274/363 - 360 x 183/363 = 1000 + 84,820/363
  = 1233.664; 365 / 1233.664 = 0.295867 -> **29.59**
* BBB: 1000 - 260 x 91/363 = 1000 - 23,660/363 = 934.821; 77 / 934.821 = 0.082369 -> **8.24**
* CCC (period starts at its first buy, D2, so its weight is 1): 400 / 1100 -> **36.36**
* Portfolio: 2000 + (550 x 274 + (1100 - 360) x 183 - 260 x 91) / 363 = 2000 + 262,460/363
  = 2723.030; 842 / 2723.030 = 0.309214 -> **30.92**
