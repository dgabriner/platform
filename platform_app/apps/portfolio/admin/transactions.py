"""Admin view for Transaction (C5)."""
from platform_app.core.admin import OwnerModelView
from platform_app.core.extensions import db
from platform_app.apps.portfolio.models.transaction import Transaction


class TransactionAdmin(OwnerModelView):
    column_list = ("id", "holding", "date", "kind", "quantity", "price", "amount", "notes", "workspace",
                   "created_at")
    column_filters = ("kind", "date", "holding_id", "workspace_id")
    column_default_sort = ("date", True)


def register(admin):
    admin.add_view(TransactionAdmin(Transaction, db.session, name="Transactions", endpoint="admin_pf_transactions",
                                    category="Macro Portfolio Planner"))
