"""Offline HTTP for connector tests: replay recorded responses, never touch the network.

    fake = FakeTransport()
    fake.add("/fred/series", json_file="tests/fixtures/fred/series_DGS10.json", params={"series_id": "DGS10"})
    fake.add("/fred/series/observations", status=429, headers={"retry-after": "2"})   # one-shot
    app.extensions["connector_transport"] = fake
    app.extensions["connector_sleep"] = fake.sleep     # records waits instead of sleeping

Routes match on URL path plus the given query params (a subset). A route added with
`times=N` answers N times and is then used up; the default answers forever. Unmatched requests
raise AssertionError, so a test cannot reach an endpoint nobody recorded.
"""
import json
import urllib.parse

from platform_app.core.connectors.http import Response


class FakeTransport:
    def __init__(self):
        self.routes = []
        self.calls = []      # (method, url without query, params dict)
        self.sleeps = []

    def add(self, path, *, status=200, body=None, json_body=None, json_file=None, headers=None, params=None,
            times=None):
        if json_file is not None:
            with open(json_file, "rb") as fh:
                body = fh.read()
        elif json_body is not None:
            body = json.dumps(json_body).encode()
        self.routes.append({"path": path, "status": status, "body": body or b"", "headers": headers or {},
                            "params": dict(params or {}), "left": times})
        return self

    def sleep(self, seconds):
        self.sleeps.append(seconds)

    def __call__(self, method, url, headers, timeout):
        parts = urllib.parse.urlsplit(url)
        params = dict(urllib.parse.parse_qsl(parts.query))
        self.calls.append((method, f"{parts.scheme}://{parts.netloc}{parts.path}", params))
        for r in self.routes:
            if r["left"] == 0 or not parts.path.endswith(r["path"]):
                continue
            if any(params.get(k) != str(v) for k, v in r["params"].items()):
                continue
            if r["left"] is not None:
                r["left"] -= 1
            return Response(r["status"], r["body"], dict(r["headers"]))
        raise AssertionError(f"FakeTransport: no recorded response for {method} {parts.path} {params}")
