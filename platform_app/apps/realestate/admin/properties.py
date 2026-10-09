"""Admin views for Property and (C7) WatchArea and the change log (read-only)."""
from platform_app.core.admin import OwnerModelView
from platform_app.core.extensions import db
from wtforms import validators
from platform_app.apps.realestate.models.change import Change
from platform_app.apps.realestate.models.property import Property
from platform_app.apps.realestate.models.watch_area import WatchArea


class PropertyAdmin(OwnerModelView):
    column_list = ("id", "name", "kind", "status", "listing_status", "apn", "address", "county", "state", "price", "acreage", "drive_minutes", "latitude", "longitude", "listing_url", "down_payment_pct", "loan_rate_pct", "loan_term_years", "notes", "source", "source_updated_on", "workspace", "created_at", "updated_at")
    column_searchable_list = ("name", "address", "county", "state", "listing_url", "notes", "apn")
    column_filters = ("name", "status", "address", "county", "state", "price", "acreage", "latitude", "longitude", "listing_url", "workspace_id", "created_at")
    column_default_sort = ("id", True)
    form_excluded_columns = ("source_ref",)
    form_args = {"drive_minutes": {"validators": [validators.Optional(),
                                                  validators.NumberRange(min=0, max=24 * 60)]}}
    form_choices = {"status": [("new", "new"), ("watching", "watching"), ("visited", "visited"), ("passed", "passed")],
                    "kind": [("listing", "listing"), ("parcel", "parcel")],
                    "listing_status": [("active", "active"), ("pending", "pending"), ("sold", "sold"),
                                       ("off_market", "off_market")]}


class WatchAreaAdmin(OwnerModelView):
    column_list = ("id", "name", "center_lat", "center_lon", "radius_miles", "max_price", "min_acreage",
                   "max_price_per_acre", "enabled", "workspace", "created_at")
    column_default_sort = ("id", True)


class ChangeAdmin(OwnerModelView):
    can_create = False
    can_edit = False
    column_list = ("id", "property_id", "kind", "old_value", "new_value", "price", "watch_area_id", "source",
                   "observed_on", "alert", "notified_at", "workspace_id", "created_at")
    column_filters = ("kind", "property_id", "alert", "workspace_id")
    column_default_sort = ("id", True)


def register(admin):
    admin.add_view(PropertyAdmin(Property, db.session, name="Properties", endpoint="admin_properties",
                                 category="Real Estate Watch"))
    admin.add_view(WatchAreaAdmin(WatchArea, db.session, name="Watch areas", endpoint="admin_re_watch_areas",
                                  category="Real Estate Watch"))
    admin.add_view(ChangeAdmin(Change, db.session, name="Changes", endpoint="admin_re_changes",
                               category="Real Estate Watch"))
