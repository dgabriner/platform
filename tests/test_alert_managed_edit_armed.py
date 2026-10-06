"""P3.2: editing a managed rule's threshold, kind or series uses initial_armed like create:
a condition that already holds after the edit starts disarmed (no fire); one that does not
hold starts armed. A name-only change leaves armed as it was."""
import pytest

from platform_app.core.alerts import evaluate_alerts
from platform_app.core.alerts.managed import sync_managed_rule
from platform_app.core.models import AlertRule
from platform_app.core.workspaces import ensure_default_workspace
from tests.alerts_helpers import add_points, events_of, make_series

REF = "someapp:1:x"


def _sync(db, series, kind, threshold, name="t"):
    with db.engine.begin() as conn:
        result = sync_managed_rule(conn, managed_by="someapp", managed_ref=REF,
                                   workspace_id=ensure_default_workspace().id, series_id=series.id, kind=kind,
                                   threshold=threshold, name=name)
    db.session.expire_all()
    return result, db.session.execute(db.select(AlertRule).filter_by(managed_ref=REF)).scalar_one()


@pytest.mark.parametrize("kind,new_threshold,armed", [
    ("above", 10, False), ("above", 12, True), ("below", 12, False), ("below", 10, True)])
def test_threshold_edit_arms_like_create(app, db, kind, new_threshold, armed):
    s = make_series(points=[(0, 11.0)])                    # latest 11
    start = 50 if kind == "above" else 1                   # starts not crossed: armed
    assert _sync(db, s, kind, start)[1].armed is True
    result, rule = _sync(db, s, kind, new_threshold)
    assert result == "updated" and rule.armed is armed
    assert evaluate_alerts()["fired"] == 0 and events_of(rule) == []


def test_kind_and_series_edits_arm_like_create(app, db):
    s = make_series("S", points=[(0, 11.0)])
    other = make_series("O", points=[(0, 3.0)])
    assert _sync(db, s, "above", 12)[1].armed is True
    assert _sync(db, s, "below", 12)[1].armed is False        # kind change: 11 <= 12 holds
    assert _sync(db, other, "below", 12)[1].armed is False    # series change: 3 <= 12 holds
    assert _sync(db, other, "above", 12)[1].armed is True     # 3 >= 12 does not hold
    assert evaluate_alerts()["fired"] == 0


def test_edit_while_firing_to_another_crossed_value_stays_quiet(app, db):
    s = make_series(points=[(0, 9.0)])
    _sync(db, s, "above", 10)
    add_points(s, [(1, 11.0)])
    assert evaluate_alerts()["fired"] == 1                    # fired and disarmed
    add_points(s, [(2, 12.0)])
    _, rule = _sync(db, s, "above", 11.5)                     # still crossed after the edit
    assert rule.armed is False
    assert evaluate_alerts()["fired"] == 0 and len(events_of(rule)) == 1
    _, rule = _sync(db, s, "above", 20)                       # not crossed: armed, fires on a cross
    assert rule.armed is True
    add_points(s, [(3, 21.0)])
    assert evaluate_alerts()["fired"] == 1


def test_name_only_change_keeps_armed(app, db):
    s = make_series(points=[(0, 11.0)])
    assert _sync(db, s, "above", 50)[1].armed is True
    add_points(s, [(1, 60.0)])
    evaluate_alerts()                                         # fires, disarmed
    result, rule = _sync(db, s, "above", 50, name="renamed")
    assert result == "updated" and rule.armed is False and rule.name == "renamed"
