"""platform_app.core.numbers: parse_finite, Finite() and loads_finite refuse nan, inf and overflow."""
import json
import math
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict
from wtforms import DecimalField, FloatField, Form
from wtforms.validators import Optional

from platform_app.core.numbers import Finite, NotFiniteError, is_finite_number, loads_finite, parse_finite
from platform_app.core.testing import BAD_JSON, BAD_NUMBERS


@pytest.mark.parametrize("bad", BAD_NUMBERS)
def test_parse_finite_refuses_bad_numbers(bad):
    with pytest.raises(NotFiniteError) as err:
        parse_finite(bad, field="price")
    assert isinstance(err.value, ValueError)
    assert str(err.value).startswith("price ")
    assert err.value.field == "price"


@pytest.mark.parametrize("raw, want", [("1.5", 1.5), (" 2 ", 2.0), ("-3", -3.0), ("0", 0.0), ("1e3", 1000.0),
                                       (7, 7.0), (2.5, 2.5), (Decimal("4.25"), 4.25)])
def test_parse_finite_accepts_finite_numbers(raw, want):
    got = parse_finite(raw)
    assert got == want and isinstance(got, float)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -float("inf"), Decimal("NaN"), Decimal("Infinity"),
                                 Decimal("1e400"), 10 ** 400, None, True, [1], b"nan"])
def test_parse_finite_refuses_non_finite_objects(bad):
    with pytest.raises(NotFiniteError):
        parse_finite(bad)


def test_parse_finite_messages_name_the_field():
    with pytest.raises(NotFiniteError, match="^acreage must be a finite number$"):
        parse_finite("inf", field="acreage")
    with pytest.raises(NotFiniteError, match="^acreage must be a number$"):
        parse_finite("abc", field="acreage")
    with pytest.raises(NotFiniteError, match="^acreage is required$"):
        parse_finite("  ", field="acreage")
    with pytest.raises(NotFiniteError, match="^value must be a finite number$"):
        parse_finite("nan")


def test_parse_finite_bounds():
    assert parse_finite("0", allow_negative=False) == 0.0
    with pytest.raises(NotFiniteError, match="^price must not be negative$"):
        parse_finite("-1", allow_negative=False, field="price")
    assert parse_finite("1440", min=0, max=1440) == 1440.0
    with pytest.raises(NotFiniteError, match="^minutes must be at most 1440$"):
        parse_finite("1441", min=0, max=1440, field="minutes")
    with pytest.raises(NotFiniteError, match="^minutes must be at least 0$"):
        parse_finite("-0.5", min=0, max=1440, field="minutes")
    with pytest.raises(NotFiniteError, match="^pct must be at most 100.5$"):
        parse_finite("101", max=100.5, field="pct")


def test_is_finite_number():
    assert is_finite_number(1) and is_finite_number(1.5) and is_finite_number(Decimal("2"))
    for bad in (float("nan"), float("inf"), Decimal("sNaN"), Decimal("1e400"), True, "1", None):
        assert not is_finite_number(bad), bad


class _NumberForm(Form):
    price = FloatField("Price", validators=[Optional(), Finite(allow_negative=False)])
    pct = DecimalField("Pct", places=None, validators=[Optional(), Finite(min=0, max=100)])


@pytest.mark.parametrize("bad", ["nan", "NaN", "inf", "-inf", "Infinity", "1e400"])
@pytest.mark.parametrize("name", ["price", "pct"])
def test_finite_validator_refuses_non_finite(name, bad):
    form = _NumberForm(MultiDict({name: bad}))
    assert not form.validate()
    assert form.errors[name]


@pytest.mark.parametrize("bad", ["", "  ", "abc"])
@pytest.mark.parametrize("name", ["price", "pct"])
def test_finite_validator_leaves_blank_to_optional_and_text_to_the_field(name, bad):
    form = _NumberForm(MultiDict({name: bad}))
    ok = form.validate()
    if bad.strip():
        assert not ok and form.errors[name]
    else:
        assert ok and getattr(form, name).data is None


def test_finite_validator_bounds_and_good_values():
    form = _NumberForm(MultiDict({"price": "12.5", "pct": "25"}))
    assert form.validate(), form.errors
    assert form.price.data == 12.5 and form.pct.data == Decimal("25")
    form = _NumberForm(MultiDict({"price": "-1", "pct": "101"}))
    assert not form.validate()
    assert form.errors["price"] == ["Price must not be negative"]
    assert form.errors["pct"] == ["Pct must be at most 100"]


def test_finite_validator_custom_message():
    class F(Form):
        x = FloatField("X", validators=[Finite(message="pick a real number")])
    form = F(MultiDict({"x": "inf"}))
    assert not form.validate() and form.errors["x"] == ["pick a real number"]


