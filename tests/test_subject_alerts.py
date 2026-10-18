"""Thesis signal and task due rules: edges, dedupe, inbox links, pause and test."""
from datetime import date, datetime, timedelta

import pytest

from platform_app.apps.commodities.models.commodity import Commodity
from platform_app.apps.projects.models.project import Project
from platform_app.apps.projects.models.task import Task
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.core.alerts.subjects import evaluate_subject_rules
from platform_app.core.extensions import db
from platform_app.core.models import Notification, SubjectAlertEvent, SubjectAlertRule
from platform_app.core.testing import make_row
from platform_app.core.workspaces import ensure_default_workspace
from tests.alerts_helpers import make_rule, make_series

TODAY = date(2026, 10, 1)
NOW = datetime(2026, 10, 1, 15, 0, 0)


def _rule(**kw):
    ws = kw.pop("workspace", None) or ensure_default_workspace()
    rule = SubjectAlertRule(workspace_id=ws.id, **kw)
    db.session.add(rule)
    db.session.commit()
    return rule


def _notes(rule):
    return db.session.execute(
        db.select(Notification).join(SubjectAlertEvent, SubjectAlertEvent.id == Notification.subject_event_id)
        .where(SubjectAlertEvent.rule_id == rule.id).order_by(Notification.id)).scalars().all()


def test_thesis_signal_baselines_then_fires_once_per_change(app, db, member, viewer):
    thesis = make_row(Thesis, title="Oil", signal="bullish")
    rule = _rule(kind="thesis_signal", subject_id=thesis.id, name="Oil signal")
    out = evaluate_subject_rules(rule_ids=[rule.id], now=NOW, today=TODAY)
    assert out["baselined"] == 1 and out["fired"] == 0
    assert _notes(rule) == []
    assert db.session.get(SubjectAlertRule, rule.id).baseline == "bullish"

    thesis.signal = "bearish"
    db.session.commit()
    out = evaluate_subject_rules(rule_ids=[rule.id], now=NOW, today=TODAY)
    assert out["fired"] == 1
    notes = _notes(rule)
    assert len(notes) == 2  # member and viewer
    assert notes[0].url == f"/worlddata/theses/{thesis.id}"
    assert "bullish" in notes[0].body and "bearish" in notes[0].body
    assert notes[0].read_at is None

    out = evaluate_subject_rules(rule_ids=[rule.id], now=NOW, today=TODAY)
    assert out["fired"] == 0 and out["unchanged"] == 1
    assert len(_notes(rule)) == 2

    thesis.signal = "bullish"
    db.session.commit()
    out = evaluate_subject_rules(rule_ids=[rule.id], now=NOW, today=TODAY)
    assert out["fired"] == 1
    assert len(_notes(rule)) == 4


def test_thesis_same_transition_is_deduped_and_baseline_still_advances(app, db, member):
    thesis = make_row(Thesis, title="Rates", signal="easing")
    rule = _rule(kind="thesis_signal", subject_id=thesis.id, baseline="tight", fire_seq=0)
    assert evaluate_subject_rules(rule_ids=[rule.id], now=NOW)["fired"] == 1
    rule = db.session.get(SubjectAlertRule, rule.id)
    rule.baseline = "tight"
    rule.fire_seq = 0
    db.session.commit()
    out = evaluate_subject_rules(rule_ids=[rule.id], now=NOW)
    assert out["fired"] == 0 and out["duplicates"] == 1
    assert len(_notes(rule)) == 1
    assert db.session.get(SubjectAlertRule, rule.id).baseline == "easing"


def test_thesis_rule_ignores_another_workspace_and_a_missing_thesis(app, db, member, make_workspace):
    other = make_workspace("signal-other")
    foreign = make_row(Thesis, title="Theirs", signal="up", workspace_id=other.id)
    rule = _rule(kind="thesis_signal", subject_id=foreign.id, baseline=None)
    assert evaluate_subject_rules(rule_ids=[rule.id], now=NOW)["no_data"] == 1
    assert _notes(rule) == []
    rule.subject_id = 999999
    db.session.commit()
    assert evaluate_subject_rules(rule_ids=[rule.id], now=NOW)["no_data"] == 1


