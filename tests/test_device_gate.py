import pytest

from app import appsettings as S, create_app, device
from app.db import Session


@pytest.fixture()
def app(tmp_path):
    return create_app({"SECRET_KEY": "x" * 32, "DATABASE_URL": f"sqlite:///{tmp_path / 't.db'}",
                       "COOKIE_SECURE": False, "TESTING": True, "SEED_DEMO": False})


def _enable():
    S.set_("device_gate", "1")
    Session.commit()


def _client_with_device(app, status):
    dev = device.Device(label="t", credential_id="abc", public_key="x", status=status)
    Session.add(dev)
    _enable()
    Session.commit()
    with app.test_request_context():
        token = device._serializer().dumps(dev.id)
    c = app.test_client()
    c.set_cookie(device.COOKIE, token)
    return c


def test_gate_off_does_not_redirect_to_device(app):
    assert "/device/" not in app.test_client().get("/").headers.get("Location", "")


def test_unknown_device_is_redirected(app):
    _enable()
    c = app.test_client()
    r = c.get("/")
    assert r.status_code == 302 and "/device/" in r.headers["Location"]
    assert c.get("/health").status_code == 200
    assert c.get("/device/").status_code == 200


def test_approved_device_passes(app):
    c = _client_with_device(app, "approved")
    assert "/device/" not in c.get("/").headers.get("Location", "")


def test_revoked_device_is_blocked(app):
    c = _client_with_device(app, "revoked")
    assert "/device/" in c.get("/").headers["Location"]
