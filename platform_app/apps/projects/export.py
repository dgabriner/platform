"""CSV export of the projects (pb_projects).
One fixed column list (P3.3), shared by the page and the API.
No workspace ids or other internal columns. See docs/export.md."""
from platform_app.apps.projects.models.project import Project
from platform_app.core.export import export_csv

TABLE = "projects"
COLUMNS = (
    "id", "name", "area", "status", "description", "target_date", "budget", "budget_spent",
    "created_at", "updated_at",
)


def csv_response():
    """Every project row of the current workspace as projects-projects-<date>.csv."""
    return export_csv(Project, COLUMNS, app="projects", table=TABLE)
