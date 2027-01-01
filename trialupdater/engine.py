"""The text conversation with a physician, and when check-ins go out.

One check-in runs like this:

  IDLE ──check-in sent──▶ AWAIT_YN ──"1"/yes──▶ AWAIT_TRIAL ──name / NCT / screenshot──▶
  AWAIT_CONFIRM ──"1"──▶ AWAIT_NOTE ──note, or "2" to skip──▶ alert saved ──▶
  AWAIT_MORE ──"2"/no──▶ IDLE

A physician can also text in unprompted at any time; that starts at AWAIT_TRIAL.

A saved alert waits for a person on the team to approve it before the public
site shows it (see review_alert), unless REQUIRE_APPROVAL is switched off.
"""
import re
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from . import config, ctgov, db, messaging, vision

_lock = threading.RLock()

IDLE, AWAIT_YN, AWAIT_TRIAL, AWAIT_CONFIRM, AWAIT_NOTE, AWAIT_MORE = (
    "IDLE", "AWAIT_YN", "AWAIT_TRIAL", "AWAIT_CONFIRM", "AWAIT_NOTE", "AWAIT_MORE",
)

STATE_LABELS = {
    IDLE: "Waiting for next check-in",
    AWAIT_YN: "Asked: any new trials?",
    AWAIT_TRIAL: "Waiting for the trial name",
    AWAIT_CONFIRM: "Waiting for them to confirm the match",
    AWAIT_NOTE: "Asked: add a note?",
    AWAIT_MORE: "Asked: any more trials?",
}

YES_WORDS = {"y", "yes", "yep", "yeah", "yup", "ya", "sure", "si"}
NO_WORDS = {"n", "no", "nope", "none", "nothing", "nah", "not"}
STOP_WORDS = {"stop", "stopall", "unsubscribe", "cancel", "end", "quit"}
START_WORDS = {"start", "unstop", "resume"}
SKIP_WORDS = {"skip", "pass"}
HELP_WORDS = {"help", "info", "?"}

ASK_YN = "Reply 1 for YES or 2 for NO."
ASK_NOTE = ("Want to add a short note for other physicians, like who the trial still needs? "
            "Reply with your note, or 2 to skip.")


# ---- small helpers --------------------------------------------------------

def _now():
    return datetime.now(timezone.utc)


def _clean(text):
    return (text or "").strip()


def parse_yes_no(text):
    """Return ('yes'|'no'|None, rest). 'Yes - PROBE' -> ('yes', 'PROBE')."""
    text = _clean(text)
    if text in ("1", "1."):
        return "yes", ""
    if text in ("2", "2."):
        return "no", ""
    match = re.match(r"^([A-Za-z]+)[\s,.:;!\-–—]*(.*)$", text, re.DOTALL)
    if not match:
        return None, text
    first, rest = match.group(1).lower(), match.group(2).strip()
    if first in YES_WORDS:
        return "yes", rest
    if first in NO_WORDS:
        return "no", ""
    return None, text


def _label(candidate):
    """Short human name for a study: 'PROBE (NCT04510597)'."""
    title = candidate.get("title") or ""
    if candidate.get("acronym"):
        name = candidate["acronym"]
    else:
        name = title if len(title) <= 70 else title[:67].rstrip() + "..."
    return f"{name} ({candidate['nct_id']})"


def _describe(candidate):
    """One line a physician can recognise the study by."""
    title = candidate.get("title") or ""
    if len(title) > 80:
        title = title[:77].rstrip() + "..."
    parts = [candidate["nct_id"]]
    if candidate.get("acronym"):
        parts.append(candidate["acronym"])
    parts.append(title)
    line = " - ".join(parts)
    if candidate.get("phase") and candidate["phase"] != "Not applicable":
        line += f" [{candidate['phase']}]"
    return line


def _reply(physician, text, channel):
    return messaging.send(physician, text, channel)


