from wtforms.validators import DataRequired

from platform_app.core.admin import OwnerModelView
from platform_app.core.extensions import db
from platform_app.apps.demo.models import Greeting


class GreetingAdmin(OwnerModelView):
    column_list = ("id", "name", "message", "author", "workspace", "created_at", "updated_at")
    column_searchable_list = ("name", "message")
    column_filters = ("name", "created_at", "author_id", "workspace_id")
    column_default_sort = ("id", True)
    form_columns = ("workspace", "name", "message", "author")
    form_args = {"workspace": {"validators": [DataRequired()]}}
    column_export_list = ("id", "name", "message", "author_id", "workspace_id", "created_at", "updated_at")


def register(admin):
    admin.add_view(GreetingAdmin(Greeting, db.session, name="Greetings", endpoint="admin_greetings", category="Demo"))
