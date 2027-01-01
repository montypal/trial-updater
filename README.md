# Trial Updater

Built for **HackTheCure 2026** (December 27, 2026 – January 3, 2027). Working name; change `APP_NAME` to rename it everywhere.

Live site: https://web-production-4496014e.up.railway.app

**The problem.** Public registries like ClinicalTrials.gov often lag behind what is really happening at a cancer center, so nobody can be sure which trials are truly open and enrolling. The people who know are the physicians running them.

**What this does.** Trial Updater texts enrolled physicians one question: *"Do you have any new clinical trials open?"* They reply `1` or `2`. On a yes they send the trial's name, NCT number or a screenshot. The app matches it to its ClinicalTrials.gov record and shows the match back to the physician. Once they confirm, they can add a short note for other physicians. A person on our team checks the report, and then it is listed publicly:

> **Dr. Rivera** wants to let you know that **Study X** is open at **her cancer center**.
> *Note from Dr. Rivera: We need 5 more patients over 50 years old for this trial.*

**Who it is for.** Physicians first: the oncologist deciding where to send a patient, and the one whose trial needs patients. The list is public, so patients and community doctors see the same thing.

**The pilot.** Prostate, bladder and kidney (genitourinary) cancer trials at Southern California cancer centers. The same text conversation works anywhere a physician has a phone, so the plan is one page per region across North America.

## HackTheCure 2026

