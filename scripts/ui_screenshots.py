"""Phone (390px) and desktop (1280px) screenshots of each app. Offline seed only.

Writes docs/screenshots/<name>-phone.png and <name>-desktop.png. Fails if a page
scrolls sideways at 390px. Does not call live APIs (testing config, flask seed).
"""
import os
import shutil
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "screenshots"
DB = Path("/tmp/hello-ui-shots.db")
PORT = 5088  # 5060 and 5061 are blocked by Chromium as SIP ports

PAGES = (
    ("home", "/home"),
    ("commodities", "/commodities/"),
    ("portfolio", "/portfolio/"),
    ("realestate", "/realestate/"),
    ("meals", "/meals/"),
    ("projects", "/projects/"),
    ("worlddata", "/worlddata/"),
    ("watchlists", "/watchlists/"),
    ("alerts", "/alerts/"),
    ("inbox", "/notifications/"),
)


def _overflow(page):
    return page.evaluate(
        """() => {
          const de = document.documentElement;
          const view = de.clientWidth;
          function contained(el) {
            let p = el.parentElement;
            while (p && p !== document.body) {
              const s = getComputedStyle(p);
              const clips = ["auto", "scroll", "hidden", "clip"].indexOf(s.overflowX) !== -1;
              const box = p.getBoundingClientRect();
              if (clips && box.right <= view + 1 && box.left >= -1) return true;
              p = p.parentElement;
            }
            return false;
          }
          let right = 0;
          let label = "";
          document.querySelectorAll("body *").forEach((el) => {
            const r = el.getBoundingClientRect();
            if (r.width < 2 || r.height < 2) return;
            if (r.right <= view + 1) return;
            if (contained(el)) return;
            if (r.right > right) {
              right = r.right;
              label = el.tagName + "." + (el.className || "").toString().slice(0, 80);
            }
          });
          return {scroll: de.scrollWidth - view, right: right ? right - view : 0, label: label};
        }"""
    )


def main():
    if DB.exists():
        DB.unlink()
    os.environ["TEST_DATABASE_URL"] = f"sqlite:///{DB}"
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from playwright.sync_api import sync_playwright
    from werkzeug.serving import make_server

    from platform_app import create_app

    app = create_app("testing", {
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{DB}",
        "CSRF_ENABLED": True,
    })
    with app.app_context():
        from flask_migrate import upgrade
        upgrade()
    seeded = app.test_cli_runner().invoke(args=["seed"])
    if seeded.exit_code != 0:
        raise SystemExit(seeded.output)

    server = make_server("127.0.0.1", PORT, app, threaded=True)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{PORT}"
    OUT.mkdir(parents=True, exist_ok=True)

    exe = os.environ.get("CHROME_PATH") or shutil.which("google-chrome") or shutil.which("chromium")
    problems = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"]) if exe else p.chromium.launch()
        for width, height, suffix in ((390, 844, "phone"), (1280, 800, "desktop")):
            page = browser.new_page(viewport={"width": width, "height": height})
            page.goto(base + "/login")
            page.fill("#email", "owner@hello-db.local")
            page.fill("#password", "test-owner-pass")
            page.click("button:has-text('Sign in')")
            page.wait_for_url("**/dashboard")
            for name, path in PAGES:
                page.goto(base + path)
                page.wait_for_load_state("networkidle")
                if width == 390:
                    info = _overflow(page)
                    if info["scroll"] > 1 or info["right"] > 1:
                        problems.append(f"{name} phone overflow {info}")
                page.screenshot(path=str(OUT / f"{name}-{suffix}.png"), full_page=True)
            page.close()
        browser.close()
    server.shutdown()
    if problems:
        raise SystemExit("horizontal overflow:\n" + "\n".join(problems))
    print(f"wrote {len(PAGES) * 2} screenshots to {OUT}")


if __name__ == "__main__":
    main()
