"""Experiment notebook: record runs and promote a successful formula into a recipe version."""
from platform_app.apps.meals.kitchen import save_version, snapshot_payload
from platform_app.apps.meals.models.experiment import STATUSES, Experiment, ExperimentRun
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.core.extensions import db
from platform_app.core.numbers import parse_finite
import json


def create_experiment(workspace_id, title, *, recipe_id=None, hypothesis=None, variables=None) -> Experiment:
    name = (title or "").strip()
    if not name:
        raise ValueError("title is required")
    recipe = None
    if recipe_id:
        recipe = db.session.execute(db.select(Recipe).where(
            Recipe.id == recipe_id, Recipe.workspace_id == workspace_id)).scalar()
        if recipe is None:
            raise ValueError("recipe not found in this workspace")
    exp = Experiment(workspace_id=workspace_id, title=name[:200], recipe_id=recipe.id if recipe else None,
                     hypothesis=(hypothesis or None), variables=(variables or None) and str(variables)[:300])
    db.session.add(exp)
    return exp


def add_run(experiment, label, **fields) -> ExperimentRun:
    name = (label or "").strip()
    if not name:
        raise ValueError("run label is required")
    run = ExperimentRun(workspace_id=experiment.workspace_id, experiment=experiment, label=name[:120])
    for key in ("flour_blend", "ratio_note", "observation"):
        if fields.get(key):
            setattr(run, key, str(fields[key]).strip()[:2000 if key == "observation" else 200])
    for key in ("hydration", "temperature_c", "ferment_hours"):
        if fields.get(key) not in (None, ""):
            setattr(run, key, parse_finite(fields[key], field=key))
    if fields.get("rating") not in (None, ""):
        stars = int(parse_finite(fields["rating"], field="rating", allow_negative=False))
        if not 1 <= stars <= 5:
            raise ValueError("rating must be 1 to 5")
        run.rating = stars
    if experiment.recipe is not None:
        run.formula_json = json.dumps(snapshot_payload(experiment.recipe), sort_keys=True)
    db.session.add(run)
    return run


def promote_experiment(experiment) -> Recipe:
    """Copy the linked recipe forward as a new version, or create a recipe from the experiment."""
    if experiment.status not in STATUSES:
        experiment.status = "open"
    recipe = experiment.recipe
    if recipe is None:
        recipe = Recipe(workspace_id=experiment.workspace_id, name=experiment.title[:200],
                        notes=experiment.hypothesis, tags="experiment")
        db.session.add(recipe)
        db.session.flush()
        experiment.recipe_id = recipe.id
    else:
        save_version(recipe, note=f"promoted from experiment {experiment.id}")
        note = experiment.hypothesis or experiment.title
        recipe.notes = ((recipe.notes or "") + "\n" + note).strip()
    experiment.promoted_recipe_id = recipe.id
    experiment.status = "successful"
    return recipe
