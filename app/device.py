"""Geräte-Freigabe per WebAuthn.

Ist das Gate aktiv (Admin → Geräte), erreichen nur vom Admin freigegebene Geräte die App.
Ablauf: Gerät registriert Passkey (pending) -> Admin gibt frei -> Gerät signiert Challenge -> signiertes Geräte-Cookie.
Notausschalter: Umgebungsvariable DEVICE_GATE_DISABLE=true.
"""
import logging
import secrets
from datetime import datetime
from typing import Optional
from urllib.parse import urlparse

from flask import (Blueprint, Response, abort, current_app, flash, g, jsonify, redirect, render_template, request,
                   session, url_for)
from itsdangerous import BadSignature, URLSafeTimedSerializer
from sqlalchemy import DateTime, Integer, String, Text, func, select
from sqlalchemy.orm import Mapped, mapped_column
from webauthn import (generate_authentication_options, generate_registration_options, options_to_json,
                      verify_authentication_response, verify_registration_response)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (AuthenticatorAttachment, AuthenticatorSelectionCriteria,
                                      ResidentKeyRequirement, UserVerificationRequirement)

from . import appsettings as S, util
from .db import Base, Session
from .security import admin_required, client_ip, rate_hit, rate_limited
from .util import utcnow

log = logging.getLogger("kombi.device")
COOKIE = "kombi_device"
OPEN_ENDPOINTS = {"static", "health", "theme"}
MAX_PENDING = 50

bp = Blueprint("device", __name__, url_prefix="/device")
admin_bp = Blueprint("devadmin", __name__, url_prefix="/admin/devices")


class Device(Base):
    __tablename__ = "devices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    label: Mapped[str] = mapped_column(String(80))
    credential_id: Mapped[str] = mapped_column(String(512), unique=True, index=True)
    public_key: Mapped[str] = mapped_column(Text)
    sign_count: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending | approved | revoked
    user_agent: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    ip: Mapped[Optional[str]] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    approved_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_seen_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


def ensure_schema(engine):
    Base.metadata.create_all(engine, tables=[Device.__table__])


def gate_active():
    return not util.env_bool("DEVICE_GATE_DISABLE", False) and S.get("device_gate") == "1"


def _cookie_seconds():
    try:
        return max(1, int(util.env("DEVICE_COOKIE_DAYS", "7"))) * 86400
    except (TypeError, ValueError):
        return 7 * 86400


def _serializer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="kombi-device")


def current_device():
    """Freigegebenes Gerät laut signiertem Cookie (Status wird bei jeder Anfrage in der DB geprüft)."""
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    try:
        did = _serializer().loads(token, max_age=_cookie_seconds())
    except BadSignature:
        return None
    dev = Session.get(Device, did)
    return dev if dev and dev.status == "approved" else None


def _set_cookie(resp, dev):
    resp.set_cookie(COOKIE, _serializer().dumps(dev.id), max_age=_cookie_seconds(), httponly=True,
                    secure=current_app.config["SESSION_COOKIE_SECURE"], samesite="Lax")
    return resp


def _safe_next(n):
    if n and n.startswith("/") and not n.startswith("//") and "\\" not in n:
        return n
    return url_for("main.dashboard")


def _rp():
    u = urlparse(current_app.config.get("BASE_URL") or request.host_url)
    return (util.env("WEBAUTHN_RP_ID", None) or u.hostname), f"{u.scheme}://{u.netloc}"


def gate():
    """before_request: sperrt alles außer /health, Static, Theme und /device/* für unbekannte Geräte."""
    ep = request.endpoint
    if ep is None or ep in OPEN_ENDPOINTS or ep.startswith("device.") or not gate_active():
        return None
    dev = current_device()
    if dev:
        g.device = dev
        return None
    if request.method not in ("GET", "HEAD"):
        abort(403)
    return redirect(url_for("device.index", next=request.full_path.rstrip("?")))


def _fail(msg, code=400):
    return jsonify(ok=False, error=msg), code


def _options_response(opts):
    return Response(options_to_json(opts), mimetype="application/json")


# ---------------------------------------------------------------- öffentlich (Gate-Seite)
@bp.get("/")
def index():
    return render_template("device_gate.html", nxt=_safe_next(request.args.get("next")))


@bp.post("/register/options")
def register_options():
    """Wird beim Laden der Seite vorab abgerufen (Safari-Nutzer-Geste); der Gerätename kommt erst beim Verify."""
    if rate_limited(f"device:reg:{client_ip()}", 8, 60):
        return _fail("Zu viele Versuche. Bitte später erneut versuchen.", 429)
    rp_id, _ = _rp()
    name = f"{S.get('app_name') or 'Kombi'} Gerät"
    opts = generate_registration_options(
        rp_id=rp_id, rp_name=S.get("app_name") or "Kombi", user_id=secrets.token_bytes(16),
        user_name=name, user_display_name=name,
        authenticator_selection=AuthenticatorSelectionCriteria(
            authenticator_attachment=AuthenticatorAttachment.PLATFORM,
            resident_key=ResidentKeyRequirement.REQUIRED,
            user_verification=UserVerificationRequirement.DISCOURAGED))
    session["dev_reg"] = {"chal": bytes_to_base64url(opts.challenge)}
    return _options_response(opts)


