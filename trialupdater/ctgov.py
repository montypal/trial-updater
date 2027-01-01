"""Look studies up on ClinicalTrials.gov (API v2) and match a physician's words to one.

Everything shown about a study comes from the registry record itself; nothing
is filled in from memory.
"""
import re

import requests

from . import institutions

API = "https://clinicaltrials.gov/api/v2/studies"
FIELDS = ",".join([
    "NCTId", "BriefTitle", "Acronym", "OverallStatus", "Phase", "Condition",
    "LeadSponsorName", "OrgStudyId", "LocationFacility", "LocationStatus",
    "LocationCity", "LocationState", "LastUpdatePostDate",
    "StudyType", "DesignAllocation", "DesignMasking",
])
TIMEOUT = 12
HEADERS = {"User-Agent": "trial-updater/1.0", "Accept": "application/json"}

NCT_RE = re.compile(r"\bNCT\s*-?\s*(\d{8})\b", re.IGNORECASE)

STATUS_LABELS = {
    "RECRUITING": "Recruiting",
    "NOT_YET_RECRUITING": "Not yet recruiting",
    "ENROLLING_BY_INVITATION": "Enrolling by invitation",
    "ACTIVE_NOT_RECRUITING": "Active, not recruiting",
    "COMPLETED": "Completed",
    "SUSPENDED": "Suspended",
    "TERMINATED": "Terminated",
    "WITHDRAWN": "Withdrawn",
    "AVAILABLE": "Available",
    "NO_LONGER_AVAILABLE": "No longer available",
    "TEMPORARILY_NOT_AVAILABLE": "Temporarily not available",
    "APPROVED_FOR_MARKETING": "Approved for marketing",
    "WITHHELD": "Withheld",
    "UNKNOWN": "Unknown status",
}

# Words that carry no information about which trial is meant.
FILLER = {
    "a", "an", "the", "is", "it", "its", "it's", "we", "i", "our", "my", "have", "has", "just",
    "opened", "open", "opening", "new", "trial", "trials", "study", "studies", "called", "named",
    "name", "for", "of", "and", "at", "in", "on", "to", "with", "yes", "yep", "yeah", "one",
    "this", "that", "here", "there", "now", "enrolling", "recruiting", "clinical", "protocol",
    "phase", "please", "thanks", "thank", "you", "hi", "hello", "also", "another", "got", "are",
}


class LookupError_(Exception):
    """ClinicalTrials.gov could not be reached or answered with an error."""


def find_nct(text):
    match = NCT_RE.search(text or "")
    return f"NCT{match.group(1)}" if match else None


def status_label(code):
    if not code:
        return None
    return STATUS_LABELS.get(code, code.replace("_", " ").capitalize())


def phase_label(phases):
    if not phases:
        return None
    names = []
    for phase in phases:
        if phase == "NA":
            return "Not applicable"
        if phase == "EARLY_PHASE1":
            names.append("Early Phase 1")
        elif phase.startswith("PHASE"):
            names.append(phase.replace("PHASE", ""))
    if not names:
        return None
    if names == ["Early Phase 1"]:
        return "Early Phase 1"
    return "Phase " + "/".join(names)


def design_label(study_type, allocation):
    """How the study is set up, in the registry's own terms: randomized, single arm and so on."""
    if study_type == "OBSERVATIONAL":
        return "Observational"
    if study_type == "EXPANDED_ACCESS":
        return "Expanded access"
    if study_type != "INTERVENTIONAL":
        return None
    return {"RANDOMIZED": "Randomized", "NON_RANDOMIZED": "Non-randomized",
            "NA": "Single arm"}.get(allocation)      # the registry's "N/A" means one group


def masking_label(masking):
    """Open label, or blinded (the registry calls it masking). None when it is not given."""
    if not masking:
        return None
    return "Open label" if masking == "NONE" else "Blinded"


def _site_check(locations, institution):
    """Does the registry list this center as a site, and with what status?"""
    aliases = institutions.aliases_for(institution)
    if not aliases:
        return None, None            # unknown center: do not guess
    for location in locations or []:
        if institutions.facility_matches(location.get("facility", ""), aliases):
            return True, status_label(location.get("status"))
    return False, None


def _to_candidate(study, institution):
    section = study.get("protocolSection", {})
    ident = section.get("identificationModule", {})
    locations = section.get("contactsLocationsModule", {}).get("locations", [])
    site_listed, site_status = _site_check(locations, institution)
    design = section.get("designModule", {})
    design_info = design.get("designInfo", {})
    return {
        "nct_id": ident.get("nctId"),
        "title": ident.get("briefTitle") or "",
        "acronym": ident.get("acronym"),
        "org_study_id": ident.get("orgStudyIdInfo", {}).get("id"),
        "phase": phase_label(design.get("phases")),
        "study_design": design_label(design.get("studyType"), design_info.get("allocation")),
        "masking": masking_label(design_info.get("maskingInfo", {}).get("masking")),
        "conditions": section.get("conditionsModule", {}).get("conditions", [])[:4],
        "sponsor": section.get("sponsorCollaboratorsModule", {}).get("leadSponsor", {}).get("name"),
        "ctgov_status": status_label(section.get("statusModule", {}).get("overallStatus")),
        "registry_updated": section.get("statusModule", {}).get("lastUpdatePostDateStruct", {}).get("date"),
        "site_listed": site_listed,
        "site_status": site_status,
    }


