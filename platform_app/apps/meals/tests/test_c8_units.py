"""C8 units: grams are canonical; other units convert at the edge with FDC portions."""
import pytest

from platform_app.apps.meals.units import UnitError, format_grams, format_imperial, normalize_unit, to_grams

ONION = [{"label": "cup, chopped", "amount": 1.0, "grams": 160.0},
         {"label": 'slice, medium (1/8" thick)', "amount": 1.0, "grams": 14.0},
         {"label": 'medium (2-1/2" dia)', "amount": 1.0, "grams": 110.0},
         {"label": "large", "amount": 1.0, "grams": 150.0},
         {"label": "rings", "amount": 10.0, "grams": 60.0}]
EGG = [{"label": "cup (4.86 large eggs)", "amount": 1.0, "grams": 243.0},
       {"label": "medium", "amount": 1.0, "grams": 44.0},
       {"label": "extra large", "amount": 1.0, "grams": 56.0},
       {"label": "large", "amount": 1.0, "grams": 50.0}]
OATS = [{"label": "cup", "amount": 1.0, "grams": 81.0}, {"label": "cup", "amount": 0.33, "grams": 27.0}]


def test_mass_units_are_exact():
    assert to_grams(250, "g") == 250
    assert to_grams(1.5, "kg") == 1500
    assert to_grams(1, "lb") == 453.59237
    assert to_grams(2, "ounces") == pytest.approx(56.69904625)
    assert to_grams(3, "") == 3                      # no unit means grams


def test_volume_uses_the_foods_own_fdc_portion():
    assert to_grams(2, "cups", OATS) == 162.0
    assert to_grams(1, "cup", ONION) == 160.0        # "cup, chopped" is a cup
    # spoons without their own portion go through the cup's density
    assert to_grams(1, "tbsp", OATS) == pytest.approx(81.0 / 16)
    assert to_grams(100, "ml", OATS) == pytest.approx(81.0 / 236.5882365 * 100)


def test_count_units_pick_the_named_portion():
    assert to_grams(1, "medium", ONION) == 110.0
    assert to_grams(2, "each", ONION) == 220.0        # each means a medium one
    assert to_grams(1, "slice", ONION) == 14.0
    assert to_grams(1, "large", EGG) == 50.0          # not "extra large", not the cup of large eggs
    assert to_grams(3, "whole", EGG) == 132.0


def test_no_guessing_without_a_portion():
    with pytest.raises(UnitError, match="enter the amount in grams"):
        to_grams(1, "cup", [])
    with pytest.raises(UnitError, match="enter the amount in grams"):
        to_grams(1, "clove", ONION)
    with pytest.raises(UnitError, match="unknown unit"):
        to_grams(1, "handful", ONION)
    for bad in (0, -1, "x", None, float("nan"), float("inf")):
        with pytest.raises(UnitError):
            to_grams(bad, "g")


def test_display_edge():
    assert normalize_unit(" Tablespoons. ") == "tbsp"
    assert format_grams(450) == "450 g" and format_grams(1250) == "1.25 kg" and format_grams(2.5) == "2.5 g"
    assert format_imperial(453.59237) == "1.00 lb" and format_imperial(56.7) == "2.0 oz"


def test_count_prefers_a_regular_or_medium_portion():
    rye = [{"label": "slice, snack-size", "amount": 1.0, "grams": 7.0},
           {"label": "slice, thin", "amount": 1.0, "grams": 25.0},
           {"label": "oz", "amount": 1.0, "grams": 28.35},
           {"label": "slice, regular", "amount": 1.0, "grams": 32.0}]      # FDC 172684, Bread, rye
    assert to_grams(2, "slice", rye) == 64.0
