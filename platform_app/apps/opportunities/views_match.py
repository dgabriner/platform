"""Saved-view matching for the opportunities dashboard. No network."""
from platform_app.apps.opportunities.rules import SAVED_VIEWS, split_categories


def matches_view(row, view_key):
    spec = SAVED_VIEWS.get(view_key)
    if spec is None:
        return True
    kinds = set(row.category_list())
    if spec["kinds"] and kinds.intersection(spec["kinds"]):
        return True
    if spec["areas"] and row.owner_area in spec["areas"] and (
            not spec["kinds"] or row.kind in spec["kinds"] or kinds.intersection(spec["kinds"])):
        return True
    hay = " ".join(filter(None, [
        row.name, row.notes, row.organization, row.business_areas, row.geography, row.categories,
    ])).lower()
    return any(token in hay for token in spec["tokens"])


def matches_saved(row, saved):
    if saved.view_key and saved.view_key in SAVED_VIEWS:
        if not matches_view(row, saved.view_key):
            return False
    if saved.kinds:
        wanted = set(split_categories(saved.kinds))
        if wanted and not wanted.intersection(row.category_list()):
            return False
    if saved.query:
        hay = " ".join(filter(None, [row.name, row.notes, row.organization, row.business_areas])).lower()
        if saved.query.lower() not in hay:
            return False
    return True