def test_paused_thesis_rule_does_not_fire(app, db, member):
    thesis = make_row(Thesis, title="Paused", signal="a")
    rule = _rule(kind="thesis_signal", subject_id=thesis.id, baseline="b", enabled=False)
    out = evaluate_subject_rules(now=NOW)
    assert out["rules"] == 0 and out["fired"] == 0
    thesis.signal = "c"
    db.session.commit()
    assert evaluate_subject_rules(now=NOW)["fired"] == 0
    assert db.session.get(SubjectAlertRule, rule.id).baseline == "b"


def test_task_due_window_edges(app, db, member):
    project = make_row(Project, name="Build")
    due_edge = make_row(Task, project_id=project.id, title="Edge", status="todo",
                        due_date=TODAY + timedelta(days=3))
    due_late = make_row(Task, project_id=project.id, title="Later", status="todo",
                        due_date=TODAY + timedelta(days=4))
    overdue = make_row(Task, project_id=project.id, title="Late", status="todo",
                       due_date=TODAY - timedelta(days=2))
    done = make_row(Task, project_id=project.id, title="Finished", status="done", due_date=TODAY)
    undated = make_row(Task, project_id=project.id, title="Someday", status="todo", due_date=None)
    rule = _rule(kind="task_due", window_days=3)
    out = evaluate_subject_rules(rule_ids=[rule.id], now=NOW, today=TODAY)
    assert out["fired"] == 2  # edge and overdue, not later, done, or undated
    urls = {n.url for n in _notes(rule)}
    assert f"/projects/{project.id}#task-{due_edge.id}" in urls
    assert f"/projects/{project.id}#task-{overdue.id}" in urls
    assert all(f"task-{due_late.id}" not in (u or "") and f"task-{done.id}" not in (u or "")
               and f"task-{undated.id}" not in (u or "") for u in urls)
    assert all("Finished" not in (n.body or "") and "Someday" not in (n.body or "") for n in _notes(rule))

    out = evaluate_subject_rules(rule_ids=[rule.id], now=NOW, today=TODAY)
    assert out["fired"] == 0 and out["duplicates"] == 2
    assert len({n.subject_event_id for n in _notes(rule)}) == 2

    due_edge.due_date = TODAY + timedelta(days=1)
    db.session.commit()
    out = evaluate_subject_rules(rule_ids=[rule.id], now=NOW, today=TODAY)
    assert out["fired"] == 1
    assert any(f"task-{due_edge.id}" in n.url and "2026-10-02" in n.body for n in _notes(rule))


def test_task_due_zero_days_is_today_or_overdue_only(app, db, member):
    project = make_row(Project, name="Today")
    make_row(Task, project_id=project.id, title="Now", status="todo", due_date=TODAY)
    make_row(Task, project_id=project.id, title="Tomorrow", status="todo",
             due_date=TODAY + timedelta(days=1))
    rule = _rule(kind="task_due", window_days=0)
    out = evaluate_subject_rules(rule_ids=[rule.id], now=NOW, today=TODAY)
    assert out["fired"] == 1
    assert len(_notes(rule)) == 1
    assert "Now" in _notes(rule)[0].body and "Tomorrow" not in _notes(rule)[0].body


def test_task_rule_can_watch_one_task(app, db, member):
    project = make_row(Project, name="One")
    watched = make_row(Task, project_id=project.id, title="Watched", status="todo", due_date=TODAY)
    make_row(Task, project_id=project.id, title="Other", status="todo", due_date=TODAY)
    rule = _rule(kind="task_due", window_days=1, subject_id=watched.id)
    assert evaluate_subject_rules(rule_ids=[rule.id], now=NOW, today=TODAY)["fired"] == 1
    bodies = [n.body for n in _notes(rule)]
    assert len(bodies) == 1 and "Watched" in bodies[0] and "Other" not in bodies[0]


