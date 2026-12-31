"""Conversation tests. ClinicalTrials.gov is replaced by a small fake so these run offline.

Run with:  python -m unittest discover -s tests
"""
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

_tmp = tempfile.mkdtemp(prefix="trialupdater-test-")
os.environ["DATA_DIR"] = _tmp
os.environ["SCHEDULER_ENABLED"] = "0"
os.environ["ADMIN_PASSWORD"] = "test-only-password"
for name in ("TWILIO_ACCOUNT_SID", "TWILIO_AUTH_TOKEN", "TWILIO_FROM_NUMBER", "ANTHROPIC_API_KEY"):
    os.environ[name] = ""
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from trialupdater import config, ctgov, db, engine, messaging  # noqa: E402

_real_get_study = ctgov.get_study          # kept so it can be tested after the fake replaces it

PROBE = {
    "nct_id": "NCT04510597", "title": "Comparing the Outcome of Immunotherapy-Based Drug "
    "Combination Therapy With or Without Surgery to Remove the Kidney in Metastatic Kidney Cancer",
    "acronym": "PROBE", "org_study_id": "S1931", "phase": "Phase 3",
    "conditions": ["Metastatic Renal Cell Carcinoma"], "sponsor": "SWOG Cancer Research Network",
    "ctgov_status": "Recruiting", "site_listed": True, "site_status": "Recruiting",
}
OTHER = {
    "nct_id": "NCT07037004", "title": "Adding a Live Biotherapeutic Product (CBM588) to "
    "Pembrolizumab", "acronym": None, "org_study_id": "24709", "phase": "Phase 2",
    "conditions": ["Kidney Cancer"], "sponsor": "City of Hope Medical Center",
    "ctgov_status": "Recruiting", "site_listed": False, "site_status": None,
}


def fake_match(text, institution="", max_results=3):
    nct = ctgov.find_nct(text)
    if nct:
        hit = [s for s in (PROBE, OTHER) if s["nct_id"] == nct]
        return hit, True
    lowered = text.lower()
    if "probe" in lowered:
        return [dict(PROBE)], False
    if "kidney" in lowered:
        return [dict(PROBE), dict(OTHER)], False
    if "outage" in lowered:
        raise ctgov.LookupError_("down")
    return [], False


def fake_get_study(nct_id, institution=""):
    return next((dict(s) for s in (PROBE, OTHER) if s["nct_id"] == nct_id), None)


class EngineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init()
        ctgov.match = fake_match
        ctgov.get_study = fake_get_study

    def setUp(self):
        for table in ("messages", "alerts", "reviews", "physicians"):
            db.execute(f"DELETE FROM {table}")
        now = db.now_iso()
        self.pid = db.execute(
            "INSERT INTO physicians (first_name, last_name, institution, phone, consent_at, "
            "consent_method, next_outreach_at, created_at) VALUES (?,?,?,?,?,?,?,?)",
            ("Test", "Physician", "City of Hope", "+15555550100", now, "verbal", now, now))

    # helpers
    def say(self, text, **kwargs):
        engine.handle_inbound(self.pid, text, "sim", **kwargs)

    def last_out(self):
        row = db.one("SELECT body FROM messages WHERE physician_id = ? AND direction = 'out' "
                     "ORDER BY id DESC LIMIT 1", (self.pid,))
        return row["body"] if row else ""

    def state(self):
        return db.get_physician(self.pid)["state"]

    def alerts(self):
        return db.list_public_alerts()

    def waiting(self):
        return db.query("SELECT * FROM alerts WHERE status = 'pending' ORDER BY id")

    def approve_all(self):
        for row in self.waiting():
            ok, detail = engine.review_alert(row["id"], True)
            self.assertTrue(ok, detail)

    # the main path: text -> yes -> name -> confirm -> note -> team check -> alert
    def test_full_yes_flow_posts_alert(self):
        ok, _ = engine.start_outreach(self.pid, "sim")
        self.assertTrue(ok)
        self.assertIn("Do you have any new clinical trials open at City of Hope", self.last_out())
        self.assertIn("Dr. Physician", self.last_out())
        self.assertEqual(self.state(), engine.AWAIT_YN)

        self.say("1")
        self.assertEqual(self.state(), engine.AWAIT_TRIAL)
        self.say("the PROBE trial")
        self.assertEqual(self.state(), engine.AWAIT_CONFIRM)
        self.assertIn("NCT04510597", self.last_out())
        self.assertEqual(self.alerts(), [])           # nothing posted before they confirm

        self.say("1")
        self.assertEqual(self.state(), engine.AWAIT_NOTE)
        self.assertIn("add a short note", self.last_out())
        self.assertEqual(self.waiting(), [])          # nothing saved until the note question is answered
        self.say("2")                                 # no note
        self.assertEqual(self.state(), engine.AWAIT_MORE)
        self.assertIn("with our team for a quick check", self.last_out())
        self.assertEqual(len(self.waiting()), 1)
        self.assertEqual(self.alerts(), [])           # and nothing public until the team approves

        self.approve_all()
        self.assertIn("now live", self.last_out())    # the physician is told
        alerts = self.alerts()
        self.assertEqual(len(alerts), 1)
        self.assertIsNone(alerts[0]["note"])
        self.assertEqual(alerts[0]["nct_id"], "NCT04510597")
        self.assertEqual(alerts[0]["physician_display"], "Dr. Physician")
        self.assertEqual(alerts[0]["institution"], "City of Hope")
        self.assertNotIn("phone", alerts[0])           # public feed never carries phone numbers

        self.say("2")
        self.assertEqual(self.state(), engine.IDLE)
        self.assertIn("Thank you, Dr. Physician", self.last_out())

    def test_no_closes_and_stretches_cadence(self):
        engine.start_outreach(self.pid, "sim")
        self.say("2")
        physician = db.get_physician(self.pid)
        self.assertEqual(physician["state"], engine.IDLE)
        self.assertEqual(physician["adaptive_step"], 1)
        gap = db.parse_iso(physician["next_outreach_at"]) - datetime.now(timezone.utc)
        self.assertAlmostEqual(gap.total_seconds() / 86400, config.ADAPTIVE_STEPS_DAYS[1], delta=0.1)
        self.assertEqual(self.alerts(), [])

    def test_yes_resets_cadence_to_frequent(self):
        db.update_physician(self.pid, adaptive_step=3)
        engine.start_outreach(self.pid, "sim")
        self.say("yes - PROBE")                        # yes and the name in one message
        self.assertEqual(self.state(), engine.AWAIT_CONFIRM)
        self.say("yes")
        self.say("skip")                               # no note
        self.say("no")
        self.assertEqual(db.get_physician(self.pid)["adaptive_step"], 0)

    def test_nct_number_direct(self):
        engine.start_outreach(self.pid, "sim")
        self.say("NCT07037004")
        self.assertEqual(self.state(), engine.AWAIT_CONFIRM)
        self.say("1")
        self.say("2")
        self.approve_all()
        self.assertEqual(self.alerts()[0]["nct_id"], "NCT07037004")
        self.assertEqual(self.alerts()[0]["site_listed"], 0)

    def test_multiple_candidates_pick_second(self):
        engine.start_outreach(self.pid, "sim")
        self.say("1")
        self.say("new kidney study")
        self.assertIn("1) NCT04510597", self.last_out())
        self.assertIn("2) NCT07037004", self.last_out())
        self.say("yes")                                # ambiguous with two choices
        self.assertEqual(self.state(), engine.AWAIT_CONFIRM)
        self.assertEqual(self.waiting(), [])
        self.say("2")
        self.say("no")
        self.assertEqual(self.waiting()[0]["nct_id"], "NCT07037004")

    def test_reject_match_then_give_nct(self):
        engine.start_outreach(self.pid, "sim")
        self.say("1")
        self.say("PROBE")
        self.say("2")                                  # not that one
        self.assertEqual(self.state(), engine.AWAIT_TRIAL)
        self.assertEqual(self.alerts(), [])
        self.say("NCT07037004")
        self.say("1")
        self.say("2")
        self.assertEqual(self.waiting()[0]["nct_id"], "NCT07037004")

    def test_duplicate_is_not_posted_twice(self):
        engine.start_outreach(self.pid, "sim")
        self.say("yes PROBE")
        self.say("1")
        self.say("2")                                  # no note
        self.say("2")                                  # no more trials
        engine.start_outreach(self.pid, "sim")
        self.say("yes PROBE")
        self.say("1")
        self.assertIn("already shared", self.last_out())
        self.assertEqual(self.state(), engine.AWAIT_MORE)   # no second note question
        self.say("2")
        self.assertEqual(len(db.query("SELECT id FROM alerts")), 1)

    # ---- the physician's note ----
    def confirm_probe(self):
        engine.start_outreach(self.pid, "sim")
        self.say("yes PROBE")
        self.say("1")
        self.assertEqual(self.state(), engine.AWAIT_NOTE)

    def test_note_is_saved_and_shown_once_approved(self):
        self.confirm_probe()
        self.say("We need 5 more patients\nover 50 years old   for this trial.")
        self.assertIn("Note added", self.last_out())
        self.assertEqual(self.state(), engine.AWAIT_MORE)
        self.assertEqual(self.waiting()[0]["note"],
                         "We need 5 more patients over 50 years old for this trial.")
        self.assertEqual(self.alerts(), [])
        self.approve_all()
        self.assertEqual(self.alerts()[0]["note"],
                         "We need 5 more patients over 50 years old for this trial.")

    def test_yes_to_the_note_question_asks_for_the_note(self):
        self.confirm_probe()
        self.say("1")
        self.assertEqual(self.state(), engine.AWAIT_NOTE)
        self.assertIn("text your note", self.last_out())
        self.say("Enrolling slowly, call before referring")
        self.assertEqual(self.waiting()[0]["note"], "Enrolling slowly, call before referring")

    def test_long_note_is_cut(self):
        self.confirm_probe()
        self.say("x" * 1000)
        self.assertEqual(len(self.waiting()[0]["note"]), config.NOTE_MAX_CHARS)

    def test_screenshot_instead_of_a_note_keeps_the_confirmed_trial(self):
        self.confirm_probe()
        media = messaging.save_media(b"\x89PNG fake", "image/png")
        self.say("", media_file=media, media_type="image/png")
        self.assertEqual(self.waiting()[0]["nct_id"], "NCT04510597")
        self.assertIsNone(self.waiting()[0]["note"])
        self.assertEqual(db.query("SELECT reason FROM reviews")[0]["reason"], "screenshot")

    def test_unanswered_note_question_still_saves_the_trial(self):
        self.confirm_probe()
        old = db.to_iso(datetime.now(timezone.utc) - timedelta(hours=config.CONVERSATION_TIMEOUT_HOURS + 1))
        db.update_physician(self.pid, state_updated_at=old)
        engine.expire_stale()
        self.assertEqual(self.state(), engine.IDLE)
        self.assertEqual(self.waiting()[0]["nct_id"], "NCT04510597")
        self.assertEqual(db.get_physician(self.pid)["adaptive_step"], 0)

    def test_stop_at_the_note_question_keeps_the_trial(self):
        self.confirm_probe()
        self.say("STOP")
        self.assertEqual(db.get_physician(self.pid)["opted_out"], 1)
        self.assertEqual(len(self.waiting()), 1)

    # ---- the team's check ----
    def test_turned_down_alert_never_shows_and_can_be_reported_again(self):
        self.confirm_probe()
        self.say("2")
        alert_id = self.waiting()[0]["id"]
        ok, _ = engine.review_alert(alert_id, False)
        self.assertTrue(ok)
        self.assertEqual(self.alerts(), [])
        ok, _ = engine.review_alert(alert_id, True)
        self.assertFalse(ok)                           # already checked
        self.say("2")
        self.confirm_probe()                           # reported again later
        self.say("Reopened last week")
        self.assertEqual(len(self.waiting()), 1)
        self.assertEqual(self.waiting()[0]["note"], "Reopened last week")

    def test_approval_can_be_switched_off(self):
        config.REQUIRE_APPROVAL = False
        try:
            self.confirm_probe()
            self.say("2")
            self.assertIn("Posted!", self.last_out())
            self.assertEqual(len(self.alerts()), 1)
        finally:
            config.REQUIRE_APPROVAL = True

    def test_web_signup_waits_for_approval(self):
        db.update_physician(self.pid, enroll_status="pending")
        ok, why = engine.start_outreach(self.pid, "sim")
        self.assertFalse(ok)
        self.assertIn("waiting", why)
        self.assertEqual(engine.run_due_outreach(), 0)
        db.update_physician(self.pid, enroll_status="approved")
        self.assertTrue(engine.start_outreach(self.pid, "sim")[0])

    def test_unmatched_twice_goes_to_review(self):
        engine.start_outreach(self.pid, "sim")
        self.say("1")
        self.say("LITESPARK-011")
        self.assertEqual(self.state(), engine.AWAIT_TRIAL)
        self.assertIn("NCT number", self.last_out())
        self.say("LITESPARK 011 study")
        self.assertEqual(self.state(), engine.AWAIT_MORE)
        reviews = db.query("SELECT * FROM reviews")
        self.assertEqual(len(reviews), 1)
        self.assertEqual(reviews[0]["reason"], "no_match")
        self.assertEqual(self.alerts(), [])

    def test_bad_nct_number(self):
        engine.start_outreach(self.pid, "sim")
        self.say("NCT99999999")
        self.assertIn("couldn't find NCT99999999", self.last_out())
        self.assertEqual(self.alerts(), [])

    def test_registry_outage_saves_for_review(self):
        engine.start_outreach(self.pid, "sim")
        self.say("1")
        self.say("the outage trial")
        self.assertEqual(db.query("SELECT reason FROM reviews")[0]["reason"], "registry_unavailable")
        self.assertEqual(self.state(), engine.AWAIT_MORE)

    def test_screenshot_without_vision_goes_to_review(self):
        media = messaging.save_media(b"\x89PNG fake", "image/png")
        engine.start_outreach(self.pid, "sim")
        self.say("1")
        self.say("", media_file=media, media_type="image/png")
        review = db.query("SELECT * FROM reviews")[0]
        self.assertEqual(review["reason"], "screenshot")
        self.assertIn("screenshot", self.last_out())
        ok, detail = engine.resolve_review(review["id"], "NCT04510597")
        self.assertTrue(ok, detail)
        self.assertEqual(self.alerts()[0]["source"], "screenshot")
        ok, _ = engine.resolve_review(review["id"], "NCT04510597")
        self.assertFalse(ok)                           # cannot be handled twice

    def test_unprompted_text_starts_a_report(self):
        self.say("We just opened PROBE")
        self.assertEqual(self.state(), engine.AWAIT_CONFIRM)

    def test_stop_and_start(self):
        engine.start_outreach(self.pid, "sim")
        self.say("STOP")
        self.assertEqual(db.get_physician(self.pid)["opted_out"], 1)
        ok, why = engine.start_outreach(self.pid, "sim")
        self.assertFalse(ok)
        self.assertIn("opted out", why)
        self.say("START")
        self.assertEqual(db.get_physician(self.pid)["opted_out"], 0)

    def test_no_consent_no_message(self):
        db.update_physician(self.pid, consent_at=None)
        ok, why = engine.start_outreach(self.pid, "sim")
        self.assertFalse(ok)
        self.assertEqual(db.query("SELECT * FROM messages"), [])

    def test_gibberish_reprompts(self):
        engine.start_outreach(self.pid, "sim")
        self.say("??")
        self.assertEqual(self.state(), engine.AWAIT_YN)
        self.say("who is this?")
        self.assertIn("Reply 1 for YES or 2 for NO", self.last_out())
        self.assertEqual(self.state(), engine.AWAIT_YN)

    def test_sms_without_twilio_fails_cleanly(self):
        ok, why = engine.start_outreach(self.pid, "sms")
        self.assertFalse(ok)
        self.assertIn("Twilio", why)
        self.assertEqual(self.state(), engine.IDLE)    # no half-open conversation

    def test_stale_conversation_expires(self):
        engine.start_outreach(self.pid, "sim")
        old = db.to_iso(datetime.now(timezone.utc) - timedelta(hours=config.CONVERSATION_TIMEOUT_HOURS + 1))
        db.update_physician(self.pid, state_updated_at=old)
        engine.expire_stale()
        physician = db.get_physician(self.pid)
        self.assertEqual(physician["state"], engine.IDLE)
        self.assertEqual(physician["adaptive_step"], 1)

    def test_send_window(self):
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(config.TIMEZONE)
        self.assertTrue(engine.in_send_window(datetime(2026, 12, 29, 10, 0, tzinfo=tz)))    # Tue 10am
        self.assertFalse(engine.in_send_window(datetime(2026, 12, 29, 21, 0, tzinfo=tz)))   # Tue 9pm
        self.assertFalse(engine.in_send_window(datetime(2026, 12, 27, 10, 0, tzinfo=tz)))   # Sunday


