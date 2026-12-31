"""Cancer centers we know how to recognise in ClinicalTrials.gov site lists.

ClinicalTrials.gov writes facility names many different ways ("UC San Diego
( Site 0050)", "University of California San Diego Moores Cancer Center").
Each center below lists the spellings we accept as that center. A center that
is not in this list still works; we just skip the "is this site listed?" check
for it rather than guess.
"""
import re

KNOWN = {
    "City of Hope": ["city of hope"],
    "UC San Diego": [
        "uc san diego", "ucsd", "university of california san diego", "moores cancer center",
        "uc san diego health",
    ],
    "UCLA": [
        "ucla", "university of california los angeles", "jonsson comprehensive cancer center",
    ],
    "USC": [
        "usc", "university of southern california", "norris comprehensive cancer center",
        "keck medicine", "keck medical center", "keck school of medicine", "usc norris",
    ],
    "UC Irvine": [
        "uc irvine", "uci", "university of california irvine", "chao family comprehensive cancer center",
    ],
    "Cedars-Sinai": ["cedars sinai"],
    "Loma Linda University": ["loma linda"],
    "Scripps": ["scripps"],
    "Hoag": ["hoag"],
    "Stanford": ["stanford"],
    "UCSF": ["ucsf", "university of california san francisco"],
    "UC Davis": ["uc davis", "university of california davis"],
}


# The pilot covers Southern California. Centers outside it are recognised (so the
# registry check still works) but are flagged for the team before anything posts.
PILOT_REGION = "Southern California"
PILOT_CENTERS = [
    "City of Hope", "UC San Diego", "UCLA", "USC", "UC Irvine", "Cedars-Sinai",
    "Loma Linda University", "Scripps", "Hoag",
]


def in_pilot_region(name):
    """True if this center is one of the pilot's Southern California centers."""
    return canonical(name) in PILOT_CENTERS


def normalize(text):
    """Lowercase, drop punctuation, squeeze spaces: 'Cedars-Sinai, LA' -> 'cedars sinai la'."""
    text = (text or "").lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def names():
    return list(KNOWN.keys())


def canonical(name):
    """Return the known center this name refers to, or None."""
    wanted = normalize(name)
    if not wanted:
        return None
    for center, aliases in KNOWN.items():
        if wanted == normalize(center) or wanted in aliases:
            return center
    return None


def aliases_for(name):
    center = canonical(name)
    return KNOWN[center] if center else None


def facility_matches(facility, aliases):
    """True if a ClinicalTrials.gov facility name is one of this center's spellings."""
    haystack = f" {normalize(facility)} "
    return any(f" {alias} " in haystack for alias in aliases)


def location_query(name):
    """Search text for ClinicalTrials.gov's location filter."""
    aliases = aliases_for(name)
    if not aliases:
        return f'"{name.strip()}"'
    return " OR ".join(f'"{alias}"' for alias in aliases)
