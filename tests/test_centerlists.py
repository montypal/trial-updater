"""Tests for the optional starting list (center trial lists read from TrialTree).

Nothing here goes online: TrialTree's answer and ClinicalTrials.gov are both faked.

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

from trialupdater import centerlists, db, engine  # noqa: E402

TREE = {
    "trials": [
        {"nctId": "NCT04510597", "locations": [
            {"locationName": "City of Hope", "piName": "Someone", "status": "RECRUITING"},
            {"locationName": "UC San Diego Health", "piName": "Someone", "status": "RECRUITING"},
            {"locationName": "USC Norris", "piName": "Someone", "status": "CLOSED"},
        ]},
        {"nctId": None, "locations": [{"locationName": "City of Hope", "status": "RECRUITING"}]},
        {"nctId": "NCT07037004", "locations": [
            {"locationName": "A Center Nobody Knows", "status": "RECRUITING"},
            {"locationName": "USC Norris", "status": "RECRUITING"},
        ]},
        "not a trial",
    ],
}


def candidate(nct_id):
    return {"nct_id": nct_id, "title": "A Study Title", "acronym": "PROBE", "phase": "Phase 3",
            "conditions": ["Kidney Cancer"], "sponsor": "A Sponsor", "ctgov_status": "Recruiting",
            "site_listed": True, "site_status": "Recruiting"}


class CenterListTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        db.init()

    def setUp(self):
        for table in ("messages", "alerts", "reviews", "physicians"):
            db.execute(f"DELETE FROM {table}")

    def test_reads_only_nct_and_center(self):
        pairs, skipped = centerlists.read_pairs(TREE)
        self.assertEqual(pairs, {"NCT04510597": ["City of Hope", "UC San Diego"],
                                 "NCT07037004": ["USC"]})
        self.assertEqual(skipped, {"no_nct": 1, "unknown_center": 1})

    def test_garbage_is_ignored(self):
        self.assertEqual(centerlists.read_pairs("nonsense")[0], {})
        self.assertEqual(centerlists.read_pairs({"trials": "nope"})[0], {})

    def test_entry_has_no_physician_and_is_labelled(self):
        self.assertTrue(centerlists.add_entry(candidate("NCT04510597"), "City of Hope"))
        self.assertFalse(centerlists.add_entry(candidate("NCT04510597"), "City of Hope"))  # no doubles
        row = db.one("SELECT * FROM alerts")
        self.assertIsNone(row["physician_id"])
        self.assertEqual(row["source"], "center_list")
        self.assertNotIn("Dr.", row["physician_display"])
        self.assertEqual(centerlists.count(), 1)

    def test_importing_again_refreshes_registry_details(self):
        centerlists.add_entry(candidate("NCT04510597"), "City of Hope")
        newer = dict(candidate("NCT04510597"), ctgov_status="Active, not recruiting",
                     registry_updated="2026-10-08", study_design="Randomized", masking="Open label")
        self.assertFalse(centerlists.add_entry(newer, "City of Hope"))
        row = db.one("SELECT * FROM alerts")
        self.assertEqual(row["ctgov_status"], "Active, not recruiting")
        self.assertEqual(row["registry_updated"], "2026-10-08")
        self.assertEqual(row["study_design"], "Randomized")
        self.assertEqual(row["masking"], "Open label")

    def test_physician_alert_replaces_list_entry_and_sorts_first(self):
        centerlists.add_entry(candidate("NCT04510597"), "City of Hope")
        centerlists.add_entry(candidate("NCT07037004"), "City of Hope")
        now = db.now_iso()
        pid = db.execute(
            "INSERT INTO physicians (first_name, last_name, institution, phone, consent_at, "
            "consent_method, created_at) VALUES (?,?,?,?,?,?,?)",
            ("Test", "Physician", "City of Hope", "+15555550101", now, "verbal", now))
        alert_id, _ = engine.post_alert(db.get_physician(pid), candidate("NCT04510597"), "text", "sim")
        # Until the team approves it, the list entry is what the public sees.
        self.assertEqual([a["source"] for a in db.list_public_alerts()], ["center_list", "center_list"])
        self.assertTrue(engine.review_alert(alert_id, True)[0])
        public = db.list_public_alerts()
        self.assertEqual([(a["nct_id"], a["source"]) for a in public],
                         [("NCT04510597", "text"), ("NCT07037004", "center_list")])
        # and the list does not bring back what a physician already confirmed
        self.assertFalse(centerlists.add_entry(candidate("NCT04510597"), "City of Hope"))

    def test_remove_all_leaves_physician_alerts(self):
        centerlists.add_entry(candidate("NCT07037004"), "USC")
        now = db.now_iso()
        pid = db.execute(
            "INSERT INTO physicians (first_name, last_name, institution, phone, consent_at, "
            "consent_method, created_at) VALUES (?,?,?,?,?,?,?)",
            ("Test", "Physician", "City of Hope", "+15555550102", now, "verbal", now))
        engine.post_alert(db.get_physician(pid), candidate("NCT04510597"), "text", "sim", approved=True)
        self.assertEqual(centerlists.remove_all(), 1)
        self.assertEqual([a["source"] for a in db.list_public_alerts()], ["text"])


if __name__ == "__main__":
    unittest.main()
