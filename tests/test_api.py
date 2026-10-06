from platform_app.apps.demo.models import Greeting


def test_token_endpoint(client, driver):
    assert client.post("/api/v1/auth/token", json={"email": driver.email, "password": "bad"}).status_code == 401
    r = client.post("/api/v1/auth/token", json={"email": driver.email, "password": "password123"})
    assert r.status_code == 201 and r.json["token"].startswith("hdbt_")
    assert r.json["workspace"] == "default" and r.json["scopes"] == ["*:read"] and r.json["expires_at"]
    me = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + r.json["token"]})
    assert me.json["role"] == "viewer"  # driver is now the viewer role in the default workspace
    assert me.json["workspace"] == "default" and [w["role"] for w in me.json["workspaces"]] == ["viewer"]
    assert me.json["token"]["scopes"] == ["*:read"]


def test_me_requires_auth(client):
    r = client.get("/api/v1/auth/me")
    assert r.status_code == 401 and r.is_json


def test_crud_happy_path(client, staff, token_for):
    h = token_for(staff)
    r = client.post("/api/v1/greetings", json={"name": "Ann", "message": "Fresh loaves!"}, headers=h)
    assert r.status_code == 201
    gid = r.json["id"]
    assert r.json["author_id"] == staff.id
    assert client.get(f"/api/v1/greetings/{gid}").json["message"] == "Fresh loaves!"
    assert any(g["id"] == gid for g in client.get("/api/v1/greetings").json)
    r = client.patch(f"/api/v1/greetings/{gid}", json={"message": "Still warm"}, headers=h)
    assert r.status_code == 200 and r.json["message"] == "Still warm" and r.json["updated_at"]
    r = client.put(f"/api/v1/greetings/{gid}", json={"name": "Ann B", "message": "Bye"}, headers=h)
    assert r.json["name"] == "Ann B"
    assert client.delete(f"/api/v1/greetings/{gid}", headers=h).status_code == 204
    assert client.get(f"/api/v1/greetings/{gid}").status_code == 404


def test_list_search_and_paging(client, db):
    for i in range(5):
        db.session.add(Greeting(name=f"n{i}", message="rye" if i % 2 else "sourdough"))
    db.session.commit()
    assert len(client.get("/api/v1/greetings?q=rye").json) == 2
    assert len(client.get("/api/v1/greetings?limit=2&offset=1").json) == 2
    assert client.get("/api/v1/greetings?limit=0").status_code == 422


def test_validation_errors(client, driver, token_for):
    h = token_for(driver)
    r = client.post("/api/v1/greetings", json={"name": "", "message": "x" * 300}, headers=h)
    assert r.status_code == 422
    assert set(r.json["errors"]["json"]) == {"name", "message"}
    r = client.post("/api/v1/greetings", json={"name": "a", "message": "b", "id": 9}, headers=h)
    assert r.status_code == 422  # unknown/dump-only fields rejected


def test_permissions(client, driver, staff, make_user, token_for):
    other = make_user("other@test.local", "driver")
    hd, ho, hs = token_for(driver), token_for(other), token_for(staff)
    assert client.post("/api/v1/greetings", json={"name": "a", "message": "b"}).status_code == 401
    gid = client.post("/api/v1/greetings", json={"name": "a", "message": "b"}, headers=hd).json["id"]
    assert client.patch(f"/api/v1/greetings/{gid}", json={"message": "x"}, headers=ho).status_code == 403
    assert client.patch(f"/api/v1/greetings/{gid}", json={"message": "x"}, headers=hd).status_code == 200
    assert client.patch(f"/api/v1/greetings/{gid}", json={"message": "y"}, headers=hs).status_code == 200
    assert client.delete(f"/api/v1/greetings/{gid}", headers=hd).status_code == 403
    assert client.delete(f"/api/v1/greetings/{gid}", headers=hs).status_code == 204


def test_session_auth_works_for_api(client, login, driver):
    login(driver)
    assert client.post("/api/v1/greetings", json={"name": "a", "message": "b"}).status_code == 201


def test_users_endpoint_owner_only(client, owner, driver, token_for):
    assert client.get("/api/v1/users", headers=token_for(driver)).status_code == 403
    r = client.get("/api/v1/users", headers=token_for(owner))
    assert r.status_code == 200 and "password_hash" not in r.json[0]


def test_openapi_and_docs(client):
    spec = client.get("/openapi.json").json
    assert "/api/v1/greetings" in spec["paths"] and "/api/v1/greetings/{greeting_id}" in spec["paths"]
    assert "bearerAuth" in spec["components"]["securitySchemes"]
    html = client.get("/docs").data.decode()
    assert "/_swagger-ui/swagger-ui-bundle.js" in html and "cdn" not in html.lower()
    assert client.get("/_swagger-ui/swagger-ui-bundle.js").status_code == 200
