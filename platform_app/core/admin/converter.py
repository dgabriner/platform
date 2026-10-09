"""Form converter for SQLAlchemy 2.1 float columns.

Flask-Admin 2.2 converts a column by class name, and its only number converter is
``Numeric``. SQLAlchemy 2.1 ``Float`` no longer subclasses ``Numeric`` (both sit on
``NumericCommon``), so ``Float``, ``Double`` and ``REAL`` matched nothing and the
column was left off the create and edit form. ``OwnerModelView`` uses this converter
so every admin view gets a number field. Nullable columns already receive
``Optional``: a browser's empty string is not a float, ``Optional`` clears that
error, and the field saves ``None``. ``0`` stays ``0`` (no "blank means None" filter).

Every FloatField and DecimalField this converter builds (Float family and ``Numeric``)
also gets ``Finite()``, so admin refuses nan, inf and 1e400 on every model
(docs/specs/finite-parse.md).
"""
from flask_admin.contrib.sqla.form import AdminModelConverter
from flask_admin.model.form import converts
from wtforms import DecimalField
from wtforms import FloatField
from wtforms.widgets import NumberInput

from platform_app.core.numbers import Finite


class AdminFloatField(FloatField):
    """Number input that keeps decimals. ``step="any"`` so 1.5 is not rejected by the browser."""

    widget = NumberInput(step="any")


def _with_finite(field_args):
    validators = list(field_args.get("validators") or [])
    if not any(isinstance(v, Finite) for v in validators):
        validators.append(Finite())
    field_args["validators"] = validators
    return field_args


class FloatModelConverter(AdminModelConverter):
    """``AdminModelConverter`` plus SQLAlchemy 2.1 float types, all with ``Finite()``."""

    @converts("Float", "Double", "REAL", "DOUBLE", "DOUBLE_PRECISION")
    def handle_float_types(self, column, field_args, **extra):
        _with_finite(field_args)
        # asdecimal=True asks the column to load Decimal; keep a decimal field then.
        if getattr(column.type, "asdecimal", False):
            field_args.setdefault("places", None)
            return DecimalField(**field_args)  # finite-ok: _with_finite added Finite() to field_args
        return AdminFloatField(**field_args)  # finite-ok: _with_finite added Finite() to field_args

    @converts("Numeric")
    def handle_decimal_types(self, column, field_args, **extra):
        return super().handle_decimal_types(column, _with_finite(field_args), **extra)