class HelpersTest(unittest.TestCase):
    def test_phone_normalising(self):
        self.assertEqual(messaging.normalize_phone("(555) 555-0100"), "+15555550100")
        self.assertEqual(messaging.normalize_phone("1 555 555 0100"), "+15555550100")
        self.assertEqual(messaging.normalize_phone("+44 20 7946 0958"), "+442079460958")
        self.assertIsNone(messaging.normalize_phone("12345"))

    def test_yes_no_parsing(self):
        self.assertEqual(engine.parse_yes_no("1"), ("yes", ""))
        self.assertEqual(engine.parse_yes_no("Yes, PROBE"), ("yes", "PROBE"))
        self.assertEqual(engine.parse_yes_no("No new trials right now")[0], "no")
        self.assertEqual(engine.parse_yes_no("NCT04510597")[0], None)

    def test_nct_and_filler(self):
        self.assertEqual(ctgov.find_nct("it's nct 04510597."), "NCT04510597")
        self.assertEqual(ctgov.core_phrase("Yes, we just opened the PROBE trial"), "PROBE")

    def test_twilio_signature(self):
        # Worked example in Twilio's "Validating Requests" documentation.
        config.TWILIO_AUTH_TOKEN = "12345"
        try:
            url = "https://mycompany.com/myapp.php?foo=1&bar=2"
            params = {"CallSid": "CA1234567890ABCDE", "Caller": "+12349013030", "Digits": "1234",
                      "From": "+12349013030", "To": "+18005551212"}
            self.assertTrue(messaging.twilio_signature_valid(url, params, "0/KCTR6DLpKmkAf8muzZqo1nDgQ="))
            self.assertFalse(messaging.twilio_signature_valid(url, params, "AAAA"))
            params["Digits"] = "9999"
            self.assertFalse(messaging.twilio_signature_valid(url, params, "0/KCTR6DLpKmkAf8muzZqo1nDgQ="))
        finally:
            config.TWILIO_AUTH_TOKEN = ""

    def test_registry_rejection_is_not_a_study(self):
        # The registry answers 400 for malformed numbers such as NCT00000000.
        # That must read as "not found", never as an empty study.
        real_get = ctgov._get
        try:
            ctgov._get = lambda url, params: {"studies": []}
            self.assertIsNone(_real_get_study("NCT00000000", "City of Hope"))
            ctgov._get = lambda url, params: None
            self.assertIsNone(_real_get_study("NCT12345678", "City of Hope"))
        finally:
            ctgov._get = real_get

    def test_alert_needs_a_registry_record(self):
        with self.assertRaises(ValueError):
            engine.post_alert({"id": 1, "institution": "X", "display_name": "Dr. X"},
                              {"nct_id": None, "title": ""}, "text", "sim")

    def test_site_matching(self):
        from trialupdater import institutions
        aliases = institutions.aliases_for("USC")
        self.assertTrue(institutions.facility_matches("USC / Norris Comprehensive Cancer Center", aliases))
        self.assertFalse(institutions.facility_matches("Muscle Research Institute", aliases))
        self.assertTrue(institutions.facility_matches(
            "Cedars-Sinai Medical Center", institutions.aliases_for("cedars sinai")))
        self.assertIsNone(institutions.aliases_for("Some Unknown Clinic"))


if __name__ == "__main__":
    unittest.main()
