"""Kitchen demonstration rows for flask seed. Fake/example labels only. No network."""
from datetime import datetime, timedelta

from platform_app.apps.meals.models.food import Food
from platform_app.apps.meals.models.food_price import FoodPrice
from platform_app.apps.meals.models.ingredient_group import IngredientGroup
from platform_app.apps.meals.models.kitchen_event import EventDish, KitchenEvent
from platform_app.apps.meals.models.leftover import Leftover
from platform_app.apps.meals.models.nutrition_target import DayKind, NutritionTarget
from platform_app.apps.meals.models.pantry_item import PantryItem
from platform_app.apps.meals.models.plan_entry import PlanEntry
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.apps.meals.models.recipe_ingredient import RecipeIngredient
from platform_app.apps.meals.models.recipe_step import RecipeStep
from platform_app.apps.meals.models.staple import StapleItem, StapleList
from platform_app.core.example import SEED_NOTE
from platform_app.core.extensions import db

KITCHEN_FIXTURE = "kitchen_staples.json"

# Everyday, sourdough, endurance, holiday. Grams from kitchen practice; foods from FDC fixtures.
# (name, servings, prep, cook, rest, ferment, tags, ingredients[(fdc, grams, role)], steps)
KITCHEN_RECIPES = [
    ("Weeknight chicken rice bowl (fake)", 2, 15, 25, 5, None, "dinner, lunch, everyday",
     [(171077, 300, None), (169756, 150, None), (170379, 180, None), (171413, 14, None),
      (169230, 6, None)],
     [("prep", "Slice the chicken and rinse the rice.", 10),
      ("cook", "Simmer the rice until tender.", 20),
      ("cook", "Sear the chicken in olive oil with garlic.", 12),
      ("assemble", "Steam the broccoli and plate with the rice.", 5)]),
    ("Salmon potato plate (fake)", 2, 10, 25, 0, None, "dinner, everyday",
     [(175167, 300, None), (170026, 400, None), (170379, 160, None), (171413, 10, None)],
     [("prep", "Halve the potatoes and season the salmon.", 10),
      ("cook", "Roast the potatoes.", 25),
      ("cook", "Pan-roast the salmon and broccoli.", 12),
      ("rest", "Rest the salmon briefly before plating.", 3)]),
    ("Country sourdough loaf (fake)", 1, 40, 45, 60, 720, "bread, bake, sourdough",
     [(169761, 500, "flour"), (173647, 350, "water"), (173468, 10, "salt")],
     [("mix", "Mix 100 g flour with 100 g water for the levain.", 10),
      ("ferment", "Ferment the levain until bubbly.", 480),
      ("mix", "Add the remaining flour, water and salt. Mix to a shaggy dough.", 15),
      ("ferment", "Bulk ferment with folds.", 240),
      ("rest", "Shape and cold retard in the fridge overnight.", 720),
      ("cook", "Bake in a preheated Dutch oven.", 45),
      ("cool", "Cool completely before slicing.", 60)]),
    ("Endurance oat and banana bowl (fake)", 1, 10, 0, 480, None, "breakfast, endurance, training",
     [(173904, 80, None), (171265, 240, None), (173944, 118, None), (169640, 20, None)],
     [("mix", "Stir oats, milk, banana and honey.", 5),
      ("rest", "Chill overnight.", 480),
      ("serve", "Eat 2 to 3 hours before a long session, or as recovery with extra milk.", 5)]),
    ("Long-run rice recovery bowl (fake)", 1, 10, 20, 0, None, "dinner, endurance, post",
     [(169756, 90, None), (171077, 140, None), (171688, 150, None), (170903, 150, None)],
     [("cook", "Cook the rice.", 20),
      ("cook", "Cook the chicken through.", 12),
      ("assemble", "Serve rice, chicken, apple and yogurt. This is a planning example, not a medical protocol.", 5)]),
    ("Holiday chicken braise (fake)", 6, 30, 180, 720, None, "dinner, holiday, braise",
     [(171077, 1200, None), (170000, 220, None), (169230, 20, None), (170393, 240, None),
      (171583, 900, None), (171413, 20, None)],
     [("prep", "Season the chicken. Chop onion, garlic and carrots.", 25),
      ("cook", "Sear the chicken, then braise with vegetables and broth.", 180),
      ("cool", "Cool the pot.", 60),
      ("chill", "Refrigerate overnight so the sauce settles.", 720),
      ("reheat", "Reheat gently and skim the fat.", 30),
      ("assemble", "Serve with bread or potatoes.", 10)]),
]


