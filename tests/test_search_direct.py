"""Direct links and the extra search sources: tasks, linked series, and news."""
from platform_app.apps.projects.models.project import Project
from platform_app.apps.projects.models.task import Task
from platform_app.apps.worlddata.models.news_item import NewsItem
from platform_app.apps.worlddata.models.series_link import SeriesLink
from platform_app.apps.worlddata.models.thesis import Thesis
from platform_app.core.models import Series
from platform_app.core.testing import make_row


def test_task_news_and_series_links_are_typed_and_deep_linked(client, login, viewer, db):
    project = make_row(Project, name="Shed")
    task = make_row(Task, project_id=project.id, title="Zephyr footings", status="todo")
    thesis = make_row(Thesis, title="Oil watch")
    series = Series(source="fake", external_id="ZEPHYR", title="Zephyr crude", units="", frequency="")
    db.session.add(series)
    db.session.commit()
    link = make_row(SeriesLink, thesis_id=thesis.id, series_id=series.id, role="support")
    news = make_row(NewsItem, title="Zephyr headline", summary="a note")

    login(viewer)
    page = client.get("/search?q=zephyr").get_data(as_text=True)
    assert 'data-search-type="Tasks"' in page
    assert 'data-search-type="Series"' in page
    assert 'data-search-type="News"' in page
    assert f'href="/projects/{project.id}#task-{task.id}"' in page
    assert f'href="/worlddata/theses/{thesis.id}"' in page
    assert f'href="/worlddata/news/#news-{news.id}"' in page

    r = client.get("/api/v1/search?q=zephyr")
    by_type = {it["type"]: it for g in r.json["results"] for it in g["items"]}
    assert by_type["Tasks"]["url"] == f"/projects/{project.id}#task-{task.id}"
    assert by_type["Tasks"]["id"] == task.id
    assert by_type["Series"]["id"] == link.id
    assert by_type["Series"]["title"] == "Zephyr crude"
    assert by_type["Series"]["url"] == f"/worlddata/theses/{thesis.id}"
    assert by_type["News"]["url"] == f"/worlddata/news/#news-{news.id}"


def test_task_search_needs_tasks_read(client, scoped_token):
    project = make_row(Project, name="Quiet project")
    make_row(Task, project_id=project.id, title="Zephyr only task")
    denied = scoped_token(["search:read", "projects:read"], ceiling="viewer")
    r = client.get("/api/v1/search?q=zephyr", headers=denied)
    assert r.status_code == 200
    assert all(it["type"] != "Tasks" for g in r.json["results"] for it in g["items"])
    allowed = scoped_token(["search:read", "tasks:read"], ceiling="viewer")
    r = client.get("/api/v1/search?q=zephyr", headers=allowed)
    assert [it["type"] for g in r.json["results"] for it in g["items"]] == ["Tasks"]


def test_series_search_stays_in_the_workspace(client, make_workspace, scoped_token, db):
    other = make_workspace("search-other")
    thesis = make_row(Thesis, title="Here")
    series = Series(source="fake", external_id="ZEPH2", title="Zephyr shared series", units="", frequency="")
    db.session.add(series)
    db.session.commit()
    make_row(SeriesLink, thesis_id=thesis.id, series_id=series.id, role="context")
    other_thesis = make_row(Thesis, title="There", workspace_id=other.id)
    make_row(SeriesLink, thesis_id=other_thesis.id, series_id=series.id, role="context",
             workspace_id=other.id)
    r = client.get("/api/v1/search?q=zephyr", headers=scoped_token(
        ["search:read", "worlddata:read"], ceiling="viewer"))
    series_hits = [it for g in r.json["results"] if g["label"] == "Series" for it in g["items"]]
    assert len(series_hits) == 1 and series_hits[0]["url"] == f"/worlddata/theses/{thesis.id}"
