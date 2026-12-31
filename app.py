"""Trial Updater web app. Run with:  python app.py"""
import hmac
import json
import logging
import os
import time
from datetime import timedelta
from functools import wraps

from flask import (Flask, Response, abort, jsonify, redirect, render_template, request,
                   session, url_for)
from werkzeug.middleware.proxy_fix import ProxyFix

from trialupdater import (cancertypes, centerlists, config, db, engine, institutions,
                          messaging, worker)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("trialupdater")

EMPTY_TWIML = '<?xml version="1.0" encoding="UTF-8"?><Response></Response>'
CSRF_HEADER = "X-Requested-With"
CSRF_VALUE = "TrialUpdater"

TWILIO_ERROR_HINTS = {
    "30034": "The Twilio number is not registered with US carriers yet (A2P 10DLC).",
    "30032": "The toll-free number has not been verified yet.",
    "30007": "The carrier filtered this message.",
    "30006": "This number cannot receive texts (landline or unreachable).",
    "30003": "The phone was unreachable.",
    "21610": "This person replied STOP, so texts to them are blocked.",
    "21608": "Twilio trial accounts can only text numbers you have verified.",
}

_failed_logins = {}
_signup_tries = {}
SIGNUPS_PER_HOUR = 5          # per visitor address
MAX_WAITING_SIGNUPS = 200     # stop accepting more until the team clears the queue


