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

  function alertCard(alert, options) {
    options = options || {};
    var meta = el("div", { class: "alert-meta" });
    if (isRecent(alert.created_at, 72)) meta.appendChild(el("span", { class: "badge badge-new", text: "New" }));
    meta.appendChild(el("span", { text: "Confirmed by text" + (alert.source === "screenshot" ? " (screenshot)" : "") + " · " + formatWhen(alert.created_at) }));

    var headline = el("p", { class: "alert-headline" },
      alert.physician_display + " wants to let you know that ",
      el("strong", { text: studyName(alert) }),
      " is open at ",
      el("strong", { text: alert.institution }),
      ".");

    var chips = el("ul", { class: "chips" });
    chips.appendChild(el("li", null, el("a", {
      class: "chip chip-nct", href: "https://clinicaltrials.gov/study/" + encodeURIComponent(alert.nct_id),
      target: "_blank", rel: "noopener", text: alert.nct_id + " ↗"
    })));
    if (alert.phase && alert.phase !== "Not applicable") chips.appendChild(el("li", { class: "chip", text: alert.phase }));
    (alert.conditions || "").split(";").map(function (s) { return s.trim(); }).filter(Boolean).slice(0, 3)
      .forEach(function (condition) { chips.appendChild(el("li", { class: "chip", text: condition })); });

    return el("li", { class: "alert-card" + (options.fresh ? " is-new" : ""), "data-id": alert.id },
      meta,
      headline,
      alert.acronym ? el("p", { class: "alert-title", text: alert.title }) : null,
      chips,
      registryLine(alert));
  }

  window.TU = { el: el, formatWhen: formatWhen, formatDay: formatDay, alertCard: alertCard, studyName: studyName };
})();
