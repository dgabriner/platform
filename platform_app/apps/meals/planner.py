"""Plan helper for the Meal Planner (C8): fills a week's empty meal slots within a daily
calorie range and without excluded foods. Deterministic: no model call, same input same plan.

How it works (`plan_week`):
1. Candidates are the workspace's recipes with complete nutrition (every ingredient in grams
   with an FDC energy value). A recipe is excluded when an exclusion word appears in its name,
   tags, free-text ingredients, or any ingredient's food description or note (plain substring,
   case-insensitive, so "nut" also excludes "coconut": excluding too much is the safe side).
2. Each open slot takes recipes tagged with that meal (breakfast, lunch, dinner, snack);
   untagged recipes fit lunch and dinner. A slot with no tagged recipe takes any candidate.
3. Day by day, every combination of one recipe and 1 or `max_portions` portions per open slot
   is tried (no recipe twice in a day; a branch that cannot land in range is cut). The day's
   total per person, with the meals already planned that day, must be within
   [kcal_min, kcal_max]. Among those, the one closest to the middle wins, with a penalty per
   earlier use of a recipe that week (variety) and per extra portion, ties broken by recipe id.
4. A day with no combination in range is reported as unmet with the closest total, and the
   plan is not applied (`ok` is False). Constraints are never bent.

AI seam: `plan_week(..., ai_client=callable)` hands the same payload (pure data) to the callable
and takes back a list of {"day", "meal", "recipe_id", "portions"}. The proposal must pass
`check_plan`, the same checker the deterministic plan passes; anything that breaks a constraint
is rejected and the deterministic plan is used instead. No AI client exists in the app today.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable

from sqlalchemy.orm import selectinload

from platform_app.apps.meals.models.food import Food
from platform_app.apps.meals.models.plan_entry import PlanEntry
from platform_app.apps.meals.models.recipe import Recipe
from platform_app.apps.meals.models.recipe_ingredient import RecipeIngredient
from platform_app.apps.meals.nutrition import entry_kcal, kcal_per_serving
from platform_app.core.extensions import db

MEAL_ORDER = ("breakfast", "lunch", "dinner", "snack")
UNTAGGED_FIT = ("lunch", "dinner")
REPEAT_PENALTY = 120.0       # kcal-equivalent cost per earlier use of a recipe in the week
PORTION_PENALTY = 50.0       # per extra portion, so normal portions win when both fit
MAX_PER_SLOT = 12            # candidates tried per slot (least used first), keeps a day fast


@dataclass
class Constraints:
    kcal_min: float
    kcal_max: float
    exclusions: tuple = ()
    meals: tuple = ("breakfast", "lunch", "dinner")
    people: int = 1
    max_portions: int = 2

    def __post_init__(self):
        self.exclusions = tuple(sorted({w.strip().lower() for w in self.exclusions if w and w.strip()}))
        self.meals = tuple(m for m in MEAL_ORDER if m in set(self.meals))
        if not self.meals:
            raise ValueError("choose at least one meal to fill")
        if not (0 < self.kcal_min <= self.kcal_max <= 20000):
            raise ValueError("calorie range must satisfy 0 < min <= max <= 20000")
        if not 1 <= int(self.people) <= 20:
            raise ValueError("people must be 1 to 20")
        if not 1 <= int(self.max_portions) <= 4:
            raise ValueError("max portions must be 1 to 4")
        self.people, self.max_portions = int(self.people), int(self.max_portions)


@dataclass
class PlanResult:
    week_start: date
    constraints: Constraints
    # [{"day", "meal", "recipe_id", "name", "portions", "kcal"}]; portions and kcal are per person
    slots: list = field(default_factory=list)
    day_kcal: dict = field(default_factory=dict)   # {day: total per person incl. existing meals}
    unmet: list = field(default_factory=list)      # [{"day", "closest_kcal"}]
    skipped: list = field(default_factory=list)    # [{"recipe_id", "name", "reason"}]
    notes: list = field(default_factory=list)
    source: str = "deterministic"

    @property
    def ok(self) -> bool:
        return not self.unmet


def excluded_by(recipe, terms) -> str | None:
    """The first exclusion word found in the recipe, or None."""
    if not terms:
        return None
    parts = [recipe.name or "", recipe.tags or "", recipe.ingredients or ""]
    for ing in recipe.ingredient_rows:
        parts.append(ing.food.description if ing.food else "")
        parts.append(ing.note or "")
    text = "\n".join(parts).lower()
    return next((t for t in terms if t in text), None)


def _fits(tags: str | None) -> set:
    words = {w.strip().lower() for w in (tags or "").replace(";", ",").split(",")}
    meal_tags = words & set(MEAL_ORDER)
    return meal_tags or set(UNTAGGED_FIT)


def build_payload(workspace_id: int, week_start: date, c: Constraints) -> dict:
    """Pure data for the planner (and for an AI client later): days, open slots, kcal already
    planned per day, and candidate recipes with kcal per serving."""
    days = [week_start + timedelta(days=i) for i in range(7)]
    recipes = db.session.execute(db.select(Recipe).filter_by(workspace_id=workspace_id).options(
        selectinload(Recipe.ingredient_rows).selectinload(RecipeIngredient.food).selectinload(Food.nutrients)
    ).order_by(Recipe.id)).scalars().all()
    candidates, skipped = [], []
    for r in recipes:
        hit = excluded_by(r, c.exclusions)
        if hit:
            skipped.append({"recipe_id": r.id, "name": r.name, "reason": f"excluded ({hit})"})
            continue
        kcal = kcal_per_serving(r)
        if kcal is None:
            skipped.append({"recipe_id": r.id, "name": r.name,
                            "reason": "no nutrition (add ingredients in grams from FDC foods)"})
            continue
        candidates.append({"recipe_id": r.id, "name": r.name, "kcal_per_serving": kcal,
                           "fits": sorted(_fits(r.tags))})
    entries = db.session.execute(db.select(PlanEntry).options(
        selectinload(PlanEntry.recipe).selectinload(Recipe.ingredient_rows)
        .selectinload(RecipeIngredient.food).selectinload(Food.nutrients)
    ).filter(
        PlanEntry.workspace_id == workspace_id, PlanEntry.day >= days[0],
        PlanEntry.day <= days[-1])).scalars().all()
    fixed = {d.isoformat(): 0.0 for d in days}
    unknown = {d.isoformat(): [] for d in days}
    filled = {d.isoformat(): set() for d in days}
    for e in entries:
        k = entry_kcal(e, c.people)
        if k is None:
            unknown[e.day.isoformat()].append(e.recipe.name if e.recipe else str(e.recipe_id))
        else:
            fixed[e.day.isoformat()] += k
        filled[e.day.isoformat()].add(e.meal)
    return {
        "week_start": week_start.isoformat(),
        "days": [d.isoformat() for d in days],
        "constraints": {"kcal_min": c.kcal_min, "kcal_max": c.kcal_max, "exclusions": list(c.exclusions),
                        "meals": list(c.meals), "people": c.people, "max_portions": c.max_portions},
        "open_slots": {d: [m for m in c.meals if m not in filled[d]] for d in fixed},
        "fixed_kcal": fixed,
        "unknown_existing": unknown,
        "candidates": candidates,
        "skipped": skipped,
    }


def _slot_options(payload, meal, uses):
    cands = payload["candidates"]
    fit = [x for x in cands if meal in x["fits"]] or list(cands)
    fit.sort(key=lambda x: (uses.get(x["recipe_id"], 0), x["recipe_id"]))
    return fit[:MAX_PER_SLOT]


def _best_day(payload, day, c, uses):
    """(best combination, closest total) for one day; combination is None when none is in range."""
    slots = payload["open_slots"][day]
    fixed = payload["fixed_kcal"][day]
    if not slots:
        return [], fixed
    options = [_slot_options(payload, m, uses) for m in slots]
    portions = sorted({1, c.max_portions})
    lo_add = [min(x["kcal_per_serving"] for x in opts) for opts in options]
    hi_add = [max(x["kcal_per_serving"] for x in opts) * c.max_portions for opts in options]
    mid = (c.kcal_min + c.kcal_max) / 2
    best, best_key, closest = None, None, None

    def walk(i, total, chosen, used_ids, prune):
        nonlocal best, best_key, closest
        if i == len(slots):
            gap = 0.0 if c.kcal_min <= total <= c.kcal_max else min(abs(total - c.kcal_min), abs(total - c.kcal_max))
            if closest is None or gap < closest[0]:
                closest = (gap, total)
            if gap:
                return
            key = (abs(total - mid) + REPEAT_PENALTY * sum(uses.get(rid, 0) for rid, _p in chosen)
                   + PORTION_PENALTY * sum(p - 1 for _rid, p in chosen),
                   tuple(rid for rid, _p in chosen), tuple(p for _r, p in chosen))
            if best_key is None or key < best_key:
                best, best_key = list(chosen), key
            return
        rest_lo, rest_hi = sum(lo_add[i + 1:]), sum(hi_add[i + 1:])
        for x in options[i]:
            if x["recipe_id"] in used_ids:
                continue
            for p in portions:
                t = total + x["kcal_per_serving"] * p     # portions are per person
                if prune and (t + rest_lo > c.kcal_max or t + rest_hi < c.kcal_min):
                    continue   # this branch cannot land in range
                chosen.append((x["recipe_id"], p))
                walk(i + 1, t, chosen, used_ids | {x["recipe_id"]}, prune)
                chosen.pop()

    walk(0, fixed, [], set(), True)
    if best is None:            # no plan in range: search again without cuts for the closest total
        walk(0, fixed, [], set(), False)
        return None, (closest[1] if closest else fixed)
    return best, None


def deterministic_plan(payload, c: Constraints) -> list:
    """(slots, unmet): slots for the open meals of each day that has a plan in range, and the
    days without one with their closest total."""
    uses: dict = {}
    by_id = {x["recipe_id"]: x for x in payload["candidates"]}
    slots, unmet = [], []
    for day in payload["days"]:
        combo, closest = _best_day(payload, day, c, uses)
        if combo is None:
            unmet.append({"day": day, "closest_kcal": round(closest, 1)})
            continue
        for meal, (rid, p) in zip(payload["open_slots"][day], combo):
            uses[rid] = uses.get(rid, 0) + 1
            slots.append({"day": day, "meal": meal, "recipe_id": rid, "portions": p,
                          "name": by_id[rid]["name"]})
    return slots, unmet


def check_plan(slots, payload, c: Constraints) -> list:
    """Problems with a proposed plan (empty when it keeps every constraint): only candidate
    recipes (so nothing excluded and nutrition known), only open slots, each slot once, no
    recipe twice in a day, portions 1 to max_portions, and every day's total in range."""
    problems = []
    by_id = {x["recipe_id"]: x for x in payload["candidates"]}
    totals = dict(payload["fixed_kcal"])
    seen, day_recipes = set(), {}
    for s in slots:
        day, meal = s.get("day"), s.get("meal")
        rid, p = s.get("recipe_id"), s.get("portions", 1)
        if day not in totals:
            problems.append(f"{day}: not in this week")
            continue
        if meal not in payload["open_slots"][day]:
            problems.append(f"{day} {meal}: not an open slot")
        if (day, meal) in seen:
            problems.append(f"{day} {meal}: filled twice")
        seen.add((day, meal))
        if rid not in by_id:
            problems.append(f"{day} {meal}: recipe {rid} is not allowed (excluded, unknown or no nutrition)")
            continue
        if rid in day_recipes.setdefault(day, set()):
            problems.append(f"{day}: recipe {rid} twice in one day")
        day_recipes[day].add(rid)
        if not isinstance(p, int) or not 1 <= p <= c.max_portions:
            problems.append(f"{day} {meal}: portions must be 1 to {c.max_portions}")
            continue
        totals[day] += by_id[rid]["kcal_per_serving"] * p
    for day, total in totals.items():
        if payload["open_slots"][day] and not (c.kcal_min - 1e-6 <= total <= c.kcal_max + 1e-6):
            problems.append(f"{day}: {total:.0f} kcal is outside {c.kcal_min:.0f} to {c.kcal_max:.0f}")
    for day, opened in payload["open_slots"].items():
        for meal in opened:
            if (day, meal) not in seen:
                problems.append(f"{day} {meal}: left empty")
    return problems


