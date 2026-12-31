"""Settings, all read from environment variables (see .env.example)."""
import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


def _load_dotenv():
    """Tiny .env reader so local runs need no extra package. Real env vars win."""
    path = BASE_DIR / ".env"
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv()


def _flag(name, default=False):
    value = os.environ.get(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


# The one place the product name lives. Change APP_NAME to rename everything.
APP_NAME = os.environ.get("APP_NAME", "Trial Updater")

# Where the database and uploaded screenshots are kept. On Railway, attaching a
# volume sets RAILWAY_VOLUME_MOUNT_PATH automatically, so data survives deploys.
DATA_DIR = Path(
    os.environ.get("DATA_DIR")
    or os.environ.get("RAILWAY_VOLUME_MOUNT_PATH")
    or (BASE_DIR / "data")
)
DATA_DIR.mkdir(parents=True, exist_ok=True)
MEDIA_DIR = DATA_DIR / "media"
MEDIA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "trialupdater.db"

PORT = int(os.environ.get("PORT", "5560"))

# Admin sign-in. With no password set, the admin area stays locked.
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")


def _secret_key():
    env = os.environ.get("SECRET_KEY")
    if env:
        return env
    path = DATA_DIR / "secret_key"
    if not path.exists():
        path.write_text(secrets.token_hex(32), encoding="utf-8")
    return path.read_text(encoding="utf-8").strip()


SECRET_KEY = _secret_key()

# Public address of the site, used for Twilio webhooks and signature checks.
_domain = os.environ.get("RAILWAY_PUBLIC_DOMAIN", "")
PUBLIC_BASE_URL = (
    os.environ.get("PUBLIC_BASE_URL") or (f"https://{_domain}" if _domain else "")
).rstrip("/")

# Twilio (real text messages). All three are needed before any SMS is sent.
TWILIO_ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID", "")
TWILIO_AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN", "")
TWILIO_FROM_NUMBER = os.environ.get("TWILIO_FROM_NUMBER", "")
TWILIO_MESSAGING_SERVICE_SID = os.environ.get("TWILIO_MESSAGING_SERVICE_SID", "")

# Optional: lets the app read trial screenshots physicians text in.
ANTHROPIC_API_KEY = os.environ.get("ANTHROPIC_API_KEY", "")
VISION_MODEL = os.environ.get("VISION_MODEL", "claude-opus-5-6")

# Optional starting list: trials that centers list as open, as collected by TrialTree
# (a separate project). Only the NCT number and the center are taken from it.
TRIALTREE_URL = os.environ.get(
    "TRIALTREE_URL", "https://trialtreetest-production.up.railway.app/api/tree")

# A person on the team checks every trial a physician reports before it shows on the
# public site. Turning this off posts confirmed trials straight away.
REQUIRE_APPROVAL = _flag("REQUIRE_APPROVAL", True)

# The longest note a physician can attach to a trial.
NOTE_MAX_CHARS = 280

# When check-in texts may go out.
TIMEZONE = os.environ.get("TIMEZONE", "America/Los_Angeles")
SEND_START_HOUR = int(os.environ.get("SEND_START_HOUR", "9"))
SEND_END_HOUR = int(os.environ.get("SEND_END_HOUR", "17"))
SEND_WEEKENDS = _flag("SEND_WEEKENDS", False)

# Adaptive cadence: days between check-ins. A physician starts at the first
# step (frequent, while they still have trials to report) and moves one step
# along each time they answer "no" or do not answer. A "yes" resets to step 0.
ADAPTIVE_STEPS_DAYS = [2, 4, 7, 14, 30]

# A conversation left unanswered this long is closed and counted as no reply.
CONVERSATION_TIMEOUT_HOURS = 48

# Background scheduler on/off (tests turn it off).
SCHEDULER_ENABLED = _flag("SCHEDULER_ENABLED", True)


def twilio_configured():
    return bool(
        TWILIO_ACCOUNT_SID
        and TWILIO_AUTH_TOKEN
        and (TWILIO_FROM_NUMBER or TWILIO_MESSAGING_SERVICE_SID)
    )


def vision_configured():
    return bool(ANTHROPIC_API_KEY)