def test_task_rule_ignores_other_workspace(app, db, member, make_workspace):
    other = make_workspace("tasks-other")
    project = make_row(Project, name="Theirs", workspace_id=other.id)
    task = make_row(Task, project_id=project.id, title="Foreign", status="todo", due_date=TODAY,
                    workspace_id=other.id)
    rule = _rule(kind="task_due", window_days=5, subject_id=task.id)
    assert evaluate_subject_rules(rule_ids=[rule.id], now=NOW, today=TODAY)["no_data"] == 1
    assert _notes(rule) == []


def test_series_alert_links_to_the_commodity(app, db, member):
    series = make_series(points=[(0, 12.0)])
    commodity = make_row(Commodity, name="Wheat", series_id=series.id)
    make_rule(series, "above", 10)
    from platform_app.core.alerts import evaluate_alerts
    assert evaluate_alerts(now=NOW)["fired"] == 1
    note = db.session.execute(db.select(Notification).filter_by(user_id=member.id)).scalar_one()
    assert note.url == f"/commodities/{commodity.id}"


def test_inbox_refuses_a_non_http_url(client, login, member, db):
    ws = ensure_default_workspace()
    db.session.add(Notification(workspace_id=ws.id, user_id=member.id, kind="alert", title="Bad link",
                                body="nope", url="javascript:alert(1)"))
    db.session.commit()
    login(member)
    html = client.get("/notifications/").get_data(as_text=True)
    assert "Bad link" in html and 'href="javascript:' not in html


def test_page_creates_pauses_and_tests_a_task_rule(client, login, member, db):
    project = make_row(Project, name="Page")
    from platform_app.core.utils import display_today
    make_row(Task, project_id=project.id, title="Pour", status="todo", due_date=display_today())
    login(member)
    r = client.post("/alerts/", data={"name": "Due soon", "kind": "task_due", "window_days": "0", "task_id": ""})
    assert r.status_code == 302
    rule = db.session.execute(db.select(SubjectAlertRule)).scalar_one()
    assert rule.kind == "task_due" and rule.window_days == 0 and rule.enabled is True
    html = client.get("/alerts/").get_data(as_text=True)
    assert 'data-family="subject"' in html and "any open task due within 0 days" in html
    assert client.post(f"/alerts/subject/{rule.id}/test").status_code == 302
    assert db.session.execute(db.select(SubjectAlertEvent).filter_by(rule_id=rule.id)).scalar_one()
    assert client.post(f"/alerts/subject/{rule.id}/toggle").status_code == 302
    assert db.session.get(SubjectAlertRule, rule.id).enabled is False
    client.post("/alerts/", data={"kind": "task_due", "window_days": "-1"})
    assert db.session.execute(db.select(db.func.count()).select_from(SubjectAlertRule)).scalar() == 1


def test_daily_evaluation_enqueues_once(app, db):
    from platform_app.core.alerts.evaluator import enqueue_daily_alerts
    first = enqueue_daily_alerts()
    second = enqueue_daily_alerts()
    assert first.id == second.id and first.name == "evaluate_alerts" and first.payload["trigger"] == "nightly"


# --- PR #12 review fixes --------------------------------------------------------------------
def test_series_alert_links_to_the_holding_detail_route(app, db, member):
    from flask import url_for

    from platform_app.apps.portfolio.alerts import series_url
    from platform_app.apps.portfolio.models.holding import Holding
    series = make_series(external_id="HOLD-1", points=[(0, 12.0)])
    holding = make_row(Holding, symbol="WHT", quantity=1, series_id=series.id)
    ws = ensure_default_workspace()
    path = series_url(ws.id, series.id)
    with app.test_request_context():
        assert path == url_for("portfolio.detail", item_id=holding.id)
    assert path == f"/portfolio/holdings/{holding.id}"
    assert series_url(ws.id, series.id + 999) is None


def test_holding_alert_link_opens_the_holding(client, login, member, db):
    from platform_app.apps.portfolio.models.holding import Holding
    series = make_series(external_id="HOLD-2", points=[(0, 12.0)])
    holding = make_row(Holding, symbol="OAT", quantity=2, series_id=series.id)
    make_rule(series, "above", 10)
    from platform_app.core.alerts import evaluate_alerts
    assert evaluate_alerts(now=NOW)["fired"] == 1
    note = db.session.execute(db.select(Notification).filter_by(user_id=member.id)).scalar_one()
    assert note.url == f"/portfolio/holdings/{holding.id}"
    login(member)
    assert client.get(note.url).status_code == 200


