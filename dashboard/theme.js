(function () {
  "use strict";
  var root = document.documentElement;
  var button = document.getElementById("themeToggle");
  if (!root || !button) return;

  function setTheme(theme, persist) {
    var selected = theme === "light" ? "light" : "dark";
    root.setAttribute("data-theme", selected);
    button.textContent = selected === "light" ? "☾ Dark mode" : "☀ Light mode";
    button.setAttribute("aria-label", selected === "light" ? "Switch to dark mode" : "Switch to light mode");
    button.setAttribute("aria-pressed", selected === "light" ? "true" : "false");
    if (persist) {
      try { window.localStorage.setItem("athena-theme", selected); } catch (_) { /* Storage may be unavailable. */ }
    }
    try {
      var event = document.createEvent("Event");
      event.initEvent("athena-theme-change", false, false);
      document.dispatchEvent(event);
    } catch (_) { /* Theme remains applied even if event dispatch is unavailable. */ }
  }

  var initial = "dark";
  try {
    var stored = window.localStorage.getItem("athena-theme");
    if (stored === "light" || stored === "dark") initial = stored;
  } catch (_) { /* Keep the default dark theme when storage is unavailable. */ }
  setTheme(initial, false);
  button.addEventListener("click", function () {
    setTheme(root.getAttribute("data-theme") === "light" ? "dark" : "light", true);
  });
})();
