"""Point a series alert at the holding that uses that series, when there is one."""
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.core.extensions import db
from platform_app.core.utils import path_for


def series_url(workspace_id: int, series_id: int):
    row = db.session.execute(
        db.select(Holding.id).where(
            Holding.workspace_id == workspace_id, Holding.series_id == series_id)
        .order_by(Holding.id).limit(1)).first()
    return path_for("portfolio.detail", item_id=row[0]) if row else None
