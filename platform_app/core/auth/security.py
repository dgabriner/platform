"""Login manager wiring (session + Bearer token), CSRF for HTML forms, error pages."""
import hmac
import secrets

from flask import abort, jsonify, redirect, render_template, request, session, url_for

from platform_app.core.auth.decorators import is_api_request
from platform_app.core.auth.tokens import PRINCIPAL_ENV, init_tokens
from platform_app.core.extensions import db, login_manager

def csrf_token() -> str:
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def stamp_auth_rev(user) -> None:
    """Remember the password generation in this session so other sessions can be dropped."""
    session["auth_rev"] = int(getattr(user, "auth_rev", 0) or 0)


def _session_matches(user) -> bool:
    current = int(getattr(user, "auth_rev", 0) or 0)
    stamped = session.get("auth_rev")
    if stamped is None:
        return current == 0
    try:
        return int(stamped) == current
    except (TypeError, ValueError):
        return False


def setup_auth(app):
    from platform_app.core.models import User

    login_manager.init_app(app)

    @login_manager.user_loader
    def load_user(user_id):
        if not str(user_id).isdigit():
            return None
        user = db.session.get(User, int(user_id))
        if user is None or not _session_matches(user):
            return None
        return user

    @login_manager.request_loader
    def load_user_from_request(req):
        # set by tokens.authenticate_bearer (scoped ApiToken owner or legacy user token)
        return req.environ.get(PRINCIPAL_ENV)

    init_tokens(app)  # Bearer tokens: validated before CSRF and before any view

    @login_manager.unauthorized_handler
    def unauthorized():
        if is_api_request():
            return jsonify(code=401, status="Unauthorized",
                           message="Authentication required (session cookie or Bearer token)"), 401
        nxt = request.full_path.rstrip("?") if request.method == "GET" else None
        return redirect(url_for("auth.login", next=nxt))

    app.jinja_env.globals["csrf_token"] = csrf_token

    @app.before_request
    def csrf_protect():
        if not app.config.get("CSRF_ENABLED", True):
            return
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return
        # Flask-Admin SecureForm checks its own token. Bearer calls and cookieless API
        # clients (curl, the token endpoint) are not browser cookie CSRF.
        if request.path.startswith("/admin"):
            return
        auth = request.headers.get("Authorization", "")
        if auth[:7].lower() == "bearer ":
            return
        cookie_name = app.config.get("SESSION_COOKIE_NAME", "session")
        if request.path.startswith("/api/") and cookie_name not in request.cookies:
            return
        sent = request.form.get("csrf_token") or request.headers.get("X-CSRFToken") or ""
        expected = session.get("_csrf", "")
        if not sent or not expected or not hmac.compare_digest(sent, expected):
            abort(400, description="Missing or invalid CSRF token. Reload the page and try again.")

    def _error(code, title, hint):
        def handler(e):
            data = getattr(e, "data", None) or {}
            message = data.get("message") or getattr(e, "description", title)
            if is_api_request():
                body = {"code": code, "status": title, "message": message}
                if data.get("errors"):
                    body["errors"] = data["errors"]
                return jsonify(body), code
            return render_template("error.html", code=code, title=title,
                                   message=message, hint=hint), code
        return handler

    # Titles stay the HTTP names so API bodies keep "status": "Forbidden" and the HTML
    # page still contains the word existing tests look for. The hint is the plain-language part.
    pages = (
        (400, "Bad Request",
         "Reload the page and submit the form again. If it keeps happening, sign in once more."),
        (403, "Forbidden",
         "Your account is signed in, but it is not allowed to open this page."),
        (404, "Not Found",
         "Check the address, or use the links above to get back."),
        (429, "Too Many Requests",
         "Wait a few minutes, then try again."),
    )
    for code, title, hint in pages:
        app.register_error_handler(code, _error(code, title, hint))
