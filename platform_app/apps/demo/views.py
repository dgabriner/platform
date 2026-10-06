from flask import Blueprint, jsonify, redirect, render_template, request, url_for
from flask_login import current_user

from platform_app.core.extensions import db
from platform_app.core.jobs import enqueue
from platform_app.apps.demo.models import Greeting
from platform_app.core.models import Counter
from platform_app.core.workspaces import current_workspace_id

bp = Blueprint("demo", __name__)


def _home(error=None, status=200):
    visits = Counter.increment("visits")
    # every query is limited to the current workspace (anonymous visitors: the default workspace)
    featured = db.session.execute(Greeting.scoped().order_by(Greeting.id.asc()).limit(1)).scalar()
    recent = db.session.execute(Greeting.scoped().order_by(Greeting.id.desc()).limit(10)).scalars().all()
    return render_template("demo/home.html", visits=visits, featured=featured, recent=recent, error=error), status


@bp.get("/")
def home():
    return _home()


@bp.post("/greetings")
def add_greeting():
    data = request.get_json(silent=True) if request.is_json else request.form
    name = (data.get("name") or "").strip()[:60]
    message = (data.get("message") or "").strip()[:280]
    if not name or not message:
        if request.is_json:
            return jsonify(error="name and message are required"), 400
        return _home(error="Please fill in both name and message.", status=400)
    ws_id = current_workspace_id()
    if ws_id is None:  # signed in but not a member of any workspace
        if request.is_json:
            return jsonify(error="You are not a member of any workspace"), 403
        return _home(error="You are not a member of any workspace.", status=403)
    g = Greeting(name=name, message=message, workspace_id=ws_id,
                 author_id=current_user.id if current_user.is_authenticated else None)
    db.session.add(g)
    db.session.commit()
    enqueue("greeting_posted", greeting_id=g.id)
    if request.is_json:
        return jsonify(g.to_dict()), 201
    return redirect(url_for("demo.home"))


@bp.get("/api/greetings")
def api_greetings_legacy():
    """Legacy (v0) endpoint kept for backwards compatibility. Prefer /api/v1/greetings."""
    rows = db.session.execute(Greeting.scoped().order_by(Greeting.id.desc())).scalars().all()
    return jsonify(count=len(rows), visits=Counter.get_value("visits"), greetings=[r.to_dict() for r in rows])
