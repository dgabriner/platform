"""Admin views for suppliers and quotes."""
from platform_app.apps.commodities.models.supplier import Supplier, SupplierQuote
from platform_app.core.admin import OwnerModelView
from platform_app.core.extensions import db


class SupplierAdmin(OwnerModelView):
    column_list = ("id", "name", "contact", "lead_time_days", "min_order_note", "workspace", "created_at")
    column_searchable_list = ("name", "contact", "notes")
    column_default_sort = ("id", True)


class SupplierQuoteAdmin(OwnerModelView):
    column_list = ("id", "supplier_id", "commodity_id", "quoted_on", "package_qty", "package_unit",
                   "package_price", "freight", "currency", "workspace")
    column_default_sort = ("id", True)


def register(admin):
    admin.add_view(SupplierAdmin(Supplier, db.session, name="Suppliers", endpoint="admin_cmd_suppliers",
                                 category="Commodities Tracker"))
    admin.add_view(SupplierQuoteAdmin(SupplierQuote, db.session, name="Supplier quotes",
                                      endpoint="admin_cmd_supplier_quotes", category="Commodities Tracker"))
