/* Public alert inbox: loads alerts, then checks every few seconds for new ones. */
(function () {
  "use strict";
  var list = document.getElementById("feed");
  var empty = document.getElementById("feed-empty");
  var nomatch = document.getElementById("feed-nomatch");
  var search = document.getElementById("feed-search");
  var center = document.getElementById("feed-center");
  var summary = document.getElementById("feed-summary");
  var checked = document.getElementById("feed-checked");
  var liveDot = document.getElementById("feed-live-dot");
  var alerts = [];
  var openIds = {};          // rows the reader opened stay open when the list refreshes
  var newestId = 0;
  var firstLoad = true;

  function plural(count, word) { return count + " " + word + (count === 1 ? "" : "s"); }

  function matches(alert) {
    if (center.value && alert.institution !== center.value) return false;
    var words = search.value.trim().toLowerCase();
    if (!words) return true;
    var haystack = [alert.title, alert.acronym, alert.nct_id, alert.conditions, alert.institution,
      alert.physician_display, alert.phase, alert.sponsor].join(" ").toLowerCase();
    return words.split(/\s+/).every(function (word) { return haystack.indexOf(word) !== -1; });
  }

  function render(freshIds) {
    list.textContent = "";
    var shown = alerts.filter(matches);
    var dividerDone = false;
    shown.forEach(function (alert) {
      if (alert.source === "center_list" && !dividerDone) {
        // Everything below this line came from a list, not from a physician's text.
        dividerDone = true;
        list.appendChild(TU.el("li", { class: "feed-divider" },
          TU.el("strong", { text: "From center trial lists" }),
          " Collected by TrialTree. Not yet confirmed by a physician's text."));
      }
      list.appendChild(TU.alertCard(alert, {
        fresh: freshIds && freshIds.indexOf(alert.id) !== -1,
        open: !!openIds[alert.id],
        onToggle: function (id, open) { if (open) openIds[id] = true; else delete openIds[id]; }
      }));
    });
    empty.hidden = alerts.length !== 0;
    nomatch.hidden = !(alerts.length !== 0 && shown.length === 0);

    var centers = {}, physicians = {}, confirmed = 0, listed = 0;
    alerts.forEach(function (alert) {
      centers[alert.institution] = true;
      if (alert.source === "center_list") { listed += 1; return; }
      confirmed += 1;
      physicians[alert.physician_display + "|" + alert.institution] = true;
    });
    if (!alerts.length) summary.textContent = "";
    else if (shown.length !== alerts.length) summary.textContent = "Showing " + shown.length + " of " + alerts.length;
    else if (!listed) {
      summary.textContent = plural(confirmed, "alert") + " from " + plural(Object.keys(physicians).length, "physician") +
        " at " + plural(Object.keys(centers).length, "center");
    } else {
      summary.textContent = (confirmed ? confirmed + " confirmed by text · " : "") + listed + " from center lists · " +
        plural(Object.keys(centers).length, "center") + (confirmed ? "" : " · none confirmed by text yet");
    }

    Object.keys(centers).sort().forEach(function (name) {
      var exists = Array.prototype.some.call(center.options, function (o) { return o.value === name; });
      if (!exists) center.appendChild(TU.el("option", { value: name, text: name }));
    });
  }

  function load() {
    // Ask for everything each time so alerts the team removed also disappear.
    fetch("/api/alerts", { headers: { Accept: "application/json" } })
      .then(function (response) { return response.ok ? response.json() : Promise.reject(); })
      .then(function (data) {
        var incoming = data.alerts || [];
        var fresh = firstLoad ? [] : incoming.filter(function (a) { return a.id > newestId; })
          .map(function (a) { return a.id; });
        var signature = function (items) { return items.map(function (a) { return a.id; }).join(","); };
        var changed = firstLoad || signature(incoming) !== signature(alerts);
        alerts = incoming;
        incoming.forEach(function (a) { if (a.id > newestId) newestId = a.id; });
        if (changed) render(fresh);
        firstLoad = false;
        checked.textContent = "Live. Last checked " + new Date().toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
        liveDot.classList.remove("is-off");
      })
      .catch(function () {
        // Offline for a moment: keep what is on screen and say so.
        checked.textContent = "Can't reach the server. Trying again.";
        liveDot.classList.add("is-off");
      });
  }

  search.addEventListener("input", function () { render(); });
  center.addEventListener("change", function () { render(); });
  document.getElementById("feed-form").addEventListener("submit", function (event) { event.preventDefault(); });

  // "/" jumps to the search box, Escape clears it.
  document.addEventListener("keydown", function (event) {
    var typing = /^(INPUT|SELECT|TEXTAREA)$/.test(event.target.tagName);
    if (event.key === "/" && !typing && !event.ctrlKey && !event.metaKey && !event.altKey) {
      event.preventDefault();
      search.focus();
    } else if (event.key === "Escape" && event.target === search && search.value) {
      search.value = "";
      render();
    }
  });

  load();
  setInterval(load, 4000);
})();
