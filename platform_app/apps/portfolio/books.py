"""Ensure a default portfolio and accounts exist for legacy holdings.

Holdings keep the free-text account name. When a book is opened, missing account rows
are created from those names so cash and NAV have a place to land.
"""
from platform_app.apps.portfolio.models.book import Account, Portfolio
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.core.extensions import db
from platform_app.core.workspaces import current_workspace_id

DEFAULT_BOOK = "Default portfolio"


def ensure_default_book(workspace_id: int | None = None) -> Portfolio:
    ws_id = workspace_id or current_workspace_id()
    book = db.session.execute(
        db.select(Portfolio).where(Portfolio.workspace_id == ws_id)
        .order_by(Portfolio.id).limit(1)).scalar()
    if book is None:
        book = Portfolio(workspace_id=ws_id, name=DEFAULT_BOOK, base_currency="USD",
                         notes="Created so existing holdings have a portfolio.")
        db.session.add(book)
        db.session.flush()
    holdings = db.session.execute(
        db.select(Holding).where(Holding.workspace_id == ws_id)).scalars().all()
    accounts = {a.name: a for a in db.session.execute(
        db.select(Account).where(Account.workspace_id == ws_id,
                                 Account.portfolio_id == book.id)).scalars()}
    for holding in holdings:
        name = (holding.account or "Unassigned").strip() or "Unassigned"
        account = accounts.get(name)
        if account is None:
            account = Account(workspace_id=ws_id, portfolio_id=book.id, name=name,
                              kind="brokerage", currency=holding.currency or "USD")
            db.session.add(account)
            db.session.flush()
            accounts[name] = account
        if holding.portfolio_id is None:
            holding.portfolio_id = book.id
        if holding.book_account_id is None:
            holding.book_account_id = account.id
        if holding.currency is None:
            holding.currency = account.currency
    return book
