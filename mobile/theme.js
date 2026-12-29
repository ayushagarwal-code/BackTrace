"use strict";

/* BackTrace Mobile v1.0.1 — zero-FOUC strict-CSP theme bootstrapper. */

(function () {
  var STORAGE_KEY = "backtrace-mobile-theme";
  var DEFAULT_THEME = "dark";
  var DARK_BG = "#0D1117";
  var LIGHT_BG = "#f6f8fa";
  var root = document.documentElement;
  var transitionTimer = null;

  function readStoredTheme() {
    try {
      var val = window.localStorage.getItem(STORAGE_KEY);
      if (val === "light" || val === "dark") {
        return val;
      }
    } catch (_err) {
      /* Ignore storage restrictions. */
    }
    return DEFAULT_THEME;
  }

  function syncMetaTheme(theme) {
    var meta = document.getElementById("meta-theme-color");
    if (meta) {
      meta.setAttribute("content", theme === "light" ? LIGHT_BG : DARK_BG);
    }
  }

  function syncToggleUI(theme) {
    var isLight = theme === "light";
    var topBtn = document.getElementById("btn-theme-toggle");
    if (topBtn) {
      topBtn.setAttribute("aria-pressed", isLight ? "true" : "false");
      topBtn.setAttribute("aria-label", isLight ? "Switch to dark theme" : "Switch to light theme");
      topBtn.setAttribute("title", isLight ? "Switch to dark theme" : "Switch to light theme");
    }
    var segDark = document.getElementById("btn-theme-dark");
    var segLight = document.getElementById("btn-theme-light");
    if (segDark && segLight) {
      segDark.classList.toggle("is-active", !isLight);
      segDark.setAttribute("aria-pressed", !isLight ? "true" : "false");
      segLight.classList.toggle("is-active", isLight);
      segLight.setAttribute("aria-pressed", isLight ? "true" : "false");
    }
  }

  function applyTheme(theme, persist, animate) {
    var next = theme === "light" ? "light" : "dark";
    if (animate) {
      root.classList.add("theme-transitioning");
      if (transitionTimer) window.clearTimeout(transitionTimer);
      transitionTimer = window.setTimeout(function () {
        root.classList.remove("theme-transitioning");
        transitionTimer = null;
      }, 240);
    }
    root.setAttribute("data-theme", next);
    if (persist) {
      try {
        window.localStorage.setItem(STORAGE_KEY, next);
      } catch (_err) {
        /* Ignore storage restrictions. */
      }
    }
    syncMetaTheme(next);
    syncToggleUI(next);
    return next;
  }

  applyTheme(readStoredTheme(), false, false);

  window.BackTraceTheme = {
    get: function () {
      return root.getAttribute("data-theme") === "light" ? "light" : "dark";
    },
    set: function (theme) {
      return applyTheme(theme, true, true);
    },
    toggle: function () {
      var cur = root.getAttribute("data-theme") === "light" ? "light" : "dark";
      return applyTheme(cur === "light" ? "dark" : "light", true, true);
    },
    sync: function () {
      syncToggleUI(window.BackTraceTheme.get());
    },
  };

  function bindControls() {
    var cur = window.BackTraceTheme.get();
    syncMetaTheme(cur);
    syncToggleUI(cur);

    var topBtn = document.getElementById("btn-theme-toggle");
    if (topBtn && !topBtn.dataset.btBound) {
      topBtn.dataset.btBound = "1";
      topBtn.addEventListener("click", function () {
        window.BackTraceTheme.toggle();
      });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bindControls);
  } else {
    bindControls();
  }
})();
