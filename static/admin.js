/* Admin area: approve sign-ups and reported trials, enroll physicians, run the
   simulated phone, manage alerts. */
(function () {
  "use strict";
  var el = TU.el;
  var state = { physicians: [], alerts: [], reviews: [], failed: [], setup: {}, center_list: {} };
  var demo = { physicianId: null, lastId: 0, waiting: false, timer: null, seenAlertIds: null };
  var drawer = { physicianId: null };
  var lastSnapshot = "";

  // ---- talking to the server ---------------------------------------------
  function api(path, options) {
    options = options || {};
    var headers = { "X-Requested-With": "TrialUpdater", Accept: "application/json" };
    var body = options.body;
    if (body && !(body instanceof FormData)) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(body);
    }
    return fetch(path, { method: options.method || "GET", headers: headers, body: body, credentials: "same-origin" })
      .then(function (response) {
        if (response.status === 401) { window.location.href = "/admin/login"; throw new Error("Signed out"); }
        return response.json().catch(function () { return {}; }).then(function (data) {
          if (!response.ok) throw new Error(data.error || data.detail || "Something went wrong.");
          return data;
        });
      });
  }

  var toastTimer;
  function toast(message, isError) {
    var node = document.getElementById("toast");
    node.textContent = message;
    node.className = "toast" + (isError ? " is-error" : "");
    node.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { node.hidden = true; }, isError ? 6000 : 3200);
  }

  function refresh() {
    return api("/admin/api/state").then(function (data) {
      var snapshot = JSON.stringify(data);
      if (snapshot === lastSnapshot) return;      // nothing changed: leave the page alone
      lastSnapshot = snapshot;
      state = data;
      renderAll();
    }).catch(function (error) { if (error.message !== "Signed out") console.warn(error); });
  }

  // ---- tabs ---------------------------------------------------------------
  var tabs = Array.prototype.slice.call(document.querySelectorAll('[role="tab"]'));
  function selectTab(tab) {
    tabs.forEach(function (other) {
      var active = other === tab;
      other.setAttribute("aria-selected", active ? "true" : "false");
      other.tabIndex = active ? 0 : -1;
      document.getElementById(other.getAttribute("aria-controls")).hidden = !active;
    });
    if (tab.id === "tab-demo") startDemoPolling(); else { stopDemoPolling(); setPresenting(false); }
    try { history.replaceState(null, "", "#" + tab.id.replace("tab-", "")); } catch (e) { /* ignore */ }
  }
  tabs.forEach(function (tab, index) {
    tab.addEventListener("click", function () { selectTab(tab); });
    tab.addEventListener("keydown", function (event) {
      if (event.key !== "ArrowRight" && event.key !== "ArrowLeft") return;
      var next = tabs[(index + (event.key === "ArrowRight" ? 1 : tabs.length - 1)) % tabs.length];
      next.focus();
      selectTab(next);
    });
  });

  // ---- rendering ----------------------------------------------------------
  /* Physicians the team has approved, sign-ups still waiting, and the same split for alerts. */
  function enrolled() { return state.physicians.filter(function (p) { return p.enroll_status === "approved"; }); }
  function signups() { return state.physicians.filter(function (p) { return p.enroll_status !== "approved"; }); }
  function pendingAlerts() { return state.alerts.filter(function (a) { return a.status === "pending"; }); }
  function settledAlerts() { return state.alerts.filter(function (a) { return a.status !== "pending"; }); }

  function renderAll() {
    renderBanner();
    renderPhysicians();
    renderApprovals();
    renderDemoPicker();
    renderDemoFeed();
    renderAlerts();
    renderReviews();
    renderSetup();
    document.getElementById("count-physicians").textContent = enrolled().length || "";
    document.getElementById("count-approve").textContent = (pendingAlerts().length + signups().length) || "";
    document.getElementById("count-alerts").textContent = settledAlerts().length || "";
    document.getElementById("count-review").textContent = state.reviews.length || "";
  }

  function alertAction(alert, action, extra, done) {
    var body = { action: action };
    Object.keys(extra || {}).forEach(function (key) { body[key] = extra[key]; });
    return api("/admin/api/alerts/" + alert.id, { method: "POST", body: body })
      .then(function (data) { if (done) toast(done); else if (data.detail) toast(data.detail); refresh(); })
      .catch(function (error) { toast(error.message, true); refresh(); });
  }

  function editNote(alert) {
    var text = window.prompt("Note shown with this alert (leave empty to remove it):", alert.note || "");
    if (text === null) return;
    alertAction(alert, "set_note", { note: text }, text.trim() ? "Note saved." : "Note removed.");
  }

  function outsidePilot(name) {
    return el("p", { class: "row-flag" },
      el("strong", { text: "Outside the pilot area. " }),
      name + " is not one of the " + (state.pilot_region || "pilot") + " centers. Turn this down unless the team has agreed to add it.");
  }

  // ---- to approve ---------------------------------------------------------
  function renderApprovals() {
    var list = document.getElementById("pending-alert-list");
    list.textContent = "";
    var waiting = pendingAlerts();
    document.getElementById("pending-alert-empty").hidden = waiting.length !== 0;
    waiting.forEach(function (alert) {
      list.appendChild(el("div", { class: "row row-pending" },
        el("div", { class: "row-main" },
          el("div", { class: "row-title" }, TU.studyName(alert) + " · ",
            el("a", { href: "https://clinicaltrials.gov/study/" + alert.nct_id, target: "_blank", rel: "noopener", text: alert.nct_id })),
          el("div", { class: "row-sub", text: alert.title }),
          el("div", { class: "row-sub", text: alert.physician_display + " · " + alert.institution + " · confirmed " + TU.formatWhen(alert.created_at)
            + (alert.channel === "sim" ? " · from the demo phone" : " · by text") }),
          el("div", { class: "row-sub", text: "ClinicalTrials.gov: " + (alert.ctgov_status || "status unknown")
            + (alert.site_listed ? " · lists this center as a site" : " · does not list this center as a site yet") }),
          alert.note ? el("p", { class: "row-quote", text: "Note: “" + alert.note + "”" }) : null,
          alert.in_pilot_region ? null : outsidePilot(alert.institution)),
        el("div", { class: "row-actions" },
          el("button", { class: "btn btn-primary btn-small", type: "button", text: "Approve", onclick: function () {
            if (!alert.in_pilot_region && !window.confirm(alert.institution + " is outside the pilot area. Put this on the site anyway?")) return;
            alertAction(alert, "approve");
          } }),
          el("button", { class: "btn btn-ghost btn-small", type: "button", text: alert.note ? "Edit note" : "Add note", onclick: function () { editNote(alert); } }),
          el("button", { class: "btn btn-danger btn-small", type: "button", text: "Turn down", onclick: function () {
            if (!window.confirm("Turn this report down? It will not show on the site.")) return;
            alertAction(alert, "reject", null, "Turned down.");
          } }))));
    });

    var signupList = document.getElementById("signup-list");
    signupList.textContent = "";
    var people = signups();
    document.getElementById("signup-empty").hidden = people.length !== 0;
    people.forEach(function (p) {
      function act(action, done) {
        return api("/admin/api/physicians/" + p.id, { method: "POST", body: { action: action } })
          .then(function () { toast(done); refresh(); }).catch(function (error) { toast(error.message, true); });
      }
      signupList.appendChild(el("div", { class: "row row-pending" },
        el("div", { class: "row-main" },
          el("div", { class: "row-title", text: p.first_name + " " + p.last_name }),
          el("div", { class: "row-sub" }, p.institution + " · ", el("span", { class: "mono", text: p.phone }),
            " · signed up " + TU.formatWhen(p.created_at)),
          p.in_pilot_region ? null : outsidePilot(p.institution)),
        el("div", { class: "row-actions" },
          el("button", { class: "btn btn-primary btn-small", type: "button", text: "Approve", onclick: function () {
            if (!p.in_pilot_region && !window.confirm(p.institution + " is outside the pilot area. Approve this sign-up anyway?")) return;
            act("approve", "Approved. Check-ins can start.");
          } }),
          el("button", { class: "btn btn-danger btn-small", type: "button", text: "Decline", onclick: function () {
            if (!window.confirm("Decline and delete this sign-up from " + p.first_name + " " + p.last_name + "?")) return;
            act("decline", "Declined.");
          } }))));
    });
  }

  function renderBanner() {
    var banner = document.getElementById("banner");
    banner.textContent = "";
    if (state.setup.twilio) {
      if (state.failed.length) {
        var latest = state.failed[0];
        banner.appendChild(el("strong", { text: "A text did not go through. " }));
        banner.appendChild(document.createTextNode(
          (latest.physician_name ? "To " + latest.physician_name + ": " : "") + (latest.error || "")));
        banner.hidden = false;
      } else {
        banner.hidden = true;
      }
      return;
    }
    banner.appendChild(el("strong", { text: "Real texting is not switched on yet. " }));
    banner.appendChild(document.createTextNode(
      "No text messages are being sent. Use the Live demo tab to run the conversation on a simulated phone, and see Setup for how to connect Twilio."));
    banner.hidden = false;
  }

  function statusBadge(p) {
    if (p.opted_out) return el("span", { class: "badge badge-bad", text: "Opted out" });
    if (!p.active) return el("span", { class: "badge badge-quiet", text: "Paused" });
    if (p.state !== "IDLE") return el("span", { class: "badge", text: "In conversation" });
    return el("span", { class: "badge badge-quiet", text: "Active" });
  }

  function cadenceText(p) {
    return p.cadence_mode === "fixed"
      ? "Every " + p.fixed_interval_days + " days"
      : "Smart, currently every " + p.interval_days + " days";
  }

  function nextText(p) {
    if (p.opted_out) return "None (opted out)";
    if (!p.active) return "Paused";
    if (p.state !== "IDLE") return p.state_label;
    if (!p.next_outreach_at) return "Not scheduled. Send the first one yourself.";
    var due = new Date(p.next_outreach_at) <= new Date();
    if (due) return state.setup.twilio ? "Due now (goes out in sending hours)" : "Due, waiting for Twilio";
    return TU.formatDay(p.next_outreach_at);
  }

  function renderPhysicians() {
    var list = document.getElementById("physician-list");
    list.textContent = "";
    document.getElementById("physician-empty").hidden = enrolled().length !== 0;
    enrolled().forEach(function (p) {
      var facts = el("dl", { class: "facts" },
        el("div", null, el("dt", { text: "Check-ins" }), el("dd", { text: cadenceText(p) })),
        el("div", null, el("dt", { text: "Next check-in" }), el("dd", { text: nextText(p) })),
        el("div", null, el("dt", { text: "Last reply" }), el("dd", { text: p.last_reply_at ? TU.formatWhen(p.last_reply_at) : "None yet" })),
        el("div", null, el("dt", { text: "Trials reported" }), el("dd", { text: String(p.alert_count) })));

      var textNow = el("button", {
        class: "btn btn-primary btn-small", type: "button", text: "Text now",
        disabled: !p.can_message || !state.setup.twilio,
        title: !state.setup.twilio ? "Connect Twilio first (see Setup)" : (p.cannot_message_reason || "Send a real check-in text now"),
        onclick: function () {
          if (!window.confirm("Send a real text message to " + p.first_name + " " + p.last_name + " now?")) return;
          api("/admin/api/physicians/" + p.id + "/outreach", { method: "POST", body: { channel: "sms" } })
            .then(function (data) { toast(data.detail || "Sent."); refresh(); })
            .catch(function (error) { toast(error.message, true); refresh(); });
        }
      });
      var actions = el("div", { class: "btn-row" },
        textNow,
        el("button", { class: "btn btn-ghost btn-small", type: "button", text: "Conversation", onclick: function () { openDrawer(p); } }),
        el("button", { class: "btn btn-ghost btn-small", type: "button", text: "Try on demo phone", onclick: function () {
          demo.physicianId = p.id; demo.lastId = 0;
          document.getElementById("demo-thread").textContent = "";
          renderDemoPicker();
          selectTab(document.getElementById("tab-demo"));
        } }),
        el("button", { class: "btn btn-ghost btn-small", type: "button", text: p.active ? "Pause" : "Resume", onclick: function () {
          api("/admin/api/physicians/" + p.id, { method: "POST", body: { action: "set_active", active: !p.active } })
            .then(refresh).catch(function (error) { toast(error.message, true); });
        } }),
        el("button", { class: "btn btn-danger btn-small", type: "button", text: "Remove", onclick: function () {
          var warning = "Remove " + p.first_name + " " + p.last_name + "? This also deletes their messages and the "
            + p.alert_count + " alert(s) they reported. This cannot be undone.";
          if (!window.confirm(warning)) return;
          api("/admin/api/physicians/" + p.id, { method: "POST", body: { action: "delete" } })
            .then(function () { toast("Removed."); refresh(); }).catch(function (error) { toast(error.message, true); });
        } }));

      list.appendChild(el("article", { class: "physician" },
        el("div", { class: "physician-top" },
          el("div", null,
            el("div", { class: "physician-name", text: p.first_name + " " + p.last_name }),
            el("div", { class: "physician-sub" }, p.institution + " · ", el("span", { class: "mono", text: p.phone }))),
          statusBadge(p)),
        facts,
        actions));
    });
  }

  function renderAlerts() {
    var list = document.getElementById("alert-list");
    list.textContent = "";
    document.getElementById("alert-empty").hidden = settledAlerts().length !== 0;
    settledAlerts().forEach(function (alert) {
      var turnedDown = alert.status === "rejected";
      var fromPhysician = alert.source !== "center_list";
      function act(action, confirmText) {
        return function () {
          if (confirmText && !window.confirm(confirmText)) return;
          api("/admin/api/alerts/" + alert.id, { method: "POST", body: { action: action } })
            .then(refresh).catch(function (error) { toast(error.message, true); });
        };
      }
      list.appendChild(el("div", { class: "row" + (alert.hidden || turnedDown ? " is-hidden" : "") },
        el("div", { class: "row-main" },
          el("div", { class: "row-title", text: TU.studyName(alert) + " · " + alert.nct_id }),
          el("div", { class: "row-sub", text: alert.physician_display + " · " + alert.institution + " · " + TU.formatWhen(alert.created_at)
            + (!fromPhysician ? " · from a center list, no physician" : alert.channel === "sim" ? " · from the demo phone" : " · by text")
            + (turnedDown ? " · turned down, not on the site" : alert.hidden ? " · hidden from the site" : "") }),
          alert.note ? el("p", { class: "row-quote", text: "Note: “" + alert.note + "”" }) : null),
        el("div", { class: "row-actions" },
          fromPhysician && !turnedDown ? el("button", { class: "btn btn-ghost btn-small", type: "button", text: alert.note ? "Edit note" : "Add note", onclick: function () { editNote(alert); } }) : null,
          turnedDown ? null : el("button", { class: "btn btn-ghost btn-small", type: "button", text: alert.hidden ? "Show on site" : "Hide", onclick: act(alert.hidden ? "show" : "hide") }),
          el("button", { class: "btn btn-danger btn-small", type: "button", text: "Delete", onclick: act("delete", "Delete this alert for good?") }))));
    });
  }

  var REASONS = {
    screenshot: "Sent a screenshot that needs reading",
    no_match: "Trial name did not match a ClinicalTrials.gov record",
    registry_unavailable: "ClinicalTrials.gov was not answering"
  };

  function renderReviews() {
    var list = document.getElementById("review-list");
    // Keep whatever is being typed into an NCT box across refreshes.
    var typed = {};
    Array.prototype.forEach.call(list.querySelectorAll("input[data-review]"), function (input) {
      typed[input.getAttribute("data-review")] = input.value;
    });
    var focused = document.activeElement && document.activeElement.getAttribute("data-review");
    list.textContent = "";
    document.getElementById("review-empty").hidden = state.reviews.length !== 0;
    state.reviews.forEach(function (review) {
      var input = el("input", { type: "text", placeholder: "NCT01234567", "data-review": review.id, "aria-label": "NCT number", maxlength: 14 });
      if (typed[review.id]) input.value = typed[review.id];
      function settle(nct) {
        api("/admin/api/reviews/" + review.id, { method: "POST", body: nct ? { nct_id: nct } : {} })
          .then(function (data) { toast(data.detail || "Done."); refresh(); })
          .catch(function (error) { toast(error.message, true); });
      }
      list.appendChild(el("div", { class: "row" },
        el("div", { class: "row-main" },
          el("div", { class: "row-title", text: review.physician_name }),
          el("div", { class: "row-sub", text: (REASONS[review.reason] || review.reason) + " · " + TU.formatWhen(review.created_at) }),
          review.raw_text ? el("p", { class: "row-quote", text: "“" + review.raw_text + "”" }) : null,
          review.has_image ? el("img", { class: "row-thumb", src: "/admin/media/" + review.message_id, alt: "Screenshot the physician sent" }) : null),
        el("div", { class: "row-actions" },
          input,
          el("button", { class: "btn btn-primary btn-small", type: "button", text: "Post alert", onclick: function () {
            if (!input.value.trim()) { toast("Type the NCT number first.", true); return; }
            settle(input.value.trim());
          } }),
          el("button", { class: "btn btn-ghost btn-small", type: "button", text: "Dismiss", onclick: function () { settle(null); } }))));
      if (String(review.id) === focused) input.focus();
    });
  }

  function setupItem(ok, title, body) {
    var content = el("div", null, el("h3", { text: title }));
    body.forEach(function (node) { content.appendChild(node); });
    return el("div", { class: "setup-item" + (ok ? " is-ok" : "") },
      el("span", { class: "setup-mark", text: ok ? "✓" : "!" }), content);
  }

  function renderSetup() {
    var s = state.setup;
    var list = document.getElementById("setup-list");
    list.textContent = "";

    list.appendChild(setupItem(s.twilio, "Real text messages (Twilio)", s.twilio ? [
      el("p", { text: "Connected. Check-in texts go out on schedule." }),
      el("p", { text: "In Twilio, the phone number's “A message comes in” webhook must point here:" }),
      el("code", { class: "copy-line", text: s.webhook_url || "(set PUBLIC_BASE_URL so this address can be shown)" })
    ] : [
      el("p", { text: "Not connected, so no texts are sent. Everything else works, and the Live demo tab runs the full conversation on a simulated phone." }),
      el("ol", null,
        el("li", { text: "Create a Twilio account, add a payment method and buy a phone number that can send SMS." }),
        el("li", { text: "Register the number for US texting (A2P 10DLC, or toll-free verification). Carriers block unregistered numbers, and approval can take several days." }),
        el("li", { text: "In the hosting settings, add TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN and TWILIO_FROM_NUMBER, then redeploy." }),
        el("li", null, "In Twilio, set the number's “A message comes in” webhook (HTTP POST) to: ",
          el("code", { class: "copy-line", text: s.webhook_url || "https://YOUR-SITE/webhooks/twilio/sms" })))
    ]));

    list.appendChild(setupItem(s.vision, "Reading screenshots automatically", s.vision ? [
      el("p", { text: "On. When a physician texts a screenshot, the trial name or NCT number is read from it and matched." })
    ] : [
      el("p", { text: "Off. Screenshots still arrive safely and wait in “Needs review” for a person to read. To have them read automatically, add an ANTHROPIC_API_KEY in the hosting settings." })
    ]));

    list.appendChild(centerListItem());

    var hours = hour12(s.send_start) + " to " + hour12(s.send_end) + ", " + (s.send_weekends ? "every day" : "Monday to Friday") + " (" + s.timezone + ")";
    list.appendChild(setupItem(true, "Sending hours", [
      el("p", { text: "Check-ins only go out " + hours + ". Right now that window is " + (s.in_window ? "open." : "closed.") })
    ]));
    list.appendChild(setupItem(true, "Smart check-in rhythm", [
      el("p", { text: "A newly enrolled physician is asked every " + (s.adaptive_steps || [])[0] + " days. Each “no” or unanswered check-in moves them one step along: "
        + (s.adaptive_steps || []).join(", ") + " days. Any reported trial moves them back to the start, since there may be more." })
    ]));
  }

  /* The optional starting list: trials that centers list as open, read from TrialTree. */
  function centerListItem() {
    var c = state.center_list || {};
    function send(action, done) {
      api("/admin/api/center-list", { method: "POST", body: { action: action } })
        .then(function (data) { toast(done(data)); refresh(); })
        .catch(function (error) { toast(error.message, true); });
    }
    var body = [el("p", { text: "Optional. Adds the trials that centers list as open, as collected by TrialTree, so the site is not empty before physicians start texting. " +
      "Only the NCT number and the center are taken; every other detail is looked up on ClinicalTrials.gov. " +
      "They show under “From center trial lists” and never under a physician's name. A physician's text about the same study replaces the list entry." })];
    if (c.running) {
      body.push(el("p", null, el("strong", { text: "Importing: " + c.done + " of " + c.total + " studies checked on ClinicalTrials.gov." })));
    } else {
      if (c.error) body.push(el("p", { class: "notice notice-error", text: "The last import stopped: " + c.error }));
      if (c.finished_at && !c.error) {
        body.push(el("p", { text: "Last import: " + c.added + " added, " + c.already + " already here, " + c.no_nct +
          " left out for having no NCT number, " + c.ended +
          " left out because ClinicalTrials.gov says the study has ended, " + c.not_in_registry + " not found on ClinicalTrials.gov." }));
      }
      body.push(el("p", { text: c.count ? c.count + " list entries are on the site now." : "No list entries are on the site." }));
      body.push(el("div", { class: "btn-row" },
        el("button", { class: "btn btn-primary btn-small", type: "button", text: c.count ? "Check for new ones" : "Import from TrialTree", onclick: function () {
          send("import", function () { return "Import started. It takes about a minute."; });
        } }),
        c.count ? el("button", { class: "btn btn-danger btn-small", type: "button", text: "Remove all list entries", onclick: function () {
          if (!window.confirm("Remove all " + c.count + " list entries from the site? Alerts from physicians are not touched.")) return;
          send("remove", function (data) { return "Removed " + data.removed + "."; });
        } }) : null));
    }
    return setupItem(c.count > 0, "Starting list from TrialTree", body);
  }

  function hour12(hour) {
    var suffix = hour >= 12 ? "pm" : "am";
    var value = hour % 12 === 0 ? 12 : hour % 12;
    return value + suffix;
  }

  // ---- enroll form --------------------------------------------------------
  var addForm = document.getElementById("add-form");
  var cadence = document.getElementById("f-cadence");
  cadence.addEventListener("change", function () {
    document.getElementById("f-days-wrap").hidden = cadence.value !== "fixed";
  });
  addForm.addEventListener("submit", function (event) {
    event.preventDefault();
    var errorBox = document.getElementById("add-error");
    errorBox.hidden = true;
    var data = {};
    new FormData(addForm).forEach(function (value, key) { data[key] = value; });
    data.consent = document.getElementById("f-consent").checked;
    api("/admin/api/physicians", { method: "POST", body: data })
      .then(function () {
        addForm.reset();
        document.getElementById("f-days-wrap").hidden = true;
        toast("Physician enrolled.");
        refresh();
      })
      .catch(function (error) {
        errorBox.textContent = error.message;
        errorBox.hidden = false;
      });
  });

  // ---- message bubbles (shared by the demo phone and the conversation log) ---
  function bubbleNodes(message, fresh) {
    var nodes = [];
    var side = message.direction === "out" ? "them" : "me";
    var bubble = el("p", { class: "bubble " + side + (fresh ? " is-fresh" : "") });
    if (message.media_file) {
      bubble.appendChild(el("img", { src: "/admin/media/" + message.id, alt: "Screenshot sent by the physician" }));
    }
    if (message.body) bubble.appendChild(document.createTextNode(message.body));
    nodes.push(bubble);
    if (message.status === "failed") {
      nodes.push(el("p", { class: "bubble-error", text: "Not delivered. " + (message.error || "") }));
    }
    return nodes;
  }

  // ---- live demo ----------------------------------------------------------
  var thread = document.getElementById("demo-thread");
  var picker = document.getElementById("demo-physician");
  var typingNode = null;

  function renderDemoPicker() {
    var known = enrolled().map(function (p) { return p.id; });
    if (known.indexOf(demo.physicianId) === -1) {
      demo.physicianId = known.length ? known[0] : null;
      demo.lastId = 0;
      thread.textContent = "";
    }
    picker.textContent = "";
    if (!known.length) {
      picker.appendChild(el("option", { value: "", text: "Enroll a physician first" }));
    }
    enrolled().forEach(function (p) {
      picker.appendChild(el("option", { value: p.id, text: p.first_name + " " + p.last_name + " · " + p.institution, selected: p.id === demo.physicianId }));
    });
    var none = !demo.physicianId;
    ["demo-checkin", "demo-reset", "demo-text"].forEach(function (id) { document.getElementById(id).disabled = none; });
    Array.prototype.forEach.call(document.querySelectorAll("#demo-quick button, #demo-composer .send"), function (b) { b.disabled = none; });
  }

  picker.addEventListener("change", function () {
    demo.physicianId = Number(picker.value) || null;
    demo.lastId = 0;
    thread.textContent = "";
    pollDemo();
  });

  function setTyping(on) {
    if (on && !typingNode) {
      typingNode = el("div", { class: "typing", "aria-label": "Typing" }, el("i"), el("i"), el("i"));
      thread.appendChild(typingNode);
      thread.scrollTop = thread.scrollHeight;
    } else if (!on && typingNode) {
      typingNode.remove();
      typingNode = null;
    }
  }

  function pollDemo() {
    if (!demo.physicianId) return Promise.resolve();
    var id = demo.physicianId;
    return api("/admin/api/physicians/" + id + "/messages?channel=sim&after=" + demo.lastId).then(function (data) {
      if (id !== demo.physicianId) return;
      var initial = demo.lastId === 0;
      var gotReply = false;
      setTyping(false);
      data.messages.forEach(function (message) {
        bubbleNodes(message, !initial).forEach(function (node) { thread.appendChild(node); });
        demo.lastId = Math.max(demo.lastId, message.id);
        if (message.direction === "out") gotReply = true;
      });
      if (gotReply || !data.busy) demo.waiting = false;
      setTyping(demo.waiting);
      if (data.messages.length) {
        thread.scrollTop = thread.scrollHeight;
        refresh();
      }
    }).catch(function () { /* try again on the next tick */ });
  }

  function startDemoPolling() {
    stopDemoPolling();
    pollDemo();
    demo.timer = setInterval(pollDemo, 900);
  }
  function stopDemoPolling() {
    if (demo.timer) clearInterval(demo.timer);
    demo.timer = null;
  }

  document.getElementById("demo-checkin").addEventListener("click", function () {
    if (!demo.physicianId) return;
    api("/admin/api/physicians/" + demo.physicianId + "/outreach", { method: "POST", body: { channel: "sim" } })
      .then(pollDemo)
      .catch(function (error) { toast(error.message, true); });
  });

  document.getElementById("demo-reset").addEventListener("click", function () {
    if (!demo.physicianId) return;
    api("/admin/api/physicians/" + demo.physicianId + "/sim-reset", { method: "POST", body: {} })
      .then(function () {
        thread.textContent = "";
        typingNode = null;
        demo.lastId = 0;
        demo.waiting = false;
        refresh();
      })
      .catch(function (error) { toast(error.message, true); });
  });

  var presentButton = document.getElementById("demo-present");
  function setPresenting(on) {
    document.body.classList.toggle("presenting", on);
    presentButton.setAttribute("aria-pressed", on ? "true" : "false");
    presentButton.textContent = on ? "Exit presentation view" : "Presentation view";
  }
  presentButton.addEventListener("click", function () {
    setPresenting(!document.body.classList.contains("presenting"));
  });

  var imageInput = document.getElementById("demo-image");
  var imageName = document.getElementById("demo-image-name");
  imageInput.addEventListener("change", function () {
    var file = imageInput.files[0];
    imageName.hidden = !file;
    imageName.textContent = file ? "Attached: " + file.name : "";
  });

  function sendDemo(text) {
    if (!demo.physicianId) return;
    var form = new FormData();
    form.append("body", text || "");
    if (imageInput.files[0]) form.append("image", imageInput.files[0]);
    if (!text && !imageInput.files[0]) return;
    api("/admin/api/physicians/" + demo.physicianId + "/simulate", { method: "POST", body: form })
      .then(function () {
        document.getElementById("demo-text").value = "";
        imageInput.value = "";
        imageName.hidden = true;
        demo.waiting = true;
        return pollDemo();
      })
      .catch(function (error) { toast(error.message, true); });
  }

  document.getElementById("demo-composer").addEventListener("submit", function (event) {
    event.preventDefault();
    sendDemo(document.getElementById("demo-text").value.trim());
  });
  Array.prototype.forEach.call(document.querySelectorAll("#demo-quick button"), function (button) {
    button.addEventListener("click", function () { sendDemo(button.getAttribute("data-reply")); });
  });

  function renderDemoFeed() {
    var list = document.getElementById("demo-feed");
    var holding = document.getElementById("demo-pending");
    // Only what physicians reported: waiting ones on top with an approve button, then what is live.
    var mine = state.alerts.filter(function (alert) { return alert.source !== "center_list"; });
    var waiting = mine.filter(function (alert) { return alert.status === "pending"; });
    var visible = mine.filter(function (alert) { return alert.status === "approved" && !alert.hidden; });
    var signature = waiting.concat(visible).map(function (alert) { return [alert.id, alert.status, alert.note || ""].join("|"); });
    var before = demo.seenAlertIds;
    if (before && before.join(",") === signature.join(",")) return;
    var liveBefore = demo.liveIds;

    holding.textContent = "";
    waiting.forEach(function (alert) {
      holding.appendChild(el("div", { class: "review-card" },
        el("p", { class: "review-label", text: "Waiting for the team's check" }),
        el("p", { text: alert.physician_display + " reported " + TU.studyName(alert) + " (" + alert.nct_id + ") as open at " + alert.institution + ". It is not on the site yet." }),
        alert.note ? el("p", { class: "review-note", text: "Their note: “" + alert.note + "”" }) : null,
        alert.in_pilot_region ? null : outsidePilot(alert.institution),
        el("div", { class: "btn-row" },
          el("button", { class: "btn btn-primary btn-small", type: "button", text: "Approve", onclick: function () { alertAction(alert, "approve"); } }),
          el("button", { class: "btn btn-ghost btn-small", type: "button", text: "Turn down", onclick: function () { alertAction(alert, "reject", null, "Turned down."); } }))));
    });

    list.textContent = "";
    visible.forEach(function (alert, index) {
      // The newest alert shows opened up, so the full sentence is on screen for a recording.
      var fresh = !!liveBefore && liveBefore.indexOf(alert.id) === -1;
      list.appendChild(TU.alertCard(alert, { fresh: fresh, open: fresh || index === 0 }));
    });
    document.getElementById("demo-feed-empty").hidden = (visible.length + waiting.length) !== 0;
    demo.seenAlertIds = signature;
    demo.liveIds = visible.map(function (alert) { return alert.id; });
  }

  // ---- conversation drawer -----------------------------------------------
  function openDrawer(p) {
    drawer.physicianId = p.id;
    document.getElementById("drawer-title").textContent = p.first_name + " " + p.last_name;
    document.getElementById("drawer-sub").textContent = "Every message with this physician, real texts and demo-phone messages alike.";
    var log = document.getElementById("drawer-thread");
    log.textContent = "";
    document.getElementById("drawer").hidden = false;
    api("/admin/api/physicians/" + p.id + "/messages?after=0").then(function (data) {
      if (!data.messages.length) {
        log.appendChild(el("p", { class: "bubble-note", text: "No messages yet." }));
        return;
      }
      var lastLabel = "";
      data.messages.forEach(function (message) {
        var label = TU.formatWhen(message.created_at) + (message.channel === "sim" ? " · demo phone" : " · text message");
        if (label !== lastLabel) log.appendChild(el("p", { class: "bubble-note", text: label }));
        lastLabel = label;
        bubbleNodes(message, false).forEach(function (node) { log.appendChild(node); });
      });
      log.scrollTop = log.scrollHeight;
    }).catch(function (error) { toast(error.message, true); });
  }
  function closeDrawer() { document.getElementById("drawer").hidden = true; drawer.physicianId = null; }
  Array.prototype.forEach.call(document.querySelectorAll("#drawer [data-close]"), function (node) {
    node.addEventListener("click", closeDrawer);
  });
  document.addEventListener("keydown", function (event) { if (event.key === "Escape") closeDrawer(); });

  // ---- go -----------------------------------------------------------------
  function followHash() {
    var wanted = document.getElementById("tab-" + window.location.hash.replace("#", ""));
    if (wanted && wanted.getAttribute("aria-selected") !== "true") selectTab(wanted);
  }
  window.addEventListener("hashchange", followHash);
  refresh().then(followHash);
  setInterval(refresh, 5000);
})();