def _foods(workspace_id):
    return {f.fdc_id: f for f in db.session.execute(
        db.select(Food).filter_by(workspace_id=workspace_id)).scalars()}


def seed_kitchen(workspace_id, monday):
    """Add kitchen demonstration recipes, targets, pantry lots, an event and an experiment."""
    from pathlib import Path

    from platform_app.apps.meals.experiments import add_run, create_experiment
    from platform_app.apps.meals.fdc import load_fdc_json
    from platform_app.apps.meals.kitchen import save_version

    path = Path(__file__).resolve().parent / "fixtures" / "fdc" / KITCHEN_FIXTURE
    load_fdc_json(path.read_text(encoding="utf-8"), workspace_id)
    foods = _foods(workspace_id)
    recipes = []
    for name, servings, prep, cook, rest, ferment, tags, ings, steps in KITCHEN_RECIPES:
        recipe = Recipe(workspace_id=workspace_id, name=name, servings=servings, prep_minutes=prep,
                        cook_minutes=cook, rest_minutes=rest, ferment_minutes=ferment, tags=tags,
                        instructions="\n".join(s[1] for s in steps), notes=SEED_NOTE,
                        source_name="Kitchen demonstration seed", version=1)
        db.session.add(recipe)
        db.session.flush()
        group = None
        if "sourdough" in tags:
            group = IngredientGroup(workspace_id=workspace_id, recipe_id=recipe.id,
                                    name="Final dough", position=0)
            db.session.add(group)
            db.session.flush()
        for pos, (fdc_id, grams, role) in enumerate(ings):
            food = foods.get(fdc_id)
            if food is None:
                continue
            recipe.ingredient_rows.append(RecipeIngredient(
                workspace_id=workspace_id, food=food, grams=grams, quantity=grams, unit="g",
                baker_role=role, group_id=group.id if group is not None else None, position=pos))
        for pos, (kind, instruction, minutes) in enumerate(steps):
            db.session.add(RecipeStep(workspace_id=workspace_id, recipe_id=recipe.id, position=pos,
                                      kind=kind, instruction=instruction, duration_minutes=minutes))
        recipes.append(recipe)
    db.session.flush()

    sourdough = next(r for r in recipes if "sourdough" in (r.tags or ""))
    save_version(sourdough, note="first bake, 70 percent hydration")
    flour = next(i for i in sourdough.ingredient_rows if i.baker_role == "flour")
    flour.grams = 520
    flour.quantity = 520
    save_version(sourdough, note="second bake, slightly more flour")

    for kind, kcal_min, kcal_max, protein, carb, fat, fiber, sodium in (
        ("default", 2000, 2400, 110, 240, 70, 30, 2300),
        ("training", 2400, 3000, 130, 340, 75, 32, 2500),
        ("rest", 1800, 2200, 120, 200, 70, 30, 2300),
        ("endurance", 2800, 3600, 130, 420, 70, 32, 2800),
    ):
        db.session.add(NutritionTarget(
            workspace_id=workspace_id, day_kind=kind, person_label="household",
            kcal_min=kcal_min, kcal_max=kcal_max, protein_g=protein, carb_g=carb, fat_g=fat,
            fiber_g=fiber, sodium_mg=sodium,
            notes="Example planning range, not medical advice."))

    db.session.add(DayKind(workspace_id=workspace_id, day=monday + timedelta(days=1),
                           kind="training", notes=SEED_NOTE))
    db.session.add(DayKind(workspace_id=workspace_id, day=monday + timedelta(days=5),
                           kind="endurance", notes=SEED_NOTE))
    db.session.add(DayKind(workspace_id=workspace_id, day=monday + timedelta(days=6),
                           kind="rest", notes=SEED_NOTE))

    everyday = recipes[0]
    oats = recipes[3]
    recovery = recipes[4]
    db.session.add(PlanEntry(workspace_id=workspace_id, recipe=oats, day=monday + timedelta(days=5),
                             meal="breakfast", servings=1, fueling="pre", serve_time="07:00",
                             notes=SEED_NOTE))
    db.session.add(PlanEntry(workspace_id=workspace_id, recipe=recovery, day=monday + timedelta(days=5),
                             meal="dinner", servings=1, fueling="post", serve_time="18:30",
                             notes=SEED_NOTE))
    db.session.add(PlanEntry(workspace_id=workspace_id, recipe=everyday, day=monday + timedelta(days=1),
                             meal="dinner", servings=2, notes=SEED_NOTE))

    if 169761 in foods:
        row = db.session.execute(db.select(PantryItem).filter_by(
            workspace_id=workspace_id, food_id=foods[169761].id)).scalar()
        if row is None:
            db.session.add(PantryItem(workspace_id=workspace_id, food=foods[169761], grams=1000,
                                      location="pantry", note="Example flour bin (fake)"))
        db.session.add(FoodPrice(workspace_id=workspace_id, food=foods[169761], store_name="Example Market",
                                 package_grams=2268, price=4.5, note=SEED_NOTE))
    if 171077 in foods:
        db.session.add(FoodPrice(workspace_id=workspace_id, food=foods[171077], store_name="Example Market",
                                 package_grams=450, price=6.0, note=SEED_NOTE))

    staples = StapleList(workspace_id=workspace_id, name="Weekly baking staples (fake)", notes=SEED_NOTE)
    db.session.add(staples)
    db.session.flush()
    for fdc_id, grams in ((169761, 1000), (173468, 50), (171413, 250)):
        if fdc_id in foods:
            db.session.add(StapleItem(workspace_id=workspace_id, list_id=staples.id,
                                      food_id=foods[fdc_id].id, grams=grams))

    db.session.add(Leftover(workspace_id=workspace_id, recipe=recipes[5], servings=2,
                            location="fridge", stored_on=monday, note=SEED_NOTE))

    event = KitchenEvent(workspace_id=workspace_id, name="Holiday supper (fake)",
                         serve_at=datetime(monday.year, monday.month, monday.day, 18, 0) + timedelta(days=6),
                         people=6, notes=SEED_NOTE)
    db.session.add(event)
    db.session.flush()
    db.session.add(EventDish(workspace_id=workspace_id, event_id=event.id, recipe_id=recipes[5].id,
                             servings=6, serve_offset_minutes=0))
    db.session.add(EventDish(workspace_id=workspace_id, event_id=event.id, recipe_id=sourdough.id,
                             servings=1, serve_offset_minutes=-10))

    exp = create_experiment(workspace_id, "Sourdough hydration trial (fake)", recipe_id=sourdough.id,
                            hypothesis="78 percent hydration opens the crumb without losing shape.",
                            variables="hydration, bulk time")
    db.session.flush()
    add_run(exp, "70 percent bake", hydration=70, ferment_hours=12, rating=4,
            observation="Tight crumb, easy to shape.", flour_blend="white all-purpose")
    add_run(exp, "78 percent bake", hydration=78, ferment_hours=14, rating=3,
            observation="More open crumb, slacker dough.", flour_blend="white all-purpose")
    return recipes
