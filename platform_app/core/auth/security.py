"""Login manager wiring (session + Bearer token), CSRF for HTML forms, error pages."""
import hmac
import secrets

from flask import abort, jsonify, redirect, render_template, request, session, url_for

from platform_app.core.auth.decorators import is_api_request
from platform_app.core.auth.tokens import PRINCIPAL_ENV, init_tokens
from platform_app.core.extensions import db, login_manager

CSRF_EXEMPT_PREFIXES = ("/api/", "/admin")  # API uses tokens/JSON; Flask-Admin uses SecureForm


def csrf_token() -> str:
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def setup_auth(app):
    from platform_app.core.models import User

    login_manager.init_app(app)

    @login_manager.user_loader
    def load_user(user_id):
        return db.session.get(User, int(user_id)) if str(user_id).isdigit() else None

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
        if request.path.startswith(CSRF_EXEMPT_PREFIXES) or request.is_json:
            return  # JSON bodies can't be sent cross-site without a CORS preflight
        sent = request.form.get("csrf_token") or request.headers.get("X-CSRFToken") or ""
        if not sent or not hmac.compare_digest(sent, session.get("_csrf", "")):
            abort(400, description="Missing or invalid CSRF token. Reload the page and try again.")

    def _error(code, title):
        def handler(e):
            data = getattr(e, "data", None) or {}
            message = data.get("message") or getattr(e, "description", title)
            if is_api_request():
                body = {"code": code, "status": title, "message": message}
                if data.get("errors"):
                    body["errors"] = data["errors"]
                return jsonify(body), code
            return render_template("error.html", code=code, title=title,
                                   message=message), code
        return handler

    for code, title in ((400, "Bad Request"), (403, "Forbidden"), (404, "Not Found")):
        app.register_error_handler(code, _error(code, title))