@pytest.mark.parametrize("bad", BAD_JSON)
def test_loads_finite_refuses_nan_infinity_and_overflow(bad):
    assert json.loads(bad) is not None  # plain json.loads lets every one of these in
    with pytest.raises(NotFiniteError):
        loads_finite(bad)


def test_loads_finite_keeps_normal_json():
    doc = loads_finite('{"a": 1, "b": 2.5, "c": [-1e10, 0.0], "d": "NaN", "e": null}')
    assert doc == {"a": 1, "b": 2.5, "c": [-1e10, 0.0], "d": "NaN", "e": None}
    assert all(math.isfinite(v) for v in doc["c"])


def test_loads_finite_malformed_json_is_still_a_value_error():
    with pytest.raises(ValueError):
        loads_finite("{nope")


def test_bad_numbers_list_is_what_plain_float_lets_through_or_rejects():
    """Every BAD_NUMBERS entry breaks float(), yields a non-finite float, or is a form
    float() wrongly accepts ('1_000', non-ASCII digits). parse_finite refuses all of them."""
    loose = {"1_000", "\u0661\u0662", "\uff11\uff12"}
    for raw in BAD_NUMBERS:
        with pytest.raises(NotFiniteError):
            parse_finite(raw)
        if raw in loose:
            continue
        try:
            value = float(raw)
        except ValueError:
            continue
        assert not math.isfinite(value), raw


@pytest.mark.parametrize("bad", BAD_NUMBERS)
def test_optional_float_refuses_bad_numbers(app, bad):
    from platform_app.core.ui.forms import optional_float
    with app.test_request_context(method="POST", data={"budget": bad}):
        if bad.strip():
            with pytest.raises(ValueError, match="^budget "):
                optional_float("budget")
        else:
            assert optional_float("budget") is None


def test_optional_float_still_parses_numbers(app):
    from platform_app.core.ui.forms import optional_float
    with app.test_request_context(method="POST", data={"budget": " 40.5 "}):
        assert optional_float("budget") == 40.5


@pytest.mark.parametrize("bad", ["nan", "inf", "1e400"])
def test_alert_rule_threshold_refuses_non_finite(bad):
    from platform_app.core.alerts.rules import validate_rule
    with pytest.raises(ValueError, match="^threshold must be a finite number$"):
        validate_rule("above", bad, None)


def test_underflow_1e_400_becomes_zero():
    """'1e-400' is too small for a float, so it becomes 0.0. That result is finite and kept."""
    assert parse_finite("1e-400") == 0.0
    assert parse_finite("-1e-400") == 0.0
    assert loads_finite("1e-400") == 0.0
    assert loads_finite("-1e-400") == 0.0
    assert math.isfinite(parse_finite("1e-400"))


def test_parse_int_bounds_and_whole_numbers():
    from platform_app.core.numbers import parse_int
    assert parse_int(" 7 ", min=0, max=23) == 7
    assert parse_int(2, min=0, max=23) == 2
    assert parse_int("0", min=0, max=10, allow_negative=False) == 0
    with pytest.raises(NotFiniteError, match="^hour must be at most 23$"):
        parse_int("24", min=0, max=23, field="hour")
    with pytest.raises(NotFiniteError, match="^hour must be at least 0$"):
        parse_int("-1", min=0, max=23, field="hour")
    for bad in ("nan", "inf", "1e400", "1.5", "1_000", True, None, ""):
        with pytest.raises(NotFiniteError):
            parse_int(bad, field="hour")


def test_loads_finite_refuses_ints_over_2_to_63():
    limit = 2 ** 63
    assert loads_finite(str(limit)) == limit
    assert loads_finite(str(-limit)) == -limit
    assert loads_finite('{"n": 5}') == {"n": 5}
    for raw in (str(limit + 1), str(-limit - 1), "9" * 40):
        with pytest.raises(NotFiniteError, match="2\\*\\*63"):
            loads_finite(raw)


def test_finite_or_skip_drops_bad_numbers_and_logs(caplog):
    from platform_app.core.numbers import finite_or_skip
    from platform_app.core.testing import BAD_NUMBERS
    with caplog.at_level("WARNING", logger="platform.numbers"):
        assert finite_or_skip("2.5", source="fred") == 2.5
        assert finite_or_skip("1e-400", source="fred") == 0.0
        for bad in ("nan", "inf", "-inf", "Infinity", "1e400", "-1e400"):
            assert finite_or_skip(bad, source="fred") is None
        with pytest.raises(NotFiniteError):
            finite_or_skip("abc", source="fred")
    assert "fred: skipped non-finite value" in caplog.text
    # the list the connectors are tested against still refuses through parse_finite
    for bad in BAD_NUMBERS:
        with pytest.raises(NotFiniteError):
            parse_finite(bad)
