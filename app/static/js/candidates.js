/* Candidate search and multi-filter directory (newest first, advisory only) */

document.addEventListener("DOMContentLoaded", function () {
  const CH = window.CandidateHub;

  const errorBox = document.getElementById("candidatesErrorAlert");
  const tableWrap = document.getElementById("candidatesTableWrap");
  const queryInput = document.getElementById("filterQuery");
  const jobSelect = document.getElementById("filterJobId");
  const statusSelect = document.getElementById("filterStatus");
  const skillInput = document.getElementById("filterSkill");
  const dupCheckbox = document.getElementById("filterDuplicatesOnly");
  const clearBtn = document.getElementById("clearFiltersBtn");

  // Pre-fill filters from URL query parameters (e.g. /candidates?job_id=2)
  const initialParams = new URLSearchParams(window.location.search);
  if (initialParams.get("q")) queryInput.value = initialParams.get("q");
  if (initialParams.get("status")) statusSelect.value = initialParams.get("status");
  if (initialParams.get("skill")) skillInput.value = initialParams.get("skill");
  if (initialParams.get("duplicates_only") === "true") dupCheckbox.checked = true;

  async function loadJobFilterOptions() {
    try {
      const jobs = await CH.apiFetch("/api/jobs");
      jobs.forEach(function (j) {
        const opt = CH.el("option", "", j.title + (j.status === "closed" ? " (Closed)" : ""));
        opt.value = String(j.id);
        jobSelect.appendChild(opt);
      });
      if (initialParams.get("job_id")) {
        jobSelect.value = initialParams.get("job_id");
      }
    } catch (_err) {
      // Directory still functions if job list failed
    }
  }

  async function loadCandidates() {
    CH.hideAlert(errorBox);
    const params = new URLSearchParams();
    if (queryInput.value.trim()) params.set("q", queryInput.value.trim());
    if (jobSelect.value) params.set("job_id", jobSelect.value);
    if (statusSelect.value) params.set("status", statusSelect.value);
    if (skillInput.value.trim()) params.set("skill", skillInput.value.trim());
    if (dupCheckbox.checked) params.set("duplicates_only", "true");

    const qs = params.toString() ? "?" + params.toString() : "";
    try {
      allRows = await CH.apiFetch("/api/candidates" + qs);
      currentPage = 1; // new filters always start on page 1
      renderPage();
    } catch (err) {
      CH.showAlert(errorBox, err.detail || "Could not load candidates.", "err");
    }
  }

  // shortcut: pages are cut in the browser from the full filtered list; move paging to SQL past a few thousand rows.
  const PAGE_SIZE = 10;
  let allRows = [];
  let currentPage = 1;

  function renderPage() {
    const start = (currentPage - 1) * PAGE_SIZE;
    renderTable(allRows.slice(start, start + PAGE_SIZE));
    if (allRows.length > PAGE_SIZE) {
      const pagerHost = CH.el("div", "pager-bar");
      tableWrap.appendChild(pagerHost);
      CH.renderPager(pagerHost, allRows.length, currentPage, PAGE_SIZE, function (target) {
        currentPage = target;
        renderPage();
        tableWrap.scrollIntoView({ block: "start", behavior: "smooth" });
      });
    }
  }

  function renderTable(candidates) {
    CH.clearChildren(tableWrap);
    if (!candidates || candidates.length === 0) {
      tableWrap.appendChild(CH.el("div", "empty-state", "No candidates match the current filters."));
      return;
    }

    const table = CH.el("table");
    const thead = CH.el("thead");
    const hrow = CH.el("tr");
    ["Candidate", "Job Opening", "Advisory Skill Coverage", "Status", "Review Flags", "Uploaded", "Action"].forEach(function (h) {
      hrow.appendChild(CH.el("th", "", h));
    });
    thead.appendChild(hrow);
    table.appendChild(thead);

    const tbody = CH.el("tbody");
    candidates.forEach(function (c) {
      const tr = CH.el("tr");

      const tdName = CH.el("td");
      tdName.appendChild(CH.el("strong", "", c.full_name || c.original_filename));
      if (c.email) tdName.appendChild(CH.el("div", "muted small", c.email));
      if (c.location) tdName.appendChild(CH.el("div", "muted small", c.location));
      tr.appendChild(tdName);

      tr.appendChild(CH.el("td", "", c.job_title));

      const tdCov = CH.el("td");
      tdCov.appendChild(CH.el("strong", "", c.skill_coverage_pct + "%"));
      tdCov.appendChild(CH.el("span", "muted small", " (" + c.required_matched + "/" + c.required_total + " req)"));
      const meter = CH.el("progress", "cov-meter");
      meter.max = 100;
      meter.value = Number(c.skill_coverage_pct) || 0;
      meter.setAttribute("aria-label", "Advisory skill coverage " + c.skill_coverage_pct + "%");
      tdCov.appendChild(meter);
      tr.appendChild(tdCov);

      const tdStatus = CH.el("td");
      tdStatus.appendChild(CH.el("span", "badge " + CH.statusBadgeClass(c.application_status), c.application_status));
      tr.appendChild(tdStatus);

      const tdFlags = CH.el("td");
      if (c.duplicate_count > 0) {
        tdFlags.appendChild(CH.el("span", "badge b-amber", "Possible Duplicate (" + c.duplicate_count + ")"));
      }
      if (c.human_reviewed) {
        tdFlags.appendChild(CH.el("span", "badge b-green", "Human Reviewed"));
      }
      if (c.human_corrected) {
        tdFlags.appendChild(CH.el("span", "badge b-blue", "Human Corrected"));
      }
      if (c.duplicate_count === 0 && !c.human_reviewed && !c.human_corrected) {
        tdFlags.textContent = "Pending review";
      }
      tr.appendChild(tdFlags);

      tr.appendChild(CH.el("td", "small muted", CH.formatLocalDate(c.created_at)));

      const tdAction = CH.el("td");
      const openLink = CH.el("a", "btn btn-sm", "Review");
      openLink.setAttribute("href", "/candidates/" + c.id);
      tdAction.appendChild(openLink);
      tr.appendChild(tdAction);

      tbody.appendChild(tr);
    });

    table.appendChild(tbody);
    tableWrap.appendChild(table);
  }

  let debounceTimer = null;
  function scheduleSearch() {
    clearTimeout(debounceTimer);
    debounceTimer = setTimeout(loadCandidates, 180);
  }

  queryInput.addEventListener("input", scheduleSearch);
  skillInput.addEventListener("input", scheduleSearch);
  jobSelect.addEventListener("change", loadCandidates);
  statusSelect.addEventListener("change", loadCandidates);
  dupCheckbox.addEventListener("change", loadCandidates);

  clearBtn.addEventListener("click", function () {
    queryInput.value = "";
    jobSelect.value = "";
    statusSelect.value = "";
    skillInput.value = "";
    dupCheckbox.checked = false;
    loadCandidates();
  });

  loadJobFilterOptions().then(loadCandidates);
});