def plan_week(workspace_id: int, week_start: date, c: Constraints,
              ai_client: Callable[[dict], list] | None = None) -> PlanResult:
    payload = build_payload(workspace_id, week_start, c)
    result = PlanResult(week_start=week_start, constraints=c, skipped=payload["skipped"])
    for day, names in payload["unknown_existing"].items():
        if names:
            result.notes.append(f"{day}: already planned without nutrition ({', '.join(names)}); not counted")
    slots = None
    if ai_client is not None:
        proposal = ai_client(payload)
        problems = check_plan(proposal or [], payload, c)
        if problems:
            result.notes.append("AI proposal rejected: " + "; ".join(problems[:5]))
        else:
            slots, result.source = list(proposal), "ai_client"
    if slots is None:
        if not payload["candidates"]:
            result.unmet = [{"day": d, "closest_kcal": round(payload["fixed_kcal"][d], 1)}
                            for d in payload["days"] if payload["open_slots"][d]]
            result.notes.append("no recipe can be planned (see skipped)")
        else:
            slots, result.unmet = deterministic_plan(payload, c)
    by_id = {x["recipe_id"]: x for x in payload["candidates"]}
    totals = dict(payload["fixed_kcal"])
    for s in slots or []:
        s["kcal"] = by_id[s["recipe_id"]]["kcal_per_serving"] * s["portions"]
        s.setdefault("name", by_id[s["recipe_id"]]["name"])
        totals[s["day"]] += s["kcal"]
    result.slots = slots or []
    result.day_kcal = totals
    if result.ok:
        problems = check_plan(result.slots, payload, c)
        if problems:      # a planner bug must never write a plan that breaks the constraints
            result.unmet = [{"day": "check", "closest_kcal": 0.0}]
            result.notes.append("plan failed its own check: " + "; ".join(problems[:5]))
    return result


