// Runs before the page paints. Dark unless this browser was switched to light.
(() => {
  const root = document.documentElement;
  root.dataset.theme = localStorage.theme === "light" ? "light" : "dark";
  addEventListener("DOMContentLoaded", () => document.getElementById("theme")?.addEventListener("click", () => {
    localStorage.theme = root.dataset.theme = root.dataset.theme === "dark" ? "light" : "dark";
  }));
})();
