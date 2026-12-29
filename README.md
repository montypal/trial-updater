# Trial Updater

Built for **HackTheCure 2026** (December 27, 2026 – January 3, 2027). Working name; change `APP_NAME` to rename it everywhere.

Live site: https://web-production-4496014e.up.railway.app

**The problem.** Public registries like ClinicalTrials.gov often lag behind what is really happening at a cancer center, so nobody can be sure which trials are truly open and enrolling. The people who know are the physicians running them.

**What this does.** Trial Updater texts enrolled physicians one question: *"Do you have any new clinical trials open?"* They reply `1` or `2`. On a yes they send the trial's name, NCT number or a screenshot. The app matches it to its ClinicalTrials.gov record, shows the match back to the physician, and once they confirm, posts a public alert:

> **Dr. Rivera** wants to let you know that **Study X** is open at **her cancer center**.

## HackTheCure 2026

- **Track: Healthcare Access & Equity.** A trial can only help a patient who finds out it is open. The alert feed is public and free, so a patient or a community doctor far from a large cancer center sees the same up-to-date list as the people working inside it.
- **Started during the event.** Hacking opened on December 27, 2026, and the first commit in this repository is from that day. Everything here was written this week; no code was carried over from an earlier project.
- **Open-source libraries we use:** [Flask](https://flask.palletsprojects.com/) (web pages), [Waitress](https://docs.pylonsproject.org/projects/waitress/) (web server), [Requests](https://requests.readthedocs.io/) (calls to outside services), [tzdata](https://pypi.org/project/tzdata/) (time zones) and, only for the optional screenshot feature, the [Anthropic Python SDK](https://github.com/anthropics/anthropic-sdk-python). Fonts come from Google Fonts. There is no other third-party code.
- **Outside services:** the public [ClinicalTrials.gov API](https://clinicaltrials.gov/data-api/api) for study records, Twilio for text messages, Railway for hosting.
- **Data from an earlier project (not code).** The team's adviser built TrialTree before this event. An optional button in the admin reads TrialTree's public list of trials that four cancer centers list as open, and keeps only each trial's NCT number and center. No TrialTree code is used, and every detail shown is looked up fresh on ClinicalTrials.gov. See [The starting list](#the-starting-list).
- **AI use** is described in [How AI is used](#how-ai-is-used) below.

## What works today

Checked on December 28, 2026.

| Part | Status |
|------|--------|
| Public alert list (search, filter by center, open a row for details) and "How it works" page | Working |
| Example conversation anyone can play on "How it works" | Working. It runs in the browser only, with made-up names. |
| Admin: enroll a physician (with consent), manage alerts, review queue | Working |
| The whole text conversation, on the simulated phone | Working, against the real ClinicalTrials.gov |
| Matching a reply to its ClinicalTrials.gov record, including the site check | Working |
| Check-in schedule that slows down after each "no" | Working (covered by tests) |
| Starting list of trials from center lists (via TrialTree) | Working. Optional, labelled separately, removable in one click. |
| Real text messages through Twilio | Built, not switched on. Sending and receiving are tested with signed test requests, but no real text has been sent yet: the phone number needs a Twilio account and US carrier registration. |
| Automatic screenshot reading | Built, not yet tried with a real key. Until it is, screenshots wait for a person in the admin "Needs review" list. |

No physicians, trials or alerts are made up for show. An alert under a physician's name only appears when that physician confirms it. Entries from the starting list are real registered trials, shown under their own heading and never under a physician's name. The one made-up thing is the example conversation on "How it works": it is labelled as an example, uses placeholder names ("Dr. Rivera", "EXAMPLE-1"), sends nothing to the server and never appears in the alert list.

## The five steps

| # | Step | Who does it |
|---|------|-------------|
| 1 | Physician agrees to take part (verbal or email) | A person, once |
| 2 | Their mobile number is entered in the admin page | A person, once |
| 3 | The app texts "any new trials?" on a schedule | Automatic |
| 4 | The physician replies; the app reads the reply | Automatic |
| 5 | Reply is matched to ClinicalTrials.gov and published | Automatic |

Check-ins start frequent (every 2 days) because a new physician may have several trials to report. Each "no" or unanswered check-in stretches the gap: 2 → 4 → 7 → 14 → 30 days. Any reported trial resets it.

## The starting list

A brand-new alert list is empty until physicians start texting. To show what a filled list looks like, the admin **Setup** tab has an optional **Import from TrialTree** button.

- It reads TrialTree's public list and keeps two things per entry: the NCT number and the center.
- Every study is then looked up on ClinicalTrials.gov, exactly as a physician's reply is. Entries without an NCT number are left out. So are studies the registry says have ended.
- On the site these sit under **From center trial lists**, with the center in place of a physician's name and the note "No physician has confirmed it by text yet."
- When a physician confirms the same study at the same center by text, their alert replaces the list entry.
- **Remove all list entries** on the same tab takes them back out. Alerts from physicians are not touched.

## What is in here

| Page | Address | For |
|------|---------|-----|
| Alert list | `/` | Everyone. Laid out like an inbox: one row per alert, click a row to open it. Updates live as alerts arrive. Press `/` to search. |
| How it works | `/how-it-works` | Everyone. The five steps, and an example phone conversation you can play that shows how check-ins slow down after each "no". |
| Admin | `/admin` | The team: enroll physicians, demo phone, alerts, review queue, setup checklist. |

The **Live demo** tab in the admin is a simulated phone. It runs the real conversation against the real ClinicalTrials.gov and really posts alerts, but sends no text to anyone. "Presentation view" hides everything except the phone and the live feed, for screen recording.

## How AI is used

- **Built with Claude** (Claude Code wrote the code from our meeting notes; we directed and tested it).
- **Optional screenshot reading.** If an `ANTHROPIC_API_KEY` is set, a screenshot a physician texts in is read by Claude to pull out the NCT number or trial name, which is then matched like typed text. Without a key, screenshots wait in the admin "Needs review" list for a person.
- **Matching is not AI.** Study details always come straight from the ClinicalTrials.gov API. Nothing about a trial is generated or guessed, and nothing is posted until the physician confirms the match.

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
- A physician must be marked as having agreed before any message can be sent.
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
| `trialupdater/institutions.py` | Cancer centers and how the registry spells them |
| `trialupdater/centerlists.py` | The optional starting list read from TrialTree |
| `trialupdater/vision.py` | Optional screenshot reading |
| `trialupdater/db.py` | SQLite storage |
| `trialupdater/worker.py` | Background threads (incoming messages, scheduler) |
| `templates/`, `static/` | The pages, styles and browser scripts |
| `tests/test_engine.py` | Conversation tests (run offline) |
| `tests/test_centerlists.py` | Starting-list tests (run offline) |
