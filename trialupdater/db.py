"""SQLite storage. One small file, no server to run."""
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config

_write_lock = threading.RLock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS physicians (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    first_name TEXT NOT NULL,
    last_name TEXT NOT NULL,
    institution TEXT NOT NULL,
    phone TEXT NOT NULL UNIQUE,
    consent_at TEXT,
    consent_method TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    opted_out INTEGER NOT NULL DEFAULT 0,
    cadence_mode TEXT NOT NULL DEFAULT 'adaptive',
    fixed_interval_days INTEGER NOT NULL DEFAULT 14,
    adaptive_step INTEGER NOT NULL DEFAULT 0,
    state TEXT NOT NULL DEFAULT 'IDLE',
    state_data TEXT NOT NULL DEFAULT '{}',
    state_updated_at TEXT,
    next_outreach_at TEXT,
    last_outreach_at TEXT,
    last_reply_at TEXT,
    created_at TEXT NOT NULL,
    enroll_status TEXT NOT NULL DEFAULT 'approved',   -- 'pending' until the team approves a web sign-up
    signup_source TEXT NOT NULL DEFAULT 'team'        -- 'team' (entered by an admin) or 'web'
);

CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    physician_id INTEGER NOT NULL REFERENCES physicians(id) ON DELETE CASCADE,
    direction TEXT NOT NULL,          -- 'out' (to physician) or 'in' (from physician)
    channel TEXT NOT NULL,            -- 'sms' or 'sim'
    body TEXT NOT NULL DEFAULT '',
    media_file TEXT,
    media_type TEXT,
    status TEXT NOT NULL,             -- queued, sent, delivered, failed, received, simulated
    error TEXT,
    provider_sid TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_messages_physician ON messages(physician_id, id);
CREATE INDEX IF NOT EXISTS idx_messages_sid ON messages(provider_sid);

CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    physician_id INTEGER REFERENCES physicians(id) ON DELETE CASCADE,   -- NULL: from a center list
    nct_id TEXT NOT NULL,
    title TEXT NOT NULL,
    acronym TEXT,
    phase TEXT,
    conditions TEXT,
    sponsor TEXT,
    ctgov_status TEXT,
    site_listed INTEGER,              -- 1 listed, 0 not found, NULL not checked
    site_status TEXT,
    institution TEXT NOT NULL,
    physician_display TEXT NOT NULL,
    source TEXT NOT NULL,             -- 'text', 'screenshot', 'review', or 'center_list'
    channel TEXT NOT NULL,
    hidden INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'approved',   -- 'pending' (waiting for the team), 'approved', 'rejected'
    note TEXT,                                 -- the physician's own short note for other physicians
    registry_updated TEXT,                     -- date ClinicalTrials.gov last updated the record
    study_design TEXT,                         -- 'Randomized', 'Single arm', 'Observational', ...
    masking TEXT,                              -- 'Open label' or 'Blinded'
    reviewed_at TEXT,
    UNIQUE (physician_id, nct_id)
);

CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    physician_id INTEGER NOT NULL REFERENCES physicians(id) ON DELETE CASCADE,
    message_id INTEGER,
    raw_text TEXT,
    reason TEXT NOT NULL,
    channel TEXT NOT NULL,
    resolved_at TEXT,
    resolution TEXT,
    created_at TEXT NOT NULL
);
"""


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def to_iso(dt):
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value):
    if not value:
        return None
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def _connect():
    conn = sqlite3.connect(config.DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def _cursor(write=False):
    conn = _connect()
    try:
        if write:
            with _write_lock:
                yield conn
                conn.commit()
        else:
            yield conn
    finally:
        conn.close()


# The columns the very first layout had; used only when rebuilding that old table.
ALERT_COLUMNS = (
    "id, physician_id, nct_id, title, acronym, phase, conditions, sponsor, ctgov_status, "
    "site_listed, site_status, institution, physician_display, source, channel, hidden, created_at"
)

# Columns added after the first version: (table, column, definition).
ADDED_COLUMNS = [
    ("alerts", "status", "TEXT NOT NULL DEFAULT 'approved'"),
    ("alerts", "note", "TEXT"),
    ("alerts", "registry_updated", "TEXT"),
    ("alerts", "reviewed_at", "TEXT"),
    ("alerts", "study_design", "TEXT"),
    ("alerts", "masking", "TEXT"),
    ("physicians", "enroll_status", "TEXT NOT NULL DEFAULT 'approved'"),
    ("physicians", "signup_source", "TEXT NOT NULL DEFAULT 'team'"),
]


def _migrate(conn):
    """Bring an older database file up to the current layout."""
    columns = {row["name"]: row for row in conn.execute("PRAGMA table_info(alerts)")}
    if columns["physician_id"]["notnull"]:
        # Alerts used to need a physician. Entries from a center's own trial list have none,
        # and SQLite can only drop that rule by rebuilding the table.
        table = SCHEMA[SCHEMA.index("CREATE TABLE IF NOT EXISTS alerts ("):]
        table = table[:table.index(");") + 2]
        conn.executescript(
            "BEGIN;"
            "ALTER TABLE alerts RENAME TO alerts_old;"
            + table +
            f"INSERT INTO alerts ({ALERT_COLUMNS}) SELECT {ALERT_COLUMNS} FROM alerts_old;"
            "DROP TABLE alerts_old;"
            "COMMIT;"
        )
    for table, column, definition in ADDED_COLUMNS:
        have = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in have:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    # List entries used to carry an older label; keep them in step with the current one.
    conn.execute("UPDATE alerts SET physician_display = 'Center trial list' "
                 "WHERE physician_id IS NULL AND physician_display = 'TrialTree list'")
    # One center-list entry per study per center.
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_alerts_center_list "
                 "ON alerts(nct_id, institution) WHERE physician_id IS NULL")


def init():
    with _cursor(write=True) as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.executescript(SCHEMA)
        _migrate(conn)


def query(sql, args=()):
    with _cursor() as conn:
        return [dict(row) for row in conn.execute(sql, args).fetchall()]


def one(sql, args=()):
    rows = query(sql, args)
    return rows[0] if rows else None


def execute(sql, args=()):
    """Run a write. Returns the new row id for inserts."""
    with _cursor(write=True) as conn:
        cur = conn.execute(sql, args)
        return cur.lastrowid


def execute_rowcount(sql, args=()):
    with _cursor(write=True) as conn:
        return conn.execute(sql, args).rowcount


# ---- physicians -----------------------------------------------------------

def get_physician(physician_id):
    return _hydrate(one("SELECT * FROM physicians WHERE id = ?", (physician_id,)))


def get_physician_by_phone(phone):
    return _hydrate(one("SELECT * FROM physicians WHERE phone = ?", (phone,)))


def list_physicians():
    rows = query("SELECT * FROM physicians ORDER BY last_name COLLATE NOCASE, first_name COLLATE NOCASE")
    return [_hydrate(row) for row in rows]


def _hydrate(row):
    if not row:
        return None
    try:
        row["state_data"] = json.loads(row.get("state_data") or "{}")
    except ValueError:
        row["state_data"] = {}
    row["display_name"] = f"Dr. {row['last_name']}"
    return row


def set_state(physician_id, state, data=None):
    execute(
        "UPDATE physicians SET state = ?, state_data = ?, state_updated_at = ? WHERE id = ?",
        (state, json.dumps(data or {}), now_iso(), physician_id),
    )


def update_physician(physician_id, **fields):
    if not fields:
        return
    columns = ", ".join(f"{name} = ?" for name in fields)
    execute(f"UPDATE physicians SET {columns} WHERE id = ?", (*fields.values(), physician_id))


# ---- messages -------------------------------------------------------------

def add_message(physician_id, direction, channel, body, status, media_file=None,
                media_type=None, error=None, provider_sid=None):
    return execute(
        """INSERT INTO messages (physician_id, direction, channel, body, media_file, media_type,
                                 status, error, provider_sid, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (physician_id, direction, channel, body or "", media_file, media_type, status, error,
         provider_sid, now_iso()),
    )


def list_messages(physician_id, after_id=0, limit=200):
    return query(
        "SELECT * FROM messages WHERE physician_id = ? AND id > ? ORDER BY id LIMIT ?",
        (physician_id, after_id, limit),
    )


# ---- alerts ---------------------------------------------------------------

PUBLIC_ALERT_COLUMNS = (
    "id, nct_id, title, acronym, phase, conditions, sponsor, ctgov_status, site_listed, "
    "site_status, institution, physician_display, source, created_at, note, registry_updated, "
    "study_design, masking"
)


def list_public_alerts(after_id=0, limit=1000):
    """What the public feed shows. Never includes phone numbers or message text.

    Only alerts the team has approved. Alerts a physician confirmed come first,
    newest first; entries taken from a center's trial list follow.
    """
    return query(
        f"SELECT {PUBLIC_ALERT_COLUMNS} FROM alerts WHERE hidden = 0 AND status = 'approved' AND id > ? "
        "ORDER BY (physician_id IS NULL), id DESC LIMIT ?",
        (after_id, limit),
    )


def list_all_alerts():
    return query("SELECT * FROM alerts ORDER BY id DESC")
