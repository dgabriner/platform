"""Commodities Tracker pages. Every page reads only the current workspace's rows."""
from flask import Blueprint, render_template

from platform_app.apps.commodities.models.commodity import Commodity
from platform_app.core.auth.decorators import requires_role
from platform_app.core.extensions import db

bp = Blueprint("commodities", __name__, url_prefix="/commodities")


@bp.get("/")
@requires_role("viewer")
def home():
    rows = db.session.execute(Commodity.scoped().order_by(Commodity.watching.desc(), Commodity.name)
                              .limit(200)).scalars().all()
    return render_template("commodities/home.html", commodities=rows,
                           watching=sum(1 for r in rows if r.watching))
