"""Register the Meals recipe importer with the core CSV registry."""
from platform_app.apps.meals.import_recipes import recipes_importer

__all__ = ["recipes_importer"]
