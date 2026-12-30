/* Light/dark theme switch. The choice is kept in a cookie so the server renders the same theme (no flash). */
document.addEventListener("DOMContentLoaded", function () {
  const root = document.documentElement;
  document.querySelectorAll("[data-theme-toggle]").forEach(function (btn) {
    btn.addEventListener("click", function () {
      const theme = root.dataset.theme === "dark" ? "light" : "dark";
      root.dataset.theme = theme;
      document.cookie = "ch_theme=" + theme + "; path=/; max-age=31536000; SameSite=Lax";
      btn.setAttribute("aria-pressed", String(theme === "dark"));
    });
  });
});
