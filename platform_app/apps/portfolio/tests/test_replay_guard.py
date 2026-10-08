"""C5b (Reviewer follow-up): per-date floor in check_new_trades and a delete guard on the page,
the API and admin. A clean holding never goes below zero shares on any date; legacy-negative data
is never made more negative."""
import re
from datetime import date

from platform_app.apps.portfolio.ledger import check_new_trades, worsens
from platform_app.apps.portfolio.models.holding import Holding
from platform_app.apps.portfolio.models.transaction import Transaction

URL = "/api/v1/portfolio/transactions"


def _t(d, kind, q):
    return {"date": date.fromisoformat(d), "kind": kind, "quantity": q}


def test_reviewer_case_low_earlier_does_not_hide_later_oversell():
    """Stored buy 10, sell 15, buy 20 (positions 10, -5, 15). A new sell of 18 afterwards would end
    at -3. The old overall-low floor (-5) accepted it; per date, -3 is below min(0, 15) = 0."""
    stored = [_t("2025-01-01", "buy", 10), _t("2025-02-01", "sell", 15), _t("2025-03-01", "buy", 20)]
    sell18 = _t("2025-04-01", "sell", 18)
    accepted, rejected = check_new_trades(stored, [sell18])
    assert accepted == [] and rejected == [sell18]
    ok = _t("2025-04-01", "sell", 15)                  # exact exit is fine
    assert check_new_trades(stored, [ok]) == ([ok], [])
    deeper = _t("2025-02-01", "sell", 1)               # -6 on a date already at -5: worse, rejected
    assert check_new_trades(stored, [deeper])[1] == [deeper]


def test_worsens_compares_every_date():
    before = [_t("2025-01-01", "buy", 5)]
    assert worsens(before, before + [_t("2025-01-02", "sell", 6)])
    assert not worsens(before, before + [_t("2025-01-02", "sell", 5)])
    # same-day buy then sell, either order: buys first within a day
    assert not worsens([], [_t("2025-01-03", "sell", 2), _t("2025-01-03", "buy", 2)])


def _holding_with(db, trades, symbol="DEL", quantity=0.0):
    h = Holding(symbol=symbol, quantity=quantity)
    db.session.add(h)
    db.session.flush()
    rows = []
    for d, kind, q in trades:
        t = Transaction(holding_id=h.id, workspace_id=h.workspace_id, date=date.fromisoformat(d), kind=kind,
                        quantity=q, price=10.0)
        db.session.add(t)
        rows.append(t)
    db.session.commit()
    return h, rows


def test_api_delete_buy_that_backs_a_sell_is_409(client, db, owner, token_for):
    h, (buy, sell) = _holding_with(db, [("2025-01-02", "buy", 5), ("2025-02-02", "sell", 5)])
    r = client.delete(f"{URL}/{buy.id}", headers=token_for(owner))
    assert r.status_code == 409 and "below zero shares" in str(r.json)
    assert db.session.get(Transaction, buy.id) is not None


def test_api_delete_allowed_when_shares_stay_non_negative(client, db, owner, token_for):
    h, (b1, b2, sell) = _holding_with(db, [("2025-01-02", "buy", 5), ("2025-01-03", "buy", 4),
                                          ("2025-02-02", "sell", 5)])
    ho = token_for(owner)
    assert client.delete(f"{URL}/{b2.id}", headers=ho).status_code == 204   # 5 - 5 = 0 is fine
    assert client.delete(f"{URL}/{b1.id}", headers=ho).status_code == 409   # now it backs the sell
    assert client.delete(f"{URL}/{sell.id}", headers=ho).status_code == 204  # sells always delete
    assert client.delete(f"{URL}/{b1.id}", headers=ho).status_code == 204


def test_legacy_negative_is_not_made_worse(client, db, owner, token_for):
    """Legacy rows: buy 2, sell 5 (-3), buy 10 (7). Deleting the last buy would leave -3 at the end
    where the position is now 7: refused. Deleting the sell only raises positions: allowed."""
    h, (b1, sell, b2) = _holding_with(db, [("2025-01-02", "buy", 2), ("2025-02-02", "sell", 5),
                                          ("2025-03-02", "buy", 10)])
    ho = token_for(owner)
    assert client.delete(f"{URL}/{b2.id}", headers=ho).status_code == 409
    assert client.delete(f"{URL}/{sell.id}", headers=ho).status_code == 204


