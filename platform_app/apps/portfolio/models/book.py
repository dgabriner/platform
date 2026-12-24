"""Portfolio books: portfolios, accounts, cash, FX, snapshots, NAV, benchmarks, journal.

These tables sit beside the existing holdings and transactions. Snapshot quantity stays on
the holding. Ledger quantity is replayed from transactions. Cash never reuses pf_transactions,
so holding_id stays required there.
"""
import math
import re

from sqlalchemy.orm import validates

from platform_app.core.extensions import db
from platform_app.core.models.workspace import WorkspaceScoped
from platform_app.core.numbers import NotFiniteError, finite, parse_finite
from platform_app.core.utils import utcnow

CURRENCY_RE = re.compile(r"^[A-Z]{3}$")
ACCOUNT_KINDS = ("brokerage", "retirement", "crypto", "cash", "other")
CASH_KINDS = ("deposit", "withdrawal", "interest", "fee", "transfer_in", "transfer_out")
CASH_IN = ("deposit", "interest", "transfer_in")
CASH_OUT = ("withdrawal", "fee", "transfer_out")
JOURNAL_KINDS = ("thesis", "decision", "note", "review", "simulated")
QUANTITY_SOURCES = ("snapshot", "ledger")
LIQUIDITY = ("daily", "weekly", "monthly", "locked", "unknown")
SNAPSHOT_SOURCES = ("broker", "manual", "import")


def check_currency(value, *, field="currency"):
    """Three-letter currency code, upper case. Blank becomes None."""
    if value is None:
        return None
    value = str(value).strip().upper()
    if not value:
        return None
    if not CURRENCY_RE.match(value):
        raise ValueError(f"{field} must be a 3-letter code such as USD")
    return value


def check_positive_amount(value, *, field="amount"):
    try:
        amount = parse_finite(value, field=field)
    except NotFiniteError as exc:
        raise ValueError(f"{field} must be a finite number") from exc
    if amount <= 0:
        raise ValueError(f"{field} must be a positive number")
    return amount


def check_cash_kind(kind):
    kind = (kind or "").strip().lower()
    if kind not in CASH_KINDS:
        raise ValueError(f"kind must be one of {', '.join(CASH_KINDS)}")
    return kind


class Portfolio(WorkspaceScoped, db.Model):
    __tablename__ = "pf_portfolios"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(200), nullable=False)
    base_currency = db.Column(db.String(3), nullable=False, default="USD")
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    @validates("base_currency")
    def _currency(self, key, value):
        return check_currency(value, field="base currency") or "USD"

    def __str__(self):
        return self.name


class Account(WorkspaceScoped, db.Model):
    __tablename__ = "pf_accounts"

    id = db.Column(db.Integer, primary_key=True)
    portfolio_id = db.Column(db.Integer, db.ForeignKey("pf_portfolios.id", ondelete="CASCADE"),
                             nullable=False, index=True)
    name = db.Column(db.String(200), nullable=False)
    kind = db.Column(db.String(40), nullable=False, default="brokerage")
    currency = db.Column(db.String(3), nullable=False, default="USD")
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    portfolio = db.relationship("Portfolio", backref=db.backref(
        "accounts", lazy="select", cascade="all, delete-orphan", passive_deletes=True))

    @validates("kind")
    def _kind(self, key, value):
        value = (value or "brokerage").strip().lower()
        if value not in ACCOUNT_KINDS:
            raise ValueError(f"account kind must be one of {', '.join(ACCOUNT_KINDS)}")
        return value

    @validates("currency")
    def _currency(self, key, value):
        return check_currency(value) or "USD"

    def __str__(self):
        return self.name


