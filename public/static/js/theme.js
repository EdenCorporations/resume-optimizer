// Loaded in the head, before the stylesheet, so the page never flashes the wrong theme.
(function () {
  var root = document.documentElement;
  var saved = null;
  try { saved = localStorage.getItem("theme"); } catch (error) { /* storage blocked */ }
  var system = matchMedia("(prefers-color-scheme: dark)");
  function apply(theme) {
    root.dataset.theme = theme;
    var button = document.getElementById("theme-toggle");
    if (button) button.textContent = theme === "dark" ? "Light theme" : "Dark theme";
  }
  apply(saved || (system.matches ? "dark" : "light"));
  system.addEventListener("change", function (event) {
    if (!saved) apply(event.matches ? "dark" : "light");
  });
  document.addEventListener("DOMContentLoaded", function () {
    apply(root.dataset.theme);
    document.getElementById("theme-toggle").addEventListener("click", function () {
      saved = root.dataset.theme === "dark" ? "light" : "dark";
      try { localStorage.setItem("theme", saved); } catch (error) { /* storage blocked */ }
      apply(saved);
    });
  });
})();
