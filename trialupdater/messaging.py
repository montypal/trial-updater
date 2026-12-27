"""Sending and receiving messages.

Two channels share one conversation engine:
  'sms'  real text messages through Twilio
  'sim'  the simulated phone in the admin area (nothing leaves the app)
"""
import base64
import hashlib
import hmac
import re
import uuid

import requests

from . import config, db

TWILIO_API = "https://api.twilio.com/2010-04-01"
MAX_MEDIA_BYTES = 8 * 1024 * 1024
IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif", "image/webp": ".webp"}


def normalize_phone(raw):
    """Return a +1XXXXXXXXXX style number, or None if it does not look like a phone number."""
    raw = (raw or "").strip()
    digits = re.sub(r"\D", "", raw)
    if raw.startswith("+") and 8 <= len(digits) <= 15:
        return "+" + digits
    if len(digits) == 10:
        return "+1" + digits
    if len(digits) == 11 and digits.startswith("1"):
        return "+" + digits
    return None


def mask_phone(phone):
    if not phone or len(phone) < 5:
        return phone or ""
    return f"{phone[:2]} ••• ••• {phone[-4:]}"


def send(physician, body, channel):
    """Send one message to a physician and record it. Returns the message id."""
    if channel == "sim":
        return db.add_message(physician["id"], "out", "sim", body, "simulated")

    if not config.twilio_configured():
        return db.add_message(
            physician["id"], "out", "sms", body, "failed",
            error="Twilio is not connected yet, so this text was not sent.",
        )

    data = {"To": physician["phone"], "Body": body}
    if config.TWILIO_MESSAGING_SERVICE_SID:
        data["MessagingServiceSid"] = config.TWILIO_MESSAGING_SERVICE_SID
    else:
        data["From"] = config.TWILIO_FROM_NUMBER
    if config.PUBLIC_BASE_URL:
        data["StatusCallback"] = f"{config.PUBLIC_BASE_URL}/webhooks/twilio/status"

    try:
        response = requests.post(
            f"{TWILIO_API}/Accounts/{config.TWILIO_ACCOUNT_SID}/Messages.json",
            data=data,
            auth=(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN),
            timeout=15,
        )
    except requests.RequestException as exc:
        return db.add_message(physician["id"], "out", "sms", body, "failed",
                              error=f"Could not reach Twilio: {exc}")

    try:
        payload = response.json()
    except ValueError:
        payload = {}
    if response.status_code >= 400:
        detail = payload.get("message") or f"Twilio answered {response.status_code}"
        code = payload.get("code")
        return db.add_message(physician["id"], "out", "sms", body, "failed",
                              error=f"{detail} (Twilio error {code})" if code else detail)
    return db.add_message(physician["id"], "out", "sms", body, "sent",
                          provider_sid=payload.get("sid"))


def twilio_signature_valid(url, params, signature):
    """Check that a webhook really came from Twilio (their documented HMAC-SHA1 scheme)."""
    if not config.TWILIO_AUTH_TOKEN or not signature:
        return False
    payload = url + "".join(f"{key}{params[key]}" for key in sorted(params))
    digest = hmac.new(config.TWILIO_AUTH_TOKEN.encode(), payload.encode("utf-8"), hashlib.sha1).digest()
    expected = base64.b64encode(digest).decode()
    return hmac.compare_digest(expected, signature)


def save_media(content, media_type):
    """Store an uploaded screenshot in the private media folder. Returns the file name."""
    extension = IMAGE_TYPES.get(media_type)
    if not extension or not content or len(content) > MAX_MEDIA_BYTES:
        return None
    name = f"{uuid.uuid4().hex}{extension}"
    (config.MEDIA_DIR / name).write_bytes(content)
    return name


def fetch_twilio_media(url, media_type):
    """Download a picture a physician texted in. Returns the stored file name or None."""
    if media_type not in IMAGE_TYPES or not url.startswith("https://api.twilio.com/"):
        return None
    try:
        response = requests.get(
            url, auth=(config.TWILIO_ACCOUNT_SID, config.TWILIO_AUTH_TOKEN), timeout=20,
        )
    except requests.RequestException:
        return None
    if response.status_code != 200:
        return None
    return save_media(response.content, media_type)


def read_media(file_name):
    path = (config.MEDIA_DIR / file_name).resolve()
    if config.MEDIA_DIR.resolve() not in path.parents or not path.exists():
        return None
    return path.read_bytes()
