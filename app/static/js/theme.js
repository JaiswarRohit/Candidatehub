/* Light/dark theme switch. Saved in a cookie (the server renders it) and in localStorage, because Firebase
   Hosting drops every cookie except __session. Loaded in <head>, so the saved theme applies before first paint. */
(function () {
  const root = document.documentElement;
  let saved = null;
  try { saved = localStorage.getItem("ch_theme"); } catch (e) { /* storage blocked: cookie only */ }
  if (saved === "dark" || saved === "light") root.dataset.theme = saved;

  document.addEventListener("DOMContentLoaded", function () {
    document.querySelectorAll("[data-theme-toggle]").forEach(function (btn) {
      btn.setAttribute("aria-pressed", String(root.dataset.theme === "dark"));
      btn.addEventListener("click", function () {
        const theme = root.dataset.theme === "dark" ? "light" : "dark";
        root.dataset.theme = theme;
        document.cookie = "ch_theme=" + theme + "; path=/; max-age=31536000; SameSite=Lax";
        try { localStorage.setItem("ch_theme", theme); } catch (e) { /* cookie still set */ }
        btn.setAttribute("aria-pressed", String(theme === "dark"));
      });
    });
  });
})();
