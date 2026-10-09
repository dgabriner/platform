"""Test helpers shared by core and app tests (used by generated tests; no pytest import here)."""
from datetime import date, datetime
from decimal import Decimal

from platform_app.core.extensions import db

PLACEHOLDERS = {str: "Sample", int: 1, float: 1.0, bool: False, Decimal: Decimal("1"),
                date: date(2026, 1, 2), datetime: datetime(2026, 1, 2, 3, 4, 5)}

# Inputs every number parser must refuse (docs/specs/finite-parse.md). Reuse in app tests:
#   @pytest.mark.parametrize("bad", BAD_NUMBERS)
# "1e400" overflows to inf, "" and "abc" are not numbers. Add "-1" yourself where negatives
# are invalid; it is a valid number in general so it is not in this list.
BAD_NUMBERS = ["nan", "NaN", "inf", "-inf", "Infinity", "-Infinity", "1e400", "-1e400", "", "  ", "abc", "1_000", "\u0661\u0662", "\uff11\uff12"]
# JSON documents loads_finite must refuse (bare constants and float overflow).
BAD_JSON = ["NaN", "Infinity", "-Infinity", "1e400", '{"price": NaN}', '[1, Infinity]', '{"q": -1e400}']


def model_for_table(table):
    """Mapped class whose table is `table` (a Table or its name), or None."""
    name = getattr(table, "name", table)
    for mapper in db.Model.registry.mappers:
        if mapper.local_table is not None and mapper.local_table.name == name:
            return mapper.class_
    return None


def make_row(model, workspace_id=None, **values):
    """Insert and commit a `model` row. Required columns not given in `values` get placeholder
    values; required foreign keys get a new referenced row (same workspace). `workspace_id`
    None leaves workspace-scoped rows to the column default (the default workspace outside
    requests)."""
    if workspace_id is not None and "workspace_id" in model.__table__.c:
        values.setdefault("workspace_id", workspace_id)
    for col in model.__table__.columns:
        if col.name in values or col.primary_key or col.nullable or col.default is not None \
                or col.server_default is not None:
            continue
        if col.foreign_keys:
            target = model_for_table(next(iter(col.foreign_keys)).column.table)
            if target is None:
                raise ValueError(f"{model.__name__}.{col.name}: no model for the referenced table")
            values[col.name] = make_row(target, workspace_id=workspace_id).id
            continue
        value = PLACEHOLDERS.get(col.type.python_type)
        if value is None:
            raise ValueError(f"{model.__name__}.{col.name}: no placeholder for {col.type!r}; pass it explicitly")
        length = getattr(col.type, "length", None)
        values[col.name] = value[:length] if isinstance(value, str) and length else value
    obj = model(**values)
    db.session.add(obj)
    db.session.commit()
    return obj
