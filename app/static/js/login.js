/* Login and first-user bootstrap form handling */

document.addEventListener("DOMContentLoaded", function () {
  const CH = window.CandidateHub;
  const loginCard = document.getElementById("loginCard");
  const nextUrl = loginCard ? loginCard.getAttribute("data-next") || "/dashboard" : "/dashboard";
  const errorBox = document.getElementById("loginErrorAlert");

  const loginForm = document.getElementById("loginForm");
  if (loginForm) {
    loginForm.addEventListener("submit", async function (ev) {
      ev.preventDefault();
      CH.hideAlert(errorBox);
      const submitBtn = document.getElementById("loginSubmitBtn");
      submitBtn.disabled = true;
      submitBtn.textContent = "Signing in...";

      try {
        await CH.apiFetch("/api/auth/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            email: document.getElementById("loginEmail").value,
            password: document.getElementById("loginPassword").value,
          }),
        });
        window.location.href = nextUrl;
      } catch (err) {
        CH.showAlert(errorBox, err.detail || "Sign in failed.", "err");
        submitBtn.disabled = false;
        submitBtn.textContent = "Sign In";
      }
    });
  }

  const toggleBtn = document.getElementById("toggleBootstrapBtn");
  const bootstrapForm = document.getElementById("bootstrapForm");
  if (toggleBtn && bootstrapForm) {
    toggleBtn.addEventListener("click", function () {
      bootstrapForm.classList.toggle("hidden");
    });

    bootstrapForm.addEventListener("submit", async function (ev) {
      ev.preventDefault();
      CH.hideAlert(errorBox);
      const btn = document.getElementById("bootstrapSubmitBtn");
      btn.disabled = true;
      btn.textContent = "Creating account...";

      try {
        await CH.apiFetch("/api/auth/register", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            full_name: document.getElementById("regName").value,
            email: document.getElementById("regEmail").value,
            password: document.getElementById("regPassword").value,
          }),
        });
        window.location.href = nextUrl;
      } catch (err) {
        CH.showAlert(errorBox, err.detail || "Could not create account.", "err");
        btn.disabled = false;
        btn.textContent = "Create Account & Sign In";
      }
    });
  }
});