- **Track: Healthcare Access & Equity.** A trial can only help a patient who finds out it is open. The trial list is public and free, so a patient or a community doctor far from a large cancer center sees the same up-to-date list as the people working inside it.
- **Started during the event.** Hacking opened on December 27, 2026, and the first commit in this repository is from that day. Everything here was written this week; no code was carried over from an earlier project.
- **Open-source libraries we use:** [Flask](https://flask.palletsprojects.com/) (web pages), [Waitress](https://docs.pylonsproject.org/projects/waitress/) (web server), [Requests](https://requests.readthedocs.io/) (calls to outside services), [tzdata](https://pypi.org/project/tzdata/) (time zones) and, only for the optional screenshot feature, the [Anthropic Python SDK](https://github.com/anthropics/anthropic-sdk-python). Fonts come from Google Fonts. There is no other third-party code.
- **Outside services:** the public [ClinicalTrials.gov API](https://clinicaltrials.gov/data-api/api) for study records, Twilio for text messages, Railway for hosting.
- **Data from an earlier project (not code).** The team's adviser built TrialTree before this event. An optional button in the admin reads TrialTree's public list of trials that four cancer centers list as open, and keeps only each trial's NCT number and center. No TrialTree code is used, and every detail shown is looked up fresh on ClinicalTrials.gov. See [The starting list](#the-starting-list).
- **AI use** is described in [How AI is used](#how-ai-is-used) below.

## What works today

Checked on December 30, 2026.

| Part | Status |
|------|--------|
| Public trial list: grouped by cancer type and then by center, or newest first; search; filter by center; open a row for details | Working |
| A physician's note shown with their alert | Working |
| "How it works" page with an example conversation anyone can play | Working. It runs in the browser only, with made-up names. |
| About page | Working |
| Physician sign-up page | Working. A sign-up waits for the team's approval; nobody is texted before that. |
| Admin: approve or decline sign-ups, approve or turn down reported trials, enroll a physician by hand, manage alerts, review queue | Working |
| The whole text conversation, on the simulated phone | Working, against the real ClinicalTrials.gov |
| Matching a reply to its ClinicalTrials.gov record, including the site check | Working |
| Check-in schedule that slows down after each "no" | Working (covered by tests) |
| Starting list of trials from center lists (via TrialTree) | Working. Optional, labelled separately, removable in one click. |
| Real text messages through Twilio | Built, not switched on. Sending and receiving are tested with signed test requests, but no real text has been sent yet: the phone number needs a Twilio account and US carrier registration. |
| Automatic screenshot reading | Built, not yet tried with a real key. Until it is, screenshots wait for a person in the admin "Needs review" list. |

No physicians, trials or alerts are made up for show. An alert under a physician's name only appears when that physician confirms it and the team approves it. Entries from the starting list are real registered trials, marked as coming from a center's list and never shown under a physician's name. The one made-up thing is the example conversation on "How it works": it is labelled as an example, uses placeholder names ("Dr. Rivera", "EXAMPLE-1"), sends nothing to the server and never appears in the trial list.

**Dates are real too.** A physician's alert shows the time they confirmed it. A starting-list entry shows the date ClinicalTrials.gov last updated that study's record (marked "CT.gov"), because that is the only true date it has. We do not show the moment we imported it, and we do not spread imports out to look like activity.

## The steps

| # | Step | Who does it |
|---|------|-------------|
| 1 | Physician signs up on `/join`, or agrees in person and is entered by the team | The physician or a person, once |
| 2 | The team approves the sign-up | A person, once |
| 3 | The app texts "any new trials?" on a schedule | Automatic |
| 4 | The physician replies, confirms the match and can add a note | Automatic |
| 5 | The team checks the report; it is matched to ClinicalTrials.gov and listed | One click by a person |

Check-ins start frequent (every 2 days) because a new physician may have several trials to report. Each "no" or unanswered check-in stretches the gap: 2 → 4 → 7 → 14 → 30 days. Any reported trial resets it.

## The team's check

Two things wait for a person on the admin **To approve** tab:

- **Sign-ups.** Anyone can fill in the sign-up page, so nobody is texted until the team has approved them. An inbound text from a number that is not approved is ignored.
- **Reported trials.** After the physician confirms the match (and adds a note or skips it), the report is saved as waiting. The admin sees the study, the center, what the registry says and the note, and can approve it, edit the note or turn it down. On approval it goes on the site and the physician gets a text saying so.

A sign-up or report from a center outside the pilot area (Southern California) is flagged in red on that tab so it can be turned down. Setting `REQUIRE_APPROVAL=0` posts reports the moment the physician confirms; it is on by default.

## Cancer types

The front page groups trials under Bladder and urothelial, Kidney, Prostate, Testicular and germ cell, Adrenal and Penile cancer, then by center. The type is read from the conditions ClinicalTrials.gov lists for the study (`trialupdater/cancertypes.py`). Nothing is guessed: a study naming two of these cancers is listed under both, and one naming none goes under "Other or several cancer types".

## Filters

Besides cancer type and center, the front page can be narrowed by phase, study design (randomized, non-randomized, single arm, observational, expanded access), blinding (open label or blinded), the study's registry status, where the listing came from (a physician's text or a center's trial list) and whether it carries a physician's note. Phase, design, blinding and status are all read from the ClinicalTrials.gov record (`trialupdater/ctgov.py`); a study the registry gives no value for is simply left out when that filter is on. Entries saved before design and blinding were stored pick them up the next time "Check for new ones" runs on the Setup tab.

## The starting list

A brand-new alert list is empty until physicians start texting. To show what a filled list looks like, the admin **Setup** tab has an optional **Import from TrialTree** button.

- It reads TrialTree's public list and keeps two things per entry: the NCT number and the center.
- Every study is then looked up on ClinicalTrials.gov, exactly as a physician's reply is. Entries without an NCT number are left out. So are studies the registry says have ended.
- On the site these show the center in place of a physician's name and the note "No physician has confirmed it by text yet." In the newest-first view they sit under **From center trial lists**.
- When a physician reports the same study at the same center and the team approves it, their alert replaces the list entry.
- Pressing the button again (**Check for new ones**) adds new entries and refreshes the registry details of the ones already there.
- **Remove all list entries** on the same tab takes them back out. Alerts from physicians are not touched.

## What is in here

| Page | Address | For |
|------|---------|-----|
| Open trials | `/` | Everyone. Trials grouped by cancer type and center, or newest first. Click a row to open it. Updates live. Press `/` to search. |
| How it works | `/how-it-works` | Everyone. The steps, and an example phone conversation you can play, including the note and the team's check. |
| About | `/about` | Everyone. The problem, how this differs from a registry, the pilot area and where it goes next. |
| Physician sign-up | `/join` | Physicians. Name, center, mobile number and agreement. Waits for the team's approval. |
| Admin | `/admin` | The team: to approve, physicians, demo phone, alerts, review queue, setup checklist. Linked from the page footer. |

The **Live demo** tab in the admin is a simulated phone. It runs the real conversation against the real ClinicalTrials.gov and really saves what is reported, but sends no text to anyone. The report appears next to the phone with an Approve button, then as it looks on the site. "Presentation view" hides everything except the phone and that panel, for screen recording.

**Landing photo (optional).** If `static/hero.json` names a picture in `static/` along with its `alt` text (and optionally `credit`, `credit_url`, `width`, `height`), the front page shows it, with the credit line when one is given. Without that file the page has no photo.

## How AI is used

- **Built with Claude** (Claude Code wrote the code from our meeting notes; we directed and tested it).
- **Optional screenshot reading.** If an `ANTHROPIC_API_KEY` is set, a screenshot a physician texts in is read by Claude to pull out the NCT number or trial name, which is then matched like typed text. Without a key, screenshots wait in the admin "Needs review" list for a person.
- **Matching is not AI.** Study details always come straight from the ClinicalTrials.gov API. Nothing about a trial is generated or guessed, and nothing is posted until the physician confirms the match and a person on the team approves it.

## Run it on this computer

```powershell
python -m pip install -r requirements.txt
```

```powershell
python app.py
```

Then open http://localhost:5560. The admin password is the `ADMIN_PASSWORD` line in the `.env` file in this folder (copy `.env.example` to `.env` if there isn't one).

Run the tests:

```powershell
python -m unittest discover -s tests
```

## Put it online (GitHub + Railway)

1. Create an empty GitHub repository and push this folder to it.
2. In Railway: **New Project → Deploy from GitHub repo** and pick the repository.
3. On the service, open **Settings → Networking → Generate Domain** to get the public address.
4. **Attach a volume** to the service (any mount path, e.g. `/data`). The database lives there, so alerts survive redeploys. Without a volume everything resets on each deploy.
5. Under **Variables**, add `ADMIN_PASSWORD` (pick a strong one). Optional: `APP_NAME`.

## Turn on real text messages (Twilio)

Texts cost money and US carriers require registration before a number can text people, which can take several days. Until then the site and demo phone work fully.

1. Create a Twilio account, add a payment method, buy an SMS-capable number.
2. Register it for US messaging (A2P 10DLC for a local number, or toll-free verification for a toll-free number).
3. In Railway **Variables**, add `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_FROM_NUMBER` (like `+15551234567`).
4. In Twilio, open the number and set **A message comes in** to **Webhook, HTTP POST**: `https://YOUR-SITE/webhooks/twilio/sms`. The exact address is shown on the admin **Setup** tab.

Once connected, enrolled physicians get their check-ins automatically on weekdays 9am–5pm Pacific, and the **Text now** button sends one immediately.

## Privacy and safety choices

- Phone numbers are stored privately and never appear on the public site or its data feed.
- A physician must be marked as having agreed before any message can be sent, and a sign-up from the public page must be approved by the team first.
- A reported trial and its note are checked by a person before they appear. The team can edit or remove a note.
- The sign-up page is rate limited and has a hidden box that catches bots. It gives the same answer whether or not a number is already enrolled, so it cannot be used to test whose number is here.
- Replying STOP ends texts; the app will not message that number again unless they text START.
- Incoming webhooks are checked against Twilio's signature, so nobody can fake a physician's reply.
- The admin area needs a password; without `ADMIN_PASSWORD` set it stays locked.

## Code map

| File | What it does |
|------|--------------|
| `app.py` | Web pages, admin API, Twilio webhooks |
| `trialupdater/engine.py` | The text conversation and the check-in schedule |
| `trialupdater/ctgov.py` | ClinicalTrials.gov lookups and matching |
| `trialupdater/messaging.py` | Sending texts through Twilio, webhook signature check |
| `trialupdater/institutions.py` | Cancer centers, how the registry spells them, and the pilot area |
| `trialupdater/cancertypes.py` | Sorting a study into the cancer types the front page is grouped by |
| `trialupdater/centerlists.py` | The optional starting list read from TrialTree |
| `trialupdater/vision.py` | Optional screenshot reading |
| `trialupdater/db.py` | SQLite storage |
| `trialupdater/worker.py` | Background threads (incoming messages, scheduler) |
| `templates/`, `static/` | The pages, styles and browser scripts |
| `tests/test_engine.py` | Conversation tests (run offline) |
| `tests/test_centerlists.py` | Starting-list tests (run offline) |
| `tests/test_site.py` | Sign-up page, cancer types and pilot-area tests (run offline) |
