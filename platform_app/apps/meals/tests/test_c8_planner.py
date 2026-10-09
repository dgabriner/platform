"""C8 acceptance (b): the plan helper respects calorie and exclusion constraints. Deterministic,
no model call; the AI seam only accepts proposals that pass the same checker."""
import json
from datetime import date, timedelta

import pytest

from platform_app.apps.meals.models.plan_entry import PlanEntry
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.apps.meals.nutrition import day_totals, kcal_per_serving
from platform_app.apps.meals.planner import Constraints, apply_plan, build_payload, check_plan, plan_week
from platform_app.core.extensions import db as _db

from ._c8 import add_library

MONDAY = date(2026, 10, 12)
DAYS = [MONDAY + timedelta(days=i) for i in range(7)]


def _ws():
    from platform_app.core.workspaces import ensure_default_workspace
    return ensure_default_workspace().id


def _entries():
    return _db.session.execute(_db.select(PlanEntry).order_by(PlanEntry.day, PlanEntry.id)).scalars().all()


def test_week_plan_keeps_every_day_in_the_calorie_range(app, db):
    lib = add_library()
    c = Constraints(kcal_min=1500, kcal_max=1800)
    r = plan_week(_ws(), MONDAY, c)
    assert r.ok and r.source == "deterministic" and len(r.slots) == 21
    for day in DAYS:
        assert 1500 <= r.day_kcal[day.isoformat()] <= 1800
    assert {s["meal"] for s in r.slots} == {"breakfast", "lunch", "dinner"}
    breakfast_ids = {x.id for x in lib if "breakfast" in x.tags}
    assert {s["recipe_id"] for s in r.slots if s["meal"] == "breakfast"} <= breakfast_ids
    assert apply_plan(_ws(), r) == 21
    _db.session.commit()
    # recomputed from the stored plan entries, independent of the planner's own numbers
    totals = day_totals(_entries(), DAYS)
    assert all(1500 <= totals[d]["kcal"] <= 1800 and not totals[d]["unknown"] for d in DAYS), totals
    assert len({e.recipe_id for e in _entries()}) >= 6          # variety: not one recipe all week


def test_exclusions_drop_recipes_by_name_tag_or_ingredient_food(app, db):
    lib = add_library()
    by_name = {x.name: x for x in lib}
    c = Constraints(kcal_min=1400, kcal_max=1800, exclusions=("Peanut", "fish", "soup"))
    r = plan_week(_ws(), MONDAY, c)
    assert r.ok
    used = {s["recipe_id"] for s in r.slots}
    banned = {by_name["Test peanut butter toast"].id,     # food "Peanut butter, smooth style"
              by_name["Test salmon and potatoes"].id,     # food "Fish, salmon, Atlantic" (not in the name)
              by_name["Test lentil soup"].id}             # tag "soup"
    assert not used & banned
    skipped = {s["name"]: s["reason"] for s in r.skipped}
    assert skipped["Test peanut butter toast"] == "excluded (peanut)"
    assert skipped["Test salmon and potatoes"] == "excluded (fish)"
    assert skipped["Test lentil soup"] == "excluded (soup)"
    for day in DAYS:
        assert 1400 <= r.day_kcal[day.isoformat()] <= 1800


def test_impossible_range_writes_nothing_and_reports_each_day(app, db):
    add_library()
    r = plan_week(_ws(), MONDAY, Constraints(kcal_min=300, kcal_max=400))
    assert not r.ok and [u["day"] for u in r.unmet] == [d.isoformat() for d in DAYS]
    assert all(u["closest_kcal"] > 400 for u in r.unmet)     # three meals cannot fit in 400 kcal
    assert apply_plan(_ws(), r) == 0 and _entries() == []


def test_recipes_without_nutrition_are_skipped_never_planned(app, db):
    add_library()
    blank = Recipe(workspace_id=_ws(), name="Text only stew", servings=2, tags="dinner", ingredients="1 onion")
    _db.session.add(blank)
    _db.session.commit()
    r = plan_week(_ws(), MONDAY, Constraints(kcal_min=1500, kcal_max=1800))
    assert blank.id not in {s["recipe_id"] for s in r.slots}
    assert {"recipe_id": blank.id, "name": "Text only stew",
            "reason": "no nutrition (add ingredients in grams from FDC foods)"} in r.skipped
    assert kcal_per_serving(blank) is None


