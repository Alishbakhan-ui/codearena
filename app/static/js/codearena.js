/*
  CodeArena UI helpers (loaded at the end of base.html, after Bootstrap's JS).

  1. Light/dark toggle. The first choice comes from the tiny inline script in
     <head> (saved choice, else the system setting), so the page never flashes
     the wrong theme. A click saves the choice in localStorage.
  2. Tabs that keep the open tab in the URL hash (problem page).
  3. "Try code" remembers the last language used.
  4. Split workspace (solve page, Try code): a drag handle between the two
     columns. Mouse, touch and pen drag it; the arrow keys move it by 2%,
     Home/End to the limits. The width is remembered in localStorage.
  5. Sections folded on small screens (<details data-ca-open-wide>): open on
     wide screens (1200px+, where the solve page is a split view), folded
     below. Without JavaScript they stay open.
  6. While a background job runs ([data-ca-auto-reload] on the problem page:
     reference check, AI test case helper), poll its JSON status every 2 s
     (data-status-url) and reload the page ONCE when a job listed in data-jobs
     has finished. location.reload() keeps the #hash, so the same tab opens
     (a <meta refresh> with a hash only jumps to the hash). A network error
     is retried quietly; after 10 minutes, or if the server refuses (e.g. 403),
     polling stops and a "Still working? Refresh the page" note is shown.

  localStorage can throw (private mode, blocked storage), so every access is
  wrapped in try/catch and the page still works without it.
*/
(function () {
  "use strict";

  var THEME_KEY = "codearena-theme";
  var LANGUAGE_KEY = "codearena-try-language";
  var root = document.documentElement;

  function readStorage(key) {
    try {
      return window.localStorage.getItem(key);
    } catch (error) {
      return null;
    }
  }

  function writeStorage(key, value) {
    try {
      window.localStorage.setItem(key, value);
    } catch (error) {
      /* Storage unavailable: the choice just is not remembered. */
    }
  }

  /* ---- 1. Theme ------------------------------------------------------- */

  function systemTheme() {
    return window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  }

  function currentTheme() {
    return root.getAttribute("data-bs-theme") === "dark" ? "dark" : "light";
  }

  function applyTheme(theme) {
    root.setAttribute("data-bs-theme", theme);
    var next = theme === "dark" ? "light" : "dark";
    var buttons = document.querySelectorAll("[data-ca-theme-toggle]");
    for (var i = 0; i < buttons.length; i++) {
      buttons[i].setAttribute("aria-label", "Switch to " + next + " mode");
      buttons[i].setAttribute("title", "Switch to " + next + " mode");
    }
  }

  document.addEventListener("click", function (event) {
    var button = event.target.closest ? event.target.closest("[data-ca-theme-toggle]") : null;
    if (!button) return;
    var next = currentTheme() === "dark" ? "light" : "dark";
    writeStorage(THEME_KEY, next);
    applyTheme(next);
  });

  // Follow the system setting while the user has not picked a theme.
  if (window.matchMedia) {
    var media = window.matchMedia("(prefers-color-scheme: dark)");
    var onSystemChange = function () {
      var saved = readStorage(THEME_KEY);
      if (saved !== "light" && saved !== "dark") applyTheme(systemTheme());
    };
    if (media.addEventListener) media.addEventListener("change", onSystemChange);
    else if (media.addListener) media.addListener(onSystemChange);
  }

  applyTheme(currentTheme());

  /* ---- 2. Tabs in the URL hash --------------------------------------- */

  function initHashTabs(container) {
    if (!window.bootstrap || !window.bootstrap.Tab) return;

    // Show the tab that contains the element with this id (a tab pane, or a
    // section inside one, e.g. #reference-solution). Returns true if found.
    function showTabFor(id, scroll) {
      if (!id) return false;
      var target = document.getElementById(id);
      if (!target) return false;
      var pane = target.classList.contains("tab-pane") ? target : target.closest(".tab-pane");
      if (!pane || !pane.id) return false;
      var trigger = container.querySelector('[data-bs-target="#' + pane.id + '"]');
      if (!trigger) return false;
      window.bootstrap.Tab.getOrCreateInstance(trigger).show();
      if (scroll && target !== pane) {
        window.setTimeout(function () { target.scrollIntoView({ block: "start" }); }, 0);
      }
      return true;
    }

    // A form shown again with errors opens its own tab; otherwise use the hash.
    var hash = "";
    try {
      hash = decodeURIComponent(window.location.hash.slice(1));
    } catch (error) {
      hash = "";
    }
    if (!showTabFor(container.getAttribute("data-ca-initial-tab"), false)) {
      showTabFor(hash, true);
    }

    // Clicking a tab writes it into the hash, so a reload keeps it open.
    var triggers = container.querySelectorAll('[data-bs-toggle="tab"]');
    for (var i = 0; i < triggers.length; i++) {
      triggers[i].addEventListener("click", function () {
        var id = this.getAttribute("data-bs-target").slice(1);
        if (window.history && window.history.replaceState) {
          window.history.replaceState(null, "", "#" + id);
        }
      });
    }

    // In-page links such as <a href="#test-cases"> switch tabs too.
    window.addEventListener("hashchange", function () {
      showTabFor(window.location.hash.slice(1), true);
    });
  }

  var tabContainers = document.querySelectorAll("[data-ca-tabs]");
  for (var t = 0; t < tabContainers.length; t++) initHashTabs(tabContainers[t]);

  /* ---- 3. Remember the "Try code" language ---------------------------- */

  var languageForms = document.querySelectorAll("form[data-ca-remember-language]");
  for (var f = 0; f < languageForms.length; f++) {
    (function (form) {
      var select = form.querySelector('select[name="language"]');
      if (!select) return;

      // "keep": the form came back with the user's own input; do not change it.
      if (form.getAttribute("data-ca-remember-language") !== "keep") {
        var saved = readStorage(LANGUAGE_KEY);
        for (var o = 0; saved && o < select.options.length; o++) {
          if (select.options[o].value === saved) {
            select.value = saved;
            break;
          }
        }
      }

      var save = function () { writeStorage(LANGUAGE_KEY, select.value); };
      select.addEventListener("change", save);
      form.addEventListener("submit", save);
    })(languageForms[f]);
  }

  /* ---- 4. Split workspace drag handle --------------------------------- */

  var SPLIT_MIN = 25;
  var SPLIT_MAX = 70;

  function initSplit(split) {
    var handle = split.querySelector("[data-ca-split-handle]");
    if (!handle) return;
    var key = "codearena-split:" + (split.getAttribute("data-ca-split") || "default");
    var fallback = Number(split.getAttribute("data-ca-split-default")) || 45;

    function clamp(value) { return Math.min(SPLIT_MAX, Math.max(SPLIT_MIN, value)); }

    function apply(percent, remember) {
      percent = Math.round(clamp(percent) * 10) / 10;
      split.style.setProperty("--ca-split-left", percent + "%");
      handle.setAttribute("aria-valuenow", String(Math.round(percent)));
      handle.setAttribute("aria-valuetext", "Problem column " + Math.round(percent) + "% wide");
      if (remember) writeStorage(key, String(percent));
      return percent;
    }

    var saved = Number(readStorage(key));
    var current = apply(saved >= SPLIT_MIN && saved <= SPLIT_MAX ? saved : fallback, false);

    function percentAt(clientX) {
      var box = split.getBoundingClientRect();
      return box.width > 0 ? ((clientX - box.left) / box.width) * 100 : current;
    }

    var dragging = false;

    handle.addEventListener("pointerdown", function (event) {
      if (event.button !== undefined && event.button !== 0) return;
      dragging = true;
      try { handle.setPointerCapture(event.pointerId); } catch (error) { /* old browsers */ }
      handle.classList.add("is-dragging");
      split.classList.add("is-dragging");
      event.preventDefault();
    });
    handle.addEventListener("pointermove", function (event) {
      if (dragging) current = apply(percentAt(event.clientX), false);
    });
    function stop() {
      if (!dragging) return;
      dragging = false;
      handle.classList.remove("is-dragging");
      split.classList.remove("is-dragging");
      current = apply(current, true);
    }
    handle.addEventListener("pointerup", stop);
    handle.addEventListener("pointercancel", stop);
    handle.addEventListener("lostpointercapture", stop);

    handle.addEventListener("keydown", function (event) {
      var next = null;
      if (event.key === "ArrowLeft" || event.key === "ArrowDown") next = current - 2;
      else if (event.key === "ArrowRight" || event.key === "ArrowUp") next = current + 2;
      else if (event.key === "Home") next = SPLIT_MIN;
      else if (event.key === "End") next = SPLIT_MAX;
      if (next === null) return;
      event.preventDefault();
      current = apply(next, true);
    });

    // Double-click puts the handle back where it started.
    handle.addEventListener("dblclick", function () { current = apply(fallback, true); });
  }

  var splits = document.querySelectorAll("[data-ca-split]");
  for (var sp = 0; sp < splits.length; sp++) initSplit(splits[sp]);

  /* ---- 5. Open on wide screens, folded on small ones ------------------ */

  var wide = window.matchMedia ? window.matchMedia("(min-width: 1200px)").matches : true;
  var folds = document.querySelectorAll("details[data-ca-open-wide]");
  for (var fd = 0; fd < folds.length; fd++) folds[fd].open = wide;

  /* ---- 6. Reload once when a background job has finished --------------- */

  var POLL_EVERY_MS = 2000;
  var POLL_FOR_MS = 10 * 60 * 1000;

  function initAutoReload(marker) {
    var url = marker.getAttribute("data-status-url");
    var jobs = (marker.getAttribute("data-jobs") || "").split(/\s+/).filter(Boolean);
    var note = marker.querySelector("[data-ca-auto-reload-note]");
    var refresh = marker.querySelector("[data-ca-reload-page]");
    var stopAt = Date.now() + POLL_FOR_MS;
    var reloading = false;

    if (refresh) refresh.addEventListener("click", function () { window.location.reload(); });
    if (!url || !jobs.length || !window.fetch) return;

    function giveUp() {
      if (note) note.hidden = false;
    }

    function finished(data) {
      for (var j = 0; j < jobs.length; j++) {
        if (data[jobs[j]] === false) return true;
      }
      return false;
    }

    function next() {
      if (Date.now() >= stopAt) giveUp();
      else window.setTimeout(poll, POLL_EVERY_MS);
    }

    function poll() {
      fetch(url, { credentials: "same-origin", cache: "no-store", headers: { "Accept": "application/json" } })
        .then(function (response) {
          if (!response.ok) {
            // Refused or not found: the page cannot follow the job. Stop; never reload in a loop.
            var error = new Error("HTTP " + response.status);
            error.stop = response.status < 500;
            throw error;
          }
          return response.json();
        })
        .then(function (data) {
          if (finished(data)) {
            if (!reloading) {
              reloading = true;
              window.location.reload(); // Once: the new page lists only the jobs still running.
            }
            return;
          }
          next();
        })
        .catch(function (error) {
          if (error && error.stop) giveUp();
          else next(); // Network error or a 5xx: keep trying quietly.
        });
    }

    window.setTimeout(poll, POLL_EVERY_MS);
  }

  var autoReload = document.querySelector("[data-ca-auto-reload]");
  if (autoReload) initAutoReload(autoReload);
})();