def _add_review(physician, reason, channel, raw_text="", message_id=None):
    return db.execute(
        """INSERT INTO reviews (physician_id, message_id, raw_text, reason, channel, created_at)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (physician["id"], message_id, raw_text, reason, channel, db.now_iso()),
    )


# ---- scheduling -----------------------------------------------------------

def in_send_window(moment=None):
    """Check-ins only go out during working hours in the configured timezone."""
    local = (moment or _now()).astimezone(ZoneInfo(config.TIMEZONE))
    if not config.SEND_WEEKENDS and local.weekday() >= 5:
        return False
    return config.SEND_START_HOUR <= local.hour < config.SEND_END_HOUR


def interval_days(physician, step=None):
    if physician["cadence_mode"] == "fixed":
        return max(1, int(physician["fixed_interval_days"]))
    steps = config.ADAPTIVE_STEPS_DAYS
    index = physician["adaptive_step"] if step is None else step
    return steps[max(0, min(index, len(steps) - 1))]


def _schedule_next(physician, outcome):
    """outcome: 'yes' (reported a trial), 'no', or 'silent' (never answered).

    Adaptive cadence: a 'yes' keeps check-ins frequent because there may be
    more to report; each 'no' or silence stretches the gap, up to monthly.
    """
    step = physician["adaptive_step"]
    if physician["cadence_mode"] == "adaptive":
        step = 0 if outcome == "yes" else min(step + 1, len(config.ADAPTIVE_STEPS_DAYS) - 1)
    days = interval_days(physician, step)
    db.update_physician(
        physician["id"],
        adaptive_step=step,
        next_outreach_at=db.to_iso(_now() + timedelta(days=days)),
    )
    return days


def _close(physician, data, outcome=None):
    outcome = outcome or ("yes" if data.get("reported") else "no")
    days = _schedule_next(physician, outcome)
    db.set_state(physician["id"], IDLE, {})
    return days


def _when(days):
    if days <= 1:
        return "tomorrow"
    if days < 7:
        return f"in {days} days"
    if days == 7:
        return "in a week"
    if days < 28:
        return f"in {round(days / 7)} weeks"
    return "in about a month"


# ---- outreach -------------------------------------------------------------

def can_message(physician):
    if physician.get("enroll_status", "approved") != "approved":
        return False, "This sign-up is waiting for the team's approval."
    if not physician["consent_at"]:
        return False, "No consent recorded yet for this physician."
    if physician["opted_out"]:
        return False, "This physician opted out (replied STOP)."
    return True, ""


def start_outreach(physician_id, channel):
    """Send the 'do you have any new trials?' check-in. Returns (ok, detail)."""
    with _lock:
        physician = db.get_physician(physician_id)
        if not physician:
            return False, "Physician not found."
        allowed, why = can_message(physician)
        if not allowed:
            return False, why

        name, place = physician["display_name"], physician["institution"]
        if physician["last_outreach_at"]:
            text = (f"Hi {name}, {config.APP_NAME} checking in. Any new clinical trials open "
                    f"at {place}? {ASK_YN}")
        else:
            text = (f"Hi {name}, this is {config.APP_NAME}. Thanks for agreeing to share your "
                    f"open trials. Do you have any new clinical trials open at {place}? "
                    f"{ASK_YN} Reply STOP to opt out.")

        message_id = _reply(physician, text, channel)
        message = db.one("SELECT status, error FROM messages WHERE id = ?", (message_id,))
        if message["status"] == "failed":
            # Try again later rather than hammering a broken connection.
            db.update_physician(
                physician_id, next_outreach_at=db.to_iso(_now() + timedelta(hours=6)))
            return False, message["error"] or "The message could not be sent."

        db.update_physician(physician_id, last_outreach_at=db.now_iso())
        db.set_state(physician_id, AWAIT_YN, {"reported": 0, "misses": 0})
        return True, "Check-in sent."


def run_due_outreach(limit=25):
    """Scheduler tick: text every physician whose check-in is due. Real SMS only."""
    if not config.twilio_configured() or not in_send_window():
        return 0
    due = db.query(
        """SELECT id FROM physicians
           WHERE active = 1 AND opted_out = 0 AND consent_at IS NOT NULL AND state = 'IDLE'
             AND enroll_status = 'approved'
             AND next_outreach_at IS NOT NULL AND next_outreach_at <= ?
           ORDER BY next_outreach_at LIMIT ?""",
        (db.now_iso(), limit),
    )
    sent = 0
    for row in due:
        ok, _ = start_outreach(row["id"], "sms")
        sent += 1 if ok else 0
    return sent


def expire_stale():
    """Close conversations nobody answered, and schedule the next check-in."""
    cutoff = db.to_iso(_now() - timedelta(hours=config.CONVERSATION_TIMEOUT_HOURS))
    stale = db.query(
        "SELECT id FROM physicians WHERE state != 'IDLE' AND state_updated_at < ?", (cutoff,))
    with _lock:
        for row in stale:
            physician = db.get_physician(row["id"])
            if physician and physician["state"] != IDLE:
                data = physician["state_data"]
                # They confirmed a study but never answered the note question: save it as is.
                _save_confirmed(physician, data, "sms")
                _close(physician, data, "yes" if data.get("reported") else "silent")
    return len(stale)


# ---- posting alerts -------------------------------------------------------

def clean_note(text):
    """Tidy a physician's note: one line, no stray spaces, capped in length."""
    note = re.sub(r"\s+", " ", text or "").strip()
    return note[:config.NOTE_MAX_CHARS].rstrip() or None


def post_alert(physician, candidate, source, channel, note=None, approved=None):
    """Save 'Dr. X wants to let you know that Study Y is open at Z'. Returns (id, is_new).

    The alert waits for the team's approval before the public site shows it,
    unless approval is switched off or `approved` is True (a person on the
    team posting it by hand).
    """
    if not candidate.get("nct_id"):
        raise ValueError("An alert needs a ClinicalTrials.gov record")
    if approved is None:
        approved = not config.REQUIRE_APPROVAL
    status = "approved" if approved else "pending"
    site_listed = candidate.get("site_listed")
    now = db.now_iso()
    try:
        alert_id = db.execute(
            """INSERT INTO alerts (physician_id, nct_id, title, acronym, phase, conditions, sponsor,
                                   ctgov_status, site_listed, site_status, institution,
                                   physician_display, source, channel, created_at, status, note,
                                   registry_updated, reviewed_at, study_design, masking)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (physician["id"], candidate["nct_id"], candidate.get("title") or candidate["nct_id"],
             candidate.get("acronym"), candidate.get("phase"),
             "; ".join(candidate.get("conditions") or []), candidate.get("sponsor"),
             candidate.get("ctgov_status"),
             None if site_listed is None else int(bool(site_listed)),
             candidate.get("site_status"), physician["institution"], physician["display_name"],
             source, channel, now, status, clean_note(note), candidate.get("registry_updated"),
             now if approved else None, candidate.get("study_design"), candidate.get("masking")),
        )
    except sqlite3.IntegrityError:
        existing = db.one(
            "SELECT id, status FROM alerts WHERE physician_id = ? AND nct_id = ?",
            (physician["id"], candidate["nct_id"]),
        )
        if existing and existing["status"] == "rejected":
            # Turned down before and reported again: give the team a fresh look.
            db.execute("UPDATE alerts SET status = ?, note = ?, created_at = ?, reviewed_at = ? "
                       "WHERE id = ?", (status, clean_note(note), now, now if approved else None,
                                        existing["id"]))
            if approved:
                _replace_list_entry(candidate["nct_id"], physician["institution"])
            return existing["id"], True
        return (existing["id"] if existing else None), False
    if approved:
        _replace_list_entry(candidate["nct_id"], physician["institution"])
    return alert_id, True


def _replace_list_entry(nct_id, institution):
    """A physician's word replaces the same study's entry from that center's list."""
    db.execute("DELETE FROM alerts WHERE physician_id IS NULL AND nct_id = ? AND institution = ?",
               (nct_id, institution))


def already_shared(physician, nct_id):
    row = db.one("SELECT id FROM alerts WHERE physician_id = ? AND nct_id = ? "
                 "AND status != 'rejected'", (physician["id"], nct_id))
    return bool(row)


def review_alert(alert_id, approve):
    """The team's check on a reported trial. Returns (ok, detail)."""
    alert = db.one("SELECT * FROM alerts WHERE id = ?", (alert_id,))
    if not alert:
        return False, "That alert is gone."
    if alert["status"] != "pending":
        return False, "That alert has already been checked."
    if not approve:
        db.execute("UPDATE alerts SET status = 'rejected', reviewed_at = ? WHERE id = ?",
                   (db.now_iso(), alert_id))
        return True, "Turned down. It will not show on the site."
    db.execute("UPDATE alerts SET status = 'approved', reviewed_at = ? WHERE id = ?",
               (db.now_iso(), alert_id))
    _replace_list_entry(alert["nct_id"], alert["institution"])
    # Tell the physician it is live, on the channel they used, if we are able to text them.
    physician = db.get_physician(alert["physician_id"]) if alert["physician_id"] else None
    channel = alert["channel"]
    if physician and can_message(physician)[0] and (
            channel == "sim" or (channel == "sms" and config.twilio_configured())):
        name = alert["acronym"] or alert["nct_id"]
        _reply(physician, f"Good news, {physician['display_name']}: {name} ({alert['nct_id']}) is "
                          f"now live on {config.APP_NAME} as open at {alert['institution']}. "
                          "Thank you!", channel)
    return True, "Approved. It is live on the site."


# ---- inbound messages -----------------------------------------------------

def handle_inbound(physician_id, body, channel, media_file=None, media_type=None,
                   provider_sid=None):
    """Process one message from a physician and send whatever reply it calls for."""
    with _lock:
        physician = db.get_physician(physician_id)
        if not physician:
            return
        body = _clean(body)
        message_id = db.add_message(
            physician_id, "in", channel, body,
            "simulated" if channel == "sim" else "received",
            media_file=media_file, media_type=media_type, provider_sid=provider_sid,
        )
        db.update_physician(physician_id, last_reply_at=db.now_iso())

        word = re.sub(r"[^a-z?]", "", body.lower())
        if word in STOP_WORDS:
            _save_confirmed(physician, dict(physician["state_data"] or {}), channel)
            db.update_physician(physician_id, opted_out=1)
            db.set_state(physician_id, IDLE, {})
            if channel == "sim":     # for real SMS the carrier sends the opt-out notice itself
                _reply(physician, f"You're unsubscribed from {config.APP_NAME} and won't get "
                                  "more check-ins. Reply START to rejoin.", channel)
            return
        if word in START_WORDS:
            db.update_physician(physician_id, opted_out=0)
            _reply(physician, f"Welcome back to {config.APP_NAME}. We'll check in about new "
                              "trials from time to time.", channel)
            return
        if word in HELP_WORDS and not media_file:
            _reply(physician, f"{config.APP_NAME} texts you now and then to ask whether new "
                              "clinical trials have opened at your center, then posts them for "
                              "referring doctors and patients. Reply 1 = yes, 2 = no, STOP = "
                              "opt out.", channel)
            return

        state = physician["state"]
        data = dict(physician["state_data"] or {})
        data.setdefault("reported", 0)
        data.setdefault("misses", 0)

        if media_file:
            _save_confirmed(physician, data, channel)   # a picture is the next trial, not a note
            _handle_media(physician, data, body, media_file, media_type, channel, message_id)
        elif state == AWAIT_NOTE:
            _handle_note(physician, data, body, channel)
        elif state == AWAIT_CONFIRM:
            _handle_confirm(physician, data, body, channel, message_id)
        elif state == AWAIT_TRIAL:
            _handle_trial_step(physician, data, body, channel, message_id)
        else:                        # IDLE, AWAIT_YN, AWAIT_MORE
            _handle_yes_no(physician, data, body, channel, message_id, state)


def _handle_yes_no(physician, data, body, channel, message_id, state):
    answer, rest = parse_yes_no(body)
    if answer == "no":
        days = _close(physician, data)
        thanks = "Thank you" if data.get("reported") else "Thanks"
        _reply(physician, f"{thanks}, {physician['display_name']}! We'll check in again "
                          f"{_when(days)}. Text this number anytime a new trial opens.", channel)
        return
    if answer == "yes" and not rest:
        db.set_state(physician["id"], AWAIT_TRIAL, data)
        _reply(physician, "Great! Reply with the trial's name or NCT number, or send a "
                          "screenshot of it.", channel)
        return
    text = rest if answer == "yes" else body
    is_question = text.endswith("?") and not ctgov.find_nct(text)
    if not is_question and (ctgov.find_nct(text) or len(ctgov.core_phrase(text)) >= 3):
        _match_and_ask(physician, data, text, channel, message_id, source="text")
        return
    _reply(physician, f"Sorry, I didn't catch that. Any new clinical trials open at "
                      f"{physician['institution']}? {ASK_YN}", channel)
    if state == IDLE:
        db.set_state(physician["id"], AWAIT_YN, data)


def _handle_trial_step(physician, data, body, channel, message_id):
    word = body.lower().strip(" .!")
    if word in SKIP_WORDS:
        _give_up(physician, data, channel, message_id)
        return
    answer, _ = parse_yes_no(body)
    if answer == "no" and len(body) <= 12:      # "no", "never mind"
        days = _close(physician, data)
        _reply(physician, f"No problem, {physician['display_name']}. We'll check in again "
                          f"{_when(days)}. Text this number anytime a new trial opens.", channel)
        return
    _match_and_ask(physician, data, body, channel, message_id, source=data.get("source", "text"))


def _handle_confirm(physician, data, body, channel, message_id):
    candidates = data.get("candidates") or []
    word = body.lower().strip(" .!)")
    if word in SKIP_WORDS:
        _give_up(physician, data, channel, message_id)
        return

    if ctgov.find_nct(body):         # "No, it's NCT01234567" - go straight to that study
        _match_and_ask(physician, data, body, channel, message_id,
                       source=data.get("source", "text"))
        return

    choice = None
    if word.isdigit():
        number = int(word)
        if len(candidates) == 1:
            choice = 0 if number == 1 else None
            if number not in (0, 1, 2):
                choice = "unclear"
        elif 1 <= number <= len(candidates):
            choice = number - 1
        elif number != 0:
            choice = "unclear"
    else:
        answer, _ = parse_yes_no(body)
        if answer == "yes" and len(candidates) == 1:
            choice = 0
        elif answer == "no":
            choice = None
        elif len(ctgov.core_phrase(body)) >= 3:
            # They typed a different trial instead of picking a number.
            _match_and_ask(physician, data, body, channel, message_id,
                           source=data.get("source", "text"))
            return
        else:
            choice = "unclear"

    if choice == "unclear":
        if len(candidates) == 1:
            _reply(physician, f"Reply 1 if {_label(candidates[0])} is the right study, or 2 if "
                              "it isn't.", channel)
        else:
            _reply(physician, f"Reply with a number from 1 to {len(candidates)}, or 0 if none "
                              "of them is right.", channel)
        return

    if choice is None:
        data["candidates"] = []
        data["misses"] = data.get("misses", 0) + 1
        db.set_state(physician["id"], AWAIT_TRIAL, data)
        _reply(physician, "OK, not that one. Could you send the NCT number (like NCT01234567) "
                          "so I can find the exact study? Or reply SKIP and our team will "
                          "follow up.", channel)
        return

    candidate = candidates[choice]
    data["candidates"] = []
    data["misses"] = 0
    if already_shared(physician, candidate["nct_id"]):
        data["reported"] = data.get("reported", 0) + 1
        _ask_more(physician, data, channel,
                  f"You've already shared {_label(candidate)}, so we have it. Thank you!")
        return
    # Confirmed. Before saving it, offer the chance to add a note for other physicians.
    data["confirmed"] = candidate
    data["confirmed_channel"] = channel
    db.set_state(physician["id"], AWAIT_NOTE, data)
    _reply(physician, f"Thank you! {_label(candidate)} it is. {ASK_NOTE}", channel)


def _save_confirmed(physician, data, channel, note=None):
    """Save the study the physician confirmed, with their note if they gave one.

    Returns the lead-in for the next message, or None if nothing was waiting.
    """
    candidate = data.pop("confirmed", None)
    channel = data.pop("confirmed_channel", None) or channel
    if not candidate:
        return None
    post_alert(physician, candidate, data.get("source", "text"), channel, note=note)
    data["reported"] = data.get("reported", 0) + 1
    place = physician["institution"]
    if config.REQUIRE_APPROVAL:
        lead = (f"{_label(candidate)} is with our team for a quick check, then it shows as open "
                f"at {place}.")
    else:
        lead = f"Posted! {_label(candidate)} now shows as open at {place}."
    return ("Note added. " if note else "Got it. ") + lead


def _handle_note(physician, data, body, channel):
    """They confirmed a study and were asked for an optional note."""
    word = body.lower().strip(" .!)")
    answer, rest = parse_yes_no(body)
    if answer == "yes" and not rest:
        _reply(physician, f"Go ahead and text your note (up to {config.NOTE_MAX_CHARS} "
                          "characters), or reply 2 to skip.", channel)
        return
    skipping = word in SKIP_WORDS or (answer == "no" and len(body) <= 12)
    note = None if skipping else clean_note(body)
    lead = _save_confirmed(physician, data, channel, note=note)
    _ask_more(physician, data, channel, lead or "Thank you!")


def _ask_more(physician, data, channel, lead):
    data["source"] = "text"
    db.set_state(physician["id"], AWAIT_MORE, data)
    _reply(physician, f"{lead} Any other new trials? {ASK_YN}", channel)


def _give_up(physician, data, channel, message_id):
    """The physician could not be matched to a registry record: hand it to a person."""
    _add_review(physician, "no_match", channel, raw_text=data.get("last_text", ""),
                message_id=data.get("last_message_id") or message_id)
    data["reported"] = data.get("reported", 0) + 1
    data["misses"] = 0
    _ask_more(physician, data, channel,
              "No problem, I've passed it to our team to add by hand.")


def _match_and_ask(physician, data, text, channel, message_id, source):
    data["last_text"] = text
    data["last_message_id"] = message_id
    data["source"] = source
    try:
        candidates, exact = ctgov.match(text, physician["institution"])
    except ctgov.LookupError_:
        _add_review(physician, "registry_unavailable", channel, raw_text=text,
                    message_id=message_id)
        data["reported"] = data.get("reported", 0) + 1
        _ask_more(physician, data, channel,
                  "ClinicalTrials.gov isn't answering right now, so I've saved your message "
                  "and our team will add the trial.")
        return

    if not candidates:
        data["misses"] = data.get("misses", 0) + 1
        if data["misses"] >= 2:
            _give_up(physician, data, channel, message_id)
            return
        db.set_state(physician["id"], AWAIT_TRIAL, data)
        if exact:
            _reply(physician, f"I couldn't find {ctgov.find_nct(text)} on ClinicalTrials.gov. "
                              "Could you double-check the number? Or reply SKIP and our team "
                              "will follow up.", channel)
        else:
            _reply(physician, "I couldn't find that on ClinicalTrials.gov. Could you send the "
                              "NCT number (like NCT01234567)? Or reply SKIP and our team will "
                              "follow up.", channel)
        return

    data["candidates"] = candidates
    db.set_state(physician["id"], AWAIT_CONFIRM, data)
    if len(candidates) == 1:
        _reply(physician, f"I found {_describe(candidates[0])}. Is that the one? {ASK_YN}",
               channel)
    else:
        lines = [f"{index}) {_describe(c)}" for index, c in enumerate(candidates, start=1)]
        _reply(physician, "I found a few possibilities:\n" + "\n".join(lines)
               + "\nReply with the number, or 0 if none of these.", channel)


def _handle_media(physician, data, body, media_file, media_type, channel, message_id):
    """A screenshot arrived. Read it if we can; otherwise queue it for a person."""
    content = messaging.read_media(media_file)
    info = vision.extract_trial(content, media_type) if content else None
    if info:
        nct_id = ctgov.find_nct(info.get("nct_id", "")) or ctgov.find_nct(info.get("title", ""))
        attempts = [nct_id, info.get("trial_name"), info.get("protocol_id"), info.get("title")]
        for attempt in [a for a in attempts if a]:
            try:
                candidates, _ = ctgov.match(attempt, physician["institution"])
            except ctgov.LookupError_:
                break
            if candidates:
                data["last_text"] = attempt
                data["last_message_id"] = message_id
                data["source"] = "screenshot"
                data["candidates"] = candidates
                db.set_state(physician["id"], AWAIT_CONFIRM, data)
                if len(candidates) == 1:
                    _reply(physician, "Thanks for the screenshot. I read it as "
                           f"{_describe(candidates[0])}. Is that the one? {ASK_YN}", channel)
                else:
                    lines = [f"{i}) {_describe(c)}" for i, c in enumerate(candidates, start=1)]
                    _reply(physician, "Thanks for the screenshot. It could be one of these:\n"
                           + "\n".join(lines)
                           + "\nReply with the number, or 0 if none of these.", channel)
                return

    _add_review(physician, "screenshot", channel, raw_text=body, message_id=message_id)
    data["reported"] = data.get("reported", 0) + 1
    _ask_more(physician, data, channel,
              "Thanks, got your screenshot. Our team will read it and post the trial.")


# ---- admin actions --------------------------------------------------------

def resolve_review(review_id, nct_id=None):
    """Admin settles a queued item: give the NCT number to post it, or dismiss it."""
    review = db.one("SELECT * FROM reviews WHERE id = ?", (review_id,))
    if not review or review["resolved_at"]:
        return False, "That item is already handled."
    if not nct_id:
        db.execute("UPDATE reviews SET resolved_at = ?, resolution = 'dismissed' WHERE id = ?",
                   (db.now_iso(), review_id))
        return True, "Dismissed."

    physician = db.get_physician(review["physician_id"])
    clean = ctgov.find_nct(nct_id)
    if not clean:
        return False, "That doesn't look like an NCT number (NCT followed by 8 digits)."
    try:
        candidate = ctgov.get_study(clean, physician["institution"])
    except ctgov.LookupError_:
        return False, "ClinicalTrials.gov isn't answering right now. Try again in a minute."
    if not candidate:
        return False, f"{clean} was not found on ClinicalTrials.gov."
    source = "screenshot" if review["reason"] == "screenshot" else "review"
    _, is_new = post_alert(physician, candidate, source, review["channel"], approved=True)
    db.execute("UPDATE reviews SET resolved_at = ?, resolution = ? WHERE id = ?",
               (db.now_iso(), clean, review_id))
    return True, ("Posted " if is_new else "Already on the board: ") + _label(candidate)
