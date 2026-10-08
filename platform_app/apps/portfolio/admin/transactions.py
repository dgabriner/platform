"""Admin view for Transaction (C5). List and delete only (C5b): creating or editing rows here
would skip the share ledger checks, and deletes go through the same guard as the page and API.
Bulk delete is core OwnerModelView's (admin-bulk-delete-pg); this view only sets the row order."""
from wtforms.validators import ValidationError

from platform_app.apps.portfolio.ledger import delete_error
from platform_app.core.admin import OwnerModelView
from platform_app.core.extensions import db
from platform_app.apps.portfolio.models.transaction import Transaction


class TransactionAdmin(OwnerModelView):
    column_list = ("id", "holding", "date", "kind", "quantity", "price", "amount", "notes", "workspace",
                   "created_at")
    column_filters = ("kind", "date", "holding_id", "workspace_id")
    column_default_sort = ("date", True)
    can_create = False
    can_edit = False

    def on_model_delete(self, model):
        problem = delete_error(model)
        if problem:
            raise ValidationError(problem)

    def bulk_delete_order(self, rows):
        # Sells (and dividends, fees) before buys, so a bulk delete of a buy with its own sell goes
        # through in one click. Each row still hits on_model_delete, so a buy that a sell left
        # behind still needs is refused. Within each group, oldest first, then id.
        return sorted(rows, key=lambda t: (t.kind == "buy", t.date, t.id))


def register(admin):
    admin.add_view(TransactionAdmin(Transaction, db.session, name="Transactions", endpoint="admin_pf_transactions",
                                    category="Macro Portfolio Planner"))
