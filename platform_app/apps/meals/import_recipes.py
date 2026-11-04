"""CSV import of recipes on the core importer.

Columns: title (required), servings, minutes, tags, ingredients.
Title is the recipe name. Re-import updates the same title in the current workspace
and does not insert a second copy. Servings and minutes are whole numbers
(``$12`` and ``1,234`` are accepted). A fraction is a per-line error.
"""
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.core.extensions import db
from platform_app.core.imports import Field, CsvImporter, parse_import_whole, register_importer
from platform_app.core.workspaces import current_workspace_id

MAX_UPLOAD_BYTES = 256 * 1024
MAX_IMPORT_ROWS = 500
_WHOLE_MAX = 1_000_000


def _title(raw):
    if not raw:
        raise ValueError("title is required")
    return raw[:200]


def _whole(name):
    def parser(raw):
        if not raw:
            return None
        return parse_import_whole(raw, field=name, min=0, max=_WHOLE_MAX, allow_negative=False)
    return parser


def _tags(raw):
    return raw[:200] or None


def _ingredients(raw):
    return raw or None


class RecipeImporter(CsvImporter):
    app = "meals"
    label = "recipes"
    max_bytes = MAX_UPLOAD_BYTES
    max_rows = MAX_IMPORT_ROWS
    fields = (
        Field("title", required=True, parser=_title),
        Field("servings", parser=_whole("servings")),
        Field("minutes", parser=_whole("minutes")),
        Field("tags", parser=_tags),
        Field("ingredients", parser=_ingredients),
    )

    def apply(self, rows):
        ws_id = current_workspace_id()
        existing = {
            r.name: r
            for r in db.session.execute(Recipe.scoped().order_by(Recipe.id)).scalars()
        }
        added = updated = 0
        created, updated_rows = [], []
        for row in rows:
            recipe = existing.get(row["title"])
            preview = {"line": row["line"], "title": row["title"]}
            if recipe is None:
                recipe = Recipe(
                    workspace_id=ws_id, name=row["title"], servings=row["servings"],
                    prep_minutes=row["minutes"], tags=row["tags"], ingredients=row["ingredients"],
                )
                db.session.add(recipe)
                db.session.flush()
                existing[recipe.name] = recipe
                added += 1
                created.append(preview)
            else:
                recipe.servings = row["servings"]
                recipe.prep_minutes = row["minutes"]
                recipe.tags = row["tags"]
                recipe.ingredients = row["ingredients"]
                updated += 1
                updated_rows.append(preview)
        return {"added": added, "updated": updated, "created": created, "updated_rows": updated_rows}


recipes_importer = RecipeImporter()
register_importer(recipes_importer)
