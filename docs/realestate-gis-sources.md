# Real Estate GIS sources (investigation)

This note records authoritative public sources for a later GIS slice. The current workbench does not fetch them. Live fetch stays off unless Danny turns `CONNECTOR_ALLOW_NETWORK` on. Tests never call these services.

Land Intelligence remains a separate read-only snapshot app. Real Estate must not import `platform_app.apps.land`. If the two apps later share parcel keys or layer metadata, that belongs in a separately reviewed core contract.

## Distance labels

| Label | Meaning in this app |
|---|---|
| Straight-line distance | Haversine miles from San Francisco (`37.7749, -122.4194`) using stored latitude and longitude |
| Approximate travel time | `drive_minutes` entered by a person or import, not a routed result |
| Verified routing result | Only when a desk row stores `drive_method=verified_route` after a person records a routed time |

The workbench never treats straight-line miles as drive time.

## Sources to use later, where permitted

| Topic | Source | Notes |
|---|---|---|
| Parcel geometry and APN | County GIS / assessor portals | License and bulk download rules differ by county. Store only what the county terms allow. |
| Flood | FEMA National Flood Hazard Layer | Public flood zones. Confirm the panel date. |
| Wildfire | CAL FIRE Fire Hazard Severity Zones | State responsibility and local responsibility maps. |
| Elevation, slope, topography | USGS 3D Elevation Program | Derive slope from elevation; label as derived. |
| Soils and farmland | USDA NRCS SSURGO / Web Soil Survey | Agricultural potential stays an estimate until a person verifies it. |
| Groundwater and wells | California DWR well completion reports, basin boundaries | Owner statements about wells stay owner statements until a report is attached. |
| Roads and easements | County recorded maps, Caltrans public road layers | Access still needs a title review. |

## Out of scope for this slice

- Live GIS adapters
- Fetching listing pages
- Zillow, Redfin or MLS data
- Changing the Land snapshot contract
- Drive-time isolines from a routing engine
