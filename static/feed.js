/* Public alert feed: loads alerts, then checks every few seconds for new ones. */
(function () {
  "use strict";
  var list = document.getElementById("feed");
  var empty = document.getElementById("feed-empty");
  var nomatch = document.getElementById("feed-nomatch");
  var search = document.getElementById("feed-search");
  var center = document.getElementById("feed-center");
  var alerts = [];
  var newestId = 0;
  var firstLoad = true;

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
    shown.forEach(function (alert) {
      list.appendChild(TU.alertCard(alert, { fresh: freshIds && freshIds.indexOf(alert.id) !== -1 }));
    });
    empty.hidden = alerts.length !== 0;
    nomatch.hidden = !(alerts.length !== 0 && shown.length === 0);

    var centers = {}, physicians = {};
    alerts.forEach(function (alert) {
      centers[alert.institution] = true;
      physicians[alert.physician_display + "|" + alert.institution] = true;
    });
    document.getElementById("stat-alerts").textContent = alerts.length;
    document.getElementById("stat-centers").textContent = Object.keys(centers).length;
    document.getElementById("stat-physicians").textContent = Object.keys(physicians).length;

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
      })
      .catch(function () { /* offline for a moment: keep what is on screen */ });
  }

  search.addEventListener("input", function () { render(); });
  center.addEventListener("change", function () { render(); });
  load();
  setInterval(load, 4000);
})();