def test_already_planned_meals_count_toward_the_day_and_keep_their_slot(app, db):
    lib = add_library()
    pasta = next(x for x in lib if x.name == "Test pasta with tomato")
    _db.session.add(PlanEntry(workspace_id=_ws(), recipe_id=pasta.id, day=MONDAY, meal="dinner", servings=1))
    _db.session.commit()
    r = plan_week(_ws(), MONDAY, Constraints(kcal_min=1500, kcal_max=1800))
    monday = [s for s in r.slots if s["day"] == MONDAY.isoformat()]
    assert sorted(s["meal"] for s in monday) == ["breakfast", "lunch"]
    assert r.day_kcal[MONDAY.isoformat()] == pytest.approx(
        kcal_per_serving(pasta) + sum(s["kcal"] for s in monday))
    assert 1500 <= r.day_kcal[MONDAY.isoformat()] <= 1800


def test_people_and_portions(app, db):
    add_library()
    c = Constraints(kcal_min=2200, kcal_max=2500, people=2)
    r = plan_week(_ws(), MONDAY, c)
    assert r.ok and any(s["portions"] == 2 for s in r.slots)    # needs a double portion somewhere
    apply_plan(_ws(), r)
    _db.session.commit()
    assert {e.servings for e in _entries()} <= {2, 4}             # portions x 2 people
    totals = day_totals(_entries(), DAYS, people=2)
    assert all(2200 <= totals[d]["kcal"] <= 2500 for d in DAYS)


def test_snacks_and_determinism(app, db):
    add_library()
    c = Constraints(kcal_min=1700, kcal_max=2000, meals=("breakfast", "lunch", "dinner", "snack"))
    a, b = plan_week(_ws(), MONDAY, c), plan_week(_ws(), MONDAY, c)
    assert a.ok and a.slots == b.slots and len(a.slots) == 28


def test_ai_seam_rejects_a_proposal_that_breaks_a_constraint(app, db):
    lib = add_library()
    peanut = next(x for x in lib if "peanut" in x.name)
    c = Constraints(kcal_min=1500, kcal_max=1800, exclusions=("peanut",))
    seen = {}

    def sneaky_ai(payload):
        seen["payload"] = json.loads(json.dumps(payload))         # pure data, safe to send to a model
        return [{"day": d.isoformat(), "meal": m, "recipe_id": peanut.id, "portions": 1}
                for d in DAYS for m in ("breakfast", "lunch", "dinner")]

    r = plan_week(_ws(), MONDAY, c, ai_client=sneaky_ai)
    assert r.source == "deterministic" and r.ok
    assert peanut.id not in {s["recipe_id"] for s in r.slots}
    assert any(n.startswith("AI proposal rejected") for n in r.notes)
    assert peanut.id not in {x["recipe_id"] for x in seen["payload"]["candidates"]}


def test_ai_seam_accepts_a_valid_proposal(app, db):
    add_library()
    c = Constraints(kcal_min=1500, kcal_max=1800)
    good = plan_week(_ws(), MONDAY, c).slots
    proposal = [{k: s[k] for k in ("day", "meal", "recipe_id", "portions")} for s in good]
    r = plan_week(_ws(), MONDAY, c, ai_client=lambda payload: proposal)
    assert r.ok and r.source == "ai_client" and [s["recipe_id"] for s in r.slots] == [s["recipe_id"] for s in good]


def test_checker_catches_each_kind_of_problem(app, db):
    lib = add_library()
    c = Constraints(kcal_min=1500, kcal_max=1800)
    payload = build_payload(_ws(), MONDAY, c)
    oats = lib[0].id
    d0 = MONDAY.isoformat()
    probs = check_plan([{"day": d0, "meal": "breakfast", "recipe_id": oats, "portions": 1},
                        {"day": d0, "meal": "breakfast", "recipe_id": oats, "portions": 9},
                        {"day": "2030-01-01", "meal": "lunch", "recipe_id": oats, "portions": 1},
                        {"day": d0, "meal": "lunch", "recipe_id": 999999, "portions": 1}], payload, c)
    text = "\n".join(probs)
    for needle in ("filled twice", "twice in one day", "portions must be 1 to 2", "not in this week",
                   "is not allowed", "outside 1500 to 1800", "dinner: left empty"):
        assert needle in text, needle


@pytest.mark.parametrize("kw", [dict(kcal_min=0, kcal_max=10), dict(kcal_min=500, kcal_max=400),
                                dict(kcal_min=1, kcal_max=2, meals=()), dict(kcal_min=1, kcal_max=2, people=0)])
def test_constraints_validate(kw):
    with pytest.raises(ValueError):
        Constraints(**kw)


def test_workspace_isolation(app, db, make_workspace):
    other = make_workspace("meals-other")
    add_library(other.id)
    r = plan_week(_ws(), MONDAY, Constraints(kcal_min=1500, kcal_max=1800))
    assert not r.ok and r.slots == [] and "no recipe can be planned (see skipped)" in r.notes
