"""Tests for post_deploy_check.py. Offline: a loopback HTTP server and a scratch git repo.
Run: pytest tests/test_post_deploy_check.py. Never touches the live site; writes only under tmp_path.
"""
import argparse
import contextlib
import io
import json
import os
import subprocess
import threading
import time
import unittest
import unittest.mock
import importlib.util
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from tests.host_lock_env import child_env

_spec = importlib.util.spec_from_file_location(
    "post_deploy_check", Path(__file__).resolve().parents[1] / "scripts" / "post_deploy_check.py")
pdc = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pdc)

T0 = 1_800_000_000.0  # fake clock start for scripts/host_lock.py


@pytest.fixture(autouse=True)
def host_lock_sandbox(tmp_path, monkeypatch):
    """Every test gets its own host-lock state dir (never the real box one), no min gap, a fake
    clock, and fresh run-wide counters."""
    # HOST_LOCK_DIR and STATUS_DIR (under tmp_path) come from the autouse fixture in tests/conftest.py.
    assert os.environ["HOST_LOCK_DIR"].startswith(str(tmp_path.parent) + os.sep)
    monkeypatch.setenv("HOST_LOCK_MIN_GAP_S", "0")
    monkeypatch.delenv("HOST_LOCK_CALLER", raising=False)
    clock = [T0]
    monkeypatch.setattr(pdc.host_lock, "now", lambda: clock[0])
    monkeypatch.setattr(pdc.host_lock, "_state_unusable", False)
    monkeypatch.setattr(pdc.host_lock, "_log_lock_busy", False)
    monkeypatch.setattr(pdc, "_probes", 0)
    monkeypatch.setattr(pdc, "_retries_left", pdc.DEFAULT_RETRY_BUDGET)
    monkeypatch.setattr(pdc, "_lock_busy", "")
    return clock


HEALTH_OK = {"status": "ok", "env": "production", "time": "x", "checks": {
    "database": {"status": "ok", "dialect": "sqlite", "latency_ms": 1},
    "jobs": {"queued": 0, "failed": 0},
    "data": {"series": 0, "last_ingest": None, "errors_24h": 0},
    "scheduler": {"in_process": False}}}


def site(**over):
    routes = {
        "/health/live": (200, {}, json.dumps({"status": "ok"})),
        "/health": (200, {}, json.dumps(HEALTH_OK)),
        "/login": (200, {"Strict-Transport-Security": "max-age=31536000"}, "<html>login</html>"),
        "/status": (200, {}, "<html>status</html>"),
    }
    routes.update(over)
    return routes


class Handler(BaseHTTPRequestHandler):
    routes = {}
    seen = []

    def do_GET(self):  # noqa: N802
        type(self).seen.append((self.command, self.path, self.headers.get("Cookie"), self.headers.get("Authorization")))
        route = self.routes.get(self.path, (404, {}, "not found"))
        if isinstance(route, list):  # a queue of answers; the last one repeats
            route = route.pop(0) if len(route) > 1 else route[0]
        code, headers, body = route
        self.send_response(code)
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body.encode())

    def log_message(self, *a):
        pass


class Base(unittest.TestCase):
    @pytest.fixture(autouse=True)
    def _tmp(self, tmp_path, monkeypatch, host_lock_sandbox):
        self.tmp = str(tmp_path)
        self.sleeps = []
        self.clock = host_lock_sandbox

        def fake_sleep(s):  # a wait also moves the host-lock clock, so a waited-out window is over
            self.sleeps.append(s)
            self.clock[0] += s
        monkeypatch.setattr(pdc, "sleep", fake_sleep)

    def setUp(self):
        Handler.seen = []
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.repo = os.path.join(self.tmp, "repo")
        g = lambda *a: subprocess.run(["git", "-C", self.repo, *a], check=True, capture_output=True, text=True, env=child_env()).stdout.strip()  # noqa: E731
        os.makedirs(self.repo)
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], check=True, env=child_env())
        for i in range(2):
            with open(os.path.join(self.repo, "f"), "w") as fh:
                fh.write(str(i))
            g("add", "f")
            g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", f"c{i}")
        self.main = g("rev-parse", "main")
        self.pin = g("rev-parse", "main~1")
        self.tree = g("rev-parse", "main^{tree}")
        self.out = os.path.join(self.tmp, "health")

    def tearDown(self):
        self.srv.shutdown()

    def run_pdc(self, routes, *extra, pin=None, clock_advance=3600, refused_probes=None):
        Handler.routes = routes
        self.clock[0] += clock_advance  # default: an hour apart, so no quiet window carries into the next run
        extras = list(extra)
        has_flag = any(a == "--refused-probes" or str(a).startswith("--refused-probes=") for a in extras)
        has_no = "--no-refused-probes" in extras
        if refused_probes is None:  # --refused-probes is rejected with --watch, so watch runs never get it
            refused_probes = not has_flag and not has_no and "--watch" not in extras
        if refused_probes and not has_flag:
            extras.extend(["--refused-probes", "deploy"])
        argv = ["--pin", pin or self.pin, "--base", self.base, "--allow-loopback-http",
                "--repo", self.repo, "--out-dir", self.out, "--timeout", "5", "--probe-delay", "0", "--min-watch-gap", "0", *extras]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = pdc.main(argv)
        return rc, buf.getvalue()


class TestCheck(Base):
    def test_healthy_site_passes_with_sha_unverified(self):
        rc, out = self.run_pdc(site(), refused_probes=False)
        self.assertEqual(rc, 0, out)
        self.assertIn("PASS with UNVERIFIED and SKIPPED", out)
        self.assertIn("| deployed_sha | UNVERIFIED |", out)
        for p in pdc.REFUSED_PATHS:
            self.assertIn(f"| refused {p} | SKIPPED | {pdc.REFUSED_SKIP_NOT_REQUESTED} |", out)
            self.assertNotIn(f"| refused {p} | PASS", out)
        self.assertEqual(len(os.listdir(self.out)), 1)

    def test_only_gets_no_credentials(self):
        self.run_pdc(site())
        self.assertTrue(Handler.seen)
        for method, _path, cookie, auth in Handler.seen:
            self.assertEqual(method, "GET")
            self.assertIsNone(cookie)
            self.assertIsNone(auth)

    def test_version_endpoint_match_and_mismatch(self):
        rc, out = self.run_pdc(site(**{"/health/version": (200, {}, json.dumps({"sha": self.pin}))}))
        self.assertEqual(rc, 0)
        self.assertIn("matches pin", out)
        rc, out = self.run_pdc(site(**{"/version": (200, {}, json.dumps({"git_sha": self.main}))}))
        self.assertEqual(rc, 1)
        self.assertIn("| deployed_sha | FAIL |", out)

    def test_version_endpoint_without_sha_fails(self):
        rc, out = self.run_pdc(site(**{"/version": (200, {}, json.dumps({"v": "1"}))}))
        self.assertEqual(rc, 1)
        self.assertIn("without a 40 character sha", out)

    def test_version_sha_null_is_unverified_not_fail(self):
        body = json.dumps({"sha": None, "short": None})
        rc, out = self.run_pdc(site(**{"/version": (200, {}, body)}))
        self.assertEqual(rc, 0, out)
        self.assertIn("| deployed_sha | UNVERIFIED |", out)
        self.assertIn("sha null", out)

    def test_version_sha_null_with_other_bad_value_still_fails(self):
        for extra in ({"git_sha": "abc"}, {"version": "1.2"}, {"release_sha": 7}):
            with self.subTest(extra=extra):
                body = json.dumps({"sha": None, **extra})
                rc, out = self.run_pdc(site(**{"/version": (200, {}, body)}))
                self.assertEqual(rc, 1, out)
                self.assertIn("| deployed_sha | FAIL |", out)

    def test_version_sha_malformed_non_null_fails(self):
        for bad in ("abc", "", 0, False, "Z" * 40):
            with self.subTest(bad=bad):
                body = json.dumps({"sha": bad})
                rc, out = self.run_pdc(site(**{"/version": (200, {}, body)}))
                self.assertEqual(rc, 1, out)
                self.assertIn("| deployed_sha | FAIL |", out)

    def test_bad_health_values_fail(self):
        bad = json.loads(json.dumps(HEALTH_OK))
        bad["env"] = "staging"
        bad["checks"]["jobs"]["failed"] = 2
        rc, out = self.run_pdc(site(**{"/health": (200, {}, json.dumps(bad))}))
        self.assertEqual(rc, 1)
        self.assertIn("env 'staging'", out)
        self.assertIn("| jobs_failed | FAIL | failed 2", out)

    def test_missing_hsts_fails(self):
        rc, out = self.run_pdc(site(**{"/login": (200, {}, "x")}))
        self.assertEqual(rc, 1)
        self.assertIn("no Strict-Transport-Security", out)

    def test_served_secret_path_fails_and_redirect_not_followed(self):
        rc, out = self.run_pdc(site(**{"/.env": (200, {}, "SECRET"), "/.git/": (302, {"Location": "/health/live"}, "")}))
        self.assertEqual(rc, 1)
        self.assertIn("| refused /.env | FAIL | HTTP 200", out)
        self.assertIn("| refused /.git/ | FAIL | HTTP 302", out)
        self.assertNotIn("SECRET", out)

    def test_pin_not_on_main_fails(self):
        rc, out = self.run_pdc(site(), pin="0" * 40)
        self.assertEqual(rc, 1)
        self.assertIn("is not a commit", out)

    def test_origin_tree_compare(self):
        rc, out = self.run_pdc(site(), "--origin-sha", "c" * 40, "--origin-tree", self.tree[:8])
        self.assertIn("| origin_main | PASS |", out)
        rc, out = self.run_pdc(site(), "--origin-sha", "c" * 40, "--origin-tree", "deadbeef")
        self.assertEqual(rc, 1)
        self.assertIn("Origin sync needed", out)

    def test_ingest_freshness_only_when_asked(self):
        rc, out = self.run_pdc(site())
        self.assertIn("freshness check off", out)
        rc, out = self.run_pdc(site(), "--max-ingest-age-hours", "26")
        self.assertEqual(rc, 1)
        self.assertIn("no ingest yet", out)

    def test_pin_file_last_line(self):
        pf = os.path.join(self.tmp, "pin.txt")
        with open(pf, "w") as fh:
            fh.write("# comment\n" + "1" * 40 + " old\n" + self.pin + " chosen by Danny\n")
        Handler.routes = site()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = pdc.main(["--pin-file", pf, "--base", self.base, "--allow-loopback-http",
                           "--repo", self.repo, "--out-dir", self.out, "--timeout", "5", "--probe-delay", "0"])
        self.assertEqual(rc, 0)
        self.assertIn(self.pin, buf.getvalue())

    def test_https_required(self):
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                pdc.main(["--pin", self.pin, "--base", "http://example.com"])
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                pdc.main(["--pin", "abc"])


class Test429(Base):
    def hits(self, path):
        return sum(1 for _m, p, _c, _a in Handler.seen if p == path)

    def test_429_on_refused_path_is_throttled_never_pass(self):
        # Plain app-only 429s (no Retry-After, no copper-block-reason), so every path is probed.
        rc, out = self.run_pdc(site(**{p: (429, {}, "slow down") for p in pdc.REFUSED_PATHS}))
        for p in pdc.REFUSED_PATHS:
            self.assertIn(f"| refused {p} | THROTTLED | HTTP 429", out)
            self.assertNotIn(f"| refused {p} | PASS", out)
            self.assertNotIn(f"| refused {p} | FAIL", out)
        self.assertIn("Overall: **QUIET**", out)
        self.assertNotIn("PASS with UNVERIFIED", out)
        self.assertNotIn("Overall: **FAIL**", out)
        self.assertEqual(rc, 0)

    def test_other_4xx_on_refused_path_is_not_pass(self):
        rc, out = self.run_pdc(site(**{"/.env": (401, {}, "")}))
        self.assertIn("| refused /.env | FAIL | HTTP 401", out)
        self.assertEqual(rc, 1)

    def test_health_429_then_ok_retries_once_and_passes(self):
        rc, out = self.run_pdc(site(**{"/health": [(429, {"Retry-After": "3"}, ""), (200, {}, json.dumps(HEALTH_OK))]}))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.hits("/health"), 2)
        self.assertEqual(self.sleeps, [3.0])

    def test_health_live_429_twice_is_throttled_after_one_retry(self):
        rc, out = self.run_pdc(site(**{"/health/live": (429, {"Retry-After": "2"}, "")}))
        self.assertEqual(rc, 0)
        self.assertIn("| health_live | THROTTLED | HTTP 429", out)
        self.assertNotIn("Overall: **FAIL**", out)
        self.assertEqual(self.hits("/health/live"), 2)
        self.assertEqual(self.sleeps, [2.0])

    def test_huge_retry_after_skips_retry(self):
        # Retry-After over the 30 s cap: a retry would land inside the host block, so none is sent.
        rc, out = self.run_pdc(site(**{"/health": (429, {"Retry-After": "86400"}, "")}))
        self.assertEqual(self.sleeps, [])
        self.assertEqual(self.hits("/health"), 1)
        self.assertIn("| health | THROTTLED | HTTP 429 rate limited; Retry-After 86400 s is over the 30 s cap, "
                      "retry skipped |", out)
        self.assertEqual(rc, 0, out)

    def test_non_numeric_retry_after_uses_short_default(self):
        self.run_pdc(site(**{"/health": (429, {"Retry-After": "Wed, 21 Oct 2015 07:28:00 GMT"}, "")}))
        self.assertEqual(self.sleeps, [pdc.RETRY_DEFAULT_WAIT])
        self.assertEqual(pdc.RETRY_DEFAULT_WAIT, 5.0)
        self.assertLessEqual(pdc.RETRY_DEFAULT_WAIT, pdc.RETRY_AFTER_CAP)

    def test_missing_or_negative_retry_after_uses_default(self):
        self.assertEqual(pdc.retry_wait({}), pdc.RETRY_DEFAULT_WAIT)
        self.assertEqual(pdc.retry_wait({"retry-after": "-5"}), pdc.RETRY_DEFAULT_WAIT)
        self.assertEqual(pdc.retry_wait({"retry-after": "nan"}), pdc.RETRY_DEFAULT_WAIT)

    def test_retry_wait_caps_at_retry_after_cap(self):
        self.assertEqual(pdc.RETRY_AFTER_CAP, 30.0)
        self.assertEqual(pdc.retry_wait({"retry-after": "30"}), 30.0)
        self.assertEqual(pdc.retry_wait({"retry-after": "30.0"}), 30.0)
        self.assertEqual(pdc.retry_wait({"retry-after": "30.1"}), 30.0)
        self.assertEqual(pdc.retry_wait({"retry-after": "45"}), 30.0)
        self.assertEqual(pdc.retry_wait({"retry-after": "29.9"}), 29.9)

    def test_probe_delay_spaces_requests(self):
        self.run_pdc(site(), "--probe-delay", "0.25")
        self.assertTrue(self.sleeps)
        self.assertEqual(set(self.sleeps), {0.25})
        self.assertEqual(len(self.sleeps), len(Handler.seen) - 1)

    def test_429_retry_is_spaced_by_probe_delay(self):
        # Mutant P3b: the retry GET must also wait PROBE_DELAY, after the Retry-After wait.
        self.run_pdc(site(**{"/health": (429, {"Retry-After": "1"}, "")}), "--probe-delay", "0.25")
        self.assertEqual(self.hits("/health"), 2)
        i = self.sleeps.index(1.0)
        self.assertEqual(self.sleeps[i + 1], 0.25)
        self.assertEqual(self.sleeps.count(0.25), len(Handler.seen) - 1)

    def test_default_probe_delay_spaces_burst(self):
        self.assertGreaterEqual(pdc.DEFAULT_PROBE_DELAY, 2.0)
        self.assertLessEqual(pdc.DEFAULT_PROBE_DELAY, 10.0)
        with self.assertRaises(SystemExit):
            with contextlib.redirect_stderr(io.StringIO()):
                pdc.main(["--pin", self.pin, "--base", self.base, "--allow-loopback-http", "--probe-delay", "-1"])

    def test_probe_delay_rejects_nan_inf_negative(self):
        for bad in ("nan", "inf", "-inf", "-0.5"):
            err = io.StringIO()
            with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(err):
                pdc.main(["--pin", self.pin, "--base", self.base, "--allow-loopback-http", "--probe-delay=" + bad])
            self.assertEqual(cm.exception.code, 2, bad)
            self.assertIn("--probe-delay must be between 0 and 10 seconds", err.getvalue())

    def test_default_delays_literal(self):
        self.assertEqual(pdc.DEFAULT_PROBE_DELAY, 2.0)
        self.assertEqual(pdc.RETRY_AFTER_CAP, 30.0)
        self.assertEqual(pdc.RETRY_DEFAULT_WAIT, 5.0)
        self.assertEqual(pdc.retry_wait({}), 5.0)

    def test_health_503_no_retry_no_sleep(self):
        rc, out = self.run_pdc(site(**{"/health": (503, {}, "down")}))
        self.assertEqual(rc, 1)
        self.assertEqual(self.hits("/health"), 1)
        self.assertEqual(self.sleeps, [])  # probe delay is 0 in run_pdc, so any sleep would be a retry

    def test_fully_throttled_run_total_sleep_is_exact(self):
        # Host block on the first probe with Retry-After over the cap: no retry, no wait, and the
        # box-wide quiet window keeps every later probe from being sent at all.
        after = {"/health/live": "86400", "/health": "45", "/login": "10", "/.env": "3"}
        routes = site(**{p: (429, {"Retry-After": v}, "") for p, v in after.items()})
        rc, out = self.run_pdc(routes)
        self.assertEqual(rc, 0, out)
        self.assertNotIn("Overall: **FAIL**", out)
        self.assertEqual(self.sleeps, [])
        self.assertEqual([p for _m, p, _c, _a in Handler.seen], ["/health/live"])
        self.assertIn("Overall: **QUIET**", out)
        self.assertNotIn("PASS with UNVERIFIED", out)
        self.assertIn("| health_live | THROTTLED | HTTP 429", out)
        for name in ("health", "jobs_failed", "data", "scheduler", "login_hsts", "status_page",
                     "refused /.env", "deployed_sha"):
            self.assertIn(f"| {name} | QUIET | QUIET: host quiet window until ", out)
        self.assertEqual(pdc.RETRY_AFTER_CAP, 30.0)
        self.assertEqual(pdc.RETRY_DEFAULT_WAIT, 5.0)

ALL_PROBES = ("/health/live", "/health", "/login", "/status", *pdc.REFUSED_PATHS, *pdc.VERSION_PATHS)
SITE_CHECKS = ("health_live", "health", "login_hsts", "status_page",
               *("refused " + p for p in pdc.REFUSED_PATHS), "deployed_sha")
# Full table from the 5:34 PM PT 2026-11-24 live report (20261124-1734-e7d283bdd7a5.md).
EXPECTED_CHECKS = (
    "health_live", "health", "jobs_failed", "data", "scheduler",
    "login_hsts", "status_page",
    *("refused " + p for p in pdc.REFUSED_PATHS),
    "deployed_sha", "pin_on_main", "origin_main", "checker_source",
)


def all_429():
    # Plain app-only 429s: no Retry-After or copper-block-reason, so no box-wide quiet window opens
    # and every probe is still sent; the retry budget is what limits the waits.
    return site(**{p: (429, {}, "slow down") for p in ALL_PROBES})


def sha_429():
    return site(**{p: (429, {"Retry-After": "1"}, "slow down") for p in pdc.VERSION_PATHS})


