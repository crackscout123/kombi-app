import re
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select, text

from app import create_app
from app.db import Session
from app.models import CashEntry, Contact, Entry, Payment, SupportGrant, User
from app.migrations import m0005_fractional_quantities, m0006_cashflow_fractional_pieces
from app.security import hash_password
from app.services import evaluate
from app.util import today_berlin


@pytest.fixture()
def app(tmp_path):
    a = create_app({"DATABASE_URL": f"sqlite:///{tmp_path}/t.db", "SECRET_KEY": "test-secret-key-0123456789",
                    "COOKIE_SECURE": False, "TESTING": True, "ADMIN_EMAIL": "root@example.invalid",
                    "ADMIN_PASSWORD": "admin-password-1", "ADMIN_USERNAME": "root", "SEED_DEMO": False})
    with a.app_context():
        for n in ("alice", "bob"):
            u = User(username=n, email=f"{n}@example.invalid", password_hash=hash_password(f"{n}-password-1"))
            Session.add(u)
            Session.flush()
            c = Contact(user_id=u.id, first_name=f"Kontakt-von-{n}")
            Session.add(c)
            Session.flush()
            Session.add(Entry(user_id=u.id, contact_id=c.id, direction="give", category="money",
                              loan_date=today_berlin() - timedelta(days=9), principal_cents=10000, rate_cents=500))
        Session.commit()
    return a


def login(app, name, pw=None):
    c = app.test_client()
    c.get("/login")
    r = post(c, "/login", {"login": name, "password": pw or f"{name}-password-1"})
    assert r.status_code == 302, r.data
    return c


def post(c, url, data=None):
    with c.session_transaction() as s:
        s.setdefault("_csrf", "tok")
        tok = s["_csrf"]
    return c.post(url, data={**(data or {}), "csrf_token": tok})


def ids(app, name):
    with app.app_context():
        u = Session.scalar(select(User).where(User.username == name))
        e = Session.scalar(select(Entry).where(Entry.user_id == u.id))
        return u.id, e.id, e.contact_id


def test_csrf_required(app):
    c = login(app, "alice")
    assert c.post("/contacts/new", data={"first_name": "X"}).status_code == 400


def test_user_cannot_access_foreign_entry(app):
    _, eid_a, cid_a = ids(app, "alice")
    c = login(app, "bob")
    assert c.get(f"/entries/{eid_a}").status_code == 404
    assert c.get(f"/entries/{eid_a}/edit").status_code == 404
    assert post(c, f"/entries/{eid_a}/delete").status_code == 404
    assert post(c, f"/entries/{eid_a}/payments/new", {"kind": "money", "amount": "5", "paid_on": "01.01.2020"}).status_code == 404
    assert c.get(f"/entries/{eid_a}/payments/preview?kind=money&amount=5&paid_on=01.01.2020").status_code == 404
    assert post(c, f"/contacts/{cid_a}/delete").status_code == 404
    with app.app_context():
        assert Session.get(Entry, eid_a) is not None


def test_cannot_use_foreign_contact(app):
    _, _, cid_a = ids(app, "alice")
    c = login(app, "bob")
    r = post(c, "/entries/new", {"direction": "give", "category": "money", "contact_id": cid_a,
                                 "loan_date": "01.01.2026", "amount": "10", "rate": "0", "cap_type": "none"})
    assert r.status_code == 400


def test_fractional_quantity_entry_and_return(app):
    c = login(app, "alice")
    _, _, cid = ids(app, "alice")
    created = post(c, "/entries/new", {
        "direction": "give", "category": "item", "contact_id": cid,
        "loan_date": today_berlin().isoformat(), "title": "Flüssigkeit",
        "quantity": "1,5", "amount": "30", "rate": "0", "cap_type": "none",
    })
    assert created.status_code == 302
    eid = int(created.headers["Location"].rsplit("/", 1)[-1])
    returned = post(c, f"/entries/{eid}/payments/new", {
        "kind": "return", "units": "0,5", "paid_on": today_berlin().isoformat(),
    })
    assert returned.status_code == 302
    with app.app_context():
        entry = Session.get(Entry, eid)
        assert entry.quantity == Decimal("1.5")
        assert entry.payments[0].units == Decimal("0.5")
        assert evaluate(entry).open_principal == 2000
    detail = c.get(f"/entries/{eid}").get_data(as_text=True)
    assert "zurück: 0,5g von 1,5g" in detail


