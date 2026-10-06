"""Per-connector daily request budget, shared by every process that uses the database.

One row per (connector, UTC day) counting the HTTP requests made to that vendor. Rows are
claimed with one atomic INSERT ... ON CONFLICT DO UPDATE (see platform_app.core.connectors.budget),
so web workers, `flask worker` processes and the CLI all draw on the same budget and a restart
does not reset it.
"""
from platform_app.core.extensions import db
from platform_app.core.utils import utcnow


class ConnectorBudget(db.Model):
    __tablename__ = "connector_budgets"
    __table_args__ = (db.UniqueConstraint("connector", "day"),)

    id = db.Column(db.Integer, primary_key=True)
    connector = db.Column(db.String(40), nullable=False)
    day = db.Column(db.Date, nullable=False)                      # UTC day the requests count against
    requests = db.Column(db.Integer, nullable=False, default=0)   # HTTP requests made (retries included)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __repr__(self):
        return f"<ConnectorBudget {self.connector} {self.day} {self.requests}>"
