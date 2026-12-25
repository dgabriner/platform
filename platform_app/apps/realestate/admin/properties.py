"""Admin views for Property and (C7) WatchArea and the change log (list and delete only)."""
from wtforms.validators import ValidationError

from platform_app.core.admin import OwnerModelView
from platform_app.core.extensions import db
from wtforms import validators
from platform_app.apps.realestate.models.change import Change
from platform_app.apps.realestate.models.property import Property
from platform_app.apps.realestate.models.watch_area import WatchArea, check_area


class PropertyAdmin(OwnerModelView):
    column_list = ("id", "name", "kind", "status", "listing_status", "apn", "address", "county", "state", "price", "acreage", "drive_minutes", "latitude", "longitude", "listing_url", "down_payment_pct", "loan_rate_pct", "loan_term_years", "notes", "source", "source_updated_on", "workspace", "created_at", "updated_at")
    column_searchable_list = ("name", "address", "county", "state", "listing_url", "notes", "apn")
    column_filters = ("name", "status", "address", "county", "state", "price", "acreage", "latitude", "longitude", "listing_url", "workspace_id", "created_at")
    column_default_sort = ("id", True)
    form_excluded_columns = ("source_ref",)
    form_args = {"drive_minutes": {"validators": [validators.Optional(),
                                                  validators.NumberRange(min=0, max=24 * 60)]}}
    form_choices = {"status": [("discovered", "discovered"), ("new", "new"), ("researching", "researching"),
                               ("watching", "watching"), ("shortlisted", "shortlisted"), ("contacted", "contacted"),
                               ("visit_scheduled", "visit_scheduled"), ("visited", "visited"),
                               ("offer_submitted", "offer_submitted"), ("counteroffer", "counteroffer"),
                               ("under_contract", "under_contract"), ("due_diligence", "due_diligence"),
                               ("closed", "closed"), ("passed", "passed")],
                    "kind": [("listing", "listing"), ("parcel", "parcel")],
                    "listing_status": [("active", "active"), ("pending", "pending"), ("sold", "sold"),
                                       ("off_market", "off_market")]}


class WatchAreaAdmin(OwnerModelView):
    column_list = ("id", "name", "center_lat", "center_lon", "radius_miles", "max_price", "min_acreage",
                   "max_price_per_acre", "enabled", "workspace", "created_at")
    column_default_sort = ("id", True)

    def on_model_change(self, form, model, is_created):
        # the same checks as the page and API (c7-lows): radius above 0 and at most 500 miles,
        # center on the globe, limits 0 or more; a bad value refuses the save with a flash
        try:
            check_area(model.center_lat, model.center_lon, model.radius_miles, model.max_price,
                       model.min_acreage, model.max_price_per_acre)
        except (TypeError, ValueError) as exc:
            raise ValidationError(str(exc)) from None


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
