"""Point a series alert at the commodity that uses that series, when there is one."""
from platform_app.apps.commodities.models.commodity import Commodity
from platform_app.core.extensions import db
from platform_app.core.utils import path_for


def series_url(workspace_id: int, series_id: int):
    row = db.session.execute(
        db.select(Commodity.id).where(
            Commodity.workspace_id == workspace_id, Commodity.series_id == series_id)
        .order_by(Commodity.id).limit(1)).first()
    return path_for("commodities.detail", item_id=row[0]) if row else None
