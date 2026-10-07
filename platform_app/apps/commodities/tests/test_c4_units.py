"""C4 units: catalog units match the Pink Sheet series and thresholds bracket fixture values,
so seeded managed alerts do not fire on the first evaluation. Offline."""
import os

import pytest

from platform_app.apps.commodities.models.commodity import Commodity
from platform_app.apps.commodities.sources import CATALOG, ensure_catalog_series
from platform_app.core.connectors.pinksheet import SERIES, parse_monthly_workbook
from platform_app.core.workspaces import ensure_default_workspace

FIX = os.path.normpath(os.path.join(os.path.dirname(__file__), "..", "..", "..", "..",
                                    "tests", "fixtures", "pinksheet", "monthly_sample.xlsx"))


def test_pink_sheet_units_follow_the_workbook():
    assert SERIES["COCOA"]["units"] == "USD/kg"
    assert SERIES["IRON_ORE"]["units"] == "USD/dmtu"
    assert SERIES["COPPER"]["units"] == "USD/mt"


@pytest.mark.parametrize("row", CATALOG, ids=[r[0] for r in CATALOG])
def test_catalog_unit_and_thresholds_match_the_series(row):
    name, _cat, unit, source, ext, above, below, _w = row
    assert source == "pinksheet"
    assert SERIES[ext]["units"] == f"USD/{unit}", name
    with open(FIX, "rb") as fh:
        latest = parse_monthly_workbook(fh.read())[ext][-1].value
    assert below < latest < above, (name, below, latest, above)   # neither side fires at once


def test_seed_aligns_unit_and_thresholds_only_for_rows_without_a_series(app, db):
    from platform_app.apps.commodities import seed
    seed()
    db.session.commit()
    ws = ensure_default_workspace()
    rows = {c.name: c for c in db.session.execute(db.select(Commodity).filter_by(workspace_id=ws.id)).scalars()}
    copper = rows["Example Copper (fake)"]
    assert (copper.unit, copper.alert_above, copper.alert_below) == ("mt", 11000.0, 7500.0)
    assert (copper.series_source, copper.series_key, copper.series_id) == ("pinksheet", "COPPER", None)
    cocoa = rows["Example Cocoa (fake)"]          # charted on the fake series: its own scale stays
    assert cocoa.series_id is not None and (cocoa.unit, cocoa.alert_above) == ("ton", 4000.0)
    assert cocoa.series_key == "COCOA"


def test_catalog_series_get_pink_sheet_units_after_refresh(app, db):
    from platform_app.core.connectors.testing import FakeTransport
    from platform_app.core.data.refresh import refresh_series
    path = "/en/doc/pinksheet/CMO-Historical-Data-Monthly.xlsx"
    t = FakeTransport()
    with open(FIX, "rb") as fh:
        t.add(path, body=fh.read())
    app.extensions["connector_transport"] = t
    app.config["PINKSHEET_WORKBOOK_URL"] = f"https://thedocs.worldbank.org{path}"
    by_key = {s.external_id: s for s in ensure_catalog_series(with_schedules=False, commit=True)}
    for ext in ("COCOA", "IRON_ORE", "COPPER"):
        assert refresh_series(by_key[ext], trigger="test").status == "ok"
        assert by_key[ext].units == SERIES[ext]["units"]
