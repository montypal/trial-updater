/* Public trial list: loads alerts, then checks every few seconds for new ones.
   Two ways to look at it: grouped by cancer type and center, or newest first. */
(function () {
  "use strict";
  var el = TU.el;
  var groups = document.getElementById("feed-groups");
  var list = document.getElementById("feed");
  var jump = document.getElementById("type-jump");
  var empty = document.getElementById("feed-empty");
  var nomatch = document.getElementById("feed-nomatch");
  var foot = document.getElementById("feed-foot");
  var search = document.getElementById("feed-search");
  var center = document.getElementById("feed-center");
  var summary = document.getElementById("feed-summary");
  var checked = document.getElementById("feed-checked");
  var liveDot = document.getElementById("feed-live-dot");
  var viewType = document.getElementById("view-type");
  var viewNew = document.getElementById("view-new");
  var typeOrder = [];
  try { typeOrder = JSON.parse(groups.getAttribute("data-types")) || []; } catch (e) { /* fall back to the order they arrive in */ }

  var alerts = [];
  var openIds = {};          // rows the reader opened stay open when the list refreshes
  var closedTypes = {};      // cancer types the reader folded away
  var newestId = 0;
  var firstLoad = true;
  var view = "type";
  try { if (window.localStorage.getItem("tu-view") === "new") view = "new"; } catch (e) { /* private mode */ }

  function plural(count, word) { return count + " " + word + (count === 1 ? "" : "s"); }
  function slug(text) { return text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, ""); }
  function isListed(alert) { return alert.source === "center_list"; }

  function matches(alert) {
    if (center.value && alert.institution !== center.value) return false;
    var words = search.value.trim().toLowerCase();
    if (!words) return true;
    var haystack = [alert.title, alert.acronym, alert.nct_id, alert.conditions, alert.institution,
      alert.physician_display, alert.phase, alert.sponsor, alert.note, (alert.cancer_types || []).join(" ")].join(" ").toLowerCase();
    return words.split(/\s+/).every(function (word) { return haystack.indexOf(word) !== -1; });
  }

  function card(alert, freshIds, key) {
    var openKey = key + alert.id;
    return TU.alertCard(alert, {
      grouped: view === "type",
      key: key,
      fresh: freshIds && freshIds.indexOf(alert.id) !== -1,
      open: !!openIds[openKey],
      onToggle: function (id, open) { if (open) openIds[openKey] = true; else delete openIds[openKey]; }
    });
  }

  /* Newest first: what physicians confirmed, then everything from center lists. */
  function renderNewest(shown, freshIds) {
    list.textContent = "";
    var dividerDone = false;
    shown.forEach(function (alert) {
      if (isListed(alert) && !dividerDone) {
        // Everything below this line came from a list, not from a physician's text.
        dividerDone = true;
        list.appendChild(el("li", { class: "feed-divider" },
          el("strong", { text: "From center trial lists" }),
          " Not yet confirmed by a physician's text."));
      }
      list.appendChild(card(alert, freshIds, ""));
    });
  }

  /* By cancer type, then by center. Inside a center, physician-confirmed alerts come first. */
  function renderGroups(shown, freshIds) {
    groups.textContent = "";
    jump.textContent = "";
    var byType = {};
    shown.forEach(function (alert) {
      (alert.cancer_types && alert.cancer_types.length ? alert.cancer_types : ["Other or several cancer types"]).forEach(function (type) {
        (byType[type] = byType[type] || []).push(alert);
      });
    });
    var names = typeOrder.filter(function (name) { return byType[name]; })
      .concat(Object.keys(byType).filter(function (name) { return typeOrder.indexOf(name) === -1; }));

    names.forEach(function (name) {
      var items = byType[name];
      var id = "type-" + slug(name);
      var closed = !!closedTypes[name];
      var confirmed = items.filter(function (a) { return !isListed(a); }).length;
      // One study open at three centers is three rows but one trial.
      var studies = {};
      items.forEach(function (a) { studies[a.nct_id] = true; });
      var trialCount = Object.keys(studies).length;

      jump.appendChild(el("a", { class: "type-chip", href: "#" + id },
        name.replace(/ cancer$/, ""), el("span", { class: "type-chip-count", text: String(trialCount) })));

      var byCenter = {};
      items.forEach(function (alert) { (byCenter[alert.institution] = byCenter[alert.institution] || []).push(alert); });
      var body = el("div", { class: "type-body", id: id + "-body", hidden: closed });
      Object.keys(byCenter).sort(function (a, b) { return a.localeCompare(b); }).forEach(function (place) {
        var rows = byCenter[place];
        var feed = el("ol", { class: "feed" });
        rows.forEach(function (alert) { feed.appendChild(card(alert, freshIds, slug(name) + "-")); });
        body.appendChild(el("section", { class: "center-group", "aria-label": place + ", " + name },
          el("h4", { class: "center-head" }, place, el("span", { class: "center-count", text: plural(rows.length, "trial") })),
          feed));
      });

      var head = el("button", {
        class: "type-head", type: "button", "aria-expanded": closed ? "false" : "true", "aria-controls": id + "-body",
        onclick: function () {
          closedTypes[name] = !closedTypes[name];
          body.hidden = !!closedTypes[name];
          head.setAttribute("aria-expanded", closedTypes[name] ? "false" : "true");
        }
      },
        el("span", { class: "type-caret", "aria-hidden": "true" }),
        el("span", { class: "type-name", text: name }),
        el("span", { class: "type-meta", text: plural(trialCount, "trial") + " · " + plural(Object.keys(byCenter).length, "center") +
          (confirmed ? " · " + confirmed + " confirmed by text" : "") }));

      groups.appendChild(el("section", { class: "type-group", id: id }, el("h3", { class: "type-title" }, head), body));
    });
  }

  function render(freshIds) {
    var shown = alerts.filter(matches);
    var byType = view === "type";
    groups.hidden = !byType || !shown.length;
    jump.hidden = !byType || !shown.length;
    list.hidden = byType || !shown.length;
    viewType.setAttribute("aria-pressed", byType ? "true" : "false");
    viewNew.setAttribute("aria-pressed", byType ? "false" : "true");
    if (byType) renderGroups(shown, freshIds); else renderNewest(shown, freshIds);

    empty.hidden = alerts.length !== 0;
    nomatch.hidden = !(alerts.length !== 0 && shown.length === 0);
    foot.hidden = !shown.length;

    var centers = {}, confirmed = 0, listed = 0;
    alerts.forEach(function (alert) {
      centers[alert.institution] = true;
      if (isListed(alert)) listed += 1; else confirmed += 1;
    });
    if (!alerts.length) summary.textContent = "";
    else if (shown.length !== alerts.length) summary.textContent = "Showing " + shown.length + " of " + alerts.length;
    else {
      summary.textContent = plural(alerts.length, "listing") + " at " + plural(Object.keys(centers).length, "center") + " · " +
        (confirmed ? confirmed + " confirmed by a physician's text" + (listed ? " · " + listed + " from center lists" : "")
          : "all from center trial lists so far");
    }

    Object.keys(centers).sort().forEach(function (name) {
      var exists = Array.prototype.some.call(center.options, function (o) { return o.value === name; });
      if (!exists) center.appendChild(el("option", { value: name, text: name }));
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
        var signature = function (items) {
          return items.map(function (a) { return [a.id, a.note || "", a.registry_updated || "", a.ctgov_status || ""].join("|"); }).join(",");
        };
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

  function setView(next) {
    view = next;
    try { window.localStorage.setItem("tu-view", next); } catch (e) { /* private mode */ }
    render();
  }
  viewType.addEventListener("click", function () { setView("type"); });
  viewNew.addEventListener("click", function () { setView("new"); });

  // A jump chip opens its cancer type if the reader had folded it away.
  jump.addEventListener("click", function (event) {
    var link = event.target.closest ? event.target.closest("a") : null;
    if (!link) return;
    var section = document.getElementById(link.getAttribute("href").slice(1));
    var head = section && section.querySelector(".type-head");
    if (head && head.getAttribute("aria-expanded") === "false") head.click();
  });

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
