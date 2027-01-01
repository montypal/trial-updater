/* Public trial list: loads alerts, then checks every few seconds for new ones.
   The labels on the left narrow it to one cancer type, one phase or one center, and the
   row of menus above the list narrows it further (study design, blinding, registry status,
   where the listing came from). The rows can be grouped by cancer type and center, or shown
   newest first. */
(function () {
  "use strict";
  var el = TU.el;
  var groups = document.getElementById("feed-groups");
  var list = document.getElementById("feed");
  var railTypes = document.getElementById("rail-types");
  var railPhases = document.getElementById("rail-phases");
  var railCenters = document.getElementById("rail-centers");
  var title = document.getElementById("inbox-title");
  var empty = document.getElementById("feed-empty");
  var nomatch = document.getElementById("feed-nomatch");
  var foot = document.getElementById("feed-foot");
  var search = document.getElementById("feed-search");
  var summary = document.getElementById("feed-summary");
  var checked = document.getElementById("feed-checked");
  var liveDot = document.getElementById("feed-live-dot");
  var filterDesign = document.getElementById("filter-design");
  var filterMasking = document.getElementById("filter-masking");
  var filterStatus = document.getElementById("filter-status");
  var filterSource = document.getElementById("filter-source");
  var filterNote = document.getElementById("filter-note");
  var filterClear = document.getElementById("filter-clear");
  var menus = [filterDesign, filterMasking, filterStatus, filterSource, filterNote];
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
  var typeFilter = "";       // "" means every cancer type
  var phaseFilter = "";      // "" means every phase
  var centerFilter = "";     // "" means every center
  var OTHER = "Other or several cancer types";
  var NO_PHASE = "No phase listed";
  var PHASES = ["Phase 1", "Phase 2", "Phase 3", "Phase 4", NO_PHASE];
  try { if (window.localStorage.getItem("tu-view") === "new") view = "new"; } catch (e) { /* private mode */ }

  function plural(count, word) { return count + " " + word + (count === 1 ? "" : "s"); }
  function slug(text) { return text.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, ""); }
  function isListed(alert) { return alert.source === "center_list"; }

  function typesOf(alert) { return alert.cancer_types && alert.cancer_types.length ? alert.cancer_types : [OTHER]; }
  function typeOk(alert) { return !typeFilter || typesOf(alert).indexOf(typeFilter) !== -1; }
  /* "Phase 1/2" counts as Phase 1 and as Phase 2; "Early Phase 1" as Phase 1. Studies the
     registry gives no phase for (observational ones, for example) get their own label. */
  function phasesOf(alert) {
    var found = String(alert.phase || "").match(/[1-4]/g);
    return found ? found.map(function (n) { return "Phase " + n; }) : [NO_PHASE];
  }
  function phaseOk(alert) { return !phaseFilter || phasesOf(alert).indexOf(phaseFilter) !== -1; }
  function centerOk(alert) { return !centerFilter || alert.institution === centerFilter; }
  function trialCount(items) {
    // One study open at three centers is three rows but one trial.
    var studies = {};
    items.forEach(function (a) { studies[a.nct_id] = true; });
    return Object.keys(studies).length;
  }

  /* The menus above the list. Each one left on its first choice lets everything through. */
  function menusOk(alert) {
    if (filterDesign.value && alert.study_design !== filterDesign.value) return false;
    if (filterMasking.value && alert.masking !== filterMasking.value) return false;
    if (filterStatus.value && alert.ctgov_status !== filterStatus.value) return false;
    if (filterSource.value && (filterSource.value === "listed") !== isListed(alert)) return false;
    if (filterNote.value && !alert.note) return false;
    return true;
  }

  /* A menu offers only what the registry actually says about the trials on the list. */
  function fillMenu(select, order, values) {
    var names = order.filter(function (name) { return values[name]; })
      .concat(Object.keys(values).filter(function (name) { return order.indexOf(name) === -1; }).sort());
    if (select.value && names.indexOf(select.value) === -1) names.push(select.value);
    var wanted = [""].concat(names).join("|");
    var have = Array.prototype.map.call(select.options, function (o) { return o.value; }).join("|");
    if (wanted === have) return;
    var picked = select.value;
    select.textContent = "";
    select.appendChild(el("option", { value: "", text: select.getAttribute("data-any") }));
    names.forEach(function (name) { select.appendChild(el("option", { value: name, text: name })); });
    select.value = picked;
  }

  function renderMenus() {
    var designs = {}, maskings = {}, statuses = {};
    alerts.forEach(function (alert) {
      if (alert.study_design) designs[alert.study_design] = true;
      if (alert.masking) maskings[alert.masking] = true;
      if (alert.ctgov_status) statuses[alert.ctgov_status] = true;
    });
    fillMenu(filterDesign, ["Randomized", "Non-randomized", "Single arm", "Observational", "Expanded access"], designs);
    fillMenu(filterMasking, ["Open label", "Blinded"], maskings);
    fillMenu(filterStatus, ["Recruiting", "Not yet recruiting", "Enrolling by invitation", "Active, not recruiting"], statuses);
    var any = false;
    menus.forEach(function (select) {
      select.classList.toggle("is-on", !!select.value);
      if (select.value) any = true;
    });
    filterClear.hidden = !any;
  }

  function matchesSearch(alert) {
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
    var byType = {};
    shown.forEach(function (alert) {
      typesOf(alert).forEach(function (type) { (byType[type] = byType[type] || []).push(alert); });
    });
    var names = orderTypes(Object.keys(byType));
    if (typeFilter) names = names.filter(function (name) { return name === typeFilter; });

    names.forEach(function (name) {
      var items = byType[name];
      var id = "type-" + slug(name);
      var closed = !!closedTypes[name];
      var confirmed = items.filter(function (a) { return !isListed(a); }).length;
      var trials = trialCount(items);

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
        el("span", { class: "type-meta", text: plural(trials, "trial") + " · " + plural(Object.keys(byCenter).length, "center") +
          (confirmed ? " · " + confirmed + " confirmed by text" : "") }));

      groups.appendChild(el("section", { class: "type-group", id: id }, el("h3", { class: "type-title" }, head), body));
    });
  }

  function orderTypes(names) {
    return typeOrder.filter(function (name) { return names.indexOf(name) !== -1; })
      .concat(names.filter(function (name) { return typeOrder.indexOf(name) === -1; }).sort());
  }

  /* One label in the left rail. Pressing it narrows the list, like a mail label. */
  function railItem(label, count, pressed, onPick) {
    return el("li", null, el("button", { class: "rail-item", type: "button", "aria-pressed": pressed ? "true" : "false", onclick: onPick },
      el("span", { class: "rail-name", text: label }), el("span", { class: "rail-count", text: String(count) })));
  }

  function fillRail(holder, items) {
    // Keep the keyboard where it was: the buttons are rebuilt each time.
    var focused = holder.contains(document.activeElement)
      ? Array.prototype.indexOf.call(holder.querySelectorAll("button"), document.activeElement) : -1;
    holder.textContent = "";
    items.forEach(function (item) { holder.appendChild(item); });
    if (focused !== -1 && holder.querySelectorAll("button")[focused]) holder.querySelectorAll("button")[focused].focus();
  }

  function renderRail(found) {
    // Counts follow the search and the other labels, so a number is what a click would show.
    var forTypes = found.filter(phaseOk).filter(centerOk);
    var forPhases = found.filter(typeOk).filter(centerOk);
    var forCenters = found.filter(typeOk).filter(phaseOk);
    var typeNames = {}, phaseNames = {}, centerNames = {};
    alerts.forEach(function (alert) {
      typesOf(alert).forEach(function (name) { typeNames[name] = true; });
      phasesOf(alert).forEach(function (name) { phaseNames[name] = true; });
      centerNames[alert.institution] = true;
    });

    var types = [railItem("All trials", trialCount(forTypes), !typeFilter, function () { pickType(""); })];
    orderTypes(Object.keys(typeNames)).forEach(function (name) {
      var inType = forTypes.filter(function (a) { return typesOf(a).indexOf(name) !== -1; });
      types.push(railItem(name === OTHER ? "Other or several" : name.replace(/ cancer$/, ""), trialCount(inType),
        typeFilter === name, function () { pickType(name); }));
    });
    fillRail(railTypes, types);

    var phases = [railItem("All phases", trialCount(forPhases), !phaseFilter, function () { pickPhase(""); })];
    PHASES.filter(function (name) { return phaseNames[name]; }).forEach(function (name) {
      var inPhase = forPhases.filter(function (a) { return phasesOf(a).indexOf(name) !== -1; });
      phases.push(railItem(name, trialCount(inPhase), phaseFilter === name, function () { pickPhase(name); }));
    });
    fillRail(railPhases, phases);

    var centers = [railItem("All centers", forCenters.length, !centerFilter, function () { pickCenter(""); })];
    Object.keys(centerNames).sort(function (a, b) { return a.localeCompare(b); }).forEach(function (name) {
      centers.push(railItem(name, forCenters.filter(function (a) { return a.institution === name; }).length,
        centerFilter === name, function () { pickCenter(name); }));
    });
    fillRail(railCenters, centers);
  }

  function pickType(name) {
    typeFilter = name;
    if (name) delete closedTypes[name];   // picking a folded-away type opens it
    render();
  }
  function pickPhase(name) { phaseFilter = name; render(); }
  function pickCenter(name) { centerFilter = name; render(); }

  function render(freshIds) {
    renderMenus();
    var found = alerts.filter(matchesSearch).filter(menusOk);
    var shown = found.filter(typeOk).filter(phaseOk).filter(centerOk);
    var byType = view === "type";
    groups.hidden = !byType || !shown.length;
    list.hidden = byType || !shown.length;
    viewType.setAttribute("aria-pressed", byType ? "true" : "false");
    viewNew.setAttribute("aria-pressed", byType ? "false" : "true");
    if (byType) renderGroups(shown, freshIds); else renderNewest(shown, freshIds);
    renderRail(found);

    empty.hidden = alerts.length !== 0;
    nomatch.hidden = !(alerts.length !== 0 && shown.length === 0);
    foot.hidden = !shown.length;
    title.textContent = (typeFilter || "Open trials") + (phaseFilter ? " · " + phaseFilter : "") +
      (centerFilter ? " at " + centerFilter : "");

    var centers = {}, confirmed = 0, listed = 0;
    alerts.forEach(function (alert) {
      centers[alert.institution] = true;
      if (isListed(alert)) listed += 1; else confirmed += 1;
    });
    if (!alerts.length) summary.textContent = "";
    else if (shown.length !== alerts.length) summary.textContent = "Showing " + shown.length + " of " + plural(alerts.length, "listing");
    else {
      summary.textContent = plural(alerts.length, "listing") + " at " + plural(Object.keys(centers).length, "center") + " · " +
        (confirmed ? confirmed + " confirmed by a physician's text" + (listed ? " · " + listed + " from center lists" : "")
          : "all from center trial lists so far");
    }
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
          return items.map(function (a) { return [a.id, a.note || "", a.registry_updated || "", a.ctgov_status || "", a.study_design || "", a.masking || ""].join("|"); }).join(",");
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

  search.addEventListener("input", function () { render(); });
  document.getElementById("feed-form").addEventListener("submit", function (event) { event.preventDefault(); });
  menus.forEach(function (select) { select.addEventListener("change", function () { render(); }); });
  function clearMenus() { menus.forEach(function (select) { select.value = ""; }); }
  filterClear.addEventListener("click", function () { clearMenus(); render(); });
  document.getElementById("feed-clear").addEventListener("click", function () {
    search.value = "";
    typeFilter = "";
    phaseFilter = "";
    centerFilter = "";
    clearMenus();
    render();
  });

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
