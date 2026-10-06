"""target_weight is a percent of the portfolio: 0 to 100 in the model, the HTML form and the API."""
import pytest

from platform_app.apps.portfolio.models.holding import Holding, check_target_weight
from platform_app.core.testing import make_row

URL = "/api/v1/holdings"
BODY = {"symbol": "TW-TEST", "quantity": 1.0}


@pytest.mark.parametrize("value", [0, 0.0, 12.5, 100, None])
def test_check_accepts_0_to_100_and_none(value):
    assert check_target_weight(value) == (None if value is None else float(value))


@pytest.mark.parametrize("value", [-0.01, 100.01, 250, float("nan"), float("inf"), float("-inf")])
def test_check_rejects_out_of_range(value):
    with pytest.raises(ValueError, match="0 to 100"):
        check_target_weight(value)


def test_model_rejects_out_of_range(app, db):
    with pytest.raises(ValueError):
        Holding(symbol="BAD", quantity=1, target_weight=101)
    h = make_row(Holding, symbol="OK", quantity=1, target_weight=100)
    with pytest.raises(ValueError):
        h.target_weight = -1
    db.session.rollback()
    assert db.session.get(Holding, h.id).target_weight == 100


@pytest.mark.parametrize("value", [-5, 100.5, 1000])
def test_api_rejects_out_of_range_on_create_and_update(client, member, token_for, value):
    hm = token_for(member)
    r = client.post(URL, json={**BODY, "target_weight": value}, headers=hm)
    assert r.status_code == 422 and "target_weight" in str(r.json)
    r = client.post(URL, json={**BODY, "target_weight": 40}, headers=hm)
    assert r.status_code == 201
    item_id = r.json["id"]
    r = client.patch(f"{URL}/{item_id}", json={"target_weight": value}, headers=hm)
    assert r.status_code == 422
    assert client.get(f"{URL}/{item_id}", headers=hm).json["target_weight"] == 40


def test_api_accepts_bounds(client, member, token_for):
    hm = token_for(member)
    for value in (0, 100):
        r = client.post(URL, json={**BODY, "target_weight": value}, headers=hm)
        assert r.status_code == 201 and r.json["target_weight"] == value


def test_form_create_rejects_out_of_range(client, login, member, db):
    login(member)
    r = client.post("/portfolio/holdings", data={"symbol": "FORM-BAD", "quantity": "1", "target_weight": "120"},
                    follow_redirects=True)
    assert r.status_code == 200 and "target weight must be a percent from 0 to 100" in r.data.decode()
    assert db.session.execute(db.select(Holding).filter_by(symbol="FORM-BAD")).scalar() is None
    client.post("/portfolio/holdings", data={"symbol": "FORM-OK", "quantity": "1", "target_weight": "100"})
    assert db.session.execute(db.select(Holding).filter_by(symbol="FORM-OK")).scalar().target_weight == 100


def test_form_edit_rejects_out_of_range(client, login, member, db):
    h = make_row(Holding, symbol="EDIT-ME", quantity=1, target_weight=30)
    login(member)
    r = client.post(f"/portfolio/holdings/{h.id}/edit",
                    data={"symbol": "EDIT-ME", "quantity": "1", "target_weight": "-3"}, follow_redirects=True)
    assert "target weight must be a percent from 0 to 100" in r.data.decode()
    db.session.expire_all()
    assert db.session.get(Holding, h.id).target_weight == 30
