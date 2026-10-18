"""WSGI app for DreamHost shared hosting, served by FastCGI (deploy/dreamhost/dispatch.fcgi).

DreamHost shared plans dropped Passenger in 2024, so there is no passenger_wsgi.py. Apache runs
dispatch.fcgi under mod_fcgid and that file calls build_app() from here.

Settings come from a file outside the web root, ~/platform-data/platform.env by default
(override with ENV_FILE). APP_ENV defaults to production here, and the app refuses to start
unless debug is off, cookies are HTTPS only and sign-up is invite only.
"""
import os
import pwd

DEFAULT_ENV_FILE = os.path.join("platform-data", "platform.env")


def home_dir() -> str:
    """The shell user's home. mod_fcgid may not set HOME, so ask the password database."""
    return pwd.getpwuid(os.getuid()).pw_dir


def default_env_file(home: str | None = None) -> str:
    return os.path.join(home or home_dir(), DEFAULT_ENV_FILE)


class StripScriptName:
    """Apache rewrites /x to /dispatch.fcgi/x, so SCRIPT_NAME is /dispatch.fcgi. Clear it so
    url_for builds /x and the .fcgi name never shows in links."""

    def __init__(self, app):
        self.app = app

    def __call__(self, environ, start_response):
        environ["SCRIPT_NAME"] = ""
        return self.app(environ, start_response)


def check_safe(app) -> None:
    """Refuse to serve with settings that are unsafe on a public host."""
    problems = []
    if app.debug or app.config.get("DEBUG"):
        problems.append("debug mode is on")
    if app.config.get("ENV_NAME") not in ("production", "staging"):
        problems.append(f"APP_ENV is {app.config.get('ENV_NAME')!r}, expected production")
    if not app.config.get("SESSION_COOKIE_SECURE") or not app.config.get("REMEMBER_COOKIE_SECURE"):
        problems.append("cookies are not HTTPS only")
    if app.config.get("SIGNUP_MODE") != "invite":
        problems.append("SIGNUP_MODE is not invite")
    if problems:
        raise RuntimeError("Refusing to start on DreamHost: " + "; ".join(problems))


def build_app(env_file: str | None = None):
    os.environ.setdefault("APP_ENV", "production")
    path = env_file or os.environ.get("ENV_FILE") or default_env_file()
    if not os.path.isfile(path):
        raise RuntimeError(f"Settings file not found: {path}")
    os.environ["ENV_FILE"] = path
    from platform_app import create_app

    app = create_app()
    check_safe(app)
    app.wsgi_app = StripScriptName(app.wsgi_app)
    return app

