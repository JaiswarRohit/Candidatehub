/* HR overview dashboard loader */

document.addEventListener("DOMContentLoaded", async function () {
  const CH = window.CandidateHub;
  const errorBox = document.getElementById("dashboardError");
  const statusBar = document.getElementById("statusBreakdownBar");
  const recentWrap = document.getElementById("recentUploadsWrap");

  const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  // Animate a stat from 0 to its value; the final value is always written exactly.
  function countUp(id, target) {
    const node = document.getElementById(id);
    const end = Number(target) || 0;
    if (reduceMotion || end <= 0) {
      node.textContent = String(end);
      return;
    }
    const start = performance.now();
    const duration = 700;
    function frame(now) {
      const t = Math.min(1, (now - start) / duration);
      node.textContent = String(Math.round(end * (1 - Math.pow(1 - t, 3))));
      if (t < 1) requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }

  try {
    const results = await Promise.all([CH.apiFetch("/api/candidates/stats"), CH.apiFetch("/api/candidates")]);
    const stats = results[0];
    const recentAll = results[1]; // newest first

    countUp("statOpenJobs", stats.open_jobs_count);
    countUp("statTotalCandidates", stats.total_candidates);
    countUp("statHumanReviewed", stats.human_reviewed_count);
    countUp("statDuplicates", stats.candidates_with_duplicates);

    CH.clearChildren(statusBar);
    Object.keys(stats.status_counts || {}).forEach(function (statusName) {
      const pill = CH.el("div", "status-pill");
      const badge = CH.el("span", "badge " + CH.statusBadgeClass(statusName), statusName);
      const countEl = CH.el("strong", "", " " + stats.status_counts[statusName]);
      pill.appendChild(badge);
      pill.appendChild(countEl);
      statusBar.appendChild(pill);
    });

    CH.clearChildren(recentWrap);
    if (!recentAll || recentAll.length === 0) {
      const empty = CH.el("div", "empty-state");
      if (stats.open_jobs_count === 0) {
        empty.appendChild(CH.el("p", "", "No job openings or candidates yet."));
        empty.appendChild(CH.el("a", "btn btn-primary", "Create Your First Job Opening"));
        empty.lastChild.setAttribute("href", "/jobs");
      } else {
        empty.appendChild(CH.el("p", "", "No resumes uploaded yet."));
        empty.appendChild(CH.el("a", "btn btn-primary", "Upload a Resume PDF"));
        empty.lastChild.setAttribute("href", "/jobs#upload");
      }
      recentWrap.appendChild(empty);
      return;
    }

    const RECENT_PAGE_SIZE = 5;
    let recentPage = 1;

    function renderRecent() {
      CH.clearChildren(recentWrap);
      const begin = (recentPage - 1) * RECENT_PAGE_SIZE;
      const list = recentAll.slice(begin, begin + RECENT_PAGE_SIZE);
      const table = CH.el("table");
      const thead = CH.el("thead");
      const hrow = CH.el("tr");
      ["Candidate", "Job Opening", "Advisory Skill Coverage", "Status", "Review Flags", "Uploaded", "Action"].forEach(function (h) {
        hrow.appendChild(CH.el("th", "", h));
      });
      thead.appendChild(hrow);
      table.appendChild(thead);

      const tbody = CH.el("tbody");
      list.forEach(function (c) {
        const tr = CH.el("tr");

        const tdName = CH.el("td");
        tdName.appendChild(CH.el("strong", "", c.full_name || c.original_filename));
        if (c.email) {
          tdName.appendChild(CH.el("div", "muted small", c.email));
        }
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
          tdFlags.appendChild(CH.el("span", "badge b-amber", "Possible Duplicate"));
        }
        if (c.human_reviewed) {
          tdFlags.appendChild(CH.el("span", "badge b-green", "Human Reviewed"));
        } else if (c.human_corrected) {
          tdFlags.appendChild(CH.el("span", "badge b-blue", "Human Corrected"));
        }
        if (c.duplicate_count === 0 && !c.human_reviewed && !c.human_corrected) {
          tdFlags.textContent = "Pending review";
        }
        tr.appendChild(tdFlags);

        tr.appendChild(CH.el("td", "small muted", CH.formatLocalDate(c.created_at)));

        const tdAction = CH.el("td");
        const link = CH.el("a", "btn btn-sm", "Review");
        link.setAttribute("href", "/candidates/" + c.id);
        tdAction.appendChild(link);
        tr.appendChild(tdAction);

        tbody.appendChild(tr);
      });
      table.appendChild(tbody);
      recentWrap.appendChild(table);
      const pagerHost = CH.el("div", "pager-bar");
      recentWrap.appendChild(pagerHost);
      CH.renderPager(pagerHost, recentAll.length, recentPage, RECENT_PAGE_SIZE, function (target) {
        recentPage = target;
        renderRecent();
      });
    }

    renderRecent();
  } catch (err) {
    CH.showAlert(errorBox, err.detail || "Could not load dashboard metrics.", "err");
  }
});
