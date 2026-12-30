/* Shared API helper, DOM utilities (textContent only), auth sign-out, and Add HR Teammate modal */

window.CandidateHub = (function () {
  function ApiError(status, detail) {
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }

  function extractErrorDetail(data, fallbackStatus) {
    if (!data) return "Request failed (HTTP " + fallbackStatus + ").";
    if (typeof data.detail === "string") return data.detail;
    if (Array.isArray(data.detail) && data.detail.length > 0) {
      return data.detail
        .map(function (err) {
          const loc = Array.isArray(err.loc) ? err.loc[err.loc.length - 1] : "";
          return loc ? loc + ": " + err.msg : err.msg;
        })
        .join("; ");
    }
    return "Request failed (HTTP " + fallbackStatus + ").";
  }

  async function apiFetch(url, options) {
    const opts = Object.assign({ credentials: "same-origin" }, options || {});
    const response = await fetch(url, opts);

    if (response.status === 401 && url !== "/api/auth/login") {
      window.location.href = "/login";
      throw new ApiError(401, "Authentication required.");
    }

    let data = null;
    const contentType = response.headers.get("content-type") || "";
    if (contentType.indexOf("application/json") !== -1) {
      data = await response.json();
    }

    if (!response.ok) {
      throw new ApiError(response.status, extractErrorDetail(data, response.status));
    }
    return data;
  }

  function el(tag, className, text) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function clearChildren(node) {
    while (node.firstChild) {
      node.removeChild(node.firstChild);
    }
  }

  function showAlert(container, message, variant) {
    container.className = "alert alert-" + (variant || "err");
    container.textContent = message;
  }

  function hideAlert(container) {
    container.classList.add("hidden");
    container.textContent = "";
  }

  function showTempToast(node, text) {
    if (text) node.textContent = text;
    node.classList.remove("hidden");
    setTimeout(function () {
      node.classList.add("hidden");
    }, 3500);
  }

  function statusBadgeClass(status) {
    if (status === "Shortlisted" || status === "Interview" || status === "open") return "b-green";
    if (status === "New") return "b-blue";
    if (status === "On Hold") return "b-amber";
    return "b-slate";
  }

  function isSafeHttpUrl(url) {
    return typeof url === "string" && /^https?:\/\//i.test(url.trim());
  }

  function formatLocalDate(isoStr) {
    if (!isoStr) return "-";
    const d = new Date(isoStr);
    return Number.isNaN(d.getTime()) ? String(isoStr) : d.toLocaleString();
  }

  function initChrome() {
    // Collapsible side menu; the choice is kept in a cookie so the server renders the same state (no flash).
    const sidebarToggle = document.getElementById("sidebarToggle");
    if (sidebarToggle) {
      const syncToggle = function () {
        const collapsed = document.body.classList.contains("sidebar-collapsed");
        const label = collapsed ? "Expand menu" : "Collapse menu";
        sidebarToggle.setAttribute("aria-expanded", String(!collapsed));
        sidebarToggle.setAttribute("aria-label", label);
        sidebarToggle.title = label;
      };
      syncToggle();
      sidebarToggle.addEventListener("click", function () {
        const collapsed = document.body.classList.toggle("sidebar-collapsed");
        document.cookie = "ch_sidebar=" + (collapsed ? "collapsed" : "open") + "; path=/; max-age=31536000; SameSite=Lax";
        syncToggle();
      });
    }

    // Account menu behind the name / avatar (Add HR teammate, Sign out).
    const userMenuBtn = document.getElementById("userMenuBtn");
    const userMenu = document.getElementById("userMenu");
    if (userMenuBtn && userMenu) {
      const setMenu = function (open) {
        userMenu.classList.toggle("hidden", !open);
        userMenuBtn.setAttribute("aria-expanded", String(open));
      };
      userMenuBtn.addEventListener("click", function (event) {
        event.stopPropagation();
        setMenu(userMenu.classList.contains("hidden"));
        if (!userMenu.classList.contains("hidden")) userMenu.querySelector("button").focus();
      });
      userMenu.addEventListener("click", function () {
        setMenu(false); // the item's own handler still runs
      });
      document.addEventListener("click", function (event) {
        if (!userMenu.contains(event.target)) setMenu(false);
      });
      document.addEventListener("keydown", function (event) {
        if (event.key === "Escape" && !userMenu.classList.contains("hidden")) {
          setMenu(false);
          userMenuBtn.focus();
        }
      });
    }

    const logoutBtn = document.getElementById("logoutBtn");
    if (logoutBtn) {
      logoutBtn.addEventListener("click", async function () {
        logoutBtn.disabled = true;
        try {
          await apiFetch("/api/auth/logout", { method: "POST" });
        } catch (_err) {
          // Proceed to login even if logout threw
        }
        window.location.href = "/login";
      });
    }

    const toggleTeamBtn = document.getElementById("toggleTeamDrawerBtn");
    const closeTeamBtn = document.getElementById("closeTeamDrawerBtn");
    const teamDrawer = document.getElementById("teamDrawer");
    const teamForm = document.getElementById("teamRegisterForm");
    const teamAlert = document.getElementById("teamFormAlert");
    const teamToast = document.getElementById("teamSavedToast");

    if (toggleTeamBtn && teamDrawer) {
      toggleTeamBtn.addEventListener("click", function () {
        teamDrawer.classList.toggle("hidden");
      });
    }
    if (closeTeamBtn && teamDrawer) {
      closeTeamBtn.addEventListener("click", function () {
        teamDrawer.classList.add("hidden");
      });
    }
    if (teamForm) {
      teamForm.addEventListener("submit", async function (ev) {
        ev.preventDefault();
        hideAlert(teamAlert);
        const submitBtn = document.getElementById("createTeamUserBtn");
        submitBtn.disabled = true;
        try {
          const payload = {
            full_name: document.getElementById("teamFullName").value,
            email: document.getElementById("teamEmail").value,
            password: document.getElementById("teamPassword").value,
          };
          const res = await apiFetch("/api/auth/register", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
          });
          teamForm.reset();
          showTempToast(teamToast, "Created HR account for " + res.user.email + ".");
        } catch (err) {
          showAlert(teamAlert, err.detail || "Could not create HR user.", "err");
        } finally {
          submitBtn.disabled = false;
        }
      });
    }

    const healthLabel = document.getElementById("healthProviderLabel");
    const llmBanner = document.getElementById("llmMissingBanner");
    const dismissLlmBtn = document.getElementById("dismissLlmBannerBtn");
    if (dismissLlmBtn && llmBanner) {
      dismissLlmBtn.addEventListener("click", function () {
        llmBanner.classList.add("hidden");
      });
    }
    if (healthLabel) {
      fetch("/health", { credentials: "same-origin" })
        .then(function (r) {
          return r.json();
        })
        .then(function (data) {
          const provider = (data.llm_provider || "gemini").toUpperCase();
          healthLabel.textContent = "LLM: " + provider + (data.llm_configured ? " (ready)" : " (key missing)");
          healthLabel.dataset.state = data.llm_configured ? "ready" : "missing";
          if (!data.llm_configured && llmBanner) {
            llmBanner.classList.remove("hidden");
          }
        })
        .catch(function () {
          healthLabel.textContent = "Status check unavailable";
        });
    }
  }

  document.addEventListener("DOMContentLoaded", initChrome);

  // Client-side pager: "Showing a–b of n" plus Previous / page numbers / Next. Hidden when one page is enough.
  function renderPager(host, total, page, pageSize, onChange) {
    clearChildren(host);
    const pages = Math.ceil(total / pageSize);
    if (pages <= 1) return;
    const from = (page - 1) * pageSize + 1;
    const to = Math.min(total, page * pageSize);
    host.appendChild(el("span", "pager-info", "Showing " + from + "–" + to + " of " + total));

    const nav = el("nav", "pager");
    nav.setAttribute("aria-label", "Pages");
    function addButton(label, target, extraClass, ariaLabel) {
      const b = el("button", "pager-btn" + (extraClass ? " " + extraClass : ""), label);
      b.type = "button";
      if (ariaLabel) b.setAttribute("aria-label", ariaLabel);
      if (target === page) b.setAttribute("aria-current", "page");
      if (target < 1 || target > pages || target === page) {
        b.disabled = true;
      } else {
        b.addEventListener("click", function () {
          onChange(target);
        });
      }
      nav.appendChild(b);
    }

    addButton("‹ Previous", page - 1, "pager-step");
    // First, last, and the pages around the current one; gaps become "…".
    const shown = [1, pages, page - 1, page, page + 1]
      .filter(function (n, i, arr) {
        return n >= 1 && n <= pages && arr.indexOf(n) === i;
      })
      .sort(function (a, b) {
        return a - b;
      });
    shown.forEach(function (n, i) {
      if (i > 0 && n - shown[i - 1] > 1) nav.appendChild(el("span", "pager-gap", "…"));
      addButton(String(n), n, n === page ? "is-current" : "", "Page " + n);
    });
    addButton("Next ›", page + 1, "pager-step");
    host.appendChild(nav);
  }

  return {
    apiFetch: apiFetch,
    renderPager: renderPager,
    el: el,
    clearChildren: clearChildren,
    showAlert: showAlert,
    hideAlert: hideAlert,
    showTempToast: showTempToast,
    statusBadgeClass: statusBadgeClass,
    isSafeHttpUrl: isSafeHttpUrl,
    formatLocalDate: formatLocalDate,
  };
})();
