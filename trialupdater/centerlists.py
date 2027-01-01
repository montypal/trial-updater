"""A starting list: trials that cancer centers list as open, as collected by TrialTree.

TrialTree is a separate, earlier project. Nothing of its code is used here. An
admin can press a button to read its public list, and from each entry we keep
only two things: the NCT number and the center. Every study detail shown on
the site is then looked up fresh on ClinicalTrials.gov, the same way a
physician's text is.

These entries are stored without a physician and are labelled on the site as
coming from a list. They never say a physician reported them. When a physician
later confirms the same study at the same center, their alert replaces the
list entry (see engine.post_alert).
"""
import logging
import threading
import time

import requests

from . import config, ctgov, db, institutions

log = logging.getLogger("trialupdater.centerlists")

SOURCE = "center_list"
SENDER = "Center trial list"
MAX_TRIALS = 2000
# If the registry says a study is over, a list alone is not enough to call it open.
ENDED = {"Completed", "Terminated", "Withdrawn", "No longer available"}

_lock = threading.Lock()
_state = {"running": False, "total": 0, "done": 0, "added": 0, "already": 0, "no_nct": 0,
          "not_in_registry": 0, "ended": 0, "unknown_center": 0, "error": "", "finished_at": None}


def count():
    row = db.one("SELECT COUNT(*) AS n FROM alerts WHERE physician_id IS NULL AND source = ?",
                 (SOURCE,))
    return row["n"]


def status():
    with _lock:
        snapshot = dict(_state)
    snapshot["count"] = count()
    return snapshot


def remove_all():
    return db.execute_rowcount(
        "DELETE FROM alerts WHERE physician_id IS NULL AND source = ?", (SOURCE,))


def start():
    """Begin an import on its own thread. False if one is already running."""
    with _lock:
        if _state["running"]:
            return False
        _state.update(running=True, total=0, done=0, added=0, already=0, no_nct=0,
                      not_in_registry=0, ended=0, unknown_center=0, error="", finished_at=None)
    threading.Thread(target=_run, name="center-list-import", daemon=True).start()
    return True


def _bump(**changes):
    with _lock:
        for key, amount in changes.items():
            _state[key] += amount


def read_pairs(data):
    """Pick (NCT number, center) pairs out of TrialTree's list. Returns (pairs, counts)."""
    pairs, no_nct, unknown_center = {}, 0, 0
    trials = data.get("trials") if isinstance(data, dict) else None
    for trial in (trials or [])[:MAX_TRIALS]:
        if not isinstance(trial, dict):
            continue
        nct_id = ctgov.find_nct(str(trial.get("nctId") or ""))
        if not nct_id:
            no_nct += 1              # no registry record to check it against: leave it out
            continue
        for location in trial.get("locations") or []:
            if not isinstance(location, dict) or location.get("status") != "RECRUITING":
                continue
            center = institutions.canonical(str(location.get("locationName") or ""))
            if not center:
                unknown_center += 1
                continue
            pairs.setdefault(nct_id, [])
            if center not in pairs[nct_id]:
                pairs[nct_id].append(center)
    return pairs, {"no_nct": no_nct, "unknown_center": unknown_center}


def add_entry(candidate, center):
    """Store one list entry, or refresh its registry details. Returns True if it is new."""
    confirmed = db.one("SELECT id FROM alerts WHERE physician_id IS NOT NULL AND nct_id = ? "
                       "AND institution = ? AND status = 'approved'", (candidate["nct_id"], center))
    if confirmed:
        return False                 # a physician already told us about this one
    site_listed = candidate.get("site_listed")
    details = (candidate.get("title") or candidate["nct_id"], candidate.get("acronym"),
               candidate.get("phase"), "; ".join(candidate.get("conditions") or []),
               candidate.get("sponsor"), candidate.get("ctgov_status"),
               None if site_listed is None else int(bool(site_listed)),
               candidate.get("site_status"), candidate.get("registry_updated"),
               candidate.get("study_design"), candidate.get("masking"))
    refreshed = db.execute_rowcount(
        """UPDATE alerts SET title = ?, acronym = ?, phase = ?, conditions = ?, sponsor = ?,
               ctgov_status = ?, site_listed = ?, site_status = ?, registry_updated = ?,
               study_design = ?, masking = ?
           WHERE physician_id IS NULL AND nct_id = ? AND institution = ?""",
        (*details, candidate["nct_id"], center))
    if refreshed:
        return False                 # already on the list: its registry details are now current
    db.execute(
        """INSERT INTO alerts (physician_id, title, acronym, phase, conditions, sponsor,
               ctgov_status, site_listed, site_status, registry_updated, study_design, masking,
               nct_id, institution, physician_display, source, channel, created_at, status)
           VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'import', ?, 'approved')""",
        (*details, candidate["nct_id"], center, SENDER, SOURCE, db.now_iso()))
    return True


def _run():
    try:
        response = requests.get(config.TRIALTREE_URL, timeout=30,
                                headers={"User-Agent": "trial-updater/1.0",
                                         "Accept": "application/json"})
        if response.status_code != 200:
            raise RuntimeError(f"TrialTree answered {response.status_code}")
        pairs, skipped = read_pairs(response.json())
        with _lock:
            _state.update(total=len(pairs), **skipped)
        for nct_id, centers in pairs.items():
            try:
                found = ctgov.get_study_at(nct_id, centers)
            except ctgov.LookupError_:
                time.sleep(2)        # the registry hiccuped: one more try, then move on
                found = ctgov.get_study_at(nct_id, centers)
            if not found:
                _bump(not_in_registry=1, done=1)
                continue
            for center, candidate in found.items():
                if candidate.get("ctgov_status") in ENDED:
                    _bump(ended=1)
                elif add_entry(candidate, center):
                    _bump(added=1)
                else:
                    _bump(already=1)
            _bump(done=1)
            time.sleep(0.15)         # be polite to ClinicalTrials.gov
    except Exception as exc:         # report it on the Setup tab instead of dying quietly
        log.exception("The center-list import failed")
        with _lock:
            _state["error"] = str(exc)[:200] or "The import failed."
    finally:
        with _lock:
            _state["running"] = False
            _state["finished_at"] = db.now_iso()