def test_page_delete_refused_with_flash(client, login, member, db):
    h, (buy, sell) = _holding_with(db, [("2025-01-02", "buy", 5), ("2025-02-02", "sell", 3)])
    login(member)
    r = client.post(f"/portfolio/transactions/{buy.id}/delete", follow_redirects=True)
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "would take the holding below zero shares" in html
    assert db.session.get(Transaction, buy.id) is not None
    r = client.post(f"/portfolio/transactions/{sell.id}/delete", follow_redirects=True)
    assert "Deleted transaction." in r.get_data(as_text=True)
    assert db.session.get(Transaction, sell.id) is None


def test_admin_delete_refused_and_no_admin_create_or_edit(client, login, owner, db):
    h, (buy, sell) = _holding_with(db, [("2025-01-02", "buy", 5), ("2025-02-02", "sell", 5)])
    login(owner)
    page = client.get("/admin/admin_pf_transactions/").get_data(as_text=True)
    csrf = re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', page).group(1)
    r = client.post("/admin/admin_pf_transactions/delete/", data={"id": str(buy.id), "csrf_token": csrf},
                    follow_redirects=True)
    assert r.status_code == 200 and "below zero shares" in r.get_data(as_text=True)
    db.session.expire_all()
    assert db.session.get(Transaction, buy.id) is not None
    r = client.post("/admin/admin_pf_transactions/action/", data={"action": "delete", "rowid": [str(buy.id)],
                                                                    "csrf_token": csrf},
                    follow_redirects=True)
    assert r.status_code == 200 and "below zero shares" in r.get_data(as_text=True)   # not a 500 on PG
    db.session.expire_all()
    assert db.session.get(Transaction, buy.id) is not None   # bulk delete goes through the same guard
    assert client.get("/admin/admin_pf_transactions/new/").status_code in (302, 403, 404)
    assert client.get(f"/admin/admin_pf_transactions/edit/?id={buy.id}").status_code in (302, 403, 404)
    r = client.post("/admin/admin_pf_transactions/action/", data={"action": "delete", "rowid": [str(sell.id)],
                                                                    "csrf_token": csrf},
                    follow_redirects=True)
    assert r.status_code == 200   # bulk delete of a sell goes through (sells always delete)
    db.session.expire_all()
    assert db.session.get(Transaction, sell.id) is None
    r = client.post("/admin/admin_pf_transactions/delete/", data={"id": str(buy.id), "csrf_token": csrf},
                    follow_redirects=True)
    db.session.expire_all()
    assert db.session.get(Transaction, buy.id) is None   # with the sell gone the buy deletes too


def _admin_bulk_delete(client, ids):
    page = client.get("/admin/admin_pf_transactions/").get_data(as_text=True)
    csrf = re.search(r'name="csrf_token" type="hidden" value="([^"]+)"', page).group(1)
    return client.post("/admin/admin_pf_transactions/action/",
                       data={"action": "delete", "rowid": [str(i) for i in ids], "csrf_token": csrf},
                       follow_redirects=True)


def test_admin_bulk_delete_buy_with_its_sell_in_one_click(client, login, owner, db):
    """Reviewer Low 2 (C5b): rows went in id order, so the buy was refused while its sell was still
    there and it took a second click. Sells go first now, so both go in one bulk delete."""
    h, (buy, sell) = _holding_with(db, [("2025-01-02", "buy", 5), ("2025-02-02", "sell", 5)])
    assert buy.id < sell.id
    login(owner)
    r = _admin_bulk_delete(client, [buy.id, sell.id])
    body = r.get_data(as_text=True)
    assert r.status_code == 200 and "2 records were successfully deleted" in body
    assert "below zero shares" not in body
    db.session.expire_all()
    assert db.session.get(Transaction, buy.id) is None and db.session.get(Transaction, sell.id) is None


def test_admin_bulk_delete_still_refuses_a_buy_a_remaining_sell_needs(client, login, owner, db):
    """Sells first does not loosen the guard: with one sell left that needs a buy, one of the two
    selected buys is refused and the other goes."""
    h, (b1, b2, s1, s2) = _holding_with(db, [("2025-01-02", "buy", 5), ("2025-02-02", "buy", 5),
                                             ("2025-03-02", "sell", 5), ("2025-04-02", "sell", 5)])
    login(owner)
    r = _admin_bulk_delete(client, [b1.id, b2.id, s2.id])
    body = r.get_data(as_text=True)
    assert r.status_code == 200 and "below zero shares" in body and "2 records were successfully deleted" in body
    db.session.expire_all()
    assert db.session.get(Transaction, s2.id) is None
    assert db.session.get(Transaction, s1.id) is not None
    assert [db.session.get(Transaction, i) is None for i in (b1.id, b2.id)].count(True) == 1
