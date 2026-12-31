"""Sort a study into the cancer types the front page is grouped by.

The grouping is read from the conditions ClinicalTrials.gov lists for the
study. Nothing is guessed: a study whose conditions name none of these cancers
goes under "Other or several cancer types". A study that names two of them
(for example prostate and kidney) is listed under both.
"""
import re

OTHER = "Other or several cancer types"

# In the order the front page shows them. Each entry: (name, phrases that mean it).
TYPES = [
    ("Bladder and urothelial cancer", [
        "bladder", "urothelial", "nmibc", "ureter", "transitional cell",
    ]),
    ("Kidney cancer", [
        "renal cell", "kidney", "rcc", "ccrcc", "renal cancer", "renal neoplasm", "renal carcinoma",
    ]),
    ("Prostate cancer", [
        "prostate", "prostatic", "crpc", "mcrpc", "mcspc", "mhspc",
    ]),
    ("Testicular and germ cell cancer", [
        "testicular", "testis", "germ cell", "seminoma",
    ]),
    ("Adrenal cancer", [
        "adrenal", "adrenocortical", "pheochromocytoma",
    ]),
    ("Penile cancer", [
        "penile", "penis",
    ]),
]

# Used only when the conditions say nothing: the title has to name the cancer outright.
TITLE_PHRASES = {
    "Bladder and urothelial cancer": ["bladder cancer", "urothelial"],
    "Kidney cancer": ["kidney cancer", "renal cell"],
    "Prostate cancer": ["prostate cancer"],
    "Testicular and germ cell cancer": ["testicular cancer", "germ cell tumor"],
}


def names():
    return [name for name, _ in TYPES] + [OTHER]


def _words(text):
    return " " + re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip() + " "


def classify(conditions, title=""):
    """Return the cancer types a study belongs under, in display order. Never empty."""
    haystack = _words(conditions)
    found = [name for name, phrases in TYPES
             if any(f" {phrase} " in haystack or f" {phrase}s " in haystack for phrase in phrases)]
    if not found:
        words = _words(title)
        found = [name for name, _ in TYPES
                 if any(f" {phrase} " in words for phrase in TITLE_PHRASES.get(name, []))]
    return found or [OTHER]
