"""Accept racing a counterproposal on file SQLite (the live engine), through the real views.

SQLite ignores SELECT ... FOR UPDATE, so views/rooms._locked takes the write lock with a no-op
UPDATE before reading. One request pauses while it holds that lock; a timer releases it, so the
other request waits on SQLite's lock and then reads the committed result. Either order must end
with one consistent record: never agreed terms beside newer open terms, never two agreements."""
import threading

import pytest

from platform_app import create_app
from platform_app.core.extensions import db

TERMS = {"quantity": "1,000", "price": "48.25", "price_type": "fixed", "start_date": "2027-01-01",
         "term_months": "12", "shape": "", "firmness": "indicative", "expires_in": "24", "conditions": ""}
PAUSE = 0.6  # seconds the first request holds the lock


@pytest.fixture()
def file_app(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'race.db'}"})
    with app.app_context():
        from platform_app.core.workspaces import ensure_default_workspace
        db.create_all()
        ensure_default_workspace()
        db.session.commit()
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def _setup(app):
    from platform_app.apps.brokerage.models.proposal import Proposal
    from platform_app.apps.brokerage.tests.conftest import TEST_PASSWORD, Brk
    with app.app_context():
        brk = Brk()
        seller, buyer = brk.member("seller"), brk.member("buyer")
        room = brk.room(brk.listing(seller), buyer)
        ids = dict(room=room.id, seller=seller.user.email, buyer=buyer.user.email)
        db.session.remove()
    cs, cb = app.test_client(), app.test_client()
    assert cs.post("/login", data={"email": ids["seller"], "password": TEST_PASSWORD}).status_code == 302
    assert cb.post("/login", data={"email": ids["buyer"], "password": TEST_PASSWORD}).status_code == 302
    assert cb.post(f"/brokerage/rooms/{ids['room']}/proposals", data=TERMS).status_code == 302
    with app.app_context():
        ids["p1"] = db.session.execute(db.select(Proposal.id).where(Proposal.room_id == ids["room"])).scalar_one()
    return cs, cb, ids


def _statuses(app, room_id):
    from platform_app.apps.brokerage.models.proposal import Proposal
    from platform_app.apps.brokerage.models.room import Message
    with app.app_context():
        rows = db.session.execute(db.select(Proposal.seq, Proposal.status).where(Proposal.room_id == room_id)
                                  .order_by(Proposal.seq)).all()
        accepted_lines = db.session.execute(db.select(db.func.count(Message.id)).where(
            Message.room_id == room_id, Message.kind == "system", Message.body.contains("accepted proposal"))).scalar()
        return [tuple(r) for r in rows], accepted_lines


def _hold(monkeypatch, target, name):
    """Make target.name pause for PAUSE seconds after it runs (inside the lock), released by a timer."""
    original = getattr(target, name)
    entered = threading.Event()

    def slow(*a, **k):
        result = original(*a, **k)
        entered.set()
        threading.Event().wait(PAUSE)
        return result
    monkeypatch.setattr(target, name, slow)
    return entered, lambda: monkeypatch.setattr(target, name, original)


def test_counter_first_then_accept_refuses_the_superseded_terms(file_app, monkeypatch):
    from platform_app.apps.brokerage import proposals as proposals_mod
    cs, cb, ids = _setup(file_app)
    entered, restore = _hold(monkeypatch, proposals_mod, "parse")
    done = {}
    t = threading.Thread(target=lambda: done.setdefault(
        "counter", cb.post(f"/brokerage/rooms/{ids['room']}/proposals", data={**TERMS, "price": "49.00"}).status_code))
    t.start()
    assert entered.wait(5)
    restore()
    accept = cs.post(f"/brokerage/rooms/{ids['room']}/proposals/{ids['p1']}/accept")
    t.join(10)
    assert done["counter"] == 302 and accept.status_code == 302  # refused with a flash
    rows, accepted_lines = _statuses(file_app, ids["room"])
    assert rows == [(1, "superseded"), (2, "open")] and accepted_lines == 0


def test_accept_first_then_counter_is_refused(file_app, monkeypatch):
    from platform_app.apps.brokerage.views import negotiate
    cs, cb, ids = _setup(file_app)
    entered, restore = _hold(monkeypatch, negotiate, "_proposal_or_404")
    done = {}
    t = threading.Thread(target=lambda: done.setdefault(
        "accept", cs.post(f"/brokerage/rooms/{ids['room']}/proposals/{ids['p1']}/accept").status_code))
    t.start()
    assert entered.wait(5)
    restore()
    counter = cb.post(f"/brokerage/rooms/{ids['room']}/proposals", data={**TERMS, "price": "49.00"})
    t.join(10)
    assert done["accept"] == 302 and counter.status_code == 302
    rows, accepted_lines = _statuses(file_app, ids["room"])
    assert rows == [(1, "accepted")] and accepted_lines == 1
