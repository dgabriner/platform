"""Foods and pantry pages (C8): import FoodData Central JSON (2 MiB / 200 food cap), the live
FDC lookup (off unless MEALS_FDC_LIVE=1 and FDC_API_KEY are set), store sections, and what is
already at home. Foundation, SR Legacy and Survey nutrients are per 100 g. Branded nutrients
are per the labeled serving and are not rescaled. Amounts are stored in grams."""
from flask import Blueprint, redirect, render_template, request, url_for
from sqlalchemy.orm import selectinload

from platform_app.apps.meals import fdc, fdc_live
from platform_app.apps.meals.edits import EditError, InUse, delete_food, set_section, upsert_pantry
from platform_app.apps.meals.models.food import STORE_SECTIONS, Food
from platform_app.apps.meals.models.pantry_item import PantryItem
from platform_app.apps.meals.models.recipe_ingredient import RecipeIngredient
from platform_app.apps.meals.units import UNITS
from platform_app.core.auth.decorators import requires_role
from platform_app.core.connectors import ConnectorError, NotConfigured, NotFound
from platform_app.core.extensions import db
from platform_app.core.ui import (
    flash_error, flash_ok, form_str, optional_float, optional_int, parse_date, require_write,
)
from platform_app.core.workspaces import current_role, current_workspace_id, role_at_least

bp = Blueprint("meals_foods", __name__, url_prefix="/meals/foods")


def _back():
    return redirect(url_for("meals_foods.list_page", q=request.args.get("q") or None))


def _import_summary(result) -> str:
    msg = f"Imported {result['created']} new and updated {result['updated']} food(s) from FoodData Central."
    if result["no_energy"]:
        msg += f" No energy value for FDC {', '.join(map(str, result['no_energy'][:5]))}."
    if result["errors"]:
        msg += f" Skipped {len(result['errors'])}: {'; '.join(result['errors'][:3])}"
    return msg


@bp.get("/")
@requires_role("viewer")
def list_page():
    q = (request.args.get("q") or "").strip()[:100]
    stmt = Food.scoped().options(selectinload(Food.nutrients)).order_by(Food.description, Food.id)
    if q:
        stmt = stmt.where(Food.description.ilike(f"%{q}%"))
    foods = db.session.execute(stmt.limit(300)).scalars().all()
    used = dict(db.session.execute(
        db.select(RecipeIngredient.food_id, db.func.count(RecipeIngredient.id))
        .where(RecipeIngredient.workspace_id == current_workspace_id())
        .group_by(RecipeIngredient.food_id)).all())
    pantry = db.session.execute(PantryItem.scoped().options(selectinload(PantryItem.food))
                                .join(PantryItem.food).order_by(Food.description)).scalars().all()
    all_foods = db.session.execute(Food.scoped().order_by(Food.description).limit(500)).scalars().all()
    return render_template("meals/foods.html", foods=foods, used=used, pantry=pantry, q=q,
                           food_choices=[(str(f.id), f.description) for f in all_foods],
                           sections=STORE_SECTIONS, units=UNITS, tracked=fdc.TRACKED,
                           live=fdc_live.status(), max_mib=fdc.MAX_UPLOAD_BYTES // (1024 * 1024),
                           max_foods=fdc.MAX_FOODS, can_write=require_write(),
                           can_delete=role_at_least(current_role(), "admin"))


@bp.post("/import")
@requires_role("member")
def import_file():
    """Upload FDC JSON (one food, a list, a bulk download file or search results)."""
    f = request.files.get("file")
    if f is None or not f.filename:
        flash_error("Choose a FoodData Central JSON file to import")
        return _back()
    try:
        result = fdc.load_fdc_json(fdc.decode_upload(f.read(fdc.MAX_UPLOAD_BYTES + 1)), current_workspace_id())
    except (fdc.ImportLimitError, fdc.FdcFormatError) as exc:
        flash_error(str(exc))
        return _back()
    except UnicodeDecodeError:
        flash_error("FDC JSON must be UTF-8")
        return _back()
    flash_ok(_import_summary(result))
    return _back()


@bp.post("/lookup")
@requires_role("member")
def lookup():
    try:
        fdc_id = optional_int("fdc_id")
        if fdc_id is None or not 0 < fdc_id < 2**31:
            raise ValueError("FDC id must be a positive whole number")
        result = fdc_live.lookup_and_load(fdc_id, current_workspace_id())
    except (ValueError, TypeError, NotConfigured, NotFound, fdc.ImportLimitError, fdc.FdcFormatError) as exc:
        flash_error(str(exc))
        return _back()
    except ConnectorError as exc:
        flash_error(fdc_live.connector().redact(str(exc)))
        return _back()
    flash_ok(_import_summary(result))
    return _back()


@bp.post("/<int:item_id>/section")
@requires_role("member")
def update_section(item_id):
    food = Food.get_scoped_or_404(item_id, f"Food {item_id} not found")
    try:
        set_section(food, form_str("store_section", required=True))
    except (ValueError, EditError) as exc:
        flash_error(str(exc))
        return _back()
    db.session.commit()
    flash_ok(f"{food.description}: store section {food.store_section}.")
    return _back()


@bp.post("/<int:item_id>/delete")
@requires_role("admin")
def delete(item_id):
    food = Food.get_scoped_or_404(item_id, f"Food {item_id} not found")
    name = food.description
    try:
        delete_food(food)
    except InUse as exc:
        flash_error(str(exc))
        return _back()
    db.session.commit()
    flash_ok(f"Deleted {name}.")
    return _back()


@bp.post("/pantry")
@requires_role("member")
def pantry_set():
    """Set how much of a food is at home: grams, or a quantity and a unit."""
    try:
        grams, quantity = optional_float("grams"), optional_float("quantity")
        row, created = upsert_pantry(optional_int("food_id"), grams=grams,
                                     quantity=quantity if grams is None else None,
                                     unit=form_str("unit", max_len=20), note=form_str("note"),
                                     location=form_str("location", max_len=20),
                                     purchased_on=parse_date("purchased_on"),
                                     expires_on=parse_date("expires_on"))
    except (ValueError, TypeError, EditError) as exc:
        flash_error(str(exc))
        return _back()
    db.session.commit()
    flash_ok(f"{'Added' if created else 'Updated'} pantry: {row.food.description}, {row.grams:.0f} g.")
    return _back()


@bp.post("/pantry/<int:item_id>/delete")
@requires_role("member")
def pantry_delete(item_id):
    row = PantryItem.get_scoped_or_404(item_id, f"Pantry item {item_id} not found")
    name = row.food.description
    db.session.delete(row)
    db.session.commit()
    flash_ok(f"Removed {name} from the pantry.")
    return _back()