def apply_plan(workspace_id: int, result: PlanResult) -> int:
    """Write the planned slots as plan entries (servings = portions x people). Only an `ok` plan
    is written. The caller commits."""
    if not result.ok:
        return 0
    for s in result.slots:
        db.session.add(PlanEntry(workspace_id=workspace_id, recipe_id=s["recipe_id"],
                                 day=date.fromisoformat(s["day"]), meal=s["meal"],
                                 servings=s["portions"] * result.constraints.people, notes="plan helper"))
    return len(result.slots)


def explain_plan(result: PlanResult) -> list[str]:
    """Plain sentences for a preview: filled slots, unmet days, skipped recipes."""
    lines = []
    if result.ok:
        lines.append("Every open day landed inside the calorie range.")
    else:
        lines.append("Some days could not be filled without breaking a constraint.")
    for u in result.unmet:
        lines.append(f"{u['day']}: no combination fits (closest {u['closest_kcal']:.0f} kcal).")
    for s in result.skipped[:20]:
        lines.append(f"Skipped {s['name']}: {s['reason']}.")
    lines.extend(result.notes)
    return lines


def apply_partial_plan(workspace_id: int, result: PlanResult) -> int:
    """Write the slots the helper could place, even when some days stayed unmet."""
    written = 0
    for s in result.slots:
        db.session.add(PlanEntry(workspace_id=workspace_id, recipe_id=s["recipe_id"],
                                 day=date.fromisoformat(s["day"]), meal=s["meal"],
                                 servings=s["portions"] * result.constraints.people,
                                 notes="plan helper (partial)"))
        written += 1
    return written
