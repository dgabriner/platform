"""Register the Project Builder task importer with the core CSV registry."""
from platform_app.apps.projects.import_tasks import tasks_importer

__all__ = ["tasks_importer"]