def test_paused_rule_test_says_paused_and_does_not_fire(client, login, member, db):
    project = make_row(Project, name="Paused")
    from platform_app.core.utils import display_today
    make_row(Task, project_id=project.id, title="Bake", status="todo", due_date=display_today())
    rule = _rule(kind="task_due", window_days=3, enabled=False)
    series_rule = make_rule(make_series(external_id="P-1", points=[(0, 99.0)]), "above", 10, enabled=False)
    login(member)
    for url in (f"/alerts/subject/{rule.id}/test", f"/alerts/{series_rule.id}/test"):
        html = client.post(url, follow_redirects=True).get_data(as_text=True)
        assert "this rule is paused" in html and "condition is not met" not in html
    assert _notes(rule) == []
    assert db.session.execute(db.select(db.func.count()).select_from(Notification)).scalar() == 0


@pytest.mark.parametrize("raw", ["99999999999999999999", "2147483648", "0", "-3", "1.5", "nan", "1e3"])
def test_out_of_range_ids_are_form_errors(client, login, member, db, raw):
    login(member)
    for data in ({"kind": "thesis_signal", "thesis_id": raw},
                 {"kind": "task_due", "window_days": "3", "task_id": raw}):
        r = client.post("/alerts/", data=data)
        assert r.status_code == 302, (data, r.status_code)
    assert db.session.execute(db.select(db.func.count()).select_from(SubjectAlertRule)).scalar() == 0


def test_task_due_today_is_the_display_tz_day(app, db, member):
    """At 03:00 UTC on Oct 2 it is still Oct 1 in Los Angeles: a task due Oct 1 is due today
    with a 0 day window, and a task due Oct 2 is not yet in it."""
    app.config["DISPLAY_TZ"] = "America/Los_Angeles"
    project = make_row(Project, name="TZ")
    make_row(Task, project_id=project.id, title="Oct 1", status="todo", due_date=date(2026, 10, 1))
    make_row(Task, project_id=project.id, title="Oct 2", status="todo", due_date=date(2026, 10, 2))
    rule = _rule(kind="task_due", window_days=0)
    out = evaluate_subject_rules(rule_ids=[rule.id], now=datetime(2026, 10, 2, 3, 0, 0))
    assert out["fired"] == 1
    assert [n.title for n in _notes(rule)] == ["Alert: Oct 1 is due 2026-10-01"]


def test_alert_posts_refuse_a_missing_csrf_token(app, client, login, member, db):
    login(member)
    rule = _rule(kind="task_due", window_days=3)
    series_rule = make_rule(make_series(external_id="C-1", points=[(0, 1.0)]), "above", 10)
    app.config["CSRF_ENABLED"] = True
    posts = [
        ("/alerts/", {"kind": "task_due", "window_days": "1"}),
        (f"/alerts/subject/{rule.id}/edit", {"window_days": "9"}),
        (f"/alerts/subject/{rule.id}/toggle", {}),
        (f"/alerts/subject/{rule.id}/test", {}),
        (f"/alerts/subject/{rule.id}/delete", {}),
        (f"/alerts/{series_rule.id}/test", {}),
        (f"/alerts/{series_rule.id}/toggle", {}),
    ]
    for url, data in posts:
        assert client.post(url, data=data).status_code == 400, url
        assert client.post(url, data={**data, "csrf_token": "forged"}).status_code == 400, url
    fresh = db.session.get(SubjectAlertRule, rule.id)
    assert fresh is not None and fresh.enabled is True and fresh.window_days == 3
    assert db.session.execute(db.select(db.func.count()).select_from(SubjectAlertRule)).scalar() == 1
    assert db.session.execute(db.select(db.func.count()).select_from(SubjectAlertEvent)).scalar() == 0
