# C7 tracker sheet fixture (fake data)

Two CSV exports of a made-up "master tracker" sheet, a few weeks apart. Every name, place, APN,
phone and link is fake. The column names follow a typical tracker (ID, Property, Asking Price,
Acres, Status, Listing Status, Lat, Lon, Link, Notes, Updated) plus two the import ignores
(Price/Acre, which the app computes, and Agent Phone, which is not stored).

Watch area used by the tests: "Example 3 hour ring from SF (fake)", center 37.7749, -122.4194
(San Francisco), radius 150 miles, max price $500,000, min 5 acres.

Hand-checked haversine distances from the center (R = 3,958.7613 mi; 1 degree of latitude is
69.09 mi; SF to Sacramento 38.5816, -121.4944 is 75.0 mi):

| Row | Lat, lon | Miles | Price | Acres | In area? |
|---|---|---|---|---|---|
| R-001 | 38.40, -122.70 | 45.8 | $480,000 then $455,000 | 20 | yes (both prices) |
| R-002 | 38.95, -121.10 | 108.2 | $210,000 | 10 | yes |
| R-003 | 41.50, -122.30 | 257.5 | $350,000 | 40 | no (too far) |
| R-004 | 37.00, -121.50 | 73.6 | v1 "call" (line error), v2 $150,000 | 2 | no (under 5 acres) |
| R-005 | 38.50, -122.00 | 55.0 | $300,000 | 12 | yes (new in v2) |
| R-006 | 40.80, -122.10 | 209.7 | $190,000 | 15 | no (too far) |

Expected with the area created first:

* v1 import: 3 created, 1 line error (R-004 price "call", line 5), 2 alerts (area_match R-001
  and R-002). R-003's notes cell starts with "=", so it is stored with a leading quote.
* v2 import: 3 created (R-004, R-005, R-006), 1 updated (R-001), 2 unchanged, 3 alerts:
  R-001 price drop $480,000 to $455,000 (-5.2%, $22,750/acre), R-001 listing status active to
  pending, and area_match R-005.
* v2 again: 0 created, 0 updated, 6 unchanged, 0 alerts.
