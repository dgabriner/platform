"""Connector state shared by every process: the short-window rate limit per connector
(`connector_rate_limits`). The daily request count lives in `connector_budgets`
(connector_budget.py). See platform_app/core/connectors/ratelimit.py and docs/data.md."""
from platform_app.core.extensions import db
from platform_app.core.utils import utcnow


class ConnectorRateLimit(db.Model):
    """Sliding window of recent request times for one connector, shared by all workers.

    `calls` holds the wall-clock times (Unix seconds) of the requests made in the current
    window, oldest first; it never holds more than the connector's max_calls entries. It does
    not count requests over time: that is connector_budgets."""
    __tablename__ = "connector_rate_limits"

    connector = db.Column(db.String(40), primary_key=True)
    calls = db.Column(db.JSON, nullable=False, default=list)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __repr__(self):
        return f"<ConnectorRateLimit {self.connector} {len(self.calls or [])} in window>"
