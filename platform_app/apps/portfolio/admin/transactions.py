"""Admin view for Transaction (C5). List and delete only (C5b): creating or editing rows here
would skip the share ledger checks, and deletes go through the same guard as the page and API."""
from flask_admin.actions import action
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

    @action("delete", "Delete", "Are you sure you want to delete selected records?")
    def action_delete(self, ids):
        # Bulk delete: the ids arrive as strings, and Flask-Admin 2.2 with SQLAlchemy 2.1 binds them
        # as VARCHAR against the integer key, which Postgres rejects (500). Pass ints instead; each
        # row still goes through delete_model, so on_model_delete (the replay guard) runs per row.
        return super().action_delete(tuple(int(i) for i in ids))


def register(admin):
    admin.add_view(TransactionAdmin(Transaction, db.session, name="Transactions", endpoint="admin_pf_transactions",
                                    category="Macro Portfolio Planner"))
