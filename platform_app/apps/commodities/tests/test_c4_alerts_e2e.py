"""C4 acceptance: five commodities, fixture refresh -> evaluate -> one event + inbox each."""
import os

import pytest

from platform_app.apps.commodities.models.commodity import Commodity
from platform_app.apps.commodities.sources import ensure_catalog_series
from platform_app.core.alerts import evaluate_alerts
from platform_app.core.connectors.testing import FakeTransport
from platform_app.core.data.summary import latest_value
from platform_app.core.data.refresh import refresh_series
from platform_app.core.extensions import db
from platform_app.core.models import AlertEvent, Notification, Series
from platform_app.core.testing import make_row
from platform_app.core.workspaces import ensure_default_workspace

FIX = os.path.normpath(os.path.join(
    os.path.dirname(__file__), "..", "..", "..", "..", "tests", "fixtures",
    "pinksheet", "monthly_sample.xlsx"))
PATH = "/en/doc/pinksheet/CMO-Historical-Data-Monthly.xlsx"
URL = f"https://thedocs.worldbank.org{PATH}"

# Five distinct Pink Sheet series for the E2E path
FIVE = (
    ("Wheat E2E", "grains", "bu", "WHEAT_US_HRW"),
    ("Corn E2E", "grains", "bu", "MAIZE"),
    ("Gas E2E", "energy", "mmbtu", "NGAS_US"),
    ("Cocoa E2E", "sweeteners", "ton", "COCOA"),
    ("Copper E2E", "metals", "lb", "COPPER"),
)


@pytest.fixture()
def pink_transport(app):
    t = FakeTransport()
    app.extensions["connector_transport"] = t
    app.extensions["connector_sleep"] = t.sleep
    app.config["PINKSHEET_WORKBOOK_URL"] = URL
    with open(FIX, "rb") as fh:
        body = fh.read()
    t.add(PATH, body=body,
          headers={"content-type": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"})
    return t


def test_five_commodities_alerts_end_to_end(app, db, pink_transport, make_user):
    ws = ensure_default_workspace()
    user = make_user("c4-alerts@test.local", "member", workspace=ws)
    ensure_catalog_series(with_schedules=False, commit=True)

    commodities = []
    for name, category, unit, ext in FIVE:
        s = db.session.execute(db.select(Series).filter_by(source="pinksheet", external_id=ext)).scalar()
        assert s is not None
        run = refresh_series(s, trigger="c4-alert", full=True)
        assert run.status == "ok" and run.rows_upserted >= 24
        latest = latest_value(s.id)
        assert latest is not None
        # Threshold just under latest so alert_above fires once
        threshold = float(latest) - 0.01
        c = make_row(Commodity, workspace_id=ws.id, name=name, category=category, unit=unit,
                     series_id=s.id, series_source="pinksheet", series_key=ext,
                     watching=True, alert_above=threshold, alert_below=None)
        commodities.append((c, s))

    # Fresh evaluate: managed rules start armed only if condition not already met (P3.1).
    # After refresh the condition IS met, so initial_armed may be False. Arm them for E2E.
    from platform_app.core.models import AlertRule
    rules = db.session.execute(
        db.select(AlertRule).where(AlertRule.workspace_id == ws.id, AlertRule.enabled.is_(True))
    ).scalars().all()
    assert len(rules) >= 5
    for r in rules:
        if r.series_id in {s.id for _, s in commodities}:
            r.armed = True
    db.session.commit()

    out = evaluate_alerts(series_ids=[s.id for _, s in commodities])
    assert out["fired"] == 5, out

    for c, s in commodities:
        events = db.session.execute(db.select(AlertEvent).filter_by(
            workspace_id=ws.id, series_id=s.id)).scalars().all()
        assert len(events) == 1, (c.name, len(events))
        notes = db.session.execute(db.select(Notification).filter_by(
            workspace_id=ws.id, alert_event_id=events[0].id)).scalars().all()
        assert len(notes) >= 1
        assert all(n.workspace_id == ws.id for n in notes)
        assert any(n.user_id == user.id for n in notes)

    # Second evaluate does not duplicate
    out2 = evaluate_alerts(series_ids=[s.id for _, s in commodities])
    assert out2["fired"] == 0
    for c, s in commodities:
        n = db.session.execute(db.select(db.func.count(AlertEvent.id)).filter_by(
            workspace_id=ws.id, series_id=s.id)).scalar()
        assert n == 1
