(function () {
  "use strict";
  var STORAGE_KEY = "backtrace-theme";
  var root = document.documentElement;

  function readStoredTheme() {
    try {
      var val = window.localStorage.getItem(STORAGE_KEY);
      if (val === "light" || val === "dark") {
        return val;
      }
    } catch (_err) {
      // Ignore private-mode storage restrictions.
    }
    return "dark";
  }

  function applyTheme(theme) {
    var next = theme === "light" ? "light" : "dark";
    root.setAttribute("data-theme", next);
    try {
      window.localStorage.setItem(STORAGE_KEY, next);
    } catch (_err) {
      // Ignore storage errors.
    }
    var metaTheme = document.querySelector('meta[name="theme-color"]');
    if (metaTheme) {
      metaTheme.setAttribute("content", next === "light" ? "#f6f8fa" : "#0D1117");
    }
    return next;
  }

  applyTheme(readStoredTheme());

  window.BackTraceTheme = {
    get: function () {
      return root.getAttribute("data-theme") === "light" ? "light" : "dark";
    },
    set: applyTheme,
    toggle: function () {
      return applyTheme(this.get() === "dark" ? "light" : "dark");
    }
  };
})();