def test_fractional_quantity_migration_scales_existing_rows():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE entries (id INTEGER PRIMARY KEY, quantity INTEGER)"))
        conn.execute(text("CREATE TABLE payments (id INTEGER PRIMARY KEY, units INTEGER)"))
        conn.execute(text("INSERT INTO entries VALUES (1, 2)"))
        conn.execute(text("INSERT INTO payments VALUES (1, 1)"))
        m0005_fractional_quantities(conn)
        assert conn.scalar(text("SELECT quantity FROM entries WHERE id = 1")) == 2000
        assert conn.scalar(text("SELECT units FROM payments WHERE id = 1")) == 1000
    engine.dispose()


def test_fractional_cashflow_quantity_round_trips(app):
    c = login(app, "alice")
    created = post(c, "/cashflow/new", {
        "direction": "out", "amount": "5", "pieces": "1,25",
        "occurred_on": today_berlin().isoformat(),
    })
    assert created.status_code == 302
    with app.app_context():
        entry = Session.scalar(select(CashEntry))
        assert entry.pieces == Decimal("1.25")
        eid = entry.id
    assert "1,25g" in c.get("/cashflow").get_data(as_text=True)
    edit_page = c.get(f"/cashflow/{eid}/edit").get_data(as_text=True)
    assert 'name="pieces" inputmode="decimal" placeholder="0,00g" value="1,25"' in edit_page


def test_cashflow_quantity_migration_scales_existing_rows():
    engine = create_engine("sqlite://")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE cash_entries (id INTEGER PRIMARY KEY, pieces DECIMAL(100,2))"))
        conn.execute(text("INSERT INTO cash_entries VALUES (1, 2)"))
        m0006_cashflow_fractional_pieces(conn)
        assert conn.scalar(text("SELECT pieces FROM cash_entries WHERE id = 1")) == 2000
    engine.dispose()


def test_dashboard_lists_only_own(app):
    c = login(app, "bob")
    html = c.get("/").get_data(as_text=True)
    assert "Kontakt-von-bob" in html and "Kontakt-von-alice" not in html


def test_contact_detail_renders_full_activity_lists(app):
    c = login(app, "bob")
    _, _, cid = ids(app, "bob")
    html = c.get(f"/contacts/{cid}").get_data(as_text=True)
    assert "Kontakt-von-bob" in html
    assert "Geschlossene Leihgaben" in html
    assert "Alle Leihgaben" in html
    assert "Alle Cashflow-Eintr\u00e4ge" in html
    assert "Alle Gewinnspielteilnahmen" in html


def test_dashboard_shows_only_own_cashflow_totals_for_today(app):
    with app.app_context():
        alice = Session.scalar(select(User).where(User.username == "alice"))
        bob = Session.scalar(select(User).where(User.username == "bob"))
        today = today_berlin()
        Session.add_all([
            CashEntry(user_id=alice.id, direction="in", amount_cents=12500, occurred_on=today),
            CashEntry(user_id=alice.id, direction="out", amount_cents=2500, occurred_on=today),
            CashEntry(user_id=alice.id, direction="in", amount_cents=90000,
                      occurred_on=today - timedelta(days=1)),
            CashEntry(user_id=bob.id, direction="in", amount_cents=50000, occurred_on=today),
        ])
        Session.commit()

    html = login(app, "alice").get("/").get_data(as_text=True)
    assert "125,00 €" in html
    assert "25,00 €" in html
    assert "100,00 €" in html
    assert "900,00 €" not in html
    assert "500,00 €" not in html


def test_dashboard_hides_fully_paid_entries_even_with_status_filter(app):
    with app.app_context():
        entry = Session.scalar(select(Entry).join(Contact).where(Contact.first_name == "Kontakt-von-alice"))
        entry.title = "fully-paid-entry"
        Session.add(Payment(entry_id=entry.id, kind="money", amount_cents=1000000,
                            paid_on=today_berlin()))
        Session.commit()

    c = login(app, "alice")
    dashboard = c.get("/").get_data(as_text=True)
    done_filter = c.get("/?status=done").get_data(as_text=True)
    assert "fully-paid-entry" not in dashboard
    assert "fully-paid-entry" not in done_filter
    assert 'value="done"' not in dashboard


