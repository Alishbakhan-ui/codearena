/*
  CodeArena UI helpers (loaded at the end of base.html, after Bootstrap's JS).

  1. Light/dark toggle. The first choice comes from the tiny inline script in
     <head> (saved choice, else the system setting), so the page never flashes
     the wrong theme. A click saves the choice in localStorage.
  2. Tabs that keep the open tab in the URL hash (problem page).
  3. "Try code" remembers the last language used.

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
})();
