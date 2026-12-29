/* Shared helpers. Everything is built with DOM nodes and textContent, never
   innerHTML, so text that came from a phone can never run as code. */
(function () {
  "use strict";

  function el(tag, attrs) {
    var node = document.createElement(tag);
    if (attrs) {
      Object.keys(attrs).forEach(function (key) {
        var value = attrs[key];
        if (value === null || value === undefined || value === false) return;
        if (key === "class") node.className = value;
        else if (key === "text") node.textContent = value;
        else if (key.indexOf("on") === 0) node.addEventListener(key.slice(2), value);
        else node.setAttribute(key, value === true ? "" : value);
      });
    }
    for (var i = 2; i < arguments.length; i++) {
      var child = arguments[i];
      if (child === null || child === undefined || child === false) continue;
      node.appendChild(typeof child === "string" ? document.createTextNode(child) : child);
    }
    return node;
  }

  function formatWhen(iso) {
    if (!iso) return "";
    var date = new Date(iso);
    if (isNaN(date)) return "";
    return date.toLocaleString([], { month: "short", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit" });
  }

  function formatDay(iso) {
    if (!iso) return "";
    var date = new Date(iso);
    if (isNaN(date)) return "";
    return date.toLocaleDateString([], { weekday: "short", month: "short", day: "numeric" });
  }

  /* Inbox-style time: just the time today, the day this year, the full date before that. */
  function formatShort(iso) {
    if (!iso) return "";
    var date = new Date(iso);
    if (isNaN(date)) return "";
    var now = new Date();
    if (date.toDateString() === now.toDateString()) return date.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
    if (date.getFullYear() === now.getFullYear()) return date.toLocaleDateString([], { month: "short", day: "numeric" });
    return date.toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" });
  }

  function isRecent(iso, hours) {
    var date = new Date(iso);
    return !isNaN(date) && Date.now() - date.getTime() < hours * 3600 * 1000;
  }

  /* The name people know a study by: its acronym if it has one, else its title. */
  function studyName(alert) {
    return alert.acronym || alert.title;
  }

  /* What ClinicalTrials.gov currently says, set beside what the physician told us. */
  function registryLine(alert) {
    var line = el("p", { class: "registry" });
    if (!alert.ctgov_status) {
      line.appendChild(document.createTextNode("Matched to ClinicalTrials.gov record " + alert.nct_id + "."));
      return line;
    }
    line.appendChild(document.createTextNode("ClinicalTrials.gov lists this study as "));
    line.appendChild(el("strong", { text: alert.ctgov_status }));
    if (alert.site_listed === 1) {
      line.appendChild(document.createTextNode(alert.site_status
        ? " and " + alert.institution + " as " + alert.site_status.toLowerCase() + "."
        : " and includes " + alert.institution + " as a site."));
    } else if (alert.site_listed === 0) {
      line.className += " is-behind";
      line.appendChild(document.createTextNode(", but we could not find " + alert.institution + " among the sites listed there yet."));
    } else {
      line.appendChild(document.createTextNode("."));
    }
    return line;
  }

  /* One alert, laid out like a row in an inbox: who it is from, the subject, when.
     Clicking the row opens the full alert underneath it.
     options: fresh (just arrived), open (start expanded), example (made-up sample,
     so no registry link), onToggle(id, isOpen). */
  function alertCard(alert, options) {
    options = options || {};
    var conditions = (alert.conditions || "").split(";").map(function (s) { return s.trim(); }).filter(Boolean);
    var hasPhase = alert.phase && alert.phase !== "Not applicable";
    // An entry from a center's trial list has no physician behind it, and must never look as if it had.
    var listed = alert.source === "center_list";
    var unread = !listed && (options.example || isRecent(alert.created_at, 72));
    var bodyId = "alert-body-" + (options.example ? "example" : alert.id);

    // A long title is cut short in the row so "is open at ..." still fits; the full title shows when opened.
    var rowName = studyName(alert) || "";
    if (rowName.length > 58) rowName = rowName.slice(0, 55).replace(/[\s,;:(]+$/, "") + "…";
    var snippet = alert.acronym ? alert.title : [hasPhase ? alert.phase : "", conditions[0] || ""].filter(Boolean).join(" · ");
    var subject = el("span", { class: "alert-subject" },
      options.example ? el("span", { class: "tag", text: "Example" }) : null,
      el("strong", { text: rowName }),
      listed ? " is on its open-trial list" : " is open at " + alert.institution,
      snippet ? el("span", { class: "alert-snippet", text: " · " + snippet }) : null);

    var row = el("button", {
      class: "alert-row", type: "button", "aria-expanded": options.open ? "true" : "false", "aria-controls": bodyId
    },
      el("span", { class: "alert-dot", "aria-hidden": "true" }),
      el("span", { class: "alert-from", text: listed ? alert.institution : alert.physician_display }),
      subject,
      el("time", { class: "alert-when", datetime: alert.created_at, title: formatWhen(alert.created_at), text: formatShort(alert.created_at) }),
      el("span", { class: "alert-caret", "aria-hidden": "true" }));

    var chips = el("ul", { class: "chips" });
    chips.appendChild(el("li", null, options.example
      ? el("span", { class: "chip chip-nct", text: alert.nct_id })
      : el("a", {
        class: "chip chip-nct", href: "https://clinicaltrials.gov/study/" + encodeURIComponent(alert.nct_id),
        target: "_blank", rel: "noopener", text: alert.nct_id + " ↗"
      })));
    if (hasPhase) chips.appendChild(el("li", { class: "chip", text: alert.phase }));
    conditions.slice(0, 3).forEach(function (condition) { chips.appendChild(el("li", { class: "chip", text: condition })); });

    var detail = el("div", { class: "alert-detail" },
      el("p", { class: "alert-headline" },
        listed ? null : alert.physician_display + " wants to let you know that ",
        el("strong", { text: studyName(alert) }),
        listed ? " is listed as open at " : " is open at ",
        el("strong", { text: alert.institution }),
        "."),
      alert.acronym ? el("p", { class: "alert-title", text: alert.title }) : null,
      chips,
      registryLine(alert),
      el("p", {
        class: "alert-meta",
        text: listed
          ? "From TrialTree's list of trials open at this center, added " + formatWhen(alert.created_at) +
            ". No physician has confirmed it by text yet."
          : "Confirmed by text" + (alert.source === "screenshot" ? " (screenshot)" : "") + " on " + formatWhen(alert.created_at)
      }));

    var item = el("li", {
      class: "alert-card" + (listed ? " is-listed" : "") + (unread ? " is-unread" : "") + (options.open ? " is-open" : "") + (options.fresh ? " is-new" : ""),
      "data-id": alert.id
    }, row, el("div", { class: "alert-body", id: bodyId }, el("div", { class: "alert-body-inner" }, detail)));

    row.addEventListener("click", function () {
      var open = !item.classList.contains("is-open");
      item.classList.toggle("is-open", open);
      row.setAttribute("aria-expanded", open ? "true" : "false");
      if (options.onToggle) options.onToggle(alert.id, open);
    });
    return item;
  }

  window.TU = {
    el: el, formatWhen: formatWhen, formatDay: formatDay, formatShort: formatShort,
    alertCard: alertCard, studyName: studyName
  };
})();
