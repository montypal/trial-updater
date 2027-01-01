"""Tests for the public pages: cancer-type grouping, physician sign-up and the pilot area.

Nothing here goes online.

Run with:  python -m unittest discover -s tests
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="trialupdater-test-"))
os.environ["SCHEDULER_ENABLED"] = "0"
os.environ.setdefault("ADMIN_PASSWORD", "test-only-password")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app as webapp  # noqa: E402
from trialupdater import cancertypes, ctgov, db, engine, institutions  # noqa: E402

HEADERS = {"X-Requested-With": "TrialUpdater"}
SIGNUP = {"first_name": "Sample", "last_name": "Tester", "institution": "City of Hope",
          "phone": "(555) 555-0142", "consent": True}


class CancerTypeTests(unittest.TestCase):
    def test_one_type(self):
        self.assertEqual(cancertypes.classify("Metastatic Clear Cell Renal Cell Carcinoma"), ["Kidney cancer"])
        self.assertEqual(cancertypes.classify("Non-Muscle Invasive Bladder Urothelial Carcinoma"),
                         ["Bladder and urothelial cancer"])
        self.assertEqual(cancertypes.classify("Castration-Resistant Prostatic Cancer"), ["Prostate cancer"])

    def test_study_naming_two_types_is_listed_under_both(self):
        self.assertEqual(cancertypes.classify("Prostate Cancer; Kidney Cancers"),
                         ["Kidney cancer", "Prostate cancer"])

    def test_nothing_is_guessed(self):
        self.assertEqual(cancertypes.classify("Advanced Malignant Solid Neoplasm"), [cancertypes.OTHER])
        self.assertEqual(cancertypes.classify("", ""), [cancertypes.OTHER])
        # "Renal" inside another word, or a drug name, is not a cancer type.
        self.assertEqual(cancertypes.classify("Adrenaline Response"), [cancertypes.OTHER])

    def test_title_is_only_a_fallback(self):
        self.assertEqual(cancertypes.classify("", "A Study in People With Bladder Cancer"),
                         ["Bladder and urothelial cancer"])
        self.assertEqual(cancertypes.classify("Kidney Cancer", "Not About Prostate Cancer"), ["Kidney cancer"])


class PilotAreaTests(unittest.TestCase):
    def test_pilot_centers(self):
        self.assertTrue(institutions.in_pilot_region("City of Hope"))
        self.assertTrue(institutions.in_pilot_region("UC San Diego"))
        self.assertFalse(institutions.in_pilot_region("UCSF"))
        self.assertFalse(institutions.in_pilot_region("A Hospital Somewhere Else"))


class SignUpTests(unittest.TestCase):
    def setUp(self):
        db.init()
        for table in ("alerts", "reviews", "messages", "physicians"):
            db.execute(f"DELETE FROM {table}")
        webapp._signup_tries.clear()
        self.client = webapp.app.test_client()

    def join(self, **changes):
        return self.client.post("/api/join", json={**SIGNUP, **changes}, headers=HEADERS)

    def test_pages_load(self):
        for path in ("/", "/how-it-works", "/about", "/join"):
            self.assertEqual(self.client.get(path).status_code, 200, path)

    def test_signup_waits_for_the_team(self):
        self.assertEqual(self.join().status_code, 200)
        person = db.one("SELECT * FROM physicians")
        self.assertEqual(person["enroll_status"], "pending")
        self.assertEqual(person["signup_source"], "web")
        self.assertIsNone(person["next_outreach_at"])
        self.assertFalse(engine.can_message(person)[0])
        self.assertEqual(engine.run_due_outreach(), 0)

    def test_signup_needs_consent_and_a_real_number(self):
        self.assertEqual(self.join(consent=False).status_code, 400)
        self.assertEqual(self.join(phone="12345").status_code, 400)
        self.assertEqual(db.query("SELECT id FROM physicians"), [])

    def test_signup_without_the_page_header_is_blocked(self):
        self.assertEqual(self.client.post("/api/join", json=SIGNUP).status_code, 403)

    def test_hidden_box_catches_bots_quietly(self):
        self.assertEqual(self.join(website="http://spam.example").status_code, 200)
        self.assertEqual(db.query("SELECT id FROM physicians"), [])

    def test_same_number_twice_gives_the_same_answer_and_one_row(self):
        first, second = self.join(), self.join()
        self.assertEqual(first.get_json(), second.get_json())
        self.assertEqual(len(db.query("SELECT id FROM physicians")), 1)

    def test_too_many_signups_from_one_place(self):
        for n in range(webapp.SIGNUPS_PER_HOUR):
            self.assertEqual(self.join(phone=f"(555) 555-01{n:02d}").status_code, 200)
        self.assertEqual(self.join(phone="(555) 555-0199").status_code, 429)

    def test_public_feed_never_shows_phone_numbers_or_waiting_reports(self):
        self.join()
        person = db.one("SELECT * FROM physicians")
        db.update_physician(person["id"], enroll_status="approved")
        engine.post_alert(db.get_physician(person["id"]), {
            "nct_id": "NCT04510597", "title": "A Study Title", "acronym": "PROBE", "phase": "Phase 3",
            "conditions": ["Kidney Cancer"], "sponsor": "A Sponsor", "ctgov_status": "Recruiting",
            "site_listed": True, "site_status": "Recruiting", "study_design": "Randomized",
            "masking": "Blinded"}, "text", "sim", note="Needs 5 more patients")
        self.assertEqual(self.client.get("/api/alerts").get_json()["alerts"], [])
        alert = db.one("SELECT id FROM alerts")
        self.assertTrue(engine.review_alert(alert["id"], True)[0])
        body = self.client.get("/api/alerts").get_data(as_text=True)
        shown = self.client.get("/api/alerts").get_json()["alerts"]
        self.assertEqual(shown[0]["note"], "Needs 5 more patients")
        self.assertEqual(shown[0]["cancer_types"], ["Kidney cancer"])
        self.assertEqual((shown[0]["study_design"], shown[0]["masking"]), ("Randomized", "Blinded"))
        self.assertNotIn("5550142", body.replace("-", "").replace(" ", ""))
        self.assertNotIn("phone", body)


class StudyDesignTests(unittest.TestCase):
    """Design and blinding are read from the registry record, never guessed."""

    def test_design_labels(self):
        self.assertEqual(ctgov.design_label("INTERVENTIONAL", "RANDOMIZED"), "Randomized")
        self.assertEqual(ctgov.design_label("INTERVENTIONAL", "NON_RANDOMIZED"), "Non-randomized")
        self.assertEqual(ctgov.design_label("INTERVENTIONAL", "NA"), "Single arm")
        self.assertEqual(ctgov.design_label("OBSERVATIONAL", None), "Observational")
        self.assertEqual(ctgov.design_label("EXPANDED_ACCESS", None), "Expanded access")
        self.assertIsNone(ctgov.design_label("INTERVENTIONAL", None))
        self.assertIsNone(ctgov.design_label(None, None))

    def test_masking_labels(self):
        self.assertEqual(ctgov.masking_label("NONE"), "Open label")
        self.assertEqual(ctgov.masking_label("DOUBLE"), "Blinded")
        self.assertIsNone(ctgov.masking_label(None))

    def test_read_from_a_registry_record(self):
        record = {"protocolSection": {
            "identificationModule": {"nctId": "NCT04510597", "briefTitle": "A Study Title"},
            "designModule": {"studyType": "INTERVENTIONAL", "phases": ["PHASE3"],
                             "designInfo": {"allocation": "RANDOMIZED", "maskingInfo": {"masking": "NONE"}}}}}
        found = ctgov._to_candidate(record, "City of Hope")
        self.assertEqual((found["phase"], found["study_design"], found["masking"]),
                         ("Phase 3", "Randomized", "Open label"))
        bare = ctgov._to_candidate({"protocolSection": {"identificationModule": {"nctId": "NCT04510597"}}}, "")
        self.assertEqual((bare["study_design"], bare["masking"]), (None, None))


if __name__ == "__main__":
    unittest.main()