class TestRetryBudget(Base):
    def hits(self, path):
        return sum(1 for _m, p, _c, _a in Handler.seen if p == path)

    def test_budget_literal(self):
        self.assertEqual(pdc.DEFAULT_RETRY_BUDGET, 2)

    def test_all_429_site_gets_exactly_two_retries(self):
        rc, out = self.run_pdc(all_429())
        self.assertEqual(rc, 0, out)
        w = pdc.RETRY_DEFAULT_WAIT
        self.assertEqual(self.sleeps, [w, w])  # probe delay is 0, so every sleep is a retry wait
        for name in SITE_CHECKS + ("jobs_failed", "data", "scheduler"):
            self.assertIn(f"| {name} | THROTTLED | HTTP 429", out)
        self.assertEqual(self.hits("/health/live"), 2)
        self.assertEqual(self.hits("/health"), 2)
        for p in ALL_PROBES[2:]:
            self.assertEqual(self.hits(p), 1, p)
        self.assertEqual(len(Handler.seen), len(ALL_PROBES) + 2)

    def test_single_late_429_still_retries_once(self):
        rc, out = self.run_pdc(site(**{"/.git/HEAD": [(429, {"Retry-After": "4"}, ""), (404, {}, "")]}))
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.sleeps, [4.0])
        self.assertEqual(self.hits("/.git/HEAD"), 2)
        self.assertIn("| refused /.git/HEAD | PASS | HTTP 404", out)

    def test_budget_resets_between_runs(self):
        w = pdc.RETRY_DEFAULT_WAIT
        self.run_pdc(all_429())
        self.assertEqual(self.sleeps, [w, w])
        Handler.seen = []
        rc, out = self.run_pdc(all_429())
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.sleeps, [w, w, w, w])
        self.assertEqual(self.hits("/health/live"), 2)
        self.assertEqual(self.hits("/health"), 2)
        self.assertEqual(len(Handler.seen), len(ALL_PROBES) + 2)


class TestUnverifiedBestStreak(Base):
    def state(self):
        with open(os.path.join(self.out, "watch-state.json")) as f:
            return json.load(f)

    def test_unverified_best_set_and_streak_literals(self):
        self.assertEqual(pdc.UNVERIFIED_BEST, {"deployed_sha"})
        self.assertEqual(pdc.UNVERIFIED_BEST_ESCALATE_RUNS, 4)
        self.assertEqual(pdc.RATE_LIMIT_ESCALATE_RUNS, 4)
        self.assertEqual(pdc.escalate_after("deployed_sha"), 4)
        self.assertEqual(pdc.escalate_after("health"), 4)
        self.assertEqual(pdc.escalate_after("refused /.env"), 4)

    def test_deployed_sha_429_goes_blind_only_on_fourth_run_and_stays_blind(self):
        self.run_pdc(site(), "--watch", "--quiet-baseline")
        for run in (1, 2, 3):
            rc, out = self.run_pdc(sha_429(), "--watch")
            self.assertEqual(rc, 0, f"run {run}: {out}")
            self.assertNotIn("BLIND", out, f"run {run}")
            self.assertNotIn("FAIL", out, f"run {run}")
            self.assertEqual(self.state()["signature"]["deployed_sha"], "THROTTLED", f"run {run}")
            self.assertEqual(self.state()["rate_limit_streak"], {"deployed_sha": run})
        rc, out = self.run_pdc(sha_429(), "--watch")
        self.assertEqual(rc, 1, out)
        self.assertTrue(out.startswith("ALERT"), out)
        self.assertIn("- deployed_sha: BLIND: not checked for 4 runs (host quiet window)", out)
        self.assertNotIn("FAIL", out)
        n_reports = len([f for f in os.listdir(self.out) if f.endswith(".md")])
        for run in (5, 6):
            with unittest.mock.patch.object(pdc, "write_report", wraps=pdc.write_report) as wr:
                rc, out = self.run_pdc(sha_429(), "--watch")
            wr.assert_not_called()
            self.assertEqual(rc, 1, f"run {run}: {out}")
            self.assertTrue(out.startswith("UNCHANGED platform.sourflour.org "), f"run {run}: {out}")
            self.assertIn(", overall BLIND, refused probes skipped, pin ", out.splitlines()[0], f"run {run}")
            self.assertEqual(len(out.splitlines()), 1, f"run {run}: {out}")
            self.assertNotIn("- report:", out)
            self.assertEqual(len([f for f in os.listdir(self.out) if f.endswith(".md")]), n_reports)
            self.assertEqual(self.state()["signature"]["deployed_sha"], "BLIND", f"run {run}")
            self.assertEqual(self.state()["rate_limit_streak"], {"deployed_sha": run})
        rc, out = self.run_pdc(site(), "--watch")
        self.assertEqual(rc, 0, out)
        self.assertTrue(out.startswith("CHANGED"), out)  # BLIND then UNVERIFIED is not a real PASS
        self.assertEqual(self.state()["rate_limit_streak"], {})

    def test_all_429_every_row_goes_blind_together_on_run_four(self):
        # Condition 4: deployed_sha keeps its own threshold of 4 and so does everything else now.
        for run in (1, 2, 3):
            rc, out = self.run_pdc(all_429(), "--watch")
            self.assertEqual(rc, 0, f"run {run}: {out}")
            self.assertNotIn("FAIL", out, f"run {run}")
            self.assertNotIn("BLIND", out, f"run {run}")
        rc, out = self.run_pdc(all_429(), "--watch")
        self.assertEqual(rc, 1, out)
        self.assertTrue(out.startswith("ALERT"), out)
        self.assertIn(", overall BLIND, refused probes skipped, pin ", out.splitlines()[0])
        for name in ("health", "health_live", "deployed_sha"):
            self.assertIn(f"- {name}: BLIND: not checked for 4 runs (host quiet window)", out)
            self.assertEqual(self.state()["signature"][name], "BLIND")
        self.assertNotIn("FAIL", out)

    def test_deployed_sha_threshold_is_independent_of_the_general_one(self):
        with unittest.mock.patch.object(pdc, "RATE_LIMIT_ESCALATE_RUNS", 2):
            self.assertEqual(pdc.escalate_after("health"), 2)
            self.assertEqual(pdc.escalate_after("deployed_sha"), 4)
        with unittest.mock.patch.object(pdc, "UNVERIFIED_BEST_ESCALATE_RUNS", 6):
            self.assertEqual(pdc.escalate_after("health"), 4)
            self.assertEqual(pdc.escalate_after("deployed_sha"), 6)


class TestWatch(Base):
    def test_repeated_429_goes_blind_on_fourth_run_never_fail(self):
        self.run_pdc(site(), "--watch", "--quiet-baseline")
        slow = site(**{"/health/live": (429, {}, "slow down")})
        for run in (1, 2, 3):
            rc, out = self.run_pdc(slow, "--watch")
            self.assertEqual(rc, 0, f"run {run}: {out}")
            self.assertNotIn("FAIL", out)
            self.assertNotIn("BLIND", out)
        rc, out = self.run_pdc(slow, "--watch")
        self.assertEqual(rc, 1)
        self.assertIn("health_live: BLIND: not checked for 4 runs (host quiet window)", out)
        self.assertNotIn("FAIL", out)
        with open(os.path.join(self.out, "watch-state.json")) as f:
            self.assertEqual(json.load(f)["rate_limit_streak"], {"health_live": 4})
        rc, out = self.run_pdc(site(), "--watch")
        self.assertEqual(rc, 0)
        self.assertTrue(out.startswith("RECOVERED"))

    def test_throttled_then_pass_gives_no_alert(self):
        self.run_pdc(site(), "--watch", "--quiet-baseline")
        slow = site(**{"/health/live": (429, {}, "slow down")})
        rc, out = self.run_pdc(slow, "--watch")
        self.assertEqual(rc, 0)
        self.assertNotIn("ALERT", out)
        rc, out = self.run_pdc(site(), "--watch")
        self.assertEqual(rc, 0)
        self.assertNotIn("ALERT", out)

    def test_fail_then_throttled_is_changed_not_recovered(self):
        self.run_pdc(site(), "--watch", "--quiet-baseline")
        rc, out = self.run_pdc(site(**{"/health/live": (200, {}, "x")}), "--watch")
        self.assertEqual(rc, 1)
        self.assertIn("ALERT", out)
        rc, out = self.run_pdc(site(**{"/health/live": (429, {}, "slow down")}), "--watch")
        self.assertNotIn("RECOVERED", out)
        self.assertTrue(out.startswith("CHANGED"), out)
        self.assertIn("health_live: FAIL -> THROTTLED", out)
        self.assertNotIn("FAIL -> PASS", out)

    def test_429_streak_resets_on_404(self):
        self.run_pdc(site(), "--watch", "--quiet-baseline")
        slow = site(**{"/status": (429, {}, "slow down")})
        self.run_pdc(slow, "--watch")
        self.run_pdc(site(**{"/status": (404, {}, "")}), "--watch")  # a real answer (INFO)
        rc, out = self.run_pdc(slow, "--watch")
        self.assertNotIn("FAIL", out)
        self.assertEqual(rc, 0)
        with open(os.path.join(self.out, "watch-state.json")) as f:
            self.assertEqual(json.load(f)["rate_limit_streak"], {"status_page": 1})

    def _bad_state(self, state):
        os.makedirs(self.out, exist_ok=True)
        with open(os.path.join(self.out, "watch-state.json"), "w") as f:
            json.dump(state, f)
        rc, out = self.run_pdc(site(), "--watch")
        self.assertEqual(rc, 0)
        with open(os.path.join(self.out, "watch-state.json")) as f:
            self.assertIsInstance(json.load(f), dict)

    def test_state_list_top_level_falls_back(self):
        self._bad_state([])

    def test_state_list_transient_streak_falls_back(self):
        self._bad_state({"transient_streak": [1]})

    def test_state_list_rate_limit_streak_falls_back(self):
        self._bad_state({"rate_limit_streak": ["x"]})

    def _bad_count(self, key, bad, page):
        os.makedirs(self.out, exist_ok=True)
        with open(os.path.join(self.out, "watch-state.json"), "w") as f:
            json.dump({key: {"health_live": bad}}, f)
        self.run_pdc(site(**{"/health/live": page}), "--watch")
        with open(os.path.join(self.out, "watch-state.json")) as f:
            self.assertEqual(json.load(f)[key], {"health_live": 1})

    def test_state_bad_rate_limit_count_counts_as_zero(self):
        for bad in ("x", None, -3, True, 1.5):
            with self.subTest(bad=bad):
                self._bad_count("rate_limit_streak", bad, (429, {}, "slow down"))

    def test_state_bad_transient_count_counts_as_zero(self):
        for bad in ("x", None, -3, True, 1.5):
            with self.subTest(bad=bad):
                self._bad_count("transient_streak", bad, (503, {}, "busy"))

    def test_state_list_signature_falls_back(self):
        self._bad_state({"signature": ["x"]})

    def test_quiet_until_change_then_alert_and_recover(self):
        rc, out = self.run_pdc(site(), "--watch")
        self.assertIn("BASELINE", out)
        n = len(os.listdir(self.out))
        rc, out = self.run_pdc(site(), "--watch")
        self.assertEqual((rc, out), (0, ""))
        self.assertEqual(len(os.listdir(self.out)), n)  # only the state file changed
        bad = json.loads(json.dumps(HEALTH_OK))
        bad["checks"]["jobs"]["failed"] = 1
        rc, out = self.run_pdc(site(**{"/health": (200, {}, json.dumps(bad))}), "--watch")
        self.assertEqual(rc, 1)
        self.assertTrue(out.startswith("ALERT platform.sourflour.org"))
        self.assertIn("jobs_failed: PASS -> FAIL", out)
        n_reports = len([f for f in os.listdir(self.out) if f.endswith(".md")])
        with unittest.mock.patch.object(pdc, "write_report", wraps=pdc.write_report) as wr:
            rc, out = self.run_pdc(site(**{"/health": (200, {}, json.dumps(bad))}), "--watch")
        wr.assert_not_called()
        self.assertEqual(rc, 1, out)
        self.assertTrue(out.startswith("UNCHANGED platform.sourflour.org "), out)
        self.assertIn(", overall FAIL, refused probes skipped, pin ", out.splitlines()[0], out)
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertNotIn("- report:", out)
        self.assertEqual(len([f for f in os.listdir(self.out) if f.endswith(".md")]), n_reports)
        rc, out = self.run_pdc(site(), "--watch")
        self.assertTrue(out.startswith("RECOVERED"))

    def test_transient_needs_two_runs(self):
        self.run_pdc(site(), "--watch", "--quiet-baseline")
        down = site(**{"/health/live": (503, {}, "down")})
        rc, out = self.run_pdc(down, "--watch")
        self.assertEqual(out, "")  # first 5xx is pending
        rc, out = self.run_pdc(down, "--watch")
        self.assertIn("ALERT", out)
        self.assertIn("health_live: FAIL: HTTP 503", out)

    def test_quiet_baseline(self):
        rc, out = self.run_pdc(site(), "--watch", "--quiet-baseline")
        self.assertEqual(out, "")
        self.assertTrue(os.path.exists(os.path.join(self.out, "watch-state.json")))


    def test_quiet_baseline_still_prints_a_real_fail(self):
        rc, out = self.run_pdc(site(**{"/health/live": (200, {}, "x")}), "--watch", "--quiet-baseline")
        self.assertEqual(rc, 1)
        self.assertIn("ALERT", out)
        self.assertIn("health_live: FAIL", out)

    def _changed_lines(self, out):
        prefix = "- changed: "
        return [ln[len(prefix):] for ln in out.splitlines() if ln.startswith(prefix)]

    def test_alert_diff_throttled_to_info_on_status_page(self):
        self.run_pdc(site(), "--watch", "--quiet-baseline")
        self.run_pdc(site(**{"/status": (429, {}, "slow down")}), "--watch")
        rc, out = self.run_pdc(site(), "--watch")
        self.assertEqual(rc, 0, out)
        self.assertIn("status_page: THROTTLED -> INFO", self._changed_lines(out))
        self.assertNotIn("status_page: THROTTLED -> gone", self._changed_lines(out))

    def test_alert_diff_row_truly_gone(self):
        self.run_pdc(site(), "--watch", "--quiet-baseline")
        path = os.path.join(self.out, "watch-state.json")
        with open(path) as f:
            state = json.load(f)
        state["signature"]["retired_check"] = "PASS"
        with open(path, "w") as f:
            json.dump(state, f)
        rc, out = self.run_pdc(site(), "--watch")
        self.assertEqual(rc, 0, out)
        self.assertIn("retired_check: PASS -> gone", self._changed_lines(out))

    def test_alert_diff_unchanged_row_has_no_line(self):
        self.run_pdc(site(), "--watch", "--quiet-baseline")
        self.run_pdc(site(**{"/status": (429, {}, "slow down")}), "--watch")
        rc, out = self.run_pdc(site(), "--watch")
        self.assertEqual(rc, 0, out)
        changed = self._changed_lines(out)
        self.assertIn("status_page: THROTTLED -> INFO", changed)
        self.assertFalse(any(c.startswith("refused /.env:") for c in changed), changed)


class Test429ThrottledMonkeypatch(unittest.TestCase):
    """Fixture-only 429 tests: monkeypatched get(), no network."""

    @pytest.fixture(autouse=True)
    def _patch(self, monkeypatch, tmp_path):
        self.tmp = str(tmp_path)
        self.sleeps = []
        self.calls = []
        self.script = {}
        monkeypatch.setattr(pdc, "sleep", self.sleeps.append)
        monkeypatch.setattr(pdc, "_retries_left", pdc.DEFAULT_RETRY_BUDGET)  # no main() here, so reset by hand

        def fake_get(base, path, timeout):
            self.calls.append(path)
            q = self.script.get(path)
            if not q:
                return 404, {}, "not found", ""
            if len(q) > 1:
                return q.pop(0)
            return q[0]

        monkeypatch.setattr(pdc, "get", fake_get)

    def hits(self, path):
        return self.calls.count(path)

    def test_429_then_200_passes(self):
        self.script["/health/live"] = [
            (429, {"retry-after": "3"}, "", ""),
            (200, {}, json.dumps({"status": "ok"}), ""),
        ]
        r = pdc.check_live("http://127.0.0.1", 5)
        self.assertEqual(r["state"], "PASS")
        self.assertEqual(self.hits("/health/live"), 2)
        self.assertEqual(self.sleeps, [3.0])

    def test_429_twice_is_throttled_overall_not_fail(self):
        self.script["/health/live"] = [(429, {"retry-after": "2"}, "", "")]
        r = pdc.check_live("http://127.0.0.1", 5)
        self.assertEqual(r["state"], "THROTTLED")
        self.assertIn("HTTP 429", r["detail"])
        self.assertEqual(pdc.overall([r]), "QUIET")
        self.assertNotEqual(pdc.overall([r]), "FAIL")
        self.assertNotEqual(pdc.overall([r]), "PASS with UNVERIFIED")
        self.assertEqual(self.hits("/health/live"), 2)
        self.assertEqual(self.sleeps, [2.0])

    def test_retry_after_over_cap_is_not_retried(self):
        self.script["/health"] = [(429, {"retry-after": "86400"}, "", "")]
        r = pdc.check_health("http://127.0.0.1", 5, None, datetime.now(timezone.utc))[0]
        self.assertEqual(self.sleeps, [])
        self.assertEqual(self.hits("/health"), 1)
        self.assertEqual(r["state"], "THROTTLED")
        self.assertIn("retry skipped", r["detail"])
        self.assertEqual(pdc._retries_left, pdc.DEFAULT_RETRY_BUDGET)  # a skipped retry spends no budget

    def test_retry_after_at_cap_still_retries_once(self):
        self.script["/health"] = [(429, {"retry-after": "30"}, "", "")]
        pdc.check_health("http://127.0.0.1", 5, None, datetime.now(timezone.utc))
        self.assertEqual(self.sleeps, [30.0])
        self.assertEqual(self.hits("/health"), 2)

    def test_copper_header_without_retry_after_is_not_retried(self):
        # A host block with no Retry-After counts as 300 s, over the cap.
        self.script["/health"] = [(429, {"copper-block-reason": "OverClassSpam"}, "", "")]
        pdc.check_health("http://127.0.0.1", 5, None, datetime.now(timezone.utc))
        self.assertEqual(self.sleeps, [])
        self.assertEqual(self.hits("/health"), 1)

    def test_plain_429_still_retries_with_default_wait(self):
        self.script["/health"] = [(429, {}, '{"error":"rate"}', "")]
        pdc.check_health("http://127.0.0.1", 5, None, datetime.now(timezone.utc))
        self.assertEqual(self.sleeps, [pdc.RETRY_DEFAULT_WAIT])
        self.assertEqual(self.hits("/health"), 2)

    def test_exactly_one_retry(self):
        self.script["/health/live"] = [
            (429, {"retry-after": "1"}, "", ""),
            (429, {"retry-after": "1"}, "", ""),
            (429, {"retry-after": "1"}, "", ""),
        ]
        pdc.check_live("http://127.0.0.1", 5)
        self.assertEqual(self.hits("/health/live"), 2)
        self.assertEqual(self.sleeps, [1.0])

    def test_overall_throttled_only_is_quiet(self):
        res = [
            pdc.result("health_live", "PASS", '200 {"status":"ok"}'),
            pdc.result("login_hsts", "THROTTLED", "HTTP 429 rate limited", rate_limited=True),
        ]
        self.assertEqual(pdc.overall(res), "QUIET")
        self.assertNotEqual(pdc.overall(res), "PASS with UNVERIFIED")

    def test_login_429_then_200_without_hsts_fails(self):
        self.script["/login"] = [
            (429, {"retry-after": "1"}, "", ""),
            (200, {}, "login", ""),
        ]
        r = pdc.check_login("http://127.0.0.1", 5)
        self.assertEqual(r["state"], "FAIL")
        self.assertIn("no Strict-Transport-Security", r["detail"])
        self.assertEqual(self.hits("/login"), 2)

    def test_login_hsts_read_from_429(self):
        self.script["/login"] = [
            (429, {"strict-transport-security": "max-age=31536000", "retry-after": "1"}, "", ""),
        ]
        r = pdc.check_login("http://127.0.0.1", 5)
        self.assertEqual(r["state"], "PASS")
        self.assertIn("HSTS", r["detail"])
        self.assertFalse(r["answered"])

    def test_login_429_without_hsts_is_throttled(self):
        self.script["/login"] = [(429, {"retry-after": "1"}, "", "")]
        r = pdc.check_login("http://127.0.0.1", 5)
        self.assertEqual(r["state"], "THROTTLED")
        self.assertEqual(pdc.overall([r]), "QUIET")
        self.assertNotEqual(pdc.overall([r]), "FAIL")

    def test_watch_single_throttled_run_is_not_a_regression(self):
        now = datetime.now().astimezone()
        a = argparse.Namespace(out_dir=self.tmp, pin="a" * 40, quiet_baseline=True)
        ok = pdc.result("login_hsts", "PASS", "200, HSTS max-age=31536000")
        with contextlib.redirect_stdout(io.StringIO()):
            rc = pdc.watch(a, [ok], now, "report")
        self.assertEqual(rc, 0)
        throttled = pdc.result(
            "login_hsts", "THROTTLED", "HTTP 429 rate limited", rate_limited=True)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = pdc.watch(a, [throttled], now, "report")
        self.assertEqual(rc, 0)
        self.assertNotIn("ALERT", buf.getvalue())


