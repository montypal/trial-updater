/* The playable example phone on "How it works".
   It runs in the browser only: nothing is sent to the server, nothing is posted
   to the real list, and every name in it is made up. The wording and the
   check-in schedule copy the real conversation in trialupdater/engine.py. */
(function () {
  "use strict";
  var phone = document.getElementById("try-phone");
  if (!phone || !window.TU) return;
  var el = TU.el;
  var app = phone.getAttribute("data-app-name") || "Trial Updater";
  var thread = document.getElementById("try-thread");
  var replies = document.getElementById("try-replies");
  var feed = document.getElementById("try-feed");
  var feedEmpty = document.getElementById("try-feed-empty");
  var track = document.getElementById("try-cadence");
  var cadenceNote = document.getElementById("try-cadence-note");
  var reduceMotion = !!(window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches);

  var NAME = "Dr. Rivera";
  var PLACE = "Example Cancer Center";
  var STUDY = "EXAMPLE-1";
  var NCT = "NCT########";
  var LABEL = STUDY + " (" + NCT + ")";
  var ASK = "Reply 1 for YES or 2 for NO.";
  var STEPS = [2, 4, 7, 14, 30];                        // days between check-ins
  var WHEN = ["in 2 days", "in 4 days", "in a week", "in 2 weeks", "in about a month"];
  var GAP = ["2 days", "4 days", "a week", "2 weeks", "a month"];

  var state, step, reported, posted, timer, run = 0;

  function bubble(kind, text) {
    var node = el("p", { class: "bubble " + kind + " is-fresh", text: text });
    thread.appendChild(node);
    thread.scrollTop = thread.scrollHeight;
    return node;
  }

  function note(text) {
    thread.appendChild(el("p", { class: "bubble-note", text: text }));
    thread.scrollTop = thread.scrollHeight;
  }

  function setChoices(choices) {
    replies.textContent = "";
    choices.forEach(function (choice) {
      replies.appendChild(el("button", {
        type: "button", class: "chip-btn" + (choice.quiet ? " chip-quiet" : ""), text: choice.label,
        onclick: function () { choice.run(); }
      }));
    });
  }

  /* The system "types" for a moment, then answers and offers the next replies. */
  function answer(text, next) {
    var mine = run;
    setChoices([]);
    var dots = el("p", { class: "typing", "aria-hidden": "true" }, el("i"), el("i"), el("i"));
    if (!reduceMotion) {
      thread.appendChild(dots);
      thread.scrollTop = thread.scrollHeight;
    }
    timer = window.setTimeout(function () {
      if (mine !== run) return;
      if (dots.parentNode) dots.parentNode.removeChild(dots);
      bubble("them", text);
      next();
    }, reduceMotion ? 0 : 650 + Math.min(900, text.length * 6));
  }

  function say(text, reply, next) {
    bubble("me", text);
    answer(reply, next);
  }

  function showCadence(message) {
    Array.prototype.forEach.call(track.children, function (item, index) {
      item.classList.toggle("is-on", index === step);
      if (index === step) item.setAttribute("aria-current", "step"); else item.removeAttribute("aria-current");
    });
    if (message) cadenceNote.textContent = message;
  }

  function postExample() {
    posted = true;
    feedEmpty.hidden = true;
    feed.textContent = "";
    feed.appendChild(TU.alertCard({
      id: "example", physician_display: NAME, institution: PLACE, acronym: STUDY,
      title: "Example Study Title", nct_id: NCT, phase: "Phase 2", conditions: "Example cancer type",
      ctgov_status: "Recruiting", site_listed: 0, source: "text", created_at: new Date().toISOString()
    }, { example: true, open: true, fresh: true }));
  }

  /* ---- the conversation, one state at a time ---- */
  function askYesNo() {
    state = "yn";
    setChoices([
      { label: "1 (yes)", run: function () { say("1", "Great! Reply with the trial's name or NCT number, or send a screenshot of it.", askTrial); } },
      { label: "2 (no)", run: function () { close("2"); } }
    ]);
  }

  function askTrial() {
    state = "trial";
    setChoices([{ label: "The " + STUDY + " study", run: function () { found("The " + STUDY + " study"); } }]);
  }

  function found(text) {
    say(text, "I found " + NCT + " - " + STUDY + " - Example Study Title [Phase 2]. Is that the one? " + ASK, askConfirm);
  }

  function askConfirm() {
    state = "confirm";
    setChoices([
      {
        label: "1 (yes)", run: function () {
          var lead = posted
            ? "You've already shared " + LABEL + ", so it's on the board. Thank you!"
            : "Posted, thank you! " + LABEL + " now shows as open at " + PLACE + ".";
          reported += 1;
          say("1", lead + " Any other new trials? " + ASK, function () {
            if (!posted) postExample();
            askYesNo();
          });
        }
      },
      {
        label: "2 (no)", run: function () {
          say("2", "OK, not that one. Could you send the NCT number (like NCT01234567) so I can find the exact study? Or reply SKIP and our team will follow up.", function () {
            state = "retry";
            setChoices([
              { label: NCT, run: function () { found(NCT); } },
              {
                label: "SKIP", run: function () {
                  reported += 1;
                  say("SKIP", "No problem, I've passed it to our team to add by hand. Any other new trials? " + ASK, askYesNo);
                }
              }
            ]);
          });
        }
      }
    ]);
  }

  /* "No more for now": schedule the next check-in the way the real system does. */
  function close(text) {
    var before = step, message;
    if (reported) {
      step = 0;
      message = "A reported trial " + (before === 0 ? "keeps" : "brings") + " check-ins " + (before === 0 ? "at" : "back to") +
        " every 2 days, because there may be more.";
    } else {
      step = Math.min(step + 1, STEPS.length - 1);
      message = before === step
        ? "Once a month is as rare as it gets."
        : "That “no” stretched the gap from " + GAP[before] + " to " + GAP[step] + ".";
    }
    var thanks = reported ? "Thank you" : "Thanks";
    say(text, thanks + ", " + NAME + "! We'll check in again " + WHEN[step] + ". Text this number anytime a new trial opens.", function () {
      showCadence(message);
      state = "idle";
      setChoices([{
        label: "Skip ahead " + GAP[step], quiet: true, run: function () {
          reported = 0;
          note(GAP[step].charAt(0).toUpperCase() + GAP[step].slice(1) + " later");
          answer("Hi " + NAME + ", " + app + " checking in. Any new clinical trials open at " + PLACE + "? " + ASK, askYesNo);
        }
      }]);
    });
  }

  function start() {
    run += 1;
    window.clearTimeout(timer);
    step = 0; reported = 0; posted = false;
    thread.textContent = "";
    feed.textContent = "";
    feedEmpty.hidden = false;
    showCadence("A new physician starts at every 2 days. Each “no” stretches the gap. A reported trial brings it back.");
    note("Today");
    bubble("them", "Hi " + NAME + ", this is " + app + ". Thanks for agreeing to share your open trials. Do you have any " +
      "new clinical trials open at " + PLACE + "? " + ASK + " Reply STOP to opt out.").classList.remove("is-fresh");
    askYesNo();
  }

  document.getElementById("try-reset").addEventListener("click", start);
  start();
})();
