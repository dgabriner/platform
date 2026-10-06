"""Real Estate Watch pages. Every page reads only the current workspace's rows."""
from flask import Blueprint, render_template

from platform_app.apps.realestate import STATUSES
from platform_app.apps.realestate.models.property import Property
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db

bp = Blueprint("realestate", __name__, url_prefix="/realestate")


@bp.get("/")
@requires_role("viewer")
def home():
    rows = db.session.execute(Property.scoped().order_by(Property.id.desc()).limit(500)).scalars().all()
    order = {s: i for i, s in enumerate(STATUSES)}
    rows.sort(key=lambda p: order.get(p.status, len(order)))
    counts = {s: sum(1 for p in rows if p.status == s) for s in STATUSES}
    return render_template("realestate/home.html", properties=rows, counts=counts)