class TestHostLockWiring(Base):
    """post_deploy_check.py probes through scripts/host_lock.py (shared state under HOST_LOCK_DIR)."""

    def hl_state(self):
        with open(os.path.join(os.environ["HOST_LOCK_DIR"], "state.json")) as f:
            return json.load(f)

    def test_open_window_sends_nothing_and_reports_quiet_not_skipped(self):
        hl = pdc.host_lock
        os.makedirs(os.environ["HOST_LOCK_DIR"])
        self.clock[0] += 3600  # what run_pdc will do, so the window below is open during the run
        st = {}
        hl.note_response(st, "bakery.sourflour.org", 429,
                         {"Retry-After": "300", "copper-block-reason": "OverClassSpam"})
        self.clock[0] -= 3600
        hl._save(st)
        rc, out = self.run_pdc(site())
        self.assertEqual(Handler.seen, [])
        self.assertEqual(self.sleeps, [])  # no PROBE_DELAY sleeps either
        for name in SITE_CHECKS:
            self.assertIn(f"| {name} | QUIET | QUIET: host quiet window until ", out)
        self.assertIn("429 from bakery.sourflour.org, copper-block-reason OverClassSpam", out)
        self.assertNotIn("SKIPPED", out)
        self.assertNotIn("| THROTTLED |", out)
        self.assertIn("Overall: **QUIET**", out)
        self.assertNotIn("PASS with UNVERIFIED", out)
        self.assertEqual(rc, 0, out)

    def caller_log(self):
        with open(os.path.join(os.environ["HOST_LOCK_DIR"], "callers.jsonl")) as f:
            return [json.loads(ln) for ln in f.read().splitlines()]

    def test_checker_probes_are_logged_with_host_and_path_only(self):
        rc, out = self.run_pdc(site())
        recs = self.caller_log()
        self.assertTrue(recs)
        self.assertEqual({r["outcome"] for r in recs}, {"sent"})
        self.assertIn("/health/live", {r["path"] for r in recs})
        self.assertTrue(all(r["host"] == "127.0.0.1" and r["caller"]["pid"] == os.getpid() for r in recs))
        self.assertTrue(all("?" not in r["path"] and "#" not in r["path"] for r in recs))

    def test_quiet_precheck_skips_are_logged(self):
        hl = pdc.host_lock
        os.makedirs(os.environ["HOST_LOCK_DIR"])
        self.clock[0] += 3600
        st = {}
        hl.note_response(st, "bakery.sourflour.org", 429, {"Retry-After": "300"})
        self.clock[0] -= 3600
        hl._save(st)
        self.run_pdc(site())
        recs = self.caller_log()
        self.assertTrue(recs)
        self.assertEqual({(r["outcome"], r["reason"]) for r in recs}, {("skipped", "quiet")})
        self.assertIn("/health/live", {r["path"] for r in recs})

    def test_quiet_precheck_skip_logs_caller_tag(self):
        hl = pdc.host_lock
        os.makedirs(os.environ["HOST_LOCK_DIR"])
        self.clock[0] += 3600
        st = {}
        hl.note_response(st, "bakery.sourflour.org", 429, {"Retry-After": "300"})
        self.clock[0] -= 3600
        hl._save(st)
        self.assertNotIn("HOST_LOCK_CALLER", os.environ)
        self.run_pdc(site())
        recs = self.caller_log()
        self.assertTrue(recs)
        self.assertTrue(all(r["outcome"] == "skipped" and r["reason"] == "quiet" for r in recs))
        self.assertTrue(all(r["caller"]["tag"] == "post-deploy-check" for r in recs))
        os.environ["HOST_LOCK_CALLER"] = "platform-watch"
        # a second quiet run with an explicit tag
        Path(os.environ["HOST_LOCK_DIR"], "callers.jsonl").write_text("")
        self.run_pdc(site())
        recs = self.caller_log()
        self.assertTrue(recs)
        self.assertTrue(all(r["caller"]["tag"] == "platform-watch" for r in recs))
        self.assertFalse(any(r["caller"]["tag"] == "post-deploy-check" for r in recs))

    def test_quiet_is_its_own_signature_state_and_escalates(self):
        hl = pdc.host_lock
        os.makedirs(os.environ["HOST_LOCK_DIR"])

        def open_window():
            st = hl._load()
            hl.note_response(st, "staging.sourflour.org", 429, {"Retry-After": "600"})
            hl._save(st)
        self.run_pdc(site(), "--watch", "--quiet-baseline")
        for run in (1, 2, 3):
            self.clock[0] += 3600
            open_window()
            self.clock[0] -= 3600
            rc, out = self.run_pdc(site(), "--watch")
            self.assertEqual(rc, 0, f"run {run}: {out}")
            with open(os.path.join(self.out, "watch-state.json")) as f:
                sig = json.load(f)["signature"]
            self.assertEqual(sig["health"], "QUIET")
            self.assertNotIn("BLIND", out)
            self.assertNotIn("FAIL", out)
        self.assertNotIn("health: PASS -> QUIET", out)  # only run 1 printed the change
        self.clock[0] += 3600
        open_window()
        self.clock[0] -= 3600
        rc, out = self.run_pdc(site(), "--watch")
        self.assertEqual(rc, 1, out)  # a window stuck open for 4 runs is BLIND: it alerts, but it is not FAIL
        self.assertIn("- health: BLIND: not checked for 4 runs (host quiet window)", out)
        self.assertNotIn("FAIL", out)

    def test_host_block_429_opens_window_for_rest_of_run(self):
        routes = site(**{"/health": (429, {"Retry-After": "300", "copper-block-reason": "OverClassSpam"}, "")})
        rc, out = self.run_pdc(routes)
        paths = [p for _m, p, _c, _a in Handler.seen]
        self.assertEqual(paths, ["/health/live", "/health"])
        self.assertIn("| health_live | PASS |", out)
        self.assertIn("| health | THROTTLED | HTTP 429 rate limited; Retry-After 300 s", out)
        self.assertIn("| login_hsts | QUIET |", out)
        st = self.hl_state()
        self.assertEqual(st["last_host_block"]["kind"], "host_block")
        self.assertEqual(st["longest_retry_after_s"], 300.0)
        self.assertAlmostEqual(st["quiet_until"] - st["quiet_set_at"], 300.0)

    def test_app_only_429_records_but_opens_no_window(self):
        routes = site(**{"/health": (429, {"Content-Type": "application/json"}, '{"error":"rate limited"}')})
        rc, out = self.run_pdc(routes)
        self.assertNotIn("| QUIET |", out)
        self.assertEqual(self.hits("/health"), 2)  # retried once after the 5 s default wait
        st = self.hl_state()
        self.assertEqual(st["last_app_429"]["kind"], "app_only")
        self.assertNotIn("quiet_until", st)
        self.assertEqual(rc, 0, out)

    def test_short_host_block_waited_out_then_retried(self):
        routes = site(**{"/health": [(429, {"Retry-After": "3"}, ""), (200, {}, json.dumps(HEALTH_OK))]})
        rc, out = self.run_pdc(routes)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.sleeps, [3.0])
        self.assertEqual(self.hits("/health"), 2)
        self.assertNotIn("| QUIET |", out)

    def test_http_date_retry_after_within_cap_waits_that_long(self):
        from email.utils import formatdate
        when = formatdate(self.clock[0] + 3600 + 20, usegmt=True)  # 20 s after the run starts
        routes = site(**{"/health/live": [(429, {"Retry-After": when}, ""), (200, {}, json.dumps({"status": "ok"}))]})
        rc, out = self.run_pdc(routes)
        self.assertEqual(rc, 0, out)
        self.assertEqual(len(self.sleeps), 1)
        self.assertAlmostEqual(self.sleeps[0], 20.0, delta=1.0)
        self.assertEqual(self.hits("/health/live"), 2)

    def hits(self, path):
        return sum(1 for _m, p, _c, _a in Handler.seen if p == path)

    def test_lock_busy_fails_rest_of_run_fast(self):
        import fcntl
        self.assertEqual(pdc.CHECKER_LOCK_WAIT, 30.0)
        self.assertLess(pdc.CHECKER_LOCK_WAIT, pdc.host_lock.DEFAULT_LOCK_WAIT_S)
        d = os.environ["HOST_LOCK_DIR"]
        os.makedirs(d)
        with unittest.mock.patch.object(pdc, "CHECKER_LOCK_WAIT", 0.3), \
                open(os.path.join(d, "lock"), "a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)  # a stuck holder
            t = time.monotonic()
            rc, out = self.run_pdc(site())
            took = time.monotonic() - t
        self.assertEqual(Handler.seen, [])
        self.assertLess(took, 0.3 * 3)  # one 0.3 s wait for the whole run, not one per GET (11 GETs)
        self.assertIn("| health_live | FAIL | no answer (host lock busy for over 0.3 s; no probe sent)", out)
        self.assertIn("later probes in this run not sent", out)
        self.assertIn("| deployed_sha | FAIL |", out)
        self.assertIn("host lock busy", out)
        self.assertNotIn("| deployed_sha | UNVERIFIED |", out)
        self.assertNotIn("deployed SHA cannot be seen from outside yet", out)
        # status_page stays INFO for any no-answer (predates this branch); the detail already names the busy lock
        self.assertIn("| status_page | INFO | no answer (host lock busy", out)
        self.assertEqual(rc, 1, out)
        rc, out = self.run_pdc(site())  # main() resets the flag: the next run probes again
        self.assertIn("| health_live | PASS |", out)

    def test_lock_busy_skip_is_written_to_caller_log(self):
        import fcntl
        d = os.environ["HOST_LOCK_DIR"]
        os.makedirs(d, exist_ok=True)
        with unittest.mock.patch.object(pdc, "CHECKER_LOCK_WAIT", 0.2), \
                open(os.path.join(d, "lock"), "a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            rc, out = self.run_pdc(site())
        self.assertIn("later probes in this run not sent", out)
        log = Path(d) / "callers.jsonl"
        recs = [json.loads(ln) for ln in log.read_text().splitlines()]
        busy = [r for r in recs if r["outcome"] == "skipped" and r["reason"] == "busy"]
        self.assertGreaterEqual(len(busy), 2)  # first LockBusy, then fail-fast skips
        self.assertTrue(all(r["outcome"] == "skipped" and r["reason"] == "busy" for r in recs))
        paths = {r["path"] for r in recs}
        self.assertIn("/health/live", paths)
        self.assertTrue(paths - {"/health/live"})  # at least one later probe was logged as skipped

    def test_lock_busy_skip_logs_caller_tag(self):
        import fcntl
        d = os.environ["HOST_LOCK_DIR"]
        os.makedirs(d, exist_ok=True)
        self.assertNotIn("HOST_LOCK_CALLER", os.environ)
        with unittest.mock.patch.object(pdc, "CHECKER_LOCK_WAIT", 0.2), \
                open(os.path.join(d, "lock"), "a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            rc, out = self.run_pdc(site())
        self.assertIn("later probes in this run not sent", out)
        recs = [json.loads(ln) for ln in (Path(d) / "callers.jsonl").read_text().splitlines()]
        busy = [r for r in recs if r["outcome"] == "skipped" and r["reason"] == "busy"]
        self.assertGreaterEqual(len(busy), 2)  # first LockBusy, then fail-fast skips
        self.assertTrue(all(r["caller"]["tag"] == "post-deploy-check" for r in busy))
        # explicit tag on the fail-fast skip path (get() log_event) and on run_probe
        os.environ["HOST_LOCK_CALLER"] = "platform-watch"
        Path(d, "callers.jsonl").write_text("")
        with unittest.mock.patch.object(pdc, "CHECKER_LOCK_WAIT", 0.2), \
                open(os.path.join(d, "lock"), "a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            rc, out = self.run_pdc(site())
        self.assertIn("later probes in this run not sent", out)
        recs = [json.loads(ln) for ln in (Path(d) / "callers.jsonl").read_text().splitlines()]
        busy = [r for r in recs if r["outcome"] == "skipped" and r["reason"] == "busy"]
        self.assertGreaterEqual(len(busy), 2)
        self.assertTrue(all(r["caller"]["tag"] == "platform-watch" for r in busy))
        self.assertFalse(any(r["caller"]["tag"] == "post-deploy-check" for r in recs))

    def test_checker_defaults_host_lock_caller_when_unset(self):
        self.assertNotIn("HOST_LOCK_CALLER", os.environ)
        rc, out = self.run_pdc(site())
        self.assertEqual(rc, 0, out)
        self.assertNotIn("HOST_LOCK_CALLER", os.environ)
        recs = [json.loads(ln) for ln in (Path(os.environ["HOST_LOCK_DIR"]) / "callers.jsonl").read_text().splitlines()]
        self.assertTrue(recs)
        self.assertTrue(all(r["caller"]["tag"] == "post-deploy-check" for r in recs))

    def test_explicit_platform_watch_wins_over_post_deploy_check_default(self):
        os.environ["HOST_LOCK_CALLER"] = "platform-watch"
        rc, out = self.run_pdc(site())
        self.assertEqual(rc, 0, out)
        self.assertEqual(os.environ["HOST_LOCK_CALLER"], "platform-watch")
        recs = [json.loads(ln) for ln in (Path(os.environ["HOST_LOCK_DIR"]) / "callers.jsonl").read_text().splitlines()]
        self.assertTrue(recs)
        self.assertTrue(all(r["caller"]["tag"] == "platform-watch" for r in recs))
        self.assertFalse(any(r["caller"]["tag"] == "post-deploy-check" for r in recs))

    def test_empty_host_lock_caller_falls_back_to_post_deploy_check(self):
        os.environ["HOST_LOCK_CALLER"] = ""
        rc, out = self.run_pdc(site())
        self.assertEqual(rc, 0, out)
        self.assertEqual(os.environ.get("HOST_LOCK_CALLER"), "")
        recs = [json.loads(ln) for ln in (Path(os.environ["HOST_LOCK_DIR"]) / "callers.jsonl").read_text().splitlines()]
        self.assertTrue(recs)
        self.assertTrue(all(r["caller"]["tag"] == "post-deploy-check" for r in recs))

    def test_whitespace_host_lock_caller_falls_back_to_post_deploy_check(self):
        os.environ["HOST_LOCK_CALLER"] = " \t "
        rc, out = self.run_pdc(site())
        self.assertEqual(rc, 0, out)
        self.assertEqual(os.environ.get("HOST_LOCK_CALLER"), " \t ")
        recs = [json.loads(ln) for ln in (Path(os.environ["HOST_LOCK_DIR"]) / "callers.jsonl").read_text().splitlines()]
        self.assertTrue(recs)
        self.assertTrue(all(r["caller"]["tag"] == "post-deploy-check" for r in recs))

    def test_unwritable_host_lock_dir_is_transient_no_answer_not_a_crash(self):
        parent = os.path.join(self.tmp, "nowrite")
        os.makedirs(parent, mode=0o500)
        os.chmod(parent, 0o500)
        old = os.environ["HOST_LOCK_DIR"]
        os.environ["HOST_LOCK_DIR"] = os.path.join(parent, "host-lock")
        try:
            rc, out = self.run_pdc(site())
        finally:
            os.environ["HOST_LOCK_DIR"] = old
            os.chmod(parent, 0o700)
        self.assertEqual(Handler.seen, [])
        self.assertIn("host lock state unusable", out)
        self.assertIn("| health_live | FAIL | no answer (", out)
        self.assertIn("| deployed_sha | FAIL |", out)
        self.assertNotIn("| deployed_sha | UNVERIFIED |", out)
        self.assertEqual(rc, 1, out)

    def test_probes_stamp_shared_state(self):
        self.run_pdc(site())
        self.assertEqual(self.hl_state()["last_probe_end"], self.clock[0])


if __name__ == "__main__":
    unittest.main()


class CheckerSourceTests(unittest.TestCase):
    """checker_source reports which code ran; INFO only, so it never alerts."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, "scripts"))
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], check=True, env=child_env())
        self.script = os.path.join(self.repo, "scripts", "post_deploy_check.py")
        self.write("v1\n")
        self.g("add", "-A")
        self.g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c0")

    def g(self, *a):
        return subprocess.run(["git", "-C", self.repo, *a], check=True, capture_output=True, text=True, env=child_env()).stdout.strip()

    def write(self, text):
        with open(self.script, "w") as fh:
            fh.write(text)

    def row(self):
        r = pdc.check_checker_source(self.script)
        self.assertEqual(r["name"], "checker_source")
        self.assertEqual(r["state"], "INFO")
        return r["detail"]

    def test_clean_main(self):
        d = self.row()
        self.assertIn("clean main", d)
        self.assertNotIn("NOT ON MAIN", d)

    def test_untracked_file_is_still_clean(self):
        with open(os.path.join(self.repo, "2026-11-12 06:29:00"), "w"):
            pass
        self.assertIn("clean main", self.row())

    def test_uncommitted_checker_flags_dirty_and_differs(self):
        self.write("v2\n")
        d = self.row()
        self.assertIn("UNCOMMITTED CHANGES in 1 tracked file(s)", d)
        self.assertIn("CHECKER DIFFERS FROM MAIN", d)
        self.assertNotIn("clean main", d)

    def test_other_branch_flags_not_on_main(self):
        self.g("checkout", "-q", "-b", "mid-merge")
        self.write("v3\n")
        self.g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "c1")
        d = self.row()
        self.assertIn("NOT ON MAIN (on mid-merge)", d)
        self.assertIn("CHECKER DIFFERS FROM MAIN", d)
        self.assertNotIn("UNCOMMITTED", d)

    def test_export_not_git(self):
        exp = os.path.join(self.tmp, "export", "scripts")
        os.makedirs(exp)
        d = pdc.check_checker_source(os.path.join(exp, "post_deploy_check.py"))["detail"]
        self.assertIn("not a git checkout", d)

    def test_info_row_never_enters_signature(self):
        r = pdc.check_checker_source(self.script)
        self.assertEqual(pdc.signature([r]), {})
        self.assertEqual(pdc.overall([r]), "PASS")


class GitHelperTests(unittest.TestCase):
    def test_missing_git_is_127(self):
        def boom(*a, **k):
            raise FileNotFoundError("git")
        with unittest.mock.patch.object(pdc.subprocess, "run", boom):
            self.assertEqual(pdc.git("/nowhere", "status"), (127, ""))
            self.assertEqual(pdc.check_checker_source("/nowhere/scripts/x.py")["state"], "INFO")

    def test_unavailable_git_never_fails_pin(self):
        for code in (124, 127):
            with unittest.mock.patch.object(pdc, "git", lambda *a, c=code: (c, "")), \
                    unittest.mock.patch.object(pdc.os.path, "isdir", lambda p: True):
                rows = pdc.check_pin("/repo", "a" * 40, None, "abc1234")
            self.assertEqual([r["state"] for r in rows], ["UNVERIFIED"], code)
            self.assertIn(f"rc {code}", rows[0]["detail"])

    def test_unavailable_git_mid_check_is_unverified(self):
        # rev-parse and cat-file work, then merge-base or the tree read hangs.
        for hang_on in ("merge-base", "main^{tree}"):
            def fake(repo, *a, h=hang_on):
                if h in a:
                    return 124, ""
                if a[:2] == ("rev-list", "--count"):
                    return 0, "3"
                return 0, "f" * 40
            with unittest.mock.patch.object(pdc, "git", fake), \
                    unittest.mock.patch.object(pdc.os.path, "isdir", lambda p: True):
                rows = pdc.check_pin("/repo", "a" * 40, None, "fffffff")
            self.assertNotIn("FAIL", [r["state"] for r in rows], hang_on)
            self.assertIn("UNVERIFIED", [r["state"] for r in rows], hang_on)

    def test_hung_git_is_124(self):
        def hang(*a, **k):
            raise subprocess.TimeoutExpired("git", 30)
        with unittest.mock.patch.object(pdc.subprocess, "run", hang):
            self.assertEqual(pdc.git("/nowhere", "status"), (124, ""))


class ArchiveWrapperTests(unittest.TestCase):
    """scripts/run_checker_from_main.sh runs main's checker from a temp archive and stamps main's SHA."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp()
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(os.path.join(self.repo, "scripts"))
        subprocess.run(["git", "init", "-q", "-b", "main", self.repo], check=True, env=child_env())
        for name in ("post_deploy_check.py", "host_lock.py"):
            src = Path(__file__).resolve().parents[1] / "scripts" / name
            Path(self.repo, "scripts", name).write_text(src.read_text())
        self.g("add", "-A")
        self.g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "c0")
        self.main = self.g("rev-parse", "main")
        self.wrapper = str(Path(__file__).resolve().parents[1] / "scripts" / "run_checker_from_main.sh")

    def g(self, *a):
        return subprocess.run(["git", "-C", self.repo, *a], check=True, capture_output=True, text=True, env=child_env()).stdout.strip()

    def run_wrapper(self, *args):
        env = child_env(HELLO_DB_REPO=self.repo, TMPDIR=self.tmp)
        env.pop("CHECKER_ARCHIVE_SHA", None)
        return subprocess.run(["bash", self.wrapper, *args], capture_output=True, text=True, env=env, timeout=60)

    def test_runs_main_not_working_copy_and_stamps_sha(self):
        # A dirty working copy on another branch must not be what runs.
        self.g("checkout", "-q", "-b", "side")
        Path(self.repo, "scripts", "post_deploy_check.py").write_text("raise SystemExit('working copy ran')\n")
        p = self.run_wrapper("--pin", self.main, "--base", "http://127.0.0.1:9", "--allow-loopback-http",
                             "--out-dir", os.path.join(self.tmp, "out"), "--timeout", "1", "--probe-delay", "0")
        self.assertNotIn("working copy ran", p.stdout + p.stderr)
        self.assertIn(f"clean archive of main {self.main}", p.stdout)
        self.assertEqual(p.returncode, 1)  # nothing listens on :9, so the run FAILs; rc passes through
        left = [n for n in os.listdir(self.tmp) if n.startswith("pdc-main-")]
        self.assertEqual(left, [])  # temp archive cleaned up

    def test_runs_committed_main_not_head_of_other_branch(self):
        # A committed change on a checked-out side branch must not be what runs (kills HEAD-not-main mutants).
        self.g("checkout", "-q", "-b", "side")
        Path(self.repo, "scripts", "post_deploy_check.py").write_text("raise SystemExit('side branch ran')\n")
        self.g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "side")
        side = self.g("rev-parse", "HEAD")
        self.assertNotEqual(side, self.main)
        p = self.run_wrapper("--pin", self.main, "--base", "http://127.0.0.1:9", "--allow-loopback-http",
                             "--out-dir", os.path.join(self.tmp, "out"), "--timeout", "1", "--probe-delay", "0")
        self.assertNotIn("side branch ran", p.stdout + p.stderr)
        self.assertIn(f"clean archive of main {self.main}", p.stdout)
        self.assertNotIn(side, p.stdout)

    def test_bad_repo_exits_nonzero(self):
        env = child_env(HELLO_DB_REPO=os.path.join(self.tmp, "nope"))
        p = subprocess.run(["bash", self.wrapper, "--pin", self.main], capture_output=True, text=True, env=env, timeout=30)
        self.assertNotEqual(p.returncode, 0)

    def test_env_stamp_requires_full_sha(self):
        exp = os.path.join(self.tmp, "export", "scripts", "x.py")
        with unittest.mock.patch.dict(os.environ, {"CHECKER_ARCHIVE_SHA": "abc123"}):
            self.assertIn("not a git checkout", pdc.check_checker_source(exp)["detail"])


class TestWatchLock(Base):
    """One watch at a time: a second run sends no requests and leaves watch-state.json alone."""

    def state(self):
        p = os.path.join(self.out, "watch-state.json")
        return open(p, "rb").read() if os.path.exists(p) else None

    def test_held_lock_skips_without_probes_or_state_write(self):
        import fcntl
        self.run_pdc(site(), "--watch")  # baseline run writes watch-state.json
        before = self.state()
        self.assertIsNotNone(before)
        Handler.seen = []
        with open(os.path.join(self.out, "watch.lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            rc, out = self.run_pdc(site(**{"/health": (500, {}, "")}), "--watch")
        self.assertEqual(rc, 0)
        self.assertIn("watch SKIPPED: another watch run is in progress; no probes sent", out)
        self.assertEqual(Handler.seen, [])
        self.assertEqual(self.state(), before)

    def test_lock_is_released_after_a_run(self):
        self.run_pdc(site(), "--watch")
        Handler.seen = []
        rc, out = self.run_pdc(site(), "--watch")
        self.assertNotIn("SKIPPED", out)
        self.assertTrue(Handler.seen)

    def test_rerun_inside_min_gap_skips_without_probes_or_state_write(self):
        self.run_pdc(site(), "--watch")
        before = self.state()
        Handler.seen = []
        rc, out = self.run_pdc(site(**{"/health": (500, {}, "")}), "--watch", "--min-watch-gap", "1800")
        self.assertEqual(rc, 0)
        self.assertIn("watch SKIPPED: last watch run was 0 min ago (under 30); no probes sent", out)
        self.assertEqual(Handler.seen, [])
        self.assertEqual(self.state(), before)

    def test_run_after_min_gap_probes(self):
        self.run_pdc(site(), "--watch")
        p = os.path.join(self.out, "watch-state.json")
        old = time.time() - 1801
        os.utime(p, (old, old))
        Handler.seen = []
        rc, out = self.run_pdc(site(), "--watch", "--min-watch-gap", "1800")
        self.assertNotIn("SKIPPED", out)
        self.assertTrue(Handler.seen)

    def test_first_watch_run_is_not_skipped_by_gap(self):
        rc, out = self.run_pdc(site(), "--watch", "--min-watch-gap", "1800")
        self.assertNotIn("watch SKIPPED", out)
        self.assertTrue(Handler.seen)

    def run_default_gap(self, routes, *extra, refused_probes=None):
        """Like run_pdc but with --min-watch-gap omitted, so the real default applies."""
        Handler.routes = routes
        extras = list(extra)
        has_flag = any(a == "--refused-probes" or str(a).startswith("--refused-probes=") for a in extras)
        has_no = "--no-refused-probes" in extras
        if refused_probes is None:  # --refused-probes is rejected with --watch, so watch runs never get it
            refused_probes = not has_flag and not has_no and "--watch" not in extras
        if refused_probes and not has_flag:
            extras.extend(["--refused-probes", "deploy"])
        self.clock[0] += 3600  # expire the refused-probes cap; watch gap uses file mtime, not this clock
        argv = ["--pin", self.pin, "--base", self.base, "--allow-loopback-http",
                "--repo", self.repo, "--out-dir", self.out, "--timeout", "5", "--probe-delay", "0", *extras]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = pdc.main(argv)
        return rc, buf.getvalue()

    def age_state(self, seconds):
        p = os.path.join(self.out, "watch-state.json")
        old = time.time() - seconds
        os.utime(p, (old, old))

    def test_default_min_watch_gap_is_20_minutes(self):
        self.assertEqual(pdc.DEFAULT_MIN_WATCH_GAP, 1200.0)

    def test_default_gap_skips_a_quick_rerun(self):
        self.run_default_gap(site(), "--watch")
        before = self.state()
        Handler.seen = []
        rc, out = self.run_default_gap(site(**{"/health": (500, {}, "")}), "--watch")
        self.assertEqual(rc, 0)
        self.assertIn("watch SKIPPED: last watch run was 0 min ago (under 20); no probes sent", out)
        self.assertEqual(Handler.seen, [])
        self.assertEqual(self.state(), before)

    def test_default_gap_keeps_scheduled_runs_25_minutes_apart(self):
        self.run_default_gap(site(), "--watch")
        self.age_state(25 * 60)
        Handler.seen = []
        rc, out = self.run_default_gap(site(), "--watch")
        self.assertNotIn("SKIPPED", out)
        self.assertTrue(Handler.seen)

    def test_force_bypasses_gap(self):
        self.run_default_gap(site(), "--watch")
        Handler.seen = []
        rc, out = self.run_default_gap(site(), "--watch", "--force")
        self.assertNotIn("SKIPPED", out)
        self.assertTrue(Handler.seen)

    def test_force_does_not_bypass_lock(self):
        import fcntl
        self.run_default_gap(site(), "--watch")
        before = self.state()
        Handler.seen = []
        with open(os.path.join(self.out, "watch.lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            rc, out = self.run_default_gap(site(), "--watch", "--force")
        self.assertEqual(rc, 0)
        self.assertIn("watch SKIPPED: another watch run is in progress; no probes sent", out)
        self.assertEqual(Handler.seen, [])
        self.assertEqual(self.state(), before)

    def test_min_watch_gap_rejects_nan_inf_negative(self):
        for bad in ("nan", "inf", "-1"):
            err = io.StringIO()
            with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(err):
                pdc.main(["--pin", self.pin, "--base", self.base, "--allow-loopback-http", "--min-watch-gap=" + bad])
            self.assertEqual(cm.exception.code, 2, bad)
            self.assertIn("--min-watch-gap must be 0 or more seconds", err.getvalue())

    def test_non_watch_run_ignores_gap(self):
        self.run_pdc(site(), "--watch")
        Handler.seen = []
        rc, out = self.run_pdc(site(), "--min-watch-gap", "1800")
        self.assertNotIn("SKIPPED", out)
        self.assertTrue(Handler.seen)


def table_names(out):
    names = []
    for ln in out.splitlines():
        if not ln.startswith("| ") or ln.startswith("| Check") or ln.startswith("|---"):
            continue
        names.append(ln.split("|")[1].strip())
    return names


class TestQuietRollup(Base):
    def test_overall_precedence(self):
        fail = pdc.result("health", "FAIL", "jobs failed")
        pending = pdc.result("health_live", "PENDING", "no answer yet")
        quiet = pdc.result("login_hsts", "QUIET", "QUIET: host quiet window until 4:43 PM PST",
                           rate_limited=True)
        throttled = pdc.result("health_live", "THROTTLED", "HTTP 429 rate limited", rate_limited=True)
        unverified = pdc.result("origin_main", "UNVERIFIED", "no --origin-tree given")
        ok = pdc.result("pin_on_main", "PASS", "pin is on main")
        info = pdc.result("checker_source", "INFO", "clean archive")
        self.assertEqual(pdc.overall([fail, quiet, unverified]), "FAIL")
        self.assertEqual(pdc.overall([fail, pending, quiet]), "FAIL")
        self.assertEqual(pdc.overall([pending, quiet, unverified]), "PENDING")
        self.assertEqual(pdc.overall([quiet, unverified, ok, info]), "QUIET")
        self.assertEqual(pdc.overall([throttled, unverified, ok]), "QUIET")
        self.assertEqual(pdc.overall([unverified, ok, info]), "PASS with UNVERIFIED")
        self.assertEqual(pdc.overall([ok, info]), "PASS")

    def test_overall_matches_the_1638_quiet_throttled_report(self):
        # The 4:38 PM PT report listed overall PASS with UNVERIFIED while health_live was
        # THROTTLED and eight checks were QUIET. That rollup must be QUIET.
        res = [
            pdc.result("health_live", "THROTTLED", "HTTP 429 rate limited", rate_limited=True),
            pdc.result("health", "QUIET", "QUIET: host quiet window until 4:43 PM PST",
                       rate_limited=True),
            pdc.result("jobs_failed", "QUIET", "QUIET: host quiet window until 4:43 PM PST",
                       rate_limited=True),
            pdc.result("data", "QUIET", "QUIET: host quiet window until 4:43 PM PST",
                       rate_limited=True),
            pdc.result("scheduler", "QUIET", "QUIET: host quiet window until 4:43 PM PST",
                       rate_limited=True),
            pdc.result("login_hsts", "QUIET", "QUIET: host quiet window until 4:43 PM PST",
                       rate_limited=True),
            pdc.result("status_page", "QUIET", "QUIET: host quiet window until 4:43 PM PST",
                       rate_limited=True),
            pdc.result("refused /.env", "QUIET", "QUIET: host quiet window until 4:43 PM PST",
                       rate_limited=True),
            pdc.result("deployed_sha", "QUIET", "QUIET: host quiet window until 4:43 PM PST",
                       rate_limited=True),
            pdc.result("pin_on_main", "PASS", "pin is on box main"),
            pdc.result("origin_main", "UNVERIFIED", "no --origin-tree given"),
            pdc.result("checker_source", "INFO", "clean archive"),
        ]
        self.assertEqual(pdc.overall(res), "QUIET")
        self.assertNotEqual(pdc.overall(res), "PASS with UNVERIFIED")
        self.assertNotEqual(pdc.overall(res), "PASS")

    def test_all_quiet_run_lists_every_expected_check_and_overall_is_quiet(self):
        hl = pdc.host_lock
        os.makedirs(os.environ["HOST_LOCK_DIR"])
        self.clock[0] += 3600
        st = {}
        hl.note_response(st, "bakery.sourflour.org", 429,
                         {"Retry-After": "300", "copper-block-reason": "OverClassSpam"})
        self.clock[0] -= 3600
        hl._save(st)
        rc, out = self.run_pdc(site())
        self.assertEqual(rc, 0, out)
        self.assertEqual(Handler.seen, [])
        self.assertIn("Overall: **QUIET**", out)
        self.assertNotIn("PASS with UNVERIFIED", out)
        names = table_names(out)
        self.assertEqual(names, list(EXPECTED_CHECKS), names)
        for name in ("health_live", "health", "jobs_failed", "data", "scheduler",
                     "login_hsts", "status_page", "refused /.env", "refused /platform.db",
                     "refused /.git/", "refused /.git/HEAD", "deployed_sha"):
            self.assertIn(f"| {name} | QUIET |", out)
        self.assertIn("| pin_on_main | PASS |", out)
        self.assertIn("| origin_main | UNVERIFIED |", out)
        self.assertIn("| checker_source | INFO |", out)

    def test_jobs_failed_stays_in_the_table_when_health_is_throttled(self):
        rc, out = self.run_pdc(site(**{
            "/health": (429, {"Retry-After": "300", "copper-block-reason": "OverClassSpam"}, ""),
        }))
        self.assertEqual(rc, 0, out)
        self.assertIn("| health | THROTTLED |", out)
        self.assertIn("| jobs_failed | THROTTLED |", out)
        self.assertIn("| data | THROTTLED |", out)
        self.assertIn("| scheduler | THROTTLED |", out)
        names = table_names(out)
        self.assertEqual(names, list(EXPECTED_CHECKS), names)
        self.assertIn("Overall: **QUIET**", out)

    def test_busy_lock_deployed_sha_fail_is_transient(self):
        import fcntl
        d = os.environ["HOST_LOCK_DIR"]
        os.makedirs(d)
        with unittest.mock.patch.object(pdc, "CHECKER_LOCK_WAIT", 0.2), \
                open(os.path.join(d, "lock"), "a") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX)
            r = pdc.check_sha(self.base, 5, self.pin)
        self.assertEqual(r["state"], "FAIL")
        self.assertTrue(r["transient"], r)
        self.assertIs(r["transient"], True)
        self.assertIn("host lock busy", r["detail"])
        self.assertIn("deployed SHA not checked", r["detail"])

    def test_quiet_message_unusable_dir_is_transient_no_answer(self):
        # Hits the except around quiet_message() in get(): _load raises HostLockIOError.
        not_a_dir = os.path.join(self.tmp, "not-a-dir")
        with open(not_a_dir, "w") as f:
            f.write("x")
        old = os.environ["HOST_LOCK_DIR"]
        os.environ["HOST_LOCK_DIR"] = not_a_dir
        try:
            rc, out = self.run_pdc(site())
        finally:
            os.environ["HOST_LOCK_DIR"] = old
        self.assertEqual(Handler.seen, [])
        self.assertIn("host lock state unusable", out)
        self.assertIn("| health_live | FAIL | no answer (", out)
        self.assertEqual(rc, 1, out)

    def test_health_5xx_lists_children_as_unverified(self):
        rc, out = self.run_pdc(site(**{"/health": (503, {}, "down")}))
        self.assertEqual(rc, 1, out)
        self.assertIn("| health | FAIL | HTTP 503", out)
        for name in ("jobs_failed", "data", "scheduler"):
            self.assertIn(f"| {name} | UNVERIFIED | not checked; /health did not return 200 (HTTP 503)", out)
        self.assertEqual(table_names(out), list(EXPECTED_CHECKS), table_names(out))

    def test_health_no_answer_lists_children_as_unverified(self):
        import socket
        sock = socket.socket()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()
        dead = f"http://127.0.0.1:{port}"
        Handler.routes = site()
        self.clock[0] += 3600
        argv = ["--pin", self.pin, "--base", dead, "--allow-loopback-http",
                "--repo", self.repo, "--out-dir", self.out, "--timeout", "1",
                "--probe-delay", "0", "--min-watch-gap", "0"]
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = pdc.main(argv)
        out = buf.getvalue()
        self.assertEqual(rc, 1, out)
        self.assertIn("| health | FAIL | no answer (", out)
        for name in ("jobs_failed", "data", "scheduler"):
            self.assertIn(f"| {name} | UNVERIFIED | not checked; /health did not return 200 (", out)
        self.assertEqual(table_names(out), list(EXPECTED_CHECKS), table_names(out))

    def test_health_200_not_json_lists_children_as_unverified(self):
        rc, out = self.run_pdc(site(**{"/health": (200, {}, "not-json")}))
        self.assertEqual(rc, 1, out)
        self.assertIn("| health | FAIL | 200 but not JSON", out)
        for name in ("jobs_failed", "data", "scheduler"):
            self.assertIn(f"| {name} | UNVERIFIED | not checked; /health returned 200 but not JSON", out)
        self.assertEqual(table_names(out), list(EXPECTED_CHECKS), table_names(out))

    def test_quiet_and_throttled_health_children_go_blind_on_their_own(self):
        # Rows come from health_children(), not hand-built results, so a mutant that
        # drops rate_limited on the child rows fails this test.
        now = datetime.now().astimezone()
        for name in ("jobs_failed", "data", "scheduler"):
            self.assertEqual(pdc.escalate_after(name), 4, name)
        cases = (
            (pdc.QUIET, "QUIET: host quiet window until 4:43 PM PST", "QUIET"),
            (429, "retry skipped", "THROTTLED"),
        )
        for status, err, state in cases:
            out_dir = os.path.join(self.tmp, state.lower())
            os.makedirs(out_dir, exist_ok=True)
            a = argparse.Namespace(out_dir=out_dir, pin="a" * 40, quiet_baseline=True)
            kids = pdc.health_children(status, err)
            self.assertEqual([r["name"] for r in kids], ["jobs_failed", "data", "scheduler"])
            self.assertTrue(all(r["rate_limited"] for r in kids), kids)
            self.assertTrue(all(r["state"] == state for r in kids), kids)

            for run in ("r1", "r2", "r3"):
                with contextlib.redirect_stdout(io.StringIO()):
                    rc = pdc.watch(a, pdc.health_children(status, err), now, run)
                self.assertEqual(rc, 0, f"{state} {run}")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = pdc.watch(a, pdc.health_children(status, err), now, "r4")
            out = buf.getvalue()
            self.assertEqual(rc, 1, out)
            self.assertIn("ALERT", out)
            for n in ("jobs_failed", "data", "scheduler"):
                self.assertIn(f"- {n}: BLIND: not checked for 4 runs (host quiet window)", out, out)
                self.assertIn(f"{n}: {state} -> BLIND", out)

    def test_overall_names_skipped_and_does_not_treat_it_as_pass(self):
        skipped = pdc.result("refused /.env", "SKIPPED", "skipped by --no-refused-probes, runs after deploy")
        fail = pdc.result("health", "FAIL", "jobs failed")
        pending = pdc.result("health_live", "PENDING", "no answer yet")
        quiet = pdc.result("login_hsts", "QUIET", "QUIET: host quiet window until 4:43 PM PST",
                           rate_limited=True)
        throttled = pdc.result("health_live", "THROTTLED", "HTTP 429 rate limited", rate_limited=True)
        unverified = pdc.result("origin_main", "UNVERIFIED", "no --origin-tree given")
        ok = pdc.result("pin_on_main", "PASS", "pin is on main")
        info = pdc.result("checker_source", "INFO", "clean archive")
        # SKIPPED is named in the overall line, never counted as PASS or as UNVERIFIED.
        self.assertEqual(pdc.overall([ok, skipped, info]), "PASS with SKIPPED")
        self.assertEqual(pdc.overall([unverified, ok, skipped]), "PASS with UNVERIFIED and SKIPPED")
        self.assertEqual(pdc.overall([quiet, unverified, skipped]), "QUIET, refused probes skipped")
        self.assertEqual(pdc.overall([throttled, skipped, ok]), "QUIET, refused probes skipped")
        self.assertEqual(pdc.overall([pending, skipped, quiet]), "PENDING, refused probes skipped")
        self.assertEqual(pdc.overall([fail, skipped, ok]), "FAIL, refused probes skipped")
        self.assertNotEqual(pdc.overall([ok, skipped]), "PASS")
        self.assertNotEqual(pdc.overall([ok, skipped]), "PASS with UNVERIFIED")
        self.assertNotEqual(pdc.overall([unverified, skipped]), "PASS")
        self.assertNotEqual(pdc.overall([unverified, skipped]), "PASS with UNVERIFIED")
        self.assertNotEqual(pdc.overall([unverified, skipped]), "PASS with SKIPPED")
        self.assertNotEqual(pdc.overall([fail, skipped]), "PASS")
        self.assertNotEqual(pdc.overall([fail, skipped]), "PASS with SKIPPED")
        self.assertNotEqual(pdc.overall([fail, skipped]), "PASS with UNVERIFIED and SKIPPED")
        self.assertNotEqual(pdc.overall([ok, info]), "PASS with SKIPPED")


class TestNoRefusedProbes(Base):
    """--no-refused-probes skips scanner-shaped paths; default also skips unless opted in."""

    SKIP_REASON = "skipped by --no-refused-probes, runs after deploy"

    def hits(self, path):
        return sum(1 for _m, p, _c, _a in Handler.seen if p == path)

    def test_flag_sends_no_refused_path_requests_and_rows_are_skipped(self):
        rc, out = self.run_pdc(site(), "--no-refused-probes")
        self.assertEqual(rc, 0, out)
        for p in pdc.REFUSED_PATHS:
            self.assertEqual(self.hits(p), 0, p)
            self.assertIn(f"| refused {p} | SKIPPED | {self.SKIP_REASON} |", out)
            self.assertNotIn(f"| refused {p} | PASS", out)
            self.assertNotIn(f"| refused {p} | FAIL", out)
        self.assertGreater(self.hits("/health/live"), 0)
        self.assertGreater(self.hits("/health"), 0)
        self.assertIn("Overall: **PASS with UNVERIFIED and SKIPPED**", out)
        self.assertNotIn("Overall: **PASS with UNVERIFIED**\n", out + "\n")
        self.assertNotIn("Overall: **PASS**\n", out + "\n")

    def test_default_sends_no_refused_path_requests(self):
        # A 200 on /.env must not be requested (and must not fail) when the opt-in flag is off.
        rc, out = self.run_pdc(site(**{"/.env": (200, {}, "secret")}), refused_probes=False)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.hits("/.env"), 0)
        for p in pdc.REFUSED_PATHS:
            self.assertEqual(self.hits(p), 0, p)
            self.assertIn(f"| refused {p} | SKIPPED | {pdc.REFUSED_SKIP_NOT_REQUESTED} |", out)
            self.assertNotIn(f"| refused {p} | PASS", out)
            self.assertNotIn(f"| refused {p} | FAIL", out)
        self.assertIn("Overall: **PASS with UNVERIFIED and SKIPPED**", out)

    def test_watch_without_the_opt_in_flag_sends_no_refused_requests(self):
        rc, out = self.run_pdc(site(), "--watch", "--quiet-baseline", refused_probes=False)
        self.assertEqual(rc, 0, out)
        for p in pdc.REFUSED_PATHS:
            self.assertEqual(self.hits(p), 0, p)

    def test_flag_does_not_request_even_when_the_path_would_fail(self):
        rc, out = self.run_pdc(site(**{"/.env": (200, {}, "secret")}), "--no-refused-probes")
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.hits("/.env"), 0)
        self.assertIn("| refused /.env | SKIPPED |", out)
        self.assertNotIn("| refused /.env | FAIL", out)

    def test_signature_includes_skipped_not_as_pass(self):
        rows = [pdc.result("refused /.env", "SKIPPED", self.SKIP_REASON),
                pdc.result("pin_on_main", "PASS", "pin is on main")]
        self.assertEqual(pdc.signature(rows)["refused /.env"], "SKIPPED")
        self.assertNotEqual(pdc.signature(rows)["refused /.env"], "PASS")
        self.assertEqual(pdc.signature(rows)["pin_on_main"], "PASS")

    def seed_refused_signature(self, state):
        """A baseline watch run, then refused rows set to state in watch-state.json, as a state
        file from before the gate (when watch runs still probed refused paths) would have them."""
        self.run_pdc(site(), "--watch", "--quiet-baseline")
        path = os.path.join(self.out, "watch-state.json")
        with open(path) as f:
            st = json.load(f)
        for p in pdc.REFUSED_PATHS:
            st["signature"]["refused " + p] = state
        with open(path, "w") as f:
            json.dump(st, f)

    def test_watch_pass_to_skipped_is_changed_not_gone(self):
        self.seed_refused_signature("PASS")
        Handler.seen = []
        rc, out = self.run_pdc(site(), "--watch", "--no-refused-probes")
        self.assertEqual(rc, 0, out)
        self.assertTrue(out.startswith("CHANGED"), out)
        self.assertNotIn("RECOVERED", out)
        head = out.splitlines()[0]
        self.assertIn(", overall PASS with UNVERIFIED and SKIPPED, pin ", head)
        self.assertTrue(head.endswith(", refused probes skipped, not checked"), head)
        changed = [ln for ln in out.splitlines() if ln.startswith("- changed: ")]
        for p in pdc.REFUSED_PATHS:
            self.assertEqual(self.hits(p), 0, p)
            self.assertIn(f"- changed: refused {p}: PASS -> SKIPPED", changed)
            self.assertNotIn(f"- changed: refused {p}: PASS -> gone", changed)
            self.assertNotIn(f"- changed: refused {p}: PASS -> PASS", changed)

    def test_watch_second_skipped_run_is_quiet(self):
        self.run_pdc(site(), "--watch", "--quiet-baseline")
        self.run_pdc(site(), "--watch", "--no-refused-probes")
        n = len(os.listdir(self.out))
        Handler.seen = []
        rc, out = self.run_pdc(site(), "--watch", "--no-refused-probes")
        self.assertEqual((rc, out), (0, ""))
        self.assertEqual(len(os.listdir(self.out)), n)
        for p in pdc.REFUSED_PATHS:
            self.assertEqual(self.hits(p), 0, p)

    def test_fail_then_skipped_is_changed_not_recovered(self):
        self.seed_refused_signature("PASS")
        self.run_pdc(site(), "--watch", "--no-refused-probes")
        path = os.path.join(self.out, "watch-state.json")
        with open(path) as f:
            st = json.load(f)
        st["signature"]["refused /.env"] = "FAIL"  # a leak seen by an older watch run
        with open(path, "w") as f:
            json.dump(st, f)
        Handler.seen = []
        rc, out = self.run_pdc(site(**{"/.env": (200, {}, "secret")}), "--watch", "--no-refused-probes")
        self.assertEqual(self.hits("/.env"), 0)
        self.assertEqual(rc, 1, out)  # not a clean recovery: the leak was not re-checked
        self.assertNotIn("RECOVERED", out)
        self.assertTrue(out.startswith("CHANGED"), out)
        head = out.splitlines()[0]
        self.assertIn(", overall PASS with UNVERIFIED and SKIPPED, pin ", head)
        self.assertTrue(head.endswith(", refused probes skipped, not checked"), head)
        self.assertNotIn("overall PASS,", head)
        self.assertIn("refused /.env: FAIL -> SKIPPED", out)
        self.assertNotIn("FAIL -> PASS", out)
        self.assertNotIn("FAIL -> gone", out)

    def test_watch_with_the_opt_in_flag_is_rejected_and_sends_nothing(self):
        # Low 7 on 791de96: --refused-probes=deploy is a one-shot after-deploy check; with --watch
        # it would probe scanner-shaped paths every hour, so the pair is a usage error (exit 2).
        for flag in (["--refused-probes", "deploy"], ["--refused-probes=deploy"]):
            Handler.seen = []
            err = io.StringIO()
            with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(err):
                self.run_pdc(site(), "--watch", *flag)
            self.assertEqual(cm.exception.code, 2, flag)
            self.assertIn("--refused-probes=deploy cannot be combined with --watch", err.getvalue())
            self.assertEqual(Handler.seen, [], flag)
            self.assertFalse(os.path.exists(os.path.join(self.out, "watch-state.json")), flag)

    def watch_sig(self):
        with open(os.path.join(self.out, "watch-state.json")) as f:
            return json.load(f)["signature"]

    def test_watch_skipped_then_probed_is_skipped_to_pass(self):
        # Through the CLI: the baseline is a real watch run (pdc.main, refused rows SKIPPED) and the
        # probes are a real one-shot --refused-probes=deploy run (pdc.main) against loopback. A
        # watch run can no longer probe refused paths (rejected with --watch) and a one-shot run
        # does not touch watch-state, so the next watch run stays SKIPPED and quiet. The
        # SKIPPED -> PASS rule is then checked by feeding the rows that one-shot CLI run really
        # produced (captured from its run_checks) to watch() on the state the CLI baseline wrote.
        rc, out = self.run_pdc(site(), "--watch", "--quiet-baseline")
        self.assertEqual(rc, 0, out)
        for p in pdc.REFUSED_PATHS:
            self.assertEqual(self.watch_sig()["refused " + p], "SKIPPED")
        Handler.seen = []
        captured, real_run_checks = [], pdc.run_checks

        def spy(a, now):
            rows = real_run_checks(a, now)
            captured.append(rows)
            return rows
        with unittest.mock.patch.object(pdc, "run_checks", spy):
            rc, out = self.run_pdc(site())  # one-shot, adds --refused-probes deploy
        self.assertEqual(rc, 0, out)
        for p in pdc.REFUSED_PATHS:
            self.assertEqual(self.hits(p), 1, p)
            self.assertIn(f"| refused {p} | PASS |", out)
            self.assertEqual(self.watch_sig()["refused " + p], "SKIPPED")  # one-shot left it
        rc, out = self.run_pdc(site(), "--watch")
        self.assertEqual(rc, 0, out)
        self.assertNotIn("CHANGED", out)
        rows = captured[0]
        self.assertEqual({r["state"] for r in rows if r["name"].startswith("refused ")}, {"PASS"})
        wa = argparse.Namespace(out_dir=self.out, pin=self.pin, quiet_baseline=True)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = pdc.watch(wa, rows, datetime.now().astimezone(), "report text")
        out = buf.getvalue()
        self.assertEqual(rc, 0, out)
        self.assertTrue(out.startswith("CHANGED"), out)
        changed = [ln for ln in out.splitlines() if ln.startswith("- changed: ")]
        for p in pdc.REFUSED_PATHS:
            self.assertIn(f"- changed: refused {p}: SKIPPED -> PASS", changed)
            self.assertNotIn(f"- changed: refused {p}: new -> PASS", changed)

    def _all_pass_routes(self):
        return site(**{"/health/version": (200, {}, json.dumps({"sha": self.pin}))})

    def test_all_pass_skipped_exact_overall_and_head(self):
        routes = self._all_pass_routes()
        rc, out = self.run_pdc(routes, "--no-refused-probes", "--origin-sha", "c" * 40,
                               "--origin-tree", self.tree)
        self.assertEqual(rc, 0, out)
        self.assertIn("- Overall: **PASS with SKIPPED**", out)
        self.assertNotIn("- Overall: **PASS**\n", out + "\n")
        self.assertNotIn("PASS with UNVERIFIED", out)

        now = datetime(2026, 11, 25, 10, 41, tzinfo=datetime.now().astimezone().tzinfo)
        pin = "a" * 40
        a = argparse.Namespace(out_dir=os.path.join(self.tmp, "exact-head"), pin=pin,
                               quiet_baseline=True)
        ok = [pdc.result("health_live", "PASS", "ok"),
              pdc.result("refused /.env", "PASS", "HTTP 404")]
        skipped = [pdc.result("health_live", "PASS", "ok"),
                   pdc.result("refused /.env", "SKIPPED", self.SKIP_REASON)]
        self.assertEqual(pdc.overall(skipped), "PASS with SKIPPED")
        with contextlib.redirect_stdout(io.StringIO()):
            rc = pdc.watch(a, ok, now, "r1")
        self.assertEqual(rc, 0)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = pdc.watch(a, skipped, now, "r2")
        self.assertEqual(rc, 0, buf.getvalue())
        head = buf.getvalue().splitlines()[0]
        self.assertEqual(
            head,
            "CHANGED platform.sourflour.org 2026-11-25 10:41 AM PT, "
            "overall PASS with SKIPPED, pin aaaaaaaaaaaa, "
            "refused probes skipped, not checked",
        )

    def test_fail_then_skipped_exact_head_and_nonzero_exit(self):
        now = datetime(2026, 11, 25, 10, 41, tzinfo=datetime.now().astimezone().tzinfo)
        pin = "a" * 40
        a = argparse.Namespace(out_dir=os.path.join(self.tmp, "fail-skip-head"), pin=pin,
                               quiet_baseline=True)
        ok = [pdc.result("health_live", "PASS", "ok"),
              pdc.result("refused /.env", "PASS", "HTTP 404")]
        leaked = [pdc.result("health_live", "PASS", "ok"),
                  pdc.result("refused /.env", "FAIL", "HTTP 200, expected 403 or 404")]
        skipped = [pdc.result("health_live", "PASS", "ok"),
                   pdc.result("refused /.env", "SKIPPED", self.SKIP_REASON)]
        with contextlib.redirect_stdout(io.StringIO()):
            pdc.watch(a, ok, now, "r1")
        with contextlib.redirect_stdout(io.StringIO()):
            rc = pdc.watch(a, leaked, now, "r2")
        self.assertEqual(rc, 1)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = pdc.watch(a, skipped, now, "r3")
        out = buf.getvalue()
        self.assertEqual(rc, 1, out)
        head = out.splitlines()[0]
        self.assertEqual(
            head,
            "CHANGED platform.sourflour.org 2026-11-25 10:41 AM PT, "
            "overall PASS with SKIPPED, pin aaaaaaaaaaaa, "
            "refused probes skipped, not checked",
        )
        self.assertIn("refused /.env: FAIL -> SKIPPED", out)
        self.assertNotIn("RECOVERED", out)
        self.assertNotIn("FAIL -> PASS", out)

    def test_fail_with_skipped_rows_still_exits_1(self):
        bad = json.loads(json.dumps(HEALTH_OK))
        bad["checks"]["jobs"]["failed"] = 1
        rc, out = self.run_pdc(site(**{"/health": (200, {}, json.dumps(bad))}), "--no-refused-probes")
        self.assertEqual(rc, 1, out)
        self.assertIn("- Overall: **FAIL, refused probes skipped**", out)
        self.assertNotIn("- Overall: **PASS", out)



class TestRefusedProbesGate(Base):
    """Refused-path probes are opt-in after a deploy, and capped at once per host per 60 minutes."""

    FLAG = ("--refused-probes", "deploy")
    DEFAULT_REASON = "not requested; run with --refused-probes=deploy after a deploy"
    NO_FLAG_REASON = "skipped by --no-refused-probes, runs after deploy"

    def hits(self, path):
        return sum(1 for _m, p, _c, _a in Handler.seen if p == path)

    def test_default_run_sends_zero_refused_requests(self):
        rc, out = self.run_pdc(site(**{"/.env": (200, {}, "open")}), refused_probes=False)
        self.assertEqual(rc, 0, out)
        for p in pdc.REFUSED_PATHS:
            self.assertEqual(self.hits(p), 0, p)
            self.assertIn(f"| refused {p} | SKIPPED | {self.DEFAULT_REASON} |", out)
            self.assertNotIn(f"| refused {p} | PASS", out)
            self.assertNotIn(f"| refused {p} | FAIL", out)
        self.assertGreater(self.hits("/health/live"), 0)
        self.assertIn("- Overall: **PASS with UNVERIFIED and SKIPPED**", out)
        self.assertNotIn("- Overall: **PASS with UNVERIFIED**\n", out + "\n")
        self.assertNotIn("- Overall: **PASS**\n", out + "\n")
        self.assertNotIn("- Overall: **PASS** ", out)

    def test_flag_run_sends_refused_probes(self):
        rc, out = self.run_pdc(site(), *self.FLAG)
        self.assertEqual(rc, 0, out)
        for p in pdc.REFUSED_PATHS:
            self.assertEqual(self.hits(p), 1, p)
            self.assertIn(f"| refused {p} | PASS | HTTP 404 |", out)
        Handler.seen = []
        rc, out = self.run_pdc(site(**{"/.env": (200, {}, "open")}), *self.FLAG)
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.hits("/.env"), 1)
        self.assertIn("| refused /.env | FAIL | HTTP 200", out)

    def test_second_flagged_run_within_60_min_sends_zero_and_is_skipped(self):
        rc, out = self.run_pdc(site(), *self.FLAG)
        self.assertEqual(rc, 0, out)
        first_hits = {p: self.hits(p) for p in pdc.REFUSED_PATHS}
        self.assertEqual(first_hits, {p: 1 for p in pdc.REFUSED_PATHS})
        host = "127.0.0.1"
        last = pdc.host_lock.refused_probes_last(host)
        self.assertGreater(last, 0)
        nxt = last + pdc.host_lock.REFUSED_PROBES_CAP_S
        reason = (
            f"skipped; last sent at {pdc.host_lock.clock_text(last)}, "
            f"next after {pdc.host_lock.clock_text(nxt)}"
        )
        Handler.seen = []
        rc, out = self.run_pdc(site(), *self.FLAG, clock_advance=60)
        self.assertEqual(rc, 0, out)
        for p in pdc.REFUSED_PATHS:
            self.assertEqual(self.hits(p), 0, p)
            self.assertIn(f"| refused {p} | SKIPPED | {reason} |", out)
            self.assertNotIn(f"| refused {p} | PASS", out)
        self.assertIn("- Overall: **PASS with UNVERIFIED and SKIPPED**", out)
        self.assertNotIn("- Overall: **PASS with UNVERIFIED**\n", out + "\n")
        self.assertNotIn("- Overall: **PASS**\n", out + "\n")

    def test_flagged_run_after_60_min_sends_again(self):
        rc, out = self.run_pdc(site(), *self.FLAG)
        self.assertEqual(rc, 0, out)
        Handler.seen = []
        rc, out = self.run_pdc(site(), *self.FLAG)  # run_pdc advances one hour
        self.assertEqual(rc, 0, out)
        for p in pdc.REFUSED_PATHS:
            self.assertEqual(self.hits(p), 1, p)
            self.assertIn(f"| refused {p} | PASS | HTTP 404 |", out)

    def test_no_refused_probes_still_skips_even_with_the_opt_in_flag(self):
        rc, out = self.run_pdc(site(**{"/.env": (200, {}, "open")}), "--no-refused-probes")
        self.assertEqual(rc, 0, out)
        for p in pdc.REFUSED_PATHS:
            self.assertEqual(self.hits(p), 0, p)
            self.assertIn(f"| refused {p} | SKIPPED | {self.NO_FLAG_REASON} |", out)
        # Both flags: the no-op skip flag still wins, so existing callers cannot be forced on.
        Handler.seen = []
        rc, out = self.run_pdc(site(**{"/.env": (200, {}, "open")}),
                               "--no-refused-probes", *self.FLAG)
        self.assertEqual(rc, 0, out)
        for p in pdc.REFUSED_PATHS:
            self.assertEqual(self.hits(p), 0, p)
            self.assertIn(f"| refused {p} | SKIPPED | {self.NO_FLAG_REASON} |", out)

    def test_unknown_refused_probes_value_is_rejected(self):
        err = io.StringIO()
        with self.assertRaises(SystemExit) as cm, contextlib.redirect_stderr(err):
            pdc.main(["--pin", self.pin, "--base", self.base, "--allow-loopback-http",
                      "--repo", self.repo, "--out-dir", self.out, "--timeout", "5",
                      "--probe-delay", "0", "--refused-probes", "always"])
        self.assertEqual(cm.exception.code, 2)
        err_text = err.getvalue()
        self.assertIn("--refused-probes", err_text)
        self.assertIn("invalid choice", err_text)
        self.assertIn("always", err_text)

    def test_watch_without_opt_in_sends_zero_refused_requests(self):
        rc, out = self.run_pdc(site(**{"/.env": (200, {}, "open")}), "--watch", "--quiet-baseline",
                               refused_probes=False)
        self.assertEqual(rc, 0, out)
        for p in pdc.REFUSED_PATHS:
            self.assertEqual(self.hits(p), 0, p)


class TestRefusedProbesFailClosed(Base):
    """Lows 5 and 6 on 791de96: the 60 minute cap fails closed, and the send is reserved (checked
    and recorded under one host-lock hold) BEFORE the first refused-path probe."""

    FLAG = ("--refused-probes", "deploy")
    HOST = "127.0.0.1"

    def hits(self, path):
        return sum(1 for _m, p, _c, _a in Handler.seen if p == path)

    def refused_hits(self):
        return sum(self.hits(p) for p in pdc.REFUSED_PATHS)

    def state_path(self):
        return Path(os.environ["HOST_LOCK_DIR"]) / "state.json"

    def assert_skipped(self, out, text):
        for p in pdc.REFUSED_PATHS:
            row = [ln for ln in out.splitlines() if ln.startswith(f"| refused {p} | ")]
            self.assertEqual(len(row), 1, out)
            self.assertIn("| SKIPPED | ", row[0])
            self.assertIn(text, row[0])

    def test_first_run_with_no_state_sends(self):
        self.assertFalse(Path(os.environ["HOST_LOCK_DIR"]).exists())
        rc, out = self.run_pdc(site(), *self.FLAG)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.refused_hits(), len(pdc.REFUSED_PATHS))

    def test_corrupt_state_json_skips_and_says_why(self):
        os.makedirs(os.environ["HOST_LOCK_DIR"])
        self.state_path().write_text("{corrupt")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc, out = self.run_pdc(site(), *self.FLAG, clock_advance=0)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.refused_hits(), 0)
        self.assert_skipped(out, "host lock state was corrupt (corrupt JSON)")
        self.assertIn("refused probes skipped; host lock state was corrupt", err.getvalue())

    def test_far_future_last_send_is_corrupt_and_skipped(self):
        os.makedirs(os.environ["HOST_LOCK_DIR"])
        far = T0 + 3600 + 3601  # run_pdc moves the clock 3600 first
        self.state_path().write_text(json.dumps({pdc.host_lock.REFUSED_PROBES_LAST_KEY: {self.HOST: far}}))
        rc, out = self.run_pdc(site(), *self.FLAG)
        self.assertEqual(self.refused_hits(), 0)
        self.assert_skipped(out, "far in the future")

    def test_near_future_last_send_is_capped(self):
        os.makedirs(os.environ["HOST_LOCK_DIR"])
        soon = T0 + 3600 + 120
        self.state_path().write_text(json.dumps({pdc.host_lock.REFUSED_PROBES_LAST_KEY: {self.HOST: soon}}))
        rc, out = self.run_pdc(site(), *self.FLAG)
        self.assertEqual(self.refused_hits(), 0)
        self.assert_skipped(out, pdc.refused_cap_reason(soon))

    def test_unreadable_state_skips_every_refused_probe(self):
        d = Path(os.environ["HOST_LOCK_DIR"])
        d.mkdir(mode=0o700)
        (d / "state.json").symlink_to(d / "elsewhere")
        rc, out = self.run_pdc(site(), *self.FLAG)
        self.assertEqual(len(Handler.seen), 0)  # every probe fails closed, not just the refused ones
        self.assert_skipped(out, "refused probes fail closed")

    def test_reservation_is_written_before_the_first_refused_probe(self):
        order = []
        real_reserve, real_raw = pdc.host_lock.reserve_refused_probes, pdc._raw_get

        def spy_reserve(host, wait=2.0):
            r = real_reserve(host, wait=wait)
            order.append(("reserve", pdc.host_lock.refused_probes_last(host)))
            return r

        def spy_raw(base, path, timeout):
            order.append(("get", path))
            return real_raw(base, path, timeout)
        with unittest.mock.patch.object(pdc.host_lock, "reserve_refused_probes", spy_reserve), \
                unittest.mock.patch.object(pdc, "_raw_get", spy_raw):
            rc, out = self.run_pdc(site(), *self.FLAG)
        first_refused = next(i for i, e in enumerate(order) if e[0] == "get" and e[1] in pdc.REFUSED_PATHS)
        i_res = next(i for i, e in enumerate(order) if e[0] == "reserve")
        self.assertLess(i_res, first_refused, order)
        self.assertGreater(order[i_res][1], 0)  # already recorded when the probes start

    def test_crash_mid_send_still_counts_toward_the_cap(self):
        class Crash(Exception):
            pass
        real_raw = pdc._raw_get

        def crash_on_git(base, path, timeout):
            if path == "/.git/":
                raise Crash("killed mid-send")
            return real_raw(base, path, timeout)
        with unittest.mock.patch.object(pdc, "_raw_get", crash_on_git):
            with self.assertRaises(Crash):
                self.run_pdc(site(), *self.FLAG)
        self.assertEqual(self.hits("/.env"), 1)
        self.assertGreater(pdc.host_lock.refused_probes_last(self.HOST), 0)
        Handler.seen = []
        rc, out = self.run_pdc(site(), *self.FLAG, clock_advance=60)
        self.assertEqual(self.refused_hits(), 0)
        self.assert_skipped(out, "skipped; last sent at ")

    def test_nothing_sent_releases_the_reservation(self):
        # Every refused path finds the quiet window open: nothing went out, so the cap is not used.
        self.clock[0] += 3600
        hl = pdc.host_lock
        os.makedirs(os.environ["HOST_LOCK_DIR"], exist_ok=True)
        st = hl._load()
        hl.note_response(st, "staging.sourflour.org", 429, {"Retry-After": "600"})
        hl._save(st)
        rc, out = self.run_pdc(site(), *self.FLAG, clock_advance=0)
        self.assertEqual(len(Handler.seen), 0)
        self.assertIn("| refused /.env | QUIET |", out)
        self.assertEqual(hl.refused_probes_last(self.HOST), 0.0)

    def test_out_of_range_last_send_does_not_crash_the_run(self):
        # Medium on 1f2976d: 1e12 made clock_text raise ValueError and 1e308 OverflowError inside
        # reserve_refused_probes, so every --refused-probes=deploy run crashed.
        for text in ("1e12", "1e308", "Infinity", "NaN", "-5"):
            with self.subTest(text=text):
                Handler.seen = []
                d = Path(os.environ["HOST_LOCK_DIR"])
                d.mkdir(mode=0o700, exist_ok=True)
                self.state_path().write_text('{"%s": {"%s": %s}}' % (
                    pdc.host_lock.REFUSED_PROBES_LAST_KEY, self.HOST, text))
                rc, out = self.run_pdc(site(), *self.FLAG)
                self.assertEqual(rc, 0, out)
                self.assertEqual(self.refused_hits(), 0)
                self.assert_skipped(out, "rewritten to now")
                self.assertNotIn("invalid time", out)
                last = json.loads(self.state_path().read_text())[pdc.host_lock.REFUSED_PROBES_LAST_KEY]
                self.assertEqual(last[self.HOST], self.clock[0])

    def test_busy_lock_at_release_is_not_reported_as_sent_next_run(self):
        # L1 on 1f2976d: nothing was sent, the lock stayed busy for the release, so the
        # reservation is recorded as pending and the next run undoes it instead of
        # reporting "last sent at".
        self.clock[0] += 3600
        hl = pdc.host_lock
        os.makedirs(os.environ["HOST_LOCK_DIR"], exist_ok=True)
        st = hl._load()
        hl.note_response(st, "staging.sourflour.org", 429, {"Retry-After": "600"})
        hl._save(st)
        real_release = hl.release_refused_probes

        def busy_release(res, wait=1.0, attempts=3):
            with unittest.mock.patch.object(hl, "_locked", side_effect=hl.LockBusy("host lock busy")):
                return real_release(res, wait=0.01, attempts=attempts)
        err = io.StringIO()
        with unittest.mock.patch.object(hl, "release_refused_probes", busy_release), \
                contextlib.redirect_stderr(err):
            rc, out = self.run_pdc(site(), *self.FLAG, clock_advance=0)
        self.assertEqual(len(Handler.seen), 0)
        self.assertIn("reservation not released (LockBusy", err.getvalue())
        self.assertGreater(hl.refused_probes_last(self.HOST), 0)  # still in state.json
        self.assertTrue((Path(os.environ["HOST_LOCK_DIR"]) / hl.RELEASE_PENDING_NAME).exists())
        Handler.seen = []
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc, out = self.run_pdc(site(), *self.FLAG, clock_advance=900)
        self.assertNotIn("last sent at", out)
        self.assertEqual(self.refused_hits(), len(pdc.REFUSED_PATHS))
        self.assertIn("undid refused-probes reservation not released last run", err.getvalue())

    def test_unusable_state_row_names_the_doc_section(self):
        # L4 on 1f2976d: the SKIPPED row tells the operator where the fix is written down.
        d = Path(os.environ["HOST_LOCK_DIR"])
        d.mkdir(mode=0o700)
        os.mkfifo(d / "state.json")
        rc, out = self.run_pdc(site(), *self.FLAG)
        self.assertEqual(len(Handler.seen), 0)
        self.assert_skipped(out, "see docs/deploy-dreamhost.md, Clearing an unusable host-lock state")

    def test_busy_lock_earlier_in_the_run_skips_without_reserving(self):
        with unittest.mock.patch.object(pdc, "_lock_busy", "host lock busy for over 30 s; no probe sent"):
            rows = pdc.check_refused(self.base, 1, requested=True)
        self.assertTrue(all(r["state"] == "SKIPPED" for r in rows), rows)
        self.assertEqual(pdc.host_lock.refused_probes_last(self.HOST), 0.0)
        self.assertEqual(self.refused_hits(), 0)