class FxRate(WorkspaceScoped, db.Model):
    __tablename__ = "pf_fx_rates"
    __table_args__ = (db.UniqueConstraint("workspace_id", "currency", "date",
                                          name="uq_pf_fx_rates_ws_ccy_date"),)

    id = db.Column(db.Integer, primary_key=True)
    currency = db.Column(db.String(3), nullable=False, index=True)
    date = db.Column(db.Date, nullable=False, index=True)
    usd_per_unit = db.Column(db.Float, nullable=False)
    source = db.Column(db.String(80), nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    @validates("currency")
    def _currency(self, key, value):
        code = check_currency(value)
        if not code:
            raise ValueError("currency is required")
        return code

    @validates("usd_per_unit")
    def _rate(self, key, value):
        return check_positive_amount(value, field="usd per unit")


class CashMovement(WorkspaceScoped, db.Model):
    __tablename__ = "pf_cash_movements"

    id = db.Column(db.Integer, primary_key=True)
    account_id = db.Column(db.Integer, db.ForeignKey("pf_accounts.id", ondelete="CASCADE"),
                           nullable=False, index=True)
    date = db.Column(db.Date, nullable=False, index=True)
    kind = db.Column(db.String(20), nullable=False)
    amount = db.Column(db.Float, nullable=False)
    currency = db.Column(db.String(3), nullable=False, default="USD")
    counterparty_account_id = db.Column(db.Integer, db.ForeignKey("pf_accounts.id", ondelete="SET NULL"),
                                        nullable=True, index=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    account = db.relationship("Account", foreign_keys=[account_id],
                              backref=db.backref("cash_movements", lazy="select",
                                                 cascade="all, delete-orphan", passive_deletes=True))

    @validates("kind")
    def _kind(self, key, value):
        return check_cash_kind(value)

    @validates("amount")
    def _amount(self, key, value):
        return check_positive_amount(value)

    @validates("currency")
    def _currency(self, key, value):
        return check_currency(value) or "USD"

    @property
    def signed_amount(self) -> float:
        amount = finite(self.amount) or 0.0
        return amount if self.kind in CASH_IN else -amount


class HoldingSnapshot(WorkspaceScoped, db.Model):
    __tablename__ = "pf_holding_snapshots"

    id = db.Column(db.Integer, primary_key=True)
    account_id = db.Column(db.Integer, db.ForeignKey("pf_accounts.id", ondelete="SET NULL"),
                           nullable=True, index=True)
    holding_id = db.Column(db.Integer, db.ForeignKey("pf_holdings.id", ondelete="SET NULL"),
                           nullable=True, index=True)
    symbol = db.Column(db.String(40), nullable=False)
    as_of = db.Column(db.Date, nullable=False, index=True)
    quantity = db.Column(db.Float, nullable=False)
    price = db.Column(db.Float, nullable=True)
    currency = db.Column(db.String(3), nullable=False, default="USD")
    source = db.Column(db.String(40), nullable=False, default="manual")
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    @validates("source")
    def _source(self, key, value):
        value = (value or "manual").strip().lower()
        if value not in SNAPSHOT_SOURCES:
            raise ValueError(f"source must be one of {', '.join(SNAPSHOT_SOURCES)}")
        return value


class NavPoint(WorkspaceScoped, db.Model):
    __tablename__ = "pf_nav_points"
    __table_args__ = (db.UniqueConstraint("workspace_id", "portfolio_id", "date",
                                          name="uq_pf_nav_points_ws_port_date"),)

    id = db.Column(db.Integer, primary_key=True)
    portfolio_id = db.Column(db.Integer, db.ForeignKey("pf_portfolios.id", ondelete="CASCADE"),
                             nullable=False, index=True)
    date = db.Column(db.Date, nullable=False, index=True)
    nav = db.Column(db.Float, nullable=False)
    currency = db.Column(db.String(3), nullable=False, default="USD")
    source = db.Column(db.String(40), nullable=False, default="computed")
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)


class Benchmark(WorkspaceScoped, db.Model):
    __tablename__ = "pf_benchmarks"

    id = db.Column(db.Integer, primary_key=True)
    portfolio_id = db.Column(db.Integer, db.ForeignKey("pf_portfolios.id", ondelete="CASCADE"),
                             nullable=True, index=True)
    name = db.Column(db.String(200), nullable=False)
    symbol = db.Column(db.String(40), nullable=True)
    series_id = db.Column(db.Integer, db.ForeignKey("series.id", ondelete="SET NULL"),
                          nullable=True, index=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    def __str__(self):
        return self.name


class JournalEntry(WorkspaceScoped, db.Model):
    __tablename__ = "pf_journal_entries"

    id = db.Column(db.Integer, primary_key=True)
    kind = db.Column(db.String(20), nullable=False, default="note")
    title = db.Column(db.String(200), nullable=False)
    thesis_label = db.Column(db.String(80), nullable=True)
    body = db.Column(db.Text, nullable=True)
    assumptions = db.Column(db.Text, nullable=True)
    invalidation = db.Column(db.Text, nullable=True)
    target_allocation = db.Column(db.Text, nullable=True)
    decided_on = db.Column(db.Date, nullable=True)
    review_on = db.Column(db.Date, nullable=True, index=True)
    holding_id = db.Column(db.Integer, db.ForeignKey("pf_holdings.id", ondelete="SET NULL"),
                           nullable=True, index=True)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=True, onupdate=utcnow)

    @validates("kind")
    def _kind(self, key, value):
        value = (value or "note").strip().lower()
        if value not in JOURNAL_KINDS:
            raise ValueError(f"kind must be one of {', '.join(JOURNAL_KINDS)}")
        return value

    def __str__(self):
        return self.title


class TargetAllocation(WorkspaceScoped, db.Model):
    __tablename__ = "pf_target_allocations"

    id = db.Column(db.Integer, primary_key=True)
    portfolio_id = db.Column(db.Integer, db.ForeignKey("pf_portfolios.id", ondelete="CASCADE"),
                             nullable=False, index=True)
    bucket = db.Column(db.String(80), nullable=False)
    target_pct = db.Column(db.Float, nullable=False)
    notes = db.Column(db.Text, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    @validates("target_pct")
    def _pct(self, key, value):
        try:
            pct = parse_finite(value, field="target percent")
        except NotFiniteError as exc:
            raise ValueError("target percent must be a finite number") from exc
        if not math.isfinite(pct) or pct < 0 or pct > 100:
            raise ValueError("target percent must be from 0 to 100")
        return pct
