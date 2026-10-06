import time

from platform_app.apps.demo.models import Greeting
from platform_app.core.models import Counter, User


def test_greeting_defaults(db):
    g = Greeting(name="A", message="Hello")
    db.session.add(g)
    db.session.commit()
    assert g.id and g.created_at is not None and g.updated_at is None
    g.message = "Changed"
    db.session.commit()
    assert g.updated_at is not None
    assert g.to_dict()["message"] == "Changed"


def test_counter_increment(db):
    assert Counter.get_value("visits") == 0
    assert Counter.increment("visits") == 1
    assert Counter.increment("visits", by=4) == 5
    assert Counter.get_value("visits") == 5


def test_password_hashing(owner):
    assert owner.password_hash != "password123"
    assert owner.check_password("password123")
    assert not owner.check_password("nope")


def test_roles(owner, driver):
    assert owner.is_owner and owner.has_role("owner", "staff")
    assert not driver.has_role("owner", "staff")


def test_api_token_is_hashed(db, driver):
    token = driver.issue_api_token()
    db.session.commit()
    assert driver.api_token_hash != token
    assert User.from_api_token(token) == driver
    assert User.from_api_token("bogus") is None
    driver.issue_api_token()  # rotating revokes the old token
    db.session.commit()
    assert User.from_api_token(token) is None


def test_reset_token_single_use(db, driver):
    token = driver.get_reset_token()
    assert User.verify_reset_token(token) == driver
    driver.set_password("brand-new-pass")
    db.session.commit()
    assert User.verify_reset_token(token) is None


def test_reset_token_expires(app, driver):
    token = driver.get_reset_token()
    time.sleep(2.1)
    assert User.verify_reset_token(token, max_age=1) is None
    assert User.verify_reset_token("garbage") is None