class TestStatusDirSandbox(Base):
    """Low on 791de96: calls to pdc.main without --out-dir must never write the real health/ dir."""

    def test_status_dir_and_host_lock_default_are_under_tmp(self):
        base = os.path.dirname(self.tmp) + os.sep  # pytest basetemp; conftest's iso dir sits beside tmp_path
        self.assertTrue(pdc.STATUS_DIR.startswith(base), pdc.STATUS_DIR)
        self.assertTrue(pdc.host_lock.DEFAULT_DIR.startswith(pdc.STATUS_DIR), pdc.host_lock.DEFAULT_DIR)
        self.assertEqual(os.environ["STATUS_DIR"], pdc.STATUS_DIR)
        self.assertNotEqual(pdc.STATUS_DIR, "/workspace/hello-db-status")

    def test_main_without_out_dir_writes_under_the_sandbox(self):
        Handler.routes = site()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            pdc.main(["--pin", self.pin, "--base", self.base, "--allow-loopback-http",
                      "--repo", self.repo, "--timeout", "5", "--probe-delay", "0"])
        written = os.listdir(os.path.join(pdc.STATUS_DIR, "health"))
        self.assertEqual(len([f for f in written if f.endswith(".md")]), 1, written)


class TestBlind(Base):
    """BLIND: QUIET or THROTTLED on 4 watch runs in a row. It alerts and exits 1 but is never FAIL."""

    PIN = "a" * 40
    NOW = datetime(2026, 11, 25, 10, 41, tzinfo=datetime.now().astimezone().tzinfo)
    REASON = "not checked for {n} runs (host quiet window)"
    SKIP_REASON = "skipped by --no-refused-probes, runs after deploy"

    def state(self):
        with open(os.path.join(self.out, "watch-state.json")) as f:
            return json.load(f)

    def hits(self, path):
        return sum(1 for _m, p, _c, _a in Handler.seen if p == path)

    # Rows for direct watch() calls.
    @staticmethod
    def quiet(name="health_live"):
        return pdc.result(name, "QUIET", "QUIET: host quiet window until 4:43 PM PST", rate_limited=True)

    @staticmethod
    def throttled(name="health_live"):
        return pdc.result(name, "THROTTLED", "HTTP 429 rate limited", rate_limited=True)

    @staticmethod
    def ok(name="pin_on_main"):
        return pdc.result(name, "PASS", "ok")

    def skipped(self):
        return pdc.result("refused /.env", "SKIPPED", self.SKIP_REASON)

    def args(self, name="w", quiet_baseline=False):
        return argparse.Namespace(out_dir=os.path.join(self.tmp, name), pin=self.PIN,
                                  quiet_baseline=quiet_baseline)

    LATER = datetime(2026, 11, 25, 10, 42, tzinfo=datetime.now().astimezone().tzinfo)

    def watch(self, a, rows, label="r", now=None):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = pdc.watch(a, rows, now or self.NOW, label)
        return rc, buf.getvalue()

    # Condition 1: where BLIND sits in the overall line.
    def test_state_name_and_exact_overall_strings(self):
        self.assertEqual(pdc.BLIND, "BLIND")
        blind = pdc.result("health_live", "BLIND", self.REASON.format(n=4))
        self.assertEqual(pdc.overall([blind, self.ok()]), "BLIND")
        self.assertEqual(pdc.overall([blind, self.skipped(), self.ok()]), "BLIND, refused probes skipped")

    def test_precedence_fail_blind_pending_quiet_pass(self):
        blind = pdc.result("health_live", "BLIND", self.REASON.format(n=4))
        fail = pdc.result("health", "FAIL", "jobs failed")
        pending = pdc.result("login_hsts", "PENDING", "no answer yet")
        unverified = pdc.result("origin_main", "UNVERIFIED", "no --origin-tree given")
        ok = self.ok()
        sk = self.skipped()
        self.assertEqual(pdc.overall([blind, fail, ok]), "FAIL")
        self.assertEqual(pdc.overall([blind, pending, ok]), "BLIND")
        self.assertEqual(pdc.overall([pending, blind, self.quiet("data")]), "BLIND")
        self.assertEqual(pdc.overall([blind, self.quiet("data")]), "BLIND")
        self.assertEqual(pdc.overall([blind, self.throttled("data")]), "BLIND")
        self.assertEqual(pdc.overall([pending, self.quiet("data")]), "PENDING")
        self.assertEqual(pdc.overall([self.quiet("data"), unverified]), "QUIET")
        for rows in ([blind, ok], [blind, unverified], [blind, unverified, sk], [blind, sk, ok], [ok, blind]):
            got = pdc.overall(rows)
            self.assertTrue(got.startswith("BLIND"), got)
            self.assertNotIn("PASS", got)

    def test_blind_never_rolls_up_as_a_pass_variant(self):
        blind = pdc.result("refused /.env", "BLIND", self.REASON.format(n=5))
        for extra in ([], [self.ok()], [pdc.result("origin_main", "UNVERIFIED", "x")], [self.skipped()],
                      [pdc.result("origin_main", "UNVERIFIED", "x"), self.skipped()]):
            got = pdc.overall([blind, *extra])
            for bad in ("PASS", "PASS with UNVERIFIED", "PASS with SKIPPED", "PASS with UNVERIFIED and SKIPPED"):
                self.assertNotEqual(got, bad)

    def test_signature_carries_blind(self):
        self.assertEqual(pdc.signature([pdc.result("health_live", "BLIND", "x")]), {"health_live": "BLIND"})

    # Row reason and threshold.
    def test_third_run_is_quiet_fourth_is_blind_with_exact_reason(self):
        a = self.args()
        for i in (1, 2, 3):
            rc, out = self.watch(a, [self.quiet(), self.ok()], f"r{i}")
            self.assertEqual(rc, 0, out)
            self.assertNotIn("BLIND", out)
        with open(os.path.join(a.out_dir, "watch-state.json")) as f:
            st = json.load(f)
        self.assertEqual(st["signature"]["health_live"], "QUIET")
        self.assertEqual(st["rate_limit_streak"], {"health_live": 3})
        rc, out = self.watch(a, [self.quiet(), self.ok()], "r4")
        self.assertEqual(rc, 1, out)
        self.assertIn("- health_live: BLIND: not checked for 4 runs (host quiet window)", out)
        self.assertIn("- changed: health_live: QUIET -> BLIND", out)
        rc, out = self.watch(a, [self.quiet(), self.ok()], "r5", now=self.LATER)
        self.assertEqual(rc, 1, out)
        self.assertEqual(
            out.splitlines(),
            ["UNCHANGED platform.sourflour.org 2026-11-25 10:42 AM PT, overall BLIND, pin aaaaaaaaaaaa"])
        with open(os.path.join(a.out_dir, "watch-state.json")) as f:
            self.assertEqual(json.load(f)["rate_limit_streak"], {"health_live": 5})

    def test_throttled_and_quiet_mix_counts_as_one_streak(self):
        a = self.args()
        for i, row in enumerate((self.quiet(), self.throttled(), self.quiet()), 1):
            self.assertEqual(self.watch(a, [row], f"r{i}")[0], 0)
        rc, out = self.watch(a, [self.throttled()], "r4")
        self.assertEqual(rc, 1, out)
        self.assertIn("health_live: BLIND: not checked for 4 runs (host quiet window)", out)

    def test_blind_never_becomes_fail_however_long(self):
        a = self.args()
        for i in range(1, 9):
            rc, out = self.watch(a, [self.quiet()], f"r{i}")
            self.assertNotIn("FAIL", out)
        with open(os.path.join(a.out_dir, "watch-state.json")) as f:
            st = json.load(f)
        self.assertEqual(st["signature"], {"health_live": "BLIND"})
        self.assertEqual(st["rate_limit_streak"], {"health_live": 8})

    # Exact head strings, one per rollup state, never with the skip said twice.
    def test_exact_head_blind(self):
        a = self.args()
        for i in (1, 2, 3):
            self.watch(a, [self.quiet(), self.ok()], f"r{i}")
        rc, out = self.watch(a, [self.quiet(), self.ok()], "r4")
        self.assertEqual(rc, 1)
        self.assertEqual(
            out.splitlines()[0],
            "ALERT platform.sourflour.org 2026-11-25 10:41 AM PT, overall BLIND, pin aaaaaaaaaaaa")

    def test_exact_head_blind_with_skipped_says_the_skip_once(self):
        a = self.args()
        for i in (1, 2, 3):
            self.watch(a, [self.quiet(), self.skipped()], f"r{i}")
        rc, out = self.watch(a, [self.quiet(), self.skipped()], "r4")
        self.assertEqual(rc, 1)
        head = out.splitlines()[0]
        self.assertEqual(
            head,
            "ALERT platform.sourflour.org 2026-11-25 10:41 AM PT, "
            "overall BLIND, refused probes skipped, pin aaaaaaaaaaaa")
        self.assertEqual(head.count("refused probes skipped"), 1)

    def test_exact_heads_fail_pending_quiet_with_skipped_do_not_double(self):
        # FAIL: first run, so BASELINE would hide nothing; a FAIL always prints ALERT.
        a = self.args("fail")
        rc, out = self.watch(a, [pdc.result("health", "FAIL", "jobs failed"), self.skipped()])
        self.assertEqual(rc, 1)
        self.assertEqual(
            out.splitlines()[0],
            "ALERT platform.sourflour.org 2026-11-25 10:41 AM PT, "
            "overall FAIL, refused probes skipped, pin aaaaaaaaaaaa")
        # PENDING: a transient failure on its first run.
        a = self.args("pending")
        self.watch(a, [self.ok("health"), self.skipped()], "r1")
        rc, out = self.watch(a, [pdc.result("health", "FAIL", "no answer (x)", transient=True), self.skipped()], "r2")
        self.assertEqual(rc, 0)
        self.assertEqual(out, "")  # a pending transient keeps its last known state, so it prints nothing
        self.assertEqual(pdc.overall([pdc.result("health", "PENDING", "x"), self.skipped()]),
                         "PENDING, refused probes skipped")
        # QUIET: a first quiet run after a PASS run.
        a = self.args("quiet")
        self.watch(a, [self.ok("health_live"), self.skipped()], "r1")
        rc, out = self.watch(a, [self.quiet(), self.skipped()], "r2")
        self.assertEqual(rc, 0)
        head = out.splitlines()[0]
        self.assertEqual(
            head,
            "CHANGED platform.sourflour.org 2026-11-25 10:41 AM PT, "
            "overall QUIET, refused probes skipped, pin aaaaaaaaaaaa")
        self.assertEqual(head.count("refused probes skipped"), 1)

    def test_pass_heads_with_skipped_keep_their_tail(self):
        # PASS rows say "SKIPPED" in the overall, not "refused probes skipped", so the tail stays.
        a = self.args("passtail")
        self.watch(a, [self.ok("health_live"), pdc.result("refused /.env", "PASS", "HTTP 404")], "r1")
        rc, out = self.watch(a, [self.ok("health_live"), self.skipped()], "r2")
        self.assertEqual(
            out.splitlines()[0],
            "CHANGED platform.sourflour.org 2026-11-25 10:41 AM PT, overall PASS with SKIPPED, "
            "pin aaaaaaaaaaaa, refused probes skipped, not checked")

    # Condition 2: only a real answer resets the streak.
    def test_streak_is_persisted_in_watch_state_json(self):
        a = self.args()
        self.watch(a, [self.quiet()], "r1")
        self.watch(a, [self.quiet()], "r2")
        with open(os.path.join(a.out_dir, "watch-state.json")) as f:
            self.assertEqual(json.load(f)["rate_limit_streak"], {"health_live": 2})

    def test_a_streak_from_an_old_state_file_carries_over(self):
        a = self.args()
        os.makedirs(a.out_dir)
        with open(os.path.join(a.out_dir, "watch-state.json"), "w") as f:
            json.dump({"signature": {"health_live": "THROTTLED"}, "rate_limit_streak": {"health_live": 3}}, f)
        rc, out = self.watch(a, [self.throttled()])
        self.assertEqual(rc, 1, out)
        self.assertIn("health_live: BLIND: not checked for 4 runs (host quiet window)", out)

    def test_real_answer_resets_the_streak(self):
        for answer in (self.ok("health_live"),
                       pdc.result("health_live", "FAIL", "HTTP 404"),
                       pdc.result("health_live", "UNVERIFIED", "no version endpoint"),
                       pdc.result("health_live", "INFO", "HTTP 404")):
            with self.subTest(answer=answer["state"]):
                a = self.args("ans-" + answer["state"])
                for i in (1, 2, 3):
                    self.watch(a, [self.quiet()], f"r{i}")
                self.watch(a, [answer], "ans")
                with open(os.path.join(a.out_dir, "watch-state.json")) as f:
                    self.assertEqual(json.load(f)["rate_limit_streak"], {})
                rc, out = self.watch(a, [self.quiet()], "after")
                self.assertNotIn("BLIND", out)
                self.assertEqual(rc, 0)

    def test_rows_without_a_verdict_do_not_reset_the_streak(self):
        no_verdict = {
            "skipped": self.skipped(),
            "transient": pdc.result("refused /.env", "FAIL", "no answer (timeout)", transient=True),
            "unchecked child": pdc.health_children(200, "200 but not JSON")[0],
            "status_page no answer": pdc.result("status_page", "INFO", "no answer (x)", answered=False),
            "throttled": self.throttled("refused /.env"),
            "quiet": self.quiet("refused /.env"),
        }
        for label, row in no_verdict.items():
            with self.subTest(label):
                row = dict(row, name="refused /.env")
                a = self.args("hold-" + label.replace(" ", "-"))
                for i in (1, 2, 3):
                    self.watch(a, [self.quiet("refused /.env")], f"r{i}")
                self.watch(a, [row], "between")
                with open(os.path.join(a.out_dir, "watch-state.json")) as f:
                    held = json.load(f)["rate_limit_streak"]["refused /.env"]
                self.assertIn(held, (3, 4), label)  # held at 3 (or 4 when the row itself is QUIET or THROTTLED)
                if label not in ("throttled", "quiet"):
                    self.assertEqual(held, 3)
                rc, out = self.watch(a, [self.quiet("refused /.env")], "after")
                self.assertEqual(rc, 1, f"{label}: {out}")

    def test_health_children_not_checked_rows_carry_no_verdict(self):
        for status in (None, 200, 404, 500):
            for r in pdc.health_children(status, "x"):
                self.assertFalse(r["answered"], (status, r))
        self.assertTrue(pdc.result("health", "PASS", "ok")["answered"])
        self.assertFalse(pdc.result("status_page", "INFO", "x", answered=False)["answered"])

    def test_status_page_with_no_answer_carries_no_verdict(self):
        with unittest.mock.patch.object(pdc, "get_health", return_value=(None, {}, "", "TimeoutError: x")):
            row = pdc.check_status_page("http://x", 1)
        self.assertEqual((row["state"], row["answered"]), ("INFO", False))
        with unittest.mock.patch.object(pdc, "get_health", return_value=(404, {}, "", "")):
            row = pdc.check_status_page("http://x", 1)
        self.assertEqual((row["state"], row["detail"], row["answered"]), ("INFO", "HTTP 404", True))
        with unittest.mock.patch.object(pdc, "get_health", return_value=(503, {}, "", "")):
            row = pdc.check_status_page("http://x", 1)
        self.assertEqual((row["state"], row["detail"], row["answered"]), ("INFO", "HTTP 503", False))
        with unittest.mock.patch.object(pdc, "get_health", return_value=(429, {}, "", "")):
            row = pdc.check_status_page("http://x", 1)
        self.assertEqual(row["state"], "THROTTLED")
        self.assertFalse(row["answered"])

    def test_skipped_run_between_quiet_runs_does_not_reset_via_loopback(self):
        # Every run is a real CLI watch run against loopback; nothing is seeded by hand. Watch runs
        # never probe refused paths, so the streak is built on health_live (3 real 429 runs). In
        # between come a watch run SKIPPED by the watch gap (no probes) and a run whose refused
        # rows are SKIPPED and whose health_live gets no verdict (a 503). Neither resets nor
        # counts, so the next 429 is the 4th quiet run and the row turns BLIND.
        self.run_pdc(site(), "--watch", "--quiet-baseline")
        slow = site(**{"/health/live": (429, {}, "slow down")})
        for run in (1, 2, 3):
            rc, out = self.run_pdc(slow, "--watch")
            self.assertEqual(rc, 0, f"run {run}: {out}")
        self.assertEqual(self.state()["rate_limit_streak"], {"health_live": 3})
        Handler.seen = []
        rc, out = self.run_pdc(slow, "--watch", "--min-watch-gap", "3600")
        self.assertEqual(rc, 0, out)
        self.assertIn("watch SKIPPED: last watch run was", out)
        self.assertEqual(Handler.seen, [])
        self.assertEqual(self.state()["rate_limit_streak"], {"health_live": 3})
        rc, out = self.run_pdc(site(**{"/health/live": (503, {}, "busy")}), "--watch", "--no-refused-probes")
        self.assertEqual(rc, 0, out)
        self.assertEqual(sum(self.hits(p) for p in pdc.REFUSED_PATHS), 0)
        for p in pdc.REFUSED_PATHS:
            self.assertEqual(self.state()["signature"]["refused " + p], "SKIPPED")
        self.assertEqual(self.state()["rate_limit_streak"], {"health_live": 3})  # not reset, not counted
        rc, out = self.run_pdc(slow, "--watch")
        self.assertEqual(rc, 1, out)
        self.assertIn("- health_live: BLIND: not checked for 4 runs (host quiet window)", out)

    def test_quiet_run_between_quiet_runs_does_not_reset_via_loopback(self):
        self.run_pdc(site(), "--watch", "--quiet-baseline")
        slow = site(**{"/health/live": (429, {}, "slow down")})
        for run in (1, 2, 3):
            self.run_pdc(slow, "--watch")
        rc, out = self.run_pdc(slow, "--watch")
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.state()["rate_limit_streak"], {"health_live": 4})

    def test_404_after_three_quiet_runs_resets_via_loopback(self):
        self.run_pdc(site(), "--watch", "--quiet-baseline")
        slow = site(**{"/health/live": (429, {}, "slow down")})
        for run in (1, 2, 3):
            self.run_pdc(slow, "--watch")
        self.run_pdc(site(), "--watch")
        self.assertEqual(self.state()["rate_limit_streak"], {})
        for run in (1, 2, 3):
            rc, out = self.run_pdc(slow, "--watch")
            self.assertEqual(rc, 0, f"run {run}: {out}")
        self.assertNotIn("BLIND", out)

    # Condition 3: a real content FAIL is FAIL on its first run, even after a BLIND streak.
    # (Watch runs no longer probe refused paths, so health_live carries the content FAIL.)
    def test_real_env_200_right_after_a_blind_streak_is_fail_on_the_first_run(self):
        self.run_pdc(site(), "--watch", "--quiet-baseline")
        slow = site(**{"/health/live": (429, {}, "slow down")})
        for run in (1, 2, 3):
            self.run_pdc(slow, "--watch")
        rc, out = self.run_pdc(slow, "--watch")
        self.assertEqual(rc, 1, out)
        self.assertEqual(self.state()["signature"]["health_live"], "BLIND")
        rc, out = self.run_pdc(site(**{"/health/live": (200, {}, "secret")}), "--watch")
        self.assertEqual(rc, 1, out)
        head = out.splitlines()[0]
        self.assertTrue(head.startswith("ALERT platform.sourflour.org "), head)
        self.assertIn(", overall FAIL, refused probes skipped, pin ", head)
        self.assertIn("- health_live: FAIL: 200 but body is not status ok", out)
        self.assertIn("- changed: health_live: BLIND -> FAIL", out)
        self.assertNotIn("BLIND ->", out.replace("BLIND -> FAIL", ""))
        self.assertEqual(self.state()["signature"]["health_live"], "FAIL")
        self.assertEqual(self.state()["rate_limit_streak"], {})  # a real answer reset it

    def test_real_env_200_is_fail_on_first_run_without_any_streak(self):
        # One-shot after-deploy run (the only mode that probes refused paths).
        rc, out = self.run_pdc(site(**{"/.env": (200, {}, "secret")}), "--refused-probes", "deploy")
        self.assertEqual(rc, 1, out)
        self.assertIn("| refused /.env | FAIL | HTTP 200", out)

    # Recovery rules.
    def test_blind_then_pass_is_recovered_and_exits_zero(self):
        a = self.args()
        for i in (1, 2, 3, 4):
            self.watch(a, [self.quiet(), self.ok()], f"r{i}")
        rc, out = self.watch(a, [self.ok("health_live"), self.ok()], "r5")
        self.assertEqual(rc, 0, out)
        self.assertTrue(out.startswith("RECOVERED platform.sourflour.org "), out)
        self.assertIn("health_live: BLIND -> PASS", out)

    def test_blind_then_skipped_is_changed_not_recovered_and_exits_one(self):
        a = self.args()
        for i in (1, 2, 3, 4):
            self.watch(a, [self.quiet("refused /.env"), self.ok()], f"r{i}")
        rc, out = self.watch(a, [self.skipped(), self.ok()], "r5")
        self.assertEqual(rc, 1, out)
        self.assertTrue(out.startswith("CHANGED platform.sourflour.org "), out)
        self.assertNotIn("RECOVERED", out)
        self.assertIn("refused /.env: BLIND -> SKIPPED", out)
        rc, out = self.watch(a, [self.skipped(), self.ok()], "r6")
        self.assertEqual((rc, out), (0, ""))

    def test_blind_then_still_quiet_is_not_recovery(self):
        a = self.args()
        for i in (1, 2, 3, 4):
            self.watch(a, [self.quiet(), self.ok()], f"r{i}")
        rc, out = self.watch(a, [self.throttled(), self.ok()], "r5")
        self.assertEqual(rc, 1)
        self.assertNotIn("RECOVERED", out)

    def test_blind_on_the_very_first_run_prints_even_with_quiet_baseline(self):
        a = self.args(quiet_baseline=True)
        os.makedirs(a.out_dir)
        with open(os.path.join(a.out_dir, "watch-state.json"), "w") as f:
            json.dump({"rate_limit_streak": {"health_live": 3}}, f)  # no signature: this is a first run
        rc, out = self.watch(a, [self.quiet()])
        self.assertEqual(rc, 1)
        self.assertTrue(out.startswith("ALERT platform.sourflour.org "), out)
        self.assertIn("health_live: BLIND: not checked for 4 runs (host quiet window)", out)

    def test_blind_via_the_cli_exits_one_and_prints_the_alert(self):
        self.run_pdc(site(), "--watch", "--quiet-baseline")
        routes = all_429()
        for run in (1, 2, 3):
            rc, out = self.run_pdc(routes, "--watch")
            self.assertEqual(rc, 0, out)
        rc, out = self.run_pdc(routes, "--watch")
        self.assertEqual(rc, 1, out)
        self.assertIn(", overall BLIND, refused probes skipped, pin ", out.splitlines()[0])
        self.assertNotIn("PASS with", out.splitlines()[0])

    def test_unchanged_blind_exact_line_writes_no_report(self):
        a = self.args("unch-blind")
        for i in (1, 2, 3, 4):
            self.watch(a, [self.quiet(), self.ok()], f"r{i}")
        before = set(os.listdir(a.out_dir))
        with unittest.mock.patch.object(pdc, "write_report", wraps=pdc.write_report) as wr:
            rc, out = self.watch(a, [self.quiet(), self.ok()], "r5", now=self.LATER)
        wr.assert_not_called()
        self.assertEqual(rc, 1, out)
        self.assertEqual(
            out.splitlines(),
            ["UNCHANGED platform.sourflour.org 2026-11-25 10:42 AM PT, overall BLIND, pin aaaaaaaaaaaa"])
        self.assertNotIn("- report:", out)
        self.assertNotIn("ALERT", out)
        self.assertEqual(set(os.listdir(a.out_dir)), before)

    def test_unchanged_fail_exact_line_writes_no_report(self):
        a = self.args("unch-fail")
        ok = [self.ok("health_live"), self.ok()]
        leaked = [pdc.result("health_live", "FAIL", "HTTP 200, expected 403 or 404"), self.ok()]
        self.watch(a, ok, "r1")
        rc, out = self.watch(a, leaked, "r2")
        self.assertEqual(rc, 1, out)
        self.assertTrue(out.startswith("ALERT"), out)
        before = set(os.listdir(a.out_dir))
        with unittest.mock.patch.object(pdc, "write_report", wraps=pdc.write_report) as wr:
            rc, out = self.watch(a, leaked, "r3", now=self.LATER)
        wr.assert_not_called()
        self.assertEqual(rc, 1, out)
        self.assertEqual(
            out.splitlines(),
            ["UNCHANGED platform.sourflour.org 2026-11-25 10:42 AM PT, overall FAIL, pin aaaaaaaaaaaa"])
        self.assertNotIn("- report:", out)
        self.assertNotIn("ALERT", out)
        self.assertEqual(set(os.listdir(a.out_dir)), before)

    def test_unchanged_blind_with_skipped_says_the_skip_once(self):
        a = self.args("unch-blind-skip")
        rows = [self.quiet(), self.skipped()]
        for i in (1, 2, 3, 4):
            self.watch(a, rows, f"r{i}")
        before = set(os.listdir(a.out_dir))
        with unittest.mock.patch.object(pdc, "write_report", wraps=pdc.write_report) as wr:
            rc, out = self.watch(a, rows, "r5", now=self.LATER)
        wr.assert_not_called()
        self.assertEqual(rc, 1, out)
        self.assertEqual(
            out.splitlines(),
            ["UNCHANGED platform.sourflour.org 2026-11-25 10:42 AM PT, "
             "overall BLIND, refused probes skipped, pin aaaaaaaaaaaa"])
        self.assertEqual(out.count("refused probes skipped"), 1)
        self.assertNotIn("not checked", out)
        self.assertEqual(set(os.listdir(a.out_dir)), before)

    def test_unchanged_pass_prints_nothing_and_exits_zero(self):
        a = self.args("unch-pass")
        rows = [self.ok("health_live"), self.ok()]
        self.watch(a, rows, "r1")
        before = set(os.listdir(a.out_dir))
        rc, out = self.watch(a, rows, "r2")
        self.assertEqual((rc, out), (0, ""))
        self.assertEqual(set(os.listdir(a.out_dir)), before)

    def test_unchanged_pass_with_skipped_prints_nothing(self):
        a = self.args("unch-pass-skip")
        rows = [self.ok("health_live"), self.skipped()]
        self.watch(a, rows, "r1")
        rc, out = self.watch(a, rows, "r2")
        self.assertEqual((rc, out), (0, ""))


    def test_standing_fail_unanswered_is_unchanged_exit_one(self):
        # Same Low 1 rule through watch() directly: an unanswered deployed_sha after a
        # standing FAIL must print one UNCHANGED line and exit 1, not stay silent at rc 0.
        a = self.args("stand-fail-unans")
        fail = pdc.result("deployed_sha", "FAIL", "/version says deadbeefdead, pin is aaaaaaaaaaaa")
        self.watch(a, [fail, self.ok("health_live")], "r1")
        unverified = pdc.result("deployed_sha", "UNVERIFIED",
                                "no version endpoint; deployed SHA cannot be seen from outside yet",
                                answered=False)
        rc, out = self.watch(a, [unverified, self.ok("health_live")], "r2", now=self.LATER)
        self.assertEqual(rc, 1, out)
        self.assertEqual(
            out.splitlines(),
            ["UNCHANGED platform.sourflour.org 2026-11-25 10:42 AM PT, overall FAIL, pin aaaaaaaaaaaa"])
        with open(os.path.join(a.out_dir, "watch-state.json")) as f:
            self.assertEqual(json.load(f)["signature"]["deployed_sha"], "FAIL")


