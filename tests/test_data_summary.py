"""series_price_summary: fake observations only, no network."""
from datetime import date, timedelta

from platform_app.core.data.observations import upsert_observations
from platform_app.core.data.summary import latest_value, series_price_summary
from platform_app.core.extensions import db
from platform_app.core.models import Series


def test_series_price_summary_changes_and_range(app, db):
    today = date(2026, 10, 5)
    s = Series(source="fake", external_id="FAKE-SUMMARY", title="Summary (fake)", units="usd")
    db.session.add(s)
    db.session.commit()
    points = [
        (today - timedelta(days=400), 100.0),
        (today - timedelta(days=40), 110.0),
        (today - timedelta(days=10), 120.0),
        (today - timedelta(days=3), 125.0),
        (today, 130.0),
    ]
    upsert_observations(s.id, points, commit=True)
    summary = series_price_summary(s.id, today=today)
    assert summary["latest"] == 130.0
    assert summary["min"] == 100.0 and summary["max"] == 130.0
    # 1w lookback lands on the day-10 point (120); 1m on day-40 (110); 1y on day-400 (100)
    assert summary["change_1w_pct"] == round((130 - 120) / 120 * 100, 2)
    assert summary["change_1m_pct"] == round((130 - 110) / 110 * 100, 2)
    assert summary["change_1y_pct"] == round((130 - 100) / 100 * 100, 2)
    assert latest_value(s.id) == 130.0


def test_series_price_summary_empty(app, db):
    s = Series(source="fake", external_id="FAKE-EMPTY", title="Empty (fake)", units="usd")
    db.session.add(s)
    db.session.commit()
    assert series_price_summary(s.id) is None
    assert latest_value(s.id) is None