def create_app():
    app = Flask(__name__)
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    app.config.update(
        SECRET_KEY=config.SECRET_KEY,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=config.PUBLIC_BASE_URL.startswith("https://"),
        PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
        MAX_CONTENT_LENGTH=10 * 1024 * 1024,
        JSON_SORT_KEYS=False,
    )
    db.init()
    worker.start()

    @app.context_processor
    def inject_globals():
        return {"app_name": config.APP_NAME, "is_admin": bool(session.get("admin"))}

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; "
            "style-src 'self' https://fonts.googleapis.com; "
            "font-src https://fonts.gstatic.com; img-src 'self' data: blob:; "
            "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
        )
        return response

    # ---- public pages -----------------------------------------------------

    @app.get("/")
    def feed():
        return render_template("feed.html", centers=_centers_with_alerts(),
                               cancer_types=cancertypes.names(), hero=_hero_photo())

    @app.get("/how-it-works")
    def how():
        return render_template("how.html")

    @app.get("/about")
    def about():
        return render_template("about.html", region=institutions.PILOT_REGION,
                               centers=institutions.PILOT_CENTERS)

    @app.get("/join")
    def join():
        return render_template("join.html", centers=institutions.PILOT_CENTERS,
                               region=institutions.PILOT_REGION)

    @app.post("/api/join")
    def api_join():
        """A physician signs up on their own. Nothing is texted until the team approves."""
        if request.headers.get(CSRF_HEADER) != CSRF_VALUE:
            return jsonify({"error": "Request blocked."}), 403
        data = request.get_json(silent=True) or {}
        thanks = {"ok": True}
        if str(data.get("website") or "").strip():
            return jsonify(thanks)   # a field people never see was filled in: a bot
        ip = request.remote_addr or "?"
        recent = [t for t in _signup_tries.get(ip, []) if time.time() - t < 3600]
        if len(recent) >= SIGNUPS_PER_HOUR:
            return jsonify({"error": "Too many sign-ups from here. Please try again in an hour."}), 429
        fields, error = _validate_physician(data)
        if error:
            return jsonify({"error": error.replace("the physician's", "your")}), 400
        if not data.get("consent"):
            return jsonify({"error": "Please tick the box to agree before signing up."}), 400
        recent.append(time.time())
        _signup_tries[ip] = recent
        waiting = db.one("SELECT COUNT(*) AS n FROM physicians WHERE enroll_status = 'pending'")
        if waiting["n"] >= MAX_WAITING_SIGNUPS:
            return jsonify({"error": "Sign-ups are paused for the moment. Please try again later."}), 503
        if db.get_physician_by_phone(fields["phone"]):
            return jsonify(thanks)   # same answer either way, so nobody can test whose number is here
        now = db.now_iso()
        db.execute(
            """INSERT INTO physicians (first_name, last_name, institution, phone, consent_at,
                   consent_method, cadence_mode, fixed_interval_days, state_updated_at, created_at,
                   enroll_status, signup_source)
               VALUES (?, ?, ?, ?, ?, 'web sign-up', 'adaptive', 14, ?, ?, 'pending', 'web')""",
            (fields["first_name"], fields["last_name"], fields["institution"], fields["phone"],
             now, now, now),
        )
        return jsonify(thanks)

    @app.get("/api/alerts")
    def api_alerts():
        after = request.args.get("after", default=0, type=int)
        alerts = db.list_public_alerts(after_id=after)
        for alert in alerts:
            alert["cancer_types"] = cancertypes.classify(alert["conditions"], alert["title"])
        return jsonify({"alerts": alerts})

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    # ---- Twilio webhooks --------------------------------------------------

    def _twilio_request_ok():
        url = (config.PUBLIC_BASE_URL + request.full_path.rstrip("?")
               if config.PUBLIC_BASE_URL else request.url)
        return messaging.twilio_signature_valid(
            url, request.form.to_dict(), request.headers.get("X-Twilio-Signature", ""))

    @app.post("/webhooks/twilio/sms")
    def twilio_sms():
        if not _twilio_request_ok():
            abort(403)
        params = request.form.to_dict()
        phone = messaging.normalize_phone(params.get("From", ""))
        physician = db.get_physician_by_phone(phone) if phone else None
        if not physician or physician["enroll_status"] != "approved":
            log.info("Ignored a text from a number that is not enrolled")
            return Response(EMPTY_TWIML, mimetype="text/xml")
        sid = params.get("MessageSid")
        if sid and db.one("SELECT id FROM messages WHERE provider_sid = ? AND direction = 'in'",
                          (sid,)):
            return Response(EMPTY_TWIML, mimetype="text/xml")     # Twilio retry: already handled
        worker.submit(_process_sms, physician["id"], params)
        return Response(EMPTY_TWIML, mimetype="text/xml")

    @app.post("/webhooks/twilio/status")
    def twilio_status():
        if not _twilio_request_ok():
            abort(403)
        sid = request.form.get("MessageSid", "")
        status = request.form.get("MessageStatus", "")
        code = request.form.get("ErrorCode", "")
        if sid and status == "delivered":
            db.execute("UPDATE messages SET status = 'delivered' WHERE provider_sid = ? "
                       "AND direction = 'out'", (sid,))
        elif sid and status in ("failed", "undelivered"):
            hint = TWILIO_ERROR_HINTS.get(code, "The text was not delivered.")
            error = f"{hint} (Twilio error {code})" if code else hint
            db.execute("UPDATE messages SET status = 'failed', error = ? WHERE provider_sid = ? "
                       "AND direction = 'out'", (error, sid))
        return ("", 204)

    # ---- admin sign-in ----------------------------------------------------

    def admin_required(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not session.get("admin"):
                if request.path.startswith("/admin/api/"):
                    return jsonify({"error": "Please sign in again."}), 401
                return redirect(url_for("login"))
            if request.method != "GET" and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
                return jsonify({"error": "Request blocked."}), 403
            return view(*args, **kwargs)
        return wrapped

    @app.route("/admin/login", methods=["GET", "POST"])
    def login():
        error = None
        if request.method == "POST":
            ip = request.remote_addr or "?"
            recent = [t for t in _failed_logins.get(ip, []) if time.time() - t < 600]
            if not config.ADMIN_PASSWORD:
                error = "The admin area is locked because no ADMIN_PASSWORD is set."
            elif len(recent) >= 8:
                error = "Too many tries. Please wait ten minutes."
            elif hmac.compare_digest(request.form.get("password", "").encode(),
                                     config.ADMIN_PASSWORD.encode()):
                session.clear()
                session["admin"] = True
                session.permanent = True
                _failed_logins.pop(ip, None)
                return redirect(url_for("admin"))
            else:
                recent.append(time.time())
                _failed_logins[ip] = recent
                error = "That password isn't right."
        return render_template("login.html", error=error, locked=not config.ADMIN_PASSWORD)

    @app.post("/admin/logout")
    def logout():
        session.clear()
        return redirect(url_for("feed"))

    @app.get("/admin")
    @admin_required
    def admin():
        return render_template("admin.html", center_names=institutions.names())

    # ---- admin API --------------------------------------------------------

    @app.get("/admin/api/state")
    @admin_required
    def admin_state():
        counts = {row["physician_id"]: row["n"] for row in db.query(
            "SELECT physician_id, COUNT(*) AS n FROM alerts GROUP BY physician_id")}
        physicians = [_physician_view(p, counts.get(p["id"], 0)) for p in db.list_physicians()]
        names = {p["id"]: f"{p['first_name']} {p['last_name']}" for p in physicians}
        reviews = db.query("SELECT * FROM reviews WHERE resolved_at IS NULL ORDER BY id DESC")
        for review in reviews:
            review["physician_name"] = names.get(review["physician_id"], "")
            message = db.one("SELECT media_file FROM messages WHERE id = ?",
                             (review["message_id"],)) if review["message_id"] else None
            review["has_image"] = bool(message and message["media_file"])
        failed = db.query(
            "SELECT m.id, m.physician_id, m.error, m.created_at FROM messages m "
            "WHERE m.status = 'failed' AND m.direction = 'out' ORDER BY m.id DESC LIMIT 5")
        for item in failed:
            item["physician_name"] = names.get(item["physician_id"], "")
        alerts = db.list_all_alerts()
        for alert in alerts:
            alert["in_pilot_region"] = institutions.in_pilot_region(alert["institution"])
        return jsonify({
            "physicians": physicians,
            "alerts": alerts,
            "pilot_region": institutions.PILOT_REGION,
            "require_approval": config.REQUIRE_APPROVAL,
            "reviews": reviews,
            "failed": failed,
            "center_list": centerlists.status(),
            "setup": {
                "twilio": config.twilio_configured(),
                "vision": config.vision_configured(),
                "public_base_url": config.PUBLIC_BASE_URL,
                "webhook_url": (config.PUBLIC_BASE_URL + "/webhooks/twilio/sms")
                               if config.PUBLIC_BASE_URL else "",
                "in_window": engine.in_send_window(),
                "timezone": config.TIMEZONE,
                "send_start": config.SEND_START_HOUR,
                "send_end": config.SEND_END_HOUR,
                "send_weekends": config.SEND_WEEKENDS,
                "adaptive_steps": config.ADAPTIVE_STEPS_DAYS,
            },
        })

    @app.post("/admin/api/physicians")
    @admin_required
    def create_physician():
        data = request.get_json(silent=True) or {}
        fields, error = _validate_physician(data)
        if error:
            return jsonify({"error": error}), 400
        if not data.get("consent"):
            return jsonify({"error": "Please confirm the physician agreed to take part."}), 400
        if db.get_physician_by_phone(fields["phone"]):
            return jsonify({"error": "That phone number is already enrolled."}), 400
        auto_start = data.get("first_checkin", "auto") == "auto"
        now = db.now_iso()
        physician_id = db.execute(
            """INSERT INTO physicians (first_name, last_name, institution, phone, consent_at,
                   consent_method, cadence_mode, fixed_interval_days, next_outreach_at,
                   state_updated_at, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (fields["first_name"], fields["last_name"], fields["institution"], fields["phone"],
             now, str(data.get("consent_method") or "verbal")[:40], fields["cadence_mode"],
             fields["fixed_interval_days"], now if auto_start else None, now, now),
        )
        return jsonify({"id": physician_id})

    @app.post("/admin/api/physicians/<int:physician_id>")
    @admin_required
    def update_physician(physician_id):
        physician = db.get_physician(physician_id)
        if not physician:
            return jsonify({"error": "Physician not found."}), 404
        data = request.get_json(silent=True) or {}
        if data.get("action") in ("delete", "decline"):
            db.execute("DELETE FROM physicians WHERE id = ?", (physician_id,))
            return jsonify({"ok": True})
        if data.get("action") == "approve":
            # A web sign-up the team has checked: check-ins can start.
            db.update_physician(physician_id, enroll_status="approved",
                                next_outreach_at=db.now_iso())
            return jsonify({"ok": True})
        if data.get("action") == "set_active":
            db.update_physician(physician_id, active=1 if data.get("active") else 0)
            return jsonify({"ok": True})
        merged = {**physician, **data}
        fields, error = _validate_physician(merged)
        if error:
            return jsonify({"error": error}), 400
        other = db.get_physician_by_phone(fields["phone"])
        if other and other["id"] != physician_id:
            return jsonify({"error": "That phone number is already enrolled."}), 400
        db.update_physician(physician_id, **fields)
        return jsonify({"ok": True})

    @app.post("/admin/api/physicians/<int:physician_id>/outreach")
    @admin_required
    def outreach(physician_id):
        channel = (request.get_json(silent=True) or {}).get("channel", "sim")
        if channel not in ("sms", "sim"):
            return jsonify({"error": "Unknown channel."}), 400
        ok, detail = engine.start_outreach(physician_id, channel)
        return jsonify({"ok": ok, "detail": detail}), (200 if ok else 400)

    @app.get("/admin/api/physicians/<int:physician_id>/messages")
    @admin_required
    def messages(physician_id):
        physician = db.get_physician(physician_id)
        if not physician:
            return jsonify({"error": "Physician not found."}), 404
        after = request.args.get("after", default=0, type=int)
        rows = db.list_messages(physician_id, after_id=after)
        channel = request.args.get("channel")
        if channel in ("sms", "sim"):
            rows = [row for row in rows if row["channel"] == channel]
        return jsonify({
            "messages": rows,
            "busy": worker.busy(),
            "state": physician["state"],
            "state_label": engine.STATE_LABELS.get(physician["state"], physician["state"]),
        })

    @app.post("/admin/api/physicians/<int:physician_id>/simulate")
    @admin_required
    def simulate(physician_id):
        """A reply typed into the simulated phone, exactly as if the physician had texted it."""
        if not db.get_physician(physician_id):
            return jsonify({"error": "Physician not found."}), 404
        body = request.form.get("body", "")[:1000]
        media_file = media_type = None
        upload = request.files.get("image")
        if upload and upload.filename:
            media_type = upload.mimetype
            media_file = messaging.save_media(upload.read(), media_type)
            if not media_file:
                return jsonify({"error": "Please attach a PNG, JPEG, GIF or WebP image under "
                                         "8 MB."}), 400
        if not body.strip() and not media_file:
            return jsonify({"error": "Type a reply first."}), 400
        worker.submit(engine.handle_inbound, physician_id, body, "sim", media_file, media_type)
        return jsonify({"ok": True})

    @app.post("/admin/api/physicians/<int:physician_id>/sim-reset")
    @admin_required
    def sim_reset(physician_id):
        """Clear the simulated conversation so a demo can be recorded again from the top."""
        if not db.get_physician(physician_id):
            return jsonify({"error": "Physician not found."}), 404
        db.execute("DELETE FROM messages WHERE physician_id = ? AND channel = 'sim'",
                   (physician_id,))
        db.set_state(physician_id, engine.IDLE, {})
        return jsonify({"ok": True})

    @app.post("/admin/api/alerts/<int:alert_id>")
    @admin_required
    def update_alert(alert_id):
        data = request.get_json(silent=True) or {}
        action = data.get("action")
        if action in ("approve", "reject"):
            ok, detail = engine.review_alert(alert_id, action == "approve")
            return jsonify({"ok": ok, "detail": detail}), (200 if ok else 400)
        if action == "set_note":
            # The team can tidy or remove a physician's note before or after it is live.
            db.execute("UPDATE alerts SET note = ? WHERE id = ? AND physician_id IS NOT NULL",
                       (engine.clean_note(str(data.get("note") or "")), alert_id))
        elif action == "hide":
            db.execute("UPDATE alerts SET hidden = 1 WHERE id = ?", (alert_id,))
        elif action == "show":
            db.execute("UPDATE alerts SET hidden = 0 WHERE id = ?", (alert_id,))
        elif action == "delete":
            db.execute("DELETE FROM alerts WHERE id = ?", (alert_id,))
        else:
            return jsonify({"error": "Unknown action."}), 400
        return jsonify({"ok": True})

    @app.post("/admin/api/reviews/<int:review_id>")
    @admin_required
    def update_review(review_id):
        nct_id = (request.get_json(silent=True) or {}).get("nct_id")
        ok, detail = engine.resolve_review(review_id, nct_id)
        return jsonify({"ok": ok, "detail": detail}), (200 if ok else 400)

    @app.post("/admin/api/center-list")
    @admin_required
    def center_list():
        """Bring in, or take back out, the trials centers list as open (via TrialTree)."""
        action = (request.get_json(silent=True) or {}).get("action")
        if action == "import":
            if not centerlists.start():
                return jsonify({"error": "An import is already running."}), 400
            return jsonify({"ok": True})
        if action == "remove":
            if centerlists.status()["running"]:
                return jsonify({"error": "Wait for the import to finish first."}), 400
            return jsonify({"ok": True, "removed": centerlists.remove_all()})
        return jsonify({"error": "Unknown action."}), 400

    @app.get("/admin/media/<int:message_id>")
    @admin_required
    def media(message_id):
        message = db.one("SELECT media_file, media_type FROM messages WHERE id = ?",
                         (message_id,))
        if not message or not message["media_file"]:
            abort(404)
        content = messaging.read_media(message["media_file"])
        if content is None:
            abort(404)
        return Response(content, mimetype=message["media_type"] or "application/octet-stream")

    return app


def _process_sms(physician_id, params):
    """Runs on the worker thread: fetch any attached picture, then run the conversation."""
    media_file = media_type = None
    try:
        count = int(params.get("NumMedia", "0") or 0)
    except ValueError:
        count = 0
    for index in range(min(count, 3)):
        kind = params.get(f"MediaContentType{index}", "")
        if kind in messaging.IMAGE_TYPES:
            media_file = messaging.fetch_twilio_media(params.get(f"MediaUrl{index}", ""), kind)
            media_type = kind if media_file else None
            if media_file:
                break
    engine.handle_inbound(physician_id, params.get("Body", ""), "sms", media_file, media_type,
                          provider_sid=params.get("MessageSid"))


def _centers_with_alerts():
    rows = db.query("SELECT DISTINCT institution FROM alerts WHERE hidden = 0 "
                    "AND status = 'approved' ORDER BY institution COLLATE NOCASE")
    return [row["institution"] for row in rows]


def _validate_physician(data):
    first = str(data.get("first_name") or "").strip()[:60]
    last = str(data.get("last_name") or "").strip()[:60]
    place = str(data.get("institution") or "").strip()[:120]
    phone = messaging.normalize_phone(str(data.get("phone") or ""))
    if not first or not last:
        return None, "Please enter the physician's first and last name."
    if not place:
        return None, "Please enter the institution."
    if not phone:
        return None, "That mobile number doesn't look right. Use a 10-digit US number."
    mode = data.get("cadence_mode") if data.get("cadence_mode") in ("adaptive", "fixed") \
        else "adaptive"
    try:
        days = int(data.get("fixed_interval_days") or 14)
    except (TypeError, ValueError):
        days = 14
    return {
        "first_name": first,
        "last_name": last,
        "institution": institutions.canonical(place) or place,
        "phone": phone,
        "cadence_mode": mode,
        "fixed_interval_days": max(1, min(days, 180)),
    }, None


def _hero_photo():
    """The landing-page photograph, if one has been added.

    It is described by static/hero.json (file, alt, credit, credit_url, width, height) so
    the credit line always travels with the picture. With no file, the page has no photo.
    """
    try:
        with open(os.path.join(app_static_dir(), "hero.json"), encoding="utf-8") as handle:
            hero = json.load(handle)
    except (OSError, ValueError):
        return None
    name = str(hero.get("file") or "")
    if not name or "/" in name or "\\" in name or not os.path.isfile(os.path.join(app_static_dir(), name)):
        return None
    if not hero.get("alt") or not hero.get("credit"):
        return None
    return hero


def app_static_dir():
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


def _physician_view(physician, alert_count):
    allowed, why = engine.can_message(physician)
    return {
        "id": physician["id"],
        "first_name": physician["first_name"],
        "last_name": physician["last_name"],
        "display_name": physician["display_name"],
        "institution": physician["institution"],
        "phone": physician["phone"],
        "consent_at": physician["consent_at"],
        "consent_method": physician["consent_method"],
        "active": bool(physician["active"]),
        "opted_out": bool(physician["opted_out"]),
        "cadence_mode": physician["cadence_mode"],
        "fixed_interval_days": physician["fixed_interval_days"],
        "interval_days": engine.interval_days(physician),
        "state": physician["state"],
        "state_label": engine.STATE_LABELS.get(physician["state"], physician["state"]),
        "next_outreach_at": physician["next_outreach_at"],
        "last_outreach_at": physician["last_outreach_at"],
        "last_reply_at": physician["last_reply_at"],
        "alert_count": alert_count,
        "can_message": allowed,
        "cannot_message_reason": why,
        "enroll_status": physician["enroll_status"],
        "signup_source": physician["signup_source"],
        "created_at": physician["created_at"],
        "in_pilot_region": institutions.in_pilot_region(physician["institution"]),
    }


app = create_app()

if __name__ == "__main__":
    from waitress import serve

    hosted = bool(os.environ.get("RAILWAY_ENVIRONMENT") or os.environ.get("HOST"))
    host = os.environ.get("HOST") or ("0.0.0.0" if hosted else "127.0.0.1")
    log.info("%s is running at http://%s:%s", config.APP_NAME, host, config.PORT)
    serve(app, host=host, port=config.PORT, threads=8)
