from platform_app.apps.demo.models import Greeting
from platform_app.core.models import Counter


def test_home_shows_first_greeting_and_counts_visits(client, db):
    db.session.add(Greeting(name="World", message="Hello, world!"))
    db.session.commit()
    r = client.get("/")
    assert r.status_code == 200 and b"Hello, world!" in r.data
    client.get("/")
    assert Counter.get_value("visits") == 2
    assert b"/static/css/app.css" in r.data and b"cdn" not in r.data.lower()


def test_form_post_persists(client, db):
    r = client.post("/greetings", data={"name": "Daniel", "message": "Bread is ready"})
    assert r.status_code == 302
    assert db.session.execute(db.select(Greeting).filter_by(name="Daniel")).scalar()
    assert client.post("/greetings", data={"name": "", "message": ""}).status_code == 400


def test_legacy_api(client, db):
    client.post("/greetings", json={"name": "J", "message": "json"})
    data = client.get("/api/greetings").json
    assert data["count"] == 1 and data["greetings"][0]["message"] == "json"


def test_html_404(client):
    r = client.get("/does-not-exist")
    assert r.status_code == 404 and b"Back home" in r.data
