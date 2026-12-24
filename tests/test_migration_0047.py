"""Migration 0047_brk_negotiations: additive. A database at 0041 with real brokerage rows keeps
every row; listings become indicative; the new table and columns exist; the downgrade is clean."""
from datetime import date, datetime

import flask_migrate
import pytest
from sqlalchemy import inspect, text

from platform_app import create_app
from platform_app.core.extensions import db

PREV, HEAD = "0041_pf_research_terminal", "0047_brk_negotiations"


@pytest.fixture()
def app_at_prev(tmp_path):
    app = create_app("testing", {"SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'brk.db'}"})
    with app.app_context():
        flask_migrate.upgrade(revision=PREV)
        yield app
        db.session.remove()


def _row(table, values):
    """Insert one row, filling any other NOT NULL column without a default with a plain value."""
    for col in inspect(db.engine).get_columns(table):
        name = col["name"]
        if name in values or name == "id" or col["nullable"] or col.get("default") is not None:
            continue
        kind = str(col["type"]).upper()
        values[name] = (datetime(2026, 12, 1) if "DATE" in kind or "TIME" in kind
                        else 0 if ("INT" in kind or "BOOL" in kind or "FLOAT" in kind or "NUMERIC" in kind) else "x")
    names = ", ".join(values)
    db.session.execute(text(f"INSERT INTO {table} ({names}) VALUES ({', '.join(':' + k for k in values)})"), values)
    return db.session.execute(text(f"SELECT max(id) FROM {table}")).scalar()


def _seed_0039():
    ws = db.session.execute(text("SELECT id FROM workspaces ORDER BY id LIMIT 1")).scalar()
    if ws is None:
        db.session.execute(text("INSERT INTO workspaces (name, slug, created_at) VALUES ('W', 'w', :t)"),
                           {"t": datetime(2026, 12, 1)})
        ws = db.session.execute(text("SELECT id FROM workspaces ORDER BY id LIMIT 1")).scalar()
    uid = _row("users", {"email": "m@example.test", "name": "Member"})
    db.session.execute(text(
        "INSERT INTO brk_members (workspace_id, user_id, phone_e164, pin_hash, display_name, handle, role, is_manager, "
        "status, failed_pins, hard_locked, is_sample, created_at) "
        "VALUES (:ws, :u, '+12025550101', 'x', 'Seller', 'AB12', 'seller', 0, 'active', 0, 0, 0, :t)"),
        {"ws": ws, "u": uid, "t": datetime(2026, 12, 1)})
    mid = db.session.execute(text("SELECT max(id) FROM brk_members")).scalar()
    db.session.execute(text(
        "INSERT INTO brk_listings (workspace_id, ref, owner_id, energy_type, region, quantity, quantity_unit, shape, "
        "start_date, term_months, price_type, status, is_sample, created_at) "
        "VALUES (:ws, 'D-AB123', :m, 'power', 'ERCOT', 1000, 'MWh', '', :d, 12, 'fixed', 'active', 0, :t)"),
        {"ws": ws, "m": mid, "d": date(2027, 1, 1), "t": datetime(2026, 12, 1)})
    lid = db.session.execute(text("SELECT max(id) FROM brk_listings")).scalar()
    room = _row("brk_rooms", {"workspace_id": ws, "listing_id": lid, "buyer_id": mid, "seller_id": mid, "stage": "inquiry"})
    _row("brk_messages", {"workspace_id": ws, "room_id": room, "sender_id": mid, "kind": "text", "body": "Hello"})
    db.session.commit()
    return ws, mid, room


def test_0047_upgrade_keeps_rows_and_adds_negotiations(app_at_prev):
    _seed_0039()
    flask_migrate.upgrade(revision=HEAD)
    insp = inspect(db.engine)
    assert "brk_proposals" in insp.get_table_names()
    cols = {c["name"] for c in insp.get_columns("brk_proposals")}
    assert {"room_id", "author_id", "seq", "side", "price", "firmness", "expires_at", "status", "workspace_id"} <= cols
    assert any(ix["column_names"] == ["workspace_id"] for ix in insp.get_indexes("brk_proposals"))
    assert {"firmness", "firm_until"} <= {c["name"] for c in insp.get_columns("brk_listings")}
    assert "proposal_id" in {c["name"] for c in insp.get_columns("brk_messages")}
    row = db.session.execute(text("SELECT ref, firmness, firm_until FROM brk_listings")).one()
    assert tuple(row) == ("D-AB123", "indicative", None)


def test_0047_downgrade_is_clean(app_at_prev):
    ws, mid, room = _seed_0039()
    flask_migrate.upgrade(revision=HEAD)
    prop = _row("brk_proposals", {"workspace_id": ws, "room_id": room, "author_id": mid, "seq": 1, "side": "seller",
                                  "quantity": 10.0, "quantity_unit": "MWh", "price": 40.0, "price_type": "fixed",
                                  "start_date": date(2027, 1, 1), "term_months": 12, "shape": "",
                                  "firmness": "indicative", "status": "open"})
    _row("brk_messages", {"workspace_id": ws, "room_id": room, "sender_id": mid, "kind": "proposal",
                          "body": "Proposal 1", "proposal_id": prop})
    db.session.commit()
    flask_migrate.downgrade(revision=PREV)  # rebuilds brk_listings and brk_messages on SQLite
    assert db.session.execute(text("SELECT count(*) FROM brk_rooms")).scalar() == 1
    assert db.session.execute(text("SELECT body FROM brk_messages ORDER BY id")).scalars().all() == ["Hello", "Proposal 1"]
    assert db.session.execute(text("PRAGMA foreign_key_check")).all() == []
    insp = inspect(db.engine)
    assert "brk_proposals" not in insp.get_table_names()
    assert "firmness" not in {c["name"] for c in insp.get_columns("brk_listings")}
    assert "proposal_id" not in {c["name"] for c in insp.get_columns("brk_messages")}
    assert db.session.execute(text("SELECT ref FROM brk_listings")).scalars().all() == ["D-AB123"]
