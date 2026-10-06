"""/admin data views: owner-only, connector status, add series, refresh action, delete."""
import re

from platform_app.core.data import upsert_observations
from platform_app.core.data.refresh import add_series, refresh_series
from platform_app.core.models import Job, Observation, Series
from tests.data_helpers import offline_fred

VIEWS = ("/admin/admin_connectors/", "/admin/admin_series/", "/admin/admin_series_schedules/",
         "/admin/admin_observations/", "/admin/admin_ingest_runs/")


def _csrf(page):
    return re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', page).group(1)


def test_data_views_are_owner_only(client, login, admin_user):
    for url in VIEWS:
        assert client.get(url).status_code == 302  # to login
    login(admin_user)  # admin of default, not owner
    for url in VIEWS:
        assert client.get(url).status_code == 403


def test_owner_sees_views_and_connector_status(app, client, login, owner, db):
    s, _, _ = add_series("fred", "DGS10", fetch_metadata=False)
    refresh_series(s)  # not configured
    login(owner)
    for url in VIEWS:
        assert client.get(url).status_code == 200, url
    page = client.get("/admin/admin_connectors/").get_data(as_text=True)
    assert "not configured" in page and "FRED_API_KEY" in page and "not_configured (fred:DGS10)" in page
    app.config["FRED_API_KEY"] = "sekrit-value"
    page = client.get("/admin/admin_connectors/").get_data(as_text=True)
    assert "sekrit-value" not in page and "badge-success" in page
    assert "fred:DGS10" in client.get("/admin/admin_ingest_runs/").get_data(as_text=True)


def test_owner_adds_series_with_csrf_and_first_refresh_is_queued(client, login, owner, db):
    login(owner)
    page = client.get("/admin/admin_series/new/").get_data(as_text=True)
    assert 'value="fred"' in page
    r = client.post("/admin/admin_series/new/", data={"csrf_token": _csrf(page), "source": "fred",
                                                       "external_id": " DGS10 "})
    assert r.status_code == 302
    s = db.session.execute(db.select(Series)).scalar_one()
    assert s.key == "fred:DGS10" and s.title == "DGS10"
    job = db.session.execute(db.select(Job).filter_by(name="refresh_series")).scalar_one()
    assert job.payload == {"series_id": s.id, "trigger": "admin"}
    # duplicate is refused
    page = client.get("/admin/admin_series/new/").get_data(as_text=True)
    r = client.post("/admin/admin_series/new/", data={"csrf_token": _csrf(page), "source": "fred",
                                                       "external_id": "DGS10"})
    assert db.session.execute(db.select(db.func.count(Series.id))).scalar() == 1
    # without CSRF nothing is created
    client.post("/admin/admin_series/new/", data={"source": "fred", "external_id": "UNRATE"})
    assert db.session.execute(db.select(db.func.count(Series.id))).scalar() == 1


def test_refresh_action_and_delete(app, client, login, owner, db):
    offline_fred(app)
    s, _, _ = add_series("fred", "DGS10")
    upsert_observations(s.id, [("2026-01-01", 1.0), ("2026-01-02", 2.0)])
    login(owner)
    page = client.get("/admin/admin_series/").get_data(as_text=True)
    r = client.post("/admin/admin_series/action/", data={"csrf_token": _csrf(page), "action": "refresh",
                                                          "rowid": [str(s.id)]})
    assert r.status_code == 302
    assert db.session.execute(db.select(db.func.count(Job.id)).filter_by(name="refresh_series")).scalar() == 1
    page = client.get("/admin/admin_series/").get_data(as_text=True)
    r = client.post("/admin/admin_series/delete/", data={"csrf_token": _csrf(page), "id": str(s.id)})
    assert r.status_code == 302
    assert db.session.execute(db.select(db.func.count(Series.id))).scalar() == 0
    assert db.session.execute(db.select(db.func.count(Observation.id))).scalar() == 0


def test_schedule_admin_creates_schedule(client, login, owner, db):
    s, _, _ = add_series("fred", "DGS10", fetch_metadata=False)
    login(owner)
    page = client.get("/admin/admin_series_schedules/new/").get_data(as_text=True)
    r = client.post("/admin/admin_series_schedules/new/", data={
        "csrf_token": _csrf(page), "series": str(s.id), "interval_seconds": "21600", "enabled": "y"})
    assert r.status_code == 302
    db.session.expire_all()
    assert db.session.get(Series, s.id).schedule.interval_seconds == 21600
    assert "6h" in client.get("/admin/admin_series_schedules/").get_data(as_text=True)


def test_non_owner_admin_cannot_write_series_through_admin(client, login, admin_user, db):
    """Series are shared by every workspace: an admin of the default workspace is not the platform owner."""
    s, _, _ = add_series("fred", "DGS10", fetch_metadata=False)
    login(admin_user)
    posts = [("/admin/admin_series/new/", {"source": "fred", "external_id": "UNRATE"}),
             ("/admin/admin_series/action/", {"action": "refresh", "rowid": str(s.id)}),
             ("/admin/admin_series/delete/", {"id": str(s.id)}),
             ("/admin/admin_series_schedules/new/", {"series": str(s.id), "interval_seconds": "3600",
                                                     "enabled": "y"})]
    for url, data in posts:
        assert client.post(url, data=data).status_code == 403, url
    assert db.session.execute(db.select(db.func.count(Series.id))).scalar() == 1
    assert db.session.execute(db.select(db.func.count(Job.id))).scalar() == 0