class TestHostAnswered(Base):
    """A timeout, a 429 or a 5xx must never set answered=True on a host-probed row."""

    HOST_ROWS = (
        "health_live", "health", "jobs_failed", "data", "scheduler",
        "login_hsts", "status_page",
        *("refused " + p for p in pdc.REFUSED_PATHS),
        "deployed_sha",
    )
    # Rows a --watch run probes: refused paths are never probed by a watch run (SKIPPED).
    WATCH_HOST_ROWS = tuple(n for n in HOST_ROWS if not n.startswith("refused "))

    def state(self):
        with open(os.path.join(self.out, "watch-state.json")) as f:
            return json.load(f)

    def open_window(self):
        hl = pdc.host_lock
        os.makedirs(os.environ["HOST_LOCK_DIR"], exist_ok=True)
        st = hl._load()
        hl.note_response(st, "staging.sourflour.org", 429, {"Retry-After": "600"})
        hl._save(st)

    def quiet_runs(self, n):
        for _ in range(n):
            self.clock[0] += 3600
            self.open_window()
            self.clock[0] -= 3600
            rc, out = self.run_pdc(site(), "--watch")
        return rc, out

    def timeout_watch(self):
        return self.down_watch("timeout")

    def down_watch(self, kind):
        """One --watch run where every host GET is a timeout, 5xx, connection refused or DNS failure."""
        answers = {
            "timeout": (None, {}, "", "TimeoutError: timed out"),
            "5xx": (503, {}, "down", ""),
            "refused": (None, {}, "", "URLError: Connection refused"),
            "dns": (None, {}, "", "URLError: [Errno -2] Name or service not known"),
        }
        ret = answers[kind]
        with unittest.mock.patch.object(pdc, "_raw_get", return_value=ret):
            return self.run_pdc(site(), "--watch")

    def wipe_out(self):
        if os.path.isdir(self.out):
            for name in os.listdir(self.out):
                os.remove(os.path.join(self.out, name))

    def test_host_answered_literals(self):
        # Bounds: 199 is not an answer, 200 is; 3xx (301, 399) is a real redirect answer;
        # 428 and 499 are 4xx other than 429; 429 and 500 are not answers.
        unanswered = (None, pdc.QUIET, 199, 429, 500, 503)
        answered = (200, 201, 301, 399, 400, 401, 403, 404, 428, 499)
        for status in unanswered:
            self.assertFalse(pdc.host_answered(status), status)
        for status in answered:
            self.assertTrue(pdc.host_answered(status), status)

    def test_reviewer_quiet_then_full_site_timeout_holds_every_streak_and_does_not_post(self):
        # Reviewer's driver: QUIET x3, then a full-site timeout. Every host row, including
        # deployed_sha, holds at 3, and the watch prints nothing (no QUIET -> UNVERIFIED).
        self.run_pdc(site(), "--watch", "--quiet-baseline")
        self.quiet_runs(3)
        st = self.state()
        for name in self.WATCH_HOST_ROWS:
            self.assertEqual(st["rate_limit_streak"][name], 3, name)
            self.assertEqual(st["signature"][name], "QUIET", name)
        rc, out = self.timeout_watch()
        self.assertEqual((rc, out), (0, ""))
        st = self.state()
        for name in self.WATCH_HOST_ROWS:
            self.assertEqual(st["rate_limit_streak"][name], 3, name)
            self.assertEqual(st["signature"][name], "QUIET", name)
        # origin_main stays UNVERIFIED (local, no --origin-tree); no host row moved to UNVERIFIED.
        self.assertEqual(st["signature"]["origin_main"], "UNVERIFIED")

    def test_reviewer_full_site_timeout_on_an_existing_blind_streak_stays_blind(self):
        self.run_pdc(site(), "--watch", "--quiet-baseline")
        rc, out = self.quiet_runs(4)
        self.assertEqual(rc, 1, out)
        self.assertTrue(out.startswith("ALERT"), out)
        st = self.state()
        for name in self.WATCH_HOST_ROWS:
            self.assertEqual(st["signature"][name], "BLIND", name)
            self.assertEqual(st["rate_limit_streak"][name], 4, name)
        n_reports = len([f for f in os.listdir(self.out) if f.endswith(".md")])
        with unittest.mock.patch.object(pdc, "write_report", wraps=pdc.write_report) as wr:
            rc, out = self.timeout_watch()
        wr.assert_not_called()
        self.assertEqual(rc, 1, out)
        self.assertTrue(out.startswith("UNCHANGED platform.sourflour.org "), out)
        self.assertIn(", overall BLIND, refused probes skipped, pin ", out.splitlines()[0], out)
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertEqual(len([f for f in os.listdir(self.out) if f.endswith(".md")]), n_reports)
        st = self.state()
        for name in self.WATCH_HOST_ROWS:
            self.assertEqual(st["signature"][name], "BLIND", name)
            self.assertEqual(st["rate_limit_streak"][name], 4, name)

    def _status_503(self):
        with unittest.mock.patch.object(pdc, "get_health", return_value=(503, {}, "", "down")):
            return pdc.check_status_page("http://x", 1)

    def test_status_page_503_leaves_the_streak_and_keeps_blind(self):
        row = self._status_503()
        self.assertEqual((row["state"], row["detail"], row["answered"]), ("INFO", "HTTP 503", False))
        now = datetime(2026, 11, 25, 10, 41, tzinfo=datetime.now().astimezone().tzinfo)
        later = datetime(2026, 11, 25, 10, 42, tzinfo=now.tzinfo)
        a = argparse.Namespace(out_dir=os.path.join(self.tmp, "sp503"), pin="a" * 40,
                               quiet_baseline=False)
        quiet = pdc.result("status_page", "QUIET", "QUIET: host quiet window until 4:43 PM PST",
                           rate_limited=True, answered=False)
        for i in (1, 2, 3):
            with contextlib.redirect_stdout(io.StringIO()):
                rc = pdc.watch(a, [quiet], now, f"r{i}")
            self.assertEqual(rc, 0)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = pdc.watch(a, [self._status_503()], now, "r4")
        self.assertEqual((rc, buf.getvalue()), (0, ""))
        with open(os.path.join(a.out_dir, "watch-state.json")) as f:
            st = json.load(f)
        self.assertEqual(st["rate_limit_streak"], {"status_page": 3})
        self.assertEqual(st["signature"]["status_page"], "QUIET")

        a = argparse.Namespace(out_dir=os.path.join(self.tmp, "sp503b"), pin="a" * 40,
                               quiet_baseline=False)
        for i in (1, 2, 3, 4):
            with contextlib.redirect_stdout(io.StringIO()):
                pdc.watch(a, [quiet], now, f"r{i}")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = pdc.watch(a, [self._status_503()], later, "r5")
        out = buf.getvalue()
        self.assertEqual(rc, 1, out)
        self.assertEqual(
            out.splitlines(),
            ["UNCHANGED platform.sourflour.org 2026-11-25 10:42 AM PT, overall BLIND, pin aaaaaaaaaaaa"])
        with open(os.path.join(a.out_dir, "watch-state.json")) as f:
            st = json.load(f)
        self.assertEqual(st["signature"]["status_page"], "BLIND")
        self.assertEqual(st["rate_limit_streak"], {"status_page": 4})

    def _login_429_hsts(self):
        with unittest.mock.patch.object(
                pdc, "get_health",
                return_value=(429, {"strict-transport-security": "max-age=31536000"}, "", "")):
            return pdc.check_login("http://x", 1)

    def test_login_hsts_429_with_hsts_is_pass_but_not_answered_and_holds_the_streak(self):
        row = self._login_429_hsts()
        self.assertEqual(row["state"], "PASS")
        self.assertIn("HSTS", row["detail"])
        self.assertFalse(row["answered"])
        self.assertFalse(row["rate_limited"])
        now = datetime(2026, 11, 25, 10, 41, tzinfo=datetime.now().astimezone().tzinfo)
        later = datetime(2026, 11, 25, 10, 42, tzinfo=now.tzinfo)
        a = argparse.Namespace(out_dir=os.path.join(self.tmp, "lh429"), pin="a" * 40,
                               quiet_baseline=False)
        quiet = pdc.result("login_hsts", "QUIET", "QUIET: host quiet window until 4:43 PM PST",
                           rate_limited=True, answered=False)
        for i in (1, 2, 3):
            with contextlib.redirect_stdout(io.StringIO()):
                pdc.watch(a, [quiet], now, f"r{i}")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = pdc.watch(a, [self._login_429_hsts()], now, "r4")
        self.assertEqual((rc, buf.getvalue()), (0, ""))
        with open(os.path.join(a.out_dir, "watch-state.json")) as f:
            st = json.load(f)
        self.assertEqual(st["rate_limit_streak"], {"login_hsts": 3})
        self.assertEqual(st["signature"]["login_hsts"], "QUIET")

        a = argparse.Namespace(out_dir=os.path.join(self.tmp, "lh429b"), pin="a" * 40,
                               quiet_baseline=False)
        for i in (1, 2, 3, 4):
            with contextlib.redirect_stdout(io.StringIO()):
                pdc.watch(a, [quiet], now, f"r{i}")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = pdc.watch(a, [self._login_429_hsts()], later, "r5")
        out = buf.getvalue()
        self.assertEqual(rc, 1, out)
        self.assertTrue(out.startswith("UNCHANGED"), out)
        with open(os.path.join(a.out_dir, "watch-state.json")) as f:
            st = json.load(f)
        self.assertEqual(st["signature"]["login_hsts"], "BLIND")
        self.assertEqual(st["rate_limit_streak"], {"login_hsts": 4})

    def test_deployed_sha_all_timeouts_or_5xx_are_unverified_not_answered(self):
        pin = "a" * 40
        with unittest.mock.patch.object(pdc, "get_health", return_value=(None, {}, "", "TimeoutError: x")):
            row = pdc.check_sha("http://x", 1, pin)
        self.assertEqual(row["state"], "UNVERIFIED")
        self.assertFalse(row["answered"])
        self.assertIn("no version endpoint", row["detail"])
        with unittest.mock.patch.object(pdc, "get_health", return_value=(503, {}, "", "down")):
            row = pdc.check_sha("http://x", 1, pin)
        self.assertEqual(row["state"], "UNVERIFIED")
        self.assertFalse(row["answered"])
        with unittest.mock.patch.object(pdc, "get_health", return_value=(404, {}, "", "")):
            row = pdc.check_sha("http://x", 1, pin)
        self.assertEqual(row["state"], "UNVERIFIED")
        self.assertTrue(row["answered"])
        # a mix of 404 and timeout is still an answer: at least one path was reached
        answers = [(404, {}, "", ""), (None, {}, "", "TimeoutError: x"), (None, {}, "", "TimeoutError: x")]
        with unittest.mock.patch.object(pdc, "get_health", side_effect=answers):
            row = pdc.check_sha("http://x", 1, pin)
        self.assertEqual(row["state"], "UNVERIFIED")
        self.assertTrue(row["answered"])

    def test_timeout_429_and_5xx_never_count_as_answered_for_any_host_row(self):
        cases = {
            "timeout": (None, {}, "", "TimeoutError: timed out"),
            "429": (429, {}, "slow down", ""),
            "5xx": (503, {}, "down", ""),
        }
        now = datetime.now(timezone.utc)
        pin = "a" * 40
        for label, ret in cases.items():
            with self.subTest(label=label):
                with unittest.mock.patch.object(pdc, "get_health", return_value=ret):
                    rows = [pdc.check_live("http://x", 1)]
                    rows += pdc.check_health("http://x", 1, None, now)
                    rows.append(pdc.check_login("http://x", 1))
                    rows.append(pdc.check_status_page("http://x", 1))
                    rows += pdc.check_refused("http://x", 1, requested=True)
                    rows.append(pdc.check_sha("http://x", 1, pin))
                got = {r["name"]: r for r in rows}
                for name in self.HOST_ROWS:
                    self.assertIn(name, got, label)
                    self.assertFalse(got[name]["answered"], (label, name, got[name]))

    def test_a_real_2xx_or_4xx_other_than_429_counts_as_answered(self):
        now = datetime.now(timezone.utc)
        pin = "a" * 40
        # 200 on health paths, 404 on refused and version paths, 200 with HSTS on /login, 200 on /status
        def fake(base, path, timeout):
            if path == "/login":
                return 200, {"strict-transport-security": "max-age=31536000"}, "ok", ""
            if path in pdc.REFUSED_PATHS or path in pdc.VERSION_PATHS or path == "/status":
                return 404, {}, "no", ""
            if path == "/health/live":
                return 200, {}, json.dumps({"status": "ok"}), ""
            if path == "/health":
                return 200, {}, json.dumps(HEALTH_OK), ""
            return 200, {}, "ok", ""
        with unittest.mock.patch.object(pdc, "get_health", side_effect=fake):
            rows = [pdc.check_live("http://x", 1)]
            rows += pdc.check_health("http://x", 1, None, now)
            rows.append(pdc.check_login("http://x", 1))
            rows.append(pdc.check_status_page("http://x", 1))
            rows += pdc.check_refused("http://x", 1, requested=True)
            rows.append(pdc.check_sha("http://x", 1, pin))
        got = {r["name"]: r for r in rows}
        for name in self.HOST_ROWS:
            self.assertTrue(got[name]["answered"], (name, got[name]))

    def test_local_rows_are_not_host_probes(self):
        # pin_on_main, origin_main and checker_source never hit the host, so answered stays
        # the default True: there is no timeout, 429 or 5xx from platform.sourflour.org.
        rows = pdc.check_pin(self.repo, self.pin, None, None)
        self.assertTrue(all(r["answered"] for r in rows), rows)
        src = pdc.check_checker_source()
        self.assertTrue(src["answered"])
        self.assertEqual(src["state"], "INFO")


    def test_quiet_x3_then_outage_x2_alerts_on_the_second_run(self):
        # Liveness pin: a held quiet streak must not keep a real outage PENDING forever,
        # and a confirmed transient FAIL must exit 1. First outage is PENDING with no post;
        # second is ALERT with FAIL on health_live, health and login_hsts; third is one
        # UNCHANGED line with rc 1.
        for kind in ("timeout", "5xx", "refused", "dns"):
            with self.subTest(kind=kind):
                self.wipe_out()
                self.run_pdc(site(), "--watch", "--quiet-baseline")
                self.quiet_runs(3)
                rc, out = self.down_watch(kind)
                self.assertEqual((rc, out), (0, ""), kind)
                st = self.state()
                for name in ("health_live", "health", "login_hsts"):
                    self.assertEqual(st["signature"][name], "QUIET", (kind, name))
                    self.assertEqual(st.get("transient_streak", {}).get(name), 1, (kind, name))
                rc, out = self.down_watch(kind)
                self.assertEqual(rc, 1, f"{kind}: {out}")
                self.assertTrue(out.startswith("ALERT"), f"{kind}: {out}")
                self.assertIn("health_live: FAIL:", out)
                self.assertIn("health: FAIL:", out)
                self.assertIn("login_hsts: FAIL:", out)
                self.assertIn(", overall FAIL, refused probes skipped, pin ", out.splitlines()[0], out)
                rc, out = self.down_watch(kind)
                self.assertEqual(rc, 1, f"{kind} third: {out}")
                self.assertTrue(out.startswith("UNCHANGED platform.sourflour.org "), out)
                self.assertIn(", overall FAIL, refused probes skipped, pin ", out.splitlines()[0], out)
                self.assertEqual(len(out.splitlines()), 1, out)

    def test_blind_then_outage_x2_never_goes_silent(self):
        # After BLIND (QUIET x4), a timeout, 5xx, connection refused or DNS failure must
        # print UNCHANGED (or ALERT) and exit 1 on every run, never silent rc 0.
        for kind in ("timeout", "5xx", "refused", "dns"):
            with self.subTest(kind=kind):
                self.wipe_out()
                self.run_pdc(site(), "--watch", "--quiet-baseline")
                rc, out = self.quiet_runs(4)
                self.assertEqual(rc, 1, out)
                self.assertTrue(out.startswith("ALERT"), out)
                for run in (1, 2):
                    rc, out = self.down_watch(kind)
                    self.assertEqual(rc, 1, f"{kind} run {run}: {out}")
                    self.assertTrue(out.strip(), f"{kind} run {run} was silent with rc {rc}")
                    head = out.splitlines()[0].split()[0]
                    self.assertIn(head, ("UNCHANGED", "ALERT"), f"{kind} run {run}: {out}")

    def test_standing_deployed_sha_fail_stays_alert_on_version_path_5xx(self):
        # Low 1: a SHA-mismatch FAIL, then 5xx on every version path, used to keep FAIL in
        # the signature but print nothing and exit 0. It must print one UNCHANGED line and
        # exit 1, with overall FAIL still in the signature.
        mismatch = site(**{"/health/version": (200, {}, json.dumps({"sha": self.main}))})
        rc, out = self.run_pdc(mismatch, "--watch", "--quiet-baseline")
        self.assertEqual(rc, 1, out)
        self.assertIn("ALERT", out)
        self.assertIn("deployed_sha", out)
        self.assertEqual(self.state()["signature"]["deployed_sha"], "FAIL")
        down = site(**{
            "/health/version": (503, {}, "down"),
            "/version": (503, {}, "down"),
            "/api/v1/version": (503, {}, "down"),
        })
        n_reports = len([f for f in os.listdir(self.out) if f.endswith(".md")])
        with unittest.mock.patch.object(pdc, "write_report", wraps=pdc.write_report) as wr:
            rc, out = self.run_pdc(down, "--watch")
        wr.assert_not_called()
        self.assertEqual(rc, 1, out)
        self.assertTrue(out.startswith("UNCHANGED platform.sourflour.org "), out)
        self.assertIn(", overall FAIL, refused probes skipped, pin ", out.splitlines()[0], out)
        self.assertEqual(len(out.splitlines()), 1, out)
        self.assertEqual(len([f for f in os.listdir(self.out) if f.endswith(".md")]), n_reports)
        self.assertEqual(self.state()["signature"]["deployed_sha"], "FAIL")
