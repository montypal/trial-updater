/* Physician sign-up form. Sends the details to the server; the team approves
   each sign-up before any text message goes out. */
(function () {
  "use strict";
  var form = document.getElementById("join-form");
  if (!form) return;
  var center = document.getElementById("j-center");
  var otherWrap = document.getElementById("j-other-wrap");
  var other = document.getElementById("j-other");
  var errorBox = document.getElementById("join-error");
  var button = document.getElementById("join-submit");
  var done = document.getElementById("join-done");

  center.addEventListener("change", function () {
    otherWrap.hidden = center.value !== "other";
    if (!otherWrap.hidden) other.focus();
  });

  function fail(message) {
    errorBox.textContent = message;
    errorBox.hidden = false;
    button.disabled = false;
    button.textContent = "Sign up";
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    errorBox.hidden = true;
    var institution = center.value === "other" ? other.value.trim() : center.value;
    if (!institution) { fail("Please choose your cancer center."); return; }
    if (!document.getElementById("j-consent").checked) { fail("Please tick the box to agree before signing up."); return; }
    button.disabled = true;
    button.textContent = "Sending";
    fetch("/api/join", {
      method: "POST",
      headers: { "Content-Type": "application/json", Accept: "application/json", "X-Requested-With": "TrialUpdater" },
      body: JSON.stringify({
        first_name: document.getElementById("j-first").value,
        last_name: document.getElementById("j-last").value,
        institution: institution,
        phone: document.getElementById("j-phone").value,
        website: document.getElementById("j-website").value,
        consent: true
      })
    }).then(function (response) {
      return response.json().catch(function () { return {}; }).then(function (data) {
        if (!response.ok) throw new Error(data.error || "Something went wrong. Please try again.");
        form.hidden = true;
        done.hidden = false;
        done.focus();
      });
    }).catch(function (error) {
      fail(error.message === "Failed to fetch" ? "Can't reach the server. Please try again." : error.message);
    });
  });
})();