def test_non_admin_has_no_admin_access(app):
    c = login(app, "alice")
    for url in ("/admin/", "/admin/users", "/admin/support", "/admin/mail", "/admin/config"):
        assert c.get(url).status_code == 403


def test_admin_sees_no_names_or_details(app):
    c = login(app, "root", "admin-password-1")
    for url in ("/admin/", "/admin/users", "/admin/support", "/admin/config"):
        html = c.get(url).get_data(as_text=True)
        assert "Kontakt-von-" not in html
    _, eid_a, _ = ids(app, "alice")
    assert c.get(f"/entries/{eid_a}").status_code == 404
    assert c.get(f"/admin/support/entries/{eid_a}").status_code == 403


def make_code(app, name="alice"):
    c = login(app, name)
    html = post(c, "/settings/support/create").get_data(as_text=True)
    return re.search(r'class="code">(\d{6})<', html).group(1)


def test_support_flow(app):
    code = make_code(app)
    admin = login(app, "root", "admin-password-1")
    assert post(admin, "/admin/support", {"ident": "alice", "code": "000000" if code != "000000" else "111111"}).status_code == 302
    assert admin.get("/admin/support/dashboard").status_code == 302  # noch keine Sitzung
    r = post(admin, "/admin/support", {"ident": "alice@example.invalid", "code": code})
    assert r.status_code == 302 and r.headers["Location"].endswith("/admin/support/dashboard")
    html = admin.get("/admin/support/dashboard").get_data(as_text=True)
    assert "Kontakt-von-alice" in html and "Schreibgeschützt" in html
    _, eid_a, _ = ids(app, "alice")
    _, eid_b, _ = ids(app, "bob")
    assert admin.get(f"/admin/support/entries/{eid_a}").status_code == 200
    assert admin.get(f"/admin/support/entries/{eid_b}").status_code == 404
    assert post(admin, f"/entries/{eid_a}/delete").status_code == 404  # keine Schreibrechte
    other = login(app, "root", "admin-password-1")  # Code ist einmalig
    assert post(other, "/admin/support", {"ident": "alice", "code": code}).headers["Location"].endswith("/admin/support")
    alice = login(app, "alice")
    assert "Support-Zugriff gestartet" in alice.get("/settings").get_data(as_text=True)


def test_support_revoke_ends_session(app):
    code = make_code(app)
    admin = login(app, "root", "admin-password-1")
    post(admin, "/admin/support", {"ident": "alice", "code": code})
    alice = login(app, "alice")
    post(alice, "/settings/support/revoke")
    assert admin.get("/admin/support/dashboard").status_code == 302


def test_support_expired_code(app):
    code = make_code(app)
    with app.app_context():
        g = Session.scalar(select(SupportGrant))
        g.expires_at = g.created_at - timedelta(hours=1)
        Session.commit()
    admin = login(app, "root", "admin-password-1")
    r = post(admin, "/admin/support", {"ident": "alice", "code": code})
    assert r.headers["Location"].endswith("/admin/support")
    assert admin.get("/admin/support/dashboard").status_code == 302


def test_support_rate_limit(app):
    make_code(app)
    admin = login(app, "root", "admin-password-1")
    for _ in range(5):
        assert post(admin, "/admin/support", {"ident": "alice", "code": "123456"}).status_code == 302
    assert post(admin, "/admin/support", {"ident": "alice", "code": "123456"}).status_code == 429


def test_registration_off_by_default(app):
    assert app.test_client().get("/register").status_code == 404


def test_blocked_user_loses_session(app):
    c = login(app, "alice")
    admin = login(app, "root", "admin-password-1")
    uid, _, _ = ids(app, "alice")
    post(admin, f"/admin/users/{uid}/toggle")
    assert c.get("/").status_code == 302


def test_health(app):
    assert app.test_client().get("/health").get_json() == {"status": "ok"}