@bp.post("/register/verify")
def register_verify():
    data = request.get_json(silent=True) or {}
    st = session.pop("dev_reg", None)
    label = str(data.get("label", "")).strip()[:80]
    if not st or not label or not isinstance(data.get("credential"), dict):
        return _fail("Sitzung abgelaufen oder Gerätename fehlt. Bitte erneut versuchen.")
    rate_hit(f"device:reg:{client_ip()}")
    rp_id, origin = _rp()
    try:
        v = verify_registration_response(
            credential=data["credential"], expected_challenge=base64url_to_bytes(st["chal"]),
            expected_rp_id=rp_id, expected_origin=origin, require_user_verification=False)
    except Exception:  # noqa: BLE001
        log.warning("WebAuthn-Registrierung fehlgeschlagen", exc_info=True)
        return _fail("Registrierung fehlgeschlagen.")
    cid = bytes_to_base64url(v.credential_id)
    if Session.scalar(select(Device).where(Device.credential_id == cid)):
        return _fail("Dieses Gerät ist bereits registriert.", 409)
    admin = g.get("user") is not None and g.user.is_admin
    approve = bool(data.get("approve")) and admin
    if not approve and Session.scalar(select(func.count()).select_from(Device).where(Device.status == "pending")) >= MAX_PENDING:
        return _fail("Zu viele offene Anfragen. Bitte den Admin kontaktieren.", 429)
    dev = Device(label=label, credential_id=cid, public_key=bytes_to_base64url(v.credential_public_key),
                 sign_count=v.sign_count, status="approved" if approve else "pending",
                 user_agent=(request.user_agent.string or "")[:255], ip=client_ip(),
                 approved_at=utcnow() if approve else None)
    Session.add(dev)
    Session.commit()
    log.info("Gerät '%s' registriert (%s)", dev.label, dev.status)
    resp = jsonify(ok=True, status=dev.status)
    return _set_cookie(resp, dev) if approve else resp


@bp.post("/auth/options")
def auth_options():
    rp_id, _ = _rp()
    opts = generate_authentication_options(rp_id=rp_id, user_verification=UserVerificationRequirement.DISCOURAGED)
    session["dev_auth"] = bytes_to_base64url(opts.challenge)
    return _options_response(opts)


@bp.post("/auth/verify")
def auth_verify():
    data = request.get_json(silent=True) or {}
    chal, cred = session.pop("dev_auth", None), data.get("credential")
    if not chal or not isinstance(cred, dict):
        return _fail("Sitzung abgelaufen. Bitte erneut versuchen.")
    key = f"device:auth:{client_ip()}"
    if rate_limited(key, 20, 15):
        return _fail("Zu viele Versuche. Bitte später erneut versuchen.", 429)
    dev = Session.scalar(select(Device).where(Device.credential_id == str(cred.get("id", ""))))
    rp_id, origin = _rp()
    try:
        if not dev:
            raise ValueError("unbekanntes Gerät")
        v = verify_authentication_response(
            credential=cred, expected_challenge=base64url_to_bytes(chal), expected_rp_id=rp_id,
            expected_origin=origin, credential_public_key=base64url_to_bytes(dev.public_key),
            credential_current_sign_count=dev.sign_count, require_user_verification=False)
    except Exception:  # noqa: BLE001
        rate_hit(key)
        return _fail("Anmeldung fehlgeschlagen. Ist dieses Gerät registriert?", 403)
    if dev.status != "approved":
        return _fail("Dieses Gerät wartet noch auf Freigabe." if dev.status == "pending"
                     else "Dieses Gerät wurde gesperrt.", 403)
    dev.sign_count, dev.last_seen_at = v.new_sign_count, utcnow()
    Session.commit()
    return _set_cookie(jsonify(ok=True, next=_safe_next(data.get("next"))), dev)


# ---------------------------------------------------------------- Admin
@admin_bp.get("/")
@admin_required
def admin_index():
    rows = Session.scalars(select(Device).order_by(Device.created_at.desc())).all()
    cur = current_device()
    return render_template("admin_devices.html", devices=rows, gate_on=S.get("device_gate") == "1",
                           forced_off=util.env_bool("DEVICE_GATE_DISABLE", False),
                           current_id=cur.id if cur else None, approved_count=sum(d.status == "approved" for d in rows))


@admin_bp.post("/gate")
@admin_required
def admin_gate():
    on = request.form.get("enabled") == "1"
    if on and not current_device():
        flash("Registriere und gib zuerst dieses Gerät frei, sonst sperrst du dich selbst aus.", "error")
    else:
        S.set_("device_gate", "1" if on else "0")
        Session.commit()
        flash("Geräte-Freigabe aktiviert." if on else "Geräte-Freigabe deaktiviert.", "ok")
    return redirect(url_for("devadmin.admin_index"))


@admin_bp.post("/<int:did>/<action>")
@admin_required
def admin_action(did, action):
    if action not in ("approve", "revoke", "delete"):
        abort(404)
    dev = Session.get(Device, did) or abort(404)
    cur = current_device()
    if action != "approve" and gate_active() and cur and cur.id == dev.id:
        flash("Das aktuell genutzte Gerät kann nicht gesperrt oder gelöscht werden.", "error")
    elif action == "delete":
        Session.delete(dev)
        Session.commit()
        flash("Gerät gelöscht.", "ok")
    else:
        dev.status = "approved" if action == "approve" else "revoked"
        if action == "approve":
            dev.approved_at = utcnow()
        Session.commit()
        flash("Gerät freigegeben." if action == "approve" else "Gerät gesperrt.", "ok")
    return redirect(url_for("devadmin.admin_index"))
