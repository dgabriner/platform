"""Transaction model (C5): buys, sells, dividends and fees per holding, workspace scoped.

Buy and sell rows carry quantity and price (cash = quantity * price). Dividend and fee rows
carry a cash amount. Returns (apps/portfolio/returns.py) are computed from these rows plus
stored price observations; see README.md for the formulas.
"""
import math

from sqlalchemy.orm import validates

from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.utils import utcnow

KINDS = ("buy", "sell", "dividend", "fee")
TRADE_KINDS = ("buy", "sell")
CASH_KINDS = ("dividend", "fee")


def _positive(name, value):
    if value is None:
        raise ValueError(f"{name} is required")
    value = float(value)
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a positive number")
    return value


def check_transaction(kind, quantity=None, price=None, amount=None):
    """Normalize one transaction's fields; raises ValueError with a message safe to show.

    Shared by the model, the HTML form, the API and the CSV import so all four agree.
    Returns (kind, quantity, price, amount)."""
    kind = (kind or "").strip().lower()
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}")
    if kind in TRADE_KINDS:
        return kind, _positive("quantity", quantity), _positive("price", price), None
    return kind, None, None, _positive("amount", amount)


class Transaction(WorkspaceScoped, db.Model):
    __tablename__ = "pf_transactions"

    id = db.Column(db.Integer, primary_key=True)
    holding_id = db.Column(db.Integer, db.ForeignKey("pf_holdings.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    date = db.Column(db.Date, nullable=False, index=True)
    kind = db.Column(db.String(20), nullable=False)
    quantity = db.Column(db.Float, nullable=True)   # shares, buy and sell only
    price = db.Column(db.Float, nullable=True)      # per share, buy and sell only
    amount = db.Column(db.Float, nullable=True)     # cash, dividend and fee only
    currency = db.Column(db.String(3), nullable=True)
    fx_rate = db.Column(db.Float, nullable=True)  # USD per 1 unit of currency, optional override
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    holding = db.relationship("Holding", backref=db.backref(
        "transactions", lazy="select", cascade="all, delete-orphan", passive_deletes=True))

    @validates("kind")
    def _validate_kind(self, key, value):
        value = (value or "").strip().lower()
        if value not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}")
        return value

    @property
    def cash(self) -> float:
        """Cash value of the row (always positive): quantity * price, or amount."""
        if self.kind in TRADE_KINDS:
            return float(self.quantity or 0) * float(self.price or 0)
        return float(self.amount or 0)

    def __str__(self):
        return f"{self.date} {self.kind}"

    def __repr__(self):
        return f"<Transaction {self.id}>"
