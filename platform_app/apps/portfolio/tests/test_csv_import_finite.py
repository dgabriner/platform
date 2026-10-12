"""Holdings CSV numbers go through core parse_finite / parse_int (PR #9 rework)."""
import pytest

from platform_app.apps.portfolio.import_csv import parse_holdings_csv

HEADER = "symbol,quantity,cost_basis,target_weight,series_id\n"


@pytest.mark.parametrize("cell", ["nan", "NaN", "inf", "-inf", "Infinity", "1e400"])
def test_quantity_nonfinite_is_rejected(cell):
    rows, errors = parse_holdings_csv(HEADER + f"AAA,{cell},,,\n")
    assert rows == []
    assert errors == ["line 2: quantity must be a finite number"]


def test_quantity_negative_and_text_are_rejected():
    rows, errors = parse_holdings_csv(HEADER + "AAA,-5,,,\nBBB,lots,,,\n")
    assert rows == []
    assert errors == ["line 2: quantity must not be negative", "line 3: quantity must be a number"]


@pytest.mark.parametrize("cell,msg", [
    ("nan", "cost_basis must be a finite number"),
    ("inf", "cost_basis must be a finite number"),
    ("-1", "cost_basis must not be negative"),
])
def test_cost_basis_is_finite_and_not_negative(cell, msg):
    rows, errors = parse_holdings_csv(HEADER + f"AAA,1,{cell},,\n")
    assert rows == []
    assert errors == [f"line 2: {msg}"]


@pytest.mark.parametrize("cell", ["nan", "inf", "-3", "101"])
def test_target_weight_rejects_nonfinite_negative_and_over_100(cell):
    rows, errors = parse_holdings_csv(HEADER + f"AAA,1,,{cell},\n")
    assert rows == []
    assert len(errors) == 1 and errors[0].startswith("line 2: target")


@pytest.mark.parametrize("cell", ["1.5", "abc", "0", "-2", "nan"])
def test_series_id_must_be_a_positive_whole_number(cell):
    rows, errors = parse_holdings_csv(HEADER + f"AAA,1,,,{cell}\n")
    assert rows == []
    assert len(errors) == 1 and errors[0].startswith("line 2: series_id")


def test_good_row_still_parses():
    rows, errors = parse_holdings_csv(HEADER + " aaa , 10 , 99.5 , 25 , 3 \n")
    assert errors == []
    assert rows[0]["quantity"] == 10.0 and rows[0]["cost_basis"] == 99.5
    assert rows[0]["target_weight"] == 25.0 and rows[0]["series_id"] == 3
