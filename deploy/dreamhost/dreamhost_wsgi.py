"""WSGI app for DreamHost shared hosting, served by FastCGI (deploy/dreamhost/dispatch.fcgi).

DreamHost shared plans dropped Passenger in 2024, so there is no passenger_wsgi.py. Apache runs
dispatch.fcgi under mod_fcgid and that file calls build_app() from here.

Settings come only from a file outside the web root, ~/platform-data/platform.env by default
(override with ENV_FILE). It must belong to the shell user and be readable by nobody else, and
the code folder must not hold a .env file (create_app would load it first). APP_ENV defaults to
production. The app refuses to start unless debug is off, APP_ENV is production or staging,
both cookies are HTTPS only, sign-up is invite only, and SECRET_KEY is real (32 or more
characters and not a known placeholder).
"""
import os
import pwd
import stat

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


def check_env_file(path: str) -> None:
    """The settings file holds SECRET_KEY: it must exist, be ours, and be private (chmod 600)."""
    try:
        st = os.stat(path)
    except FileNotFoundError:
        raise RuntimeError(f"Settings file not found: {path}") from None
    if not stat.S_ISREG(st.st_mode):
        raise RuntimeError(f"Settings file is not a regular file: {path}")
    if st.st_uid != os.getuid():
        raise RuntimeError(f"Settings file {path} is not owned by this user")
    if st.st_mode & 0o077:
        raise RuntimeError(f"Settings file {path} is readable by others; run chmod 600 on it")


def check_no_repo_env(base_dir: str) -> None:
    """create_app loads <code>/.env before ENV_FILE, so a stray .env there could add settings."""
    if os.path.exists(os.path.join(base_dir, ".env")):
        raise RuntimeError(f"Refusing to start: {os.path.join(base_dir, '.env')} exists; "
                           "settings belong only in ~/platform-data/platform.env")


def check_safe(app) -> None:
    """Refuse to serve with settings that are unsafe on a public host."""
    from platform_app.core.config import check_secret_key

    problems = []
    if app.debug or app.config.get("DEBUG"):
        problems.append("debug mode is on")
    if app.config.get("ENV_NAME") not in ("production", "staging"):
        problems.append(f"APP_ENV is {app.config.get('ENV_NAME')!r}, expected production")
    if not app.config.get("SESSION_COOKIE_SECURE"):
        problems.append("session cookie is not HTTPS only")
    if not app.config.get("REMEMBER_COOKIE_SECURE"):
        problems.append("remember cookie is not HTTPS only")
    if app.config.get("SIGNUP_MODE") != "invite":
        problems.append("SIGNUP_MODE is not invite")
    try:
        check_secret_key(app.config.get("SECRET_KEY"))
    except RuntimeError as err:
        problems.append(str(err))
    if problems:
        raise RuntimeError("Refusing to start on DreamHost: " + "; ".join(problems))


def build_app(env_file: str | None = None, base_dir: str | None = None):
    from platform_app import BASE_DIR

    check_no_repo_env(base_dir or BASE_DIR)
    os.environ.setdefault("APP_ENV", "production")
    path = env_file or os.environ.get("ENV_FILE") or default_env_file()
    check_env_file(path)
    os.environ["ENV_FILE"] = path
    from platform_app import create_app

    app = create_app()
    check_safe(app)
    app.wsgi_app = StripScriptName(app.wsgi_app)
    return app
