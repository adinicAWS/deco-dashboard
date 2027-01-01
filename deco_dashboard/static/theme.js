// Theme choice for the full page: "auto" (follow the system), "light" or "dark".
// Loaded in the <head> so the saved choice is applied before the first paint.
(function () {
  var KEY = "deco-theme";
  var ORDER = ["auto", "light", "dark"];

  function read() {
    try {
      var value = localStorage.getItem(KEY);
      return value === "light" || value === "dark" ? value : "auto";
    } catch (e) {
      return "auto"; // storage blocked: the choice lasts for this visit only
    }
  }

  function apply(theme) {
    var root = document.documentElement;
    if (theme === "auto") root.removeAttribute("data-theme");
    else root.setAttribute("data-theme", theme);
  }

  function save(theme) {
    try {
      if (theme === "auto") localStorage.removeItem(KEY);
      else localStorage.setItem(KEY, theme);
    } catch (e) {}
  }

  function next(theme) {
    return ORDER[(ORDER.indexOf(theme) + 1) % ORDER.length];
  }

  window.decoTheme = { read: read, apply: apply, save: save, next: next };
  apply(read());
})();