def _get(url, params):
    try:
        response = requests.get(url, params=params, headers=HEADERS, timeout=TIMEOUT)
    except requests.RequestException as exc:
        raise LookupError_(str(exc)) from exc
    if response.status_code == 404:
        return None
    if response.status_code == 400:
        return {"studies": []}       # the registry rejected the search text
    if response.status_code != 200:
        raise LookupError_(f"ClinicalTrials.gov answered {response.status_code}")
    return response.json()


def get_study(nct_id, institution=""):
    data = _get(f"{API}/{nct_id}", {"fields": FIELDS})
    if not data or "protocolSection" not in data:
        return None                  # not found, or a number the registry rejects outright
    candidate = _to_candidate(data, institution)
    return candidate if candidate["nct_id"] else None


def get_study_at(nct_id, centers):
    """One registry lookup, checked against several centers: {center: candidate}, or None."""
    data = _get(f"{API}/{nct_id}", {"fields": FIELDS})
    if not data or "protocolSection" not in data:
        return None
    found = {center: _to_candidate(data, center) for center in centers}
    return found if all(c["nct_id"] for c in found.values()) else None


def _search(params, institution):
    params = dict(params)
    params.update({"pageSize": 5, "fields": FIELDS})
    data = _get(API, params) or {}
    return [_to_candidate(study, institution) for study in data.get("studies", [])]


def core_phrase(text):
    """Strip chatty filler: 'Yes, we just opened the PROBE trial' -> 'PROBE'."""
    words = re.findall(r"[A-Za-z0-9][A-Za-z0-9\-/.]*", text or "")
    kept = [w.strip(".-/") for w in words if w.lower().strip(".-/") not in FILLER]
    return " ".join(w for w in kept if w)


def _distinct_tokens(phrase):
    """Tokens that look like a trial nickname or protocol number (PROBE, S1931, MK-6482-011)."""
    tokens = []
    for word in phrase.split():
        has_digit = any(c.isdigit() for c in word)
        shouty = word.isupper() and len(word) >= 3
        if (has_digit and len(word) >= 3) or shouty or ("-" in word and len(word) >= 5):
            tokens.append(word)
    return tokens


def _score(candidate, phrase, tokens):
    """Higher is better. Exact nickname or protocol-number hits beat loose word overlap."""
    score = 0
    acronym = institutions.normalize(candidate.get("acronym") or "")
    org_id = institutions.normalize(candidate.get("org_study_id") or "")
    title = institutions.normalize(candidate.get("title") or "")
    wanted = institutions.normalize(phrase)
    for token in tokens + [phrase]:
        norm = institutions.normalize(token)
        if not norm:
            continue
        if acronym and norm == acronym:
            score += 50
        if org_id and (norm == org_id or org_id.endswith(norm) or norm.endswith(org_id)):
            score += 40
    words = [w for w in wanted.split() if len(w) > 2]
    if words:
        hits = sum(1 for w in words if f" {w} " in f" {title} " or w == acronym)
        score += int(20 * hits / len(words))
    if candidate.get("site_listed"):
        score += 15
    if candidate.get("ctgov_status") in ("Recruiting", "Not yet recruiting"):
        score += 5
    return score


def match(text, institution="", max_results=3):
    """Find the registry studies a physician most likely means.

    Returns (candidates, exact). `exact` is True when they gave an NCT number.
    Raises LookupError_ if the registry cannot be reached.
    """
    nct_id = find_nct(text)
    if nct_id:
        study = get_study(nct_id, institution)
        return ([study] if study else []), True

    phrase = core_phrase(text)
    if len(phrase) < 2:
        return [], False
    tokens = _distinct_tokens(phrase)
    location = institutions.location_query(institution) if institution else None

    # Narrow, high-precision searches first; widen only while we have too few.
    plans = []
    for with_location in ([True, False] if location else [False]):
        base = {"query.locn": location} if with_location else {}
        for token in tokens[:2]:
            plans.append({**base, "query.id": token})
        plans.append({**base, "query.id": phrase})
        plans.append({**base, "query.titles": phrase})
        plans.append({**base, "query.term": phrase})

    found = {}
    calls = 0
    for params in plans:
        if calls >= 9 or len(found) >= 6:
            break
        calls += 1
        for candidate in _search(params, institution):
            if candidate["nct_id"] and candidate["nct_id"] not in found:
                found[candidate["nct_id"]] = candidate
        # Stop early once a search at this center produced a strong, clear hit.
        if found and "query.locn" in params:
            best = max(_score(c, phrase, tokens) for c in found.values())
            if best >= 50:
                break

    ranked = sorted(found.values(), key=lambda c: _score(c, phrase, tokens), reverse=True)
    return ranked[:max_results], False
