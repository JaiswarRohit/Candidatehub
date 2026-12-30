/* Job openings management (create, edit, status toggle) and PDF resume upload */

document.addEventListener("DOMContentLoaded", function () {
  const CH = window.CandidateHub;

  const jobsError = document.getElementById("jobsErrorAlert");
  const jobsSuccess = document.getElementById("jobsSuccessAlert");
  const jobFormCard = document.getElementById("jobFormCard");
  const jobForm = document.getElementById("jobForm");
  const jobFormHeading = document.getElementById("jobFormHeading");
  const jobsListContainer = document.getElementById("jobsListContainer");
  const uploadJobSelect = document.getElementById("uploadJobId");
  const uploadForm = document.getElementById("uploadForm");
  const uploadError = document.getElementById("uploadErrorAlert");
  const uploadSubmitBtn = document.getElementById("uploadSubmitBtn");
  const uploadProgressText = document.getElementById("uploadProgressText");

  let editingJobId = null;

  function parseCsvList(raw) {
    return raw
      .split(",")
      .map(function (s) {
        return s.trim();
      })
      .filter(function (s) {
        return s.length > 0;
      });
  }

  function updateWeightHint() {
    const reqW = Number(document.getElementById("jobReqWeight").value || 0);
    const prefW = Number(document.getElementById("jobPrefWeight").value || 0);
    const hint = document.getElementById("weightHint");
    if (reqW >= 1 && reqW + prefW === 100) {
      hint.className = "weight-hint-ok mb-8";
      hint.textContent = "Weights total 100% (valid).";
    } else {
      hint.className = "weight-hint-err mb-8";
      hint.textContent = "Weights currently total " + (reqW + prefW) + "% — must total 100% (Required >= 1%).";
    }
  }

  function openJobForm(job) {
    CH.hideAlert(jobsError);
    CH.hideAlert(jobsSuccess);
    if (job) {
      editingJobId = job.id;
      jobFormHeading.textContent = "Edit Job Opening: " + job.title;
      document.getElementById("jobTitle").value = job.title;
      document.getElementById("jobDept").value = job.department;
      document.getElementById("jobLocation").value = job.location;
      document.getElementById("jobType").value = job.employment_type;
      document.getElementById("jobMinExp").value = String(job.min_experience_years);
      document.getElementById("jobReqWeight").value = String(job.required_weight);
      document.getElementById("jobPrefWeight").value = String(job.preferred_weight);
      document.getElementById("jobReqSkills").value = (job.required_skills || []).join(", ");
      document.getElementById("jobPrefSkills").value = (job.preferred_skills || []).join(", ");
      document.getElementById("jobDescription").value = job.description || "";
    } else {
      editingJobId = null;
      jobFormHeading.textContent = "Create Job Opening";
      jobForm.reset();
      document.getElementById("jobDept").value = "Engineering";
      document.getElementById("jobLocation").value = "Remote";
      document.getElementById("jobType").value = "Full-time";
      document.getElementById("jobMinExp").value = "2";
      document.getElementById("jobReqWeight").value = "75";
      document.getElementById("jobPrefWeight").value = "25";
    }
    updateWeightHint();
    jobFormCard.classList.remove("hidden");
  }

  async function refreshOpenJobsPicker() {
    const openJobs = await CH.apiFetch("/api/jobs?status=open");
    const previousVal = uploadJobSelect.value;
    CH.clearChildren(uploadJobSelect);

    if (openJobs.length === 0) {
      const opt = CH.el("option", "", "No open jobs available — create an open job first");
      opt.value = "";
      uploadJobSelect.appendChild(opt);
      uploadSubmitBtn.disabled = true;
      return;
    }

    uploadSubmitBtn.disabled = false;
    openJobs.forEach(function (j) {
      const opt = CH.el("option", "", j.title + " (" + j.candidate_count + " candidates)");
      opt.value = String(j.id);
      uploadJobSelect.appendChild(opt);
    });
    if (previousVal && Array.from(uploadJobSelect.options).some(function (o) { return o.value === previousVal; })) {
      uploadJobSelect.value = previousVal;
    }
  }

  async function loadJobs() {
    CH.hideAlert(jobsError);
    const params = new URLSearchParams();
    const statusVal = document.getElementById("jobFilterStatus").value;
    const queryVal = document.getElementById("jobSearchInput").value.trim();
    if (statusVal) params.set("status", statusVal);
    if (queryVal) params.set("q", queryVal);

    const qs = params.toString() ? "?" + params.toString() : "";
    try {
      const jobs = await CH.apiFetch("/api/jobs" + qs);
      await refreshOpenJobsPicker();
      renderJobsList(jobs);
    } catch (err) {
      CH.showAlert(jobsError, err.detail || "Could not load job openings.", "err");
    }
  }

  function renderJobsList(jobs) {
    CH.clearChildren(jobsListContainer);
    if (!jobs || jobs.length === 0) {
      const empty = CH.el("div", "empty-state", "No job openings match your filter. Click '+ Create Job Opening' above to add one.");
      jobsListContainer.appendChild(empty);
      return;
    }

    jobs.forEach(function (job) {
      const card = CH.el("div", "card");
      const top = CH.el("div", "row-between mb-8");

      const left = CH.el("div");
      const titleWrap = CH.el("div", "row-gap");
      titleWrap.appendChild(CH.el("strong", "", job.title));
      titleWrap.appendChild(CH.el("span", "badge " + CH.statusBadgeClass(job.status), job.status === "open" ? "Open" : "Closed"));
      titleWrap.appendChild(CH.el("span", "muted small", job.candidate_count + " candidate(s)"));
      left.appendChild(titleWrap);

      left.appendChild(
        CH.el(
          "div",
          "muted small mt-6",
          job.department +
            " · " +
            job.location +
            " · " +
            job.employment_type +
            " · " +
            job.min_experience_years +
            "+ yrs min · Weights: " +
            job.required_weight +
            "% Req / " +
            job.preferred_weight +
            "% Pref"
        )
      );

      const actions = CH.el("div", "row-gap");
      const viewCandidatesLink = CH.el("a", "btn btn-sm", "View Candidates");
      viewCandidatesLink.setAttribute("href", "/candidates?job_id=" + job.id);

      const editBtn = CH.el("button", "btn btn-sm", "Edit");
      editBtn.type = "button";
      editBtn.addEventListener("click", function () {
        openJobForm(job);
      });

      const toggleStatusBtn = CH.el("button", "btn btn-sm", job.status === "open" ? "Close Role" : "Reopen Role");
      toggleStatusBtn.type = "button";
      toggleStatusBtn.addEventListener("click", async function () {
        toggleStatusBtn.disabled = true;
        try {
          const nextStatus = job.status === "open" ? "closed" : "open";
          await CH.apiFetch("/api/jobs/" + job.id + "/status", {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status: nextStatus }),
          });
          await loadJobs();
        } catch (err) {
          CH.showAlert(jobsError, err.detail || "Could not update job status.", "err");
          toggleStatusBtn.disabled = false;
        }
      });

      actions.appendChild(viewCandidatesLink);
      actions.appendChild(editBtn);
      actions.appendChild(toggleStatusBtn);
      top.appendChild(left);
      top.appendChild(actions);

      const chips = CH.el("div", "mt-8");
      chips.appendChild(CH.el("span", "small muted", "Required: "));
      (job.required_skills || []).forEach(function (s) {
        chips.appendChild(CH.el("span", "chip chip-req", s));
      });
      if (job.preferred_skills && job.preferred_skills.length > 0) {
        chips.appendChild(CH.el("span", "small muted", " Preferred: "));
        job.preferred_skills.forEach(function (s) {
          chips.appendChild(CH.el("span", "chip", s));
        });
      }

      card.appendChild(top);
      card.appendChild(chips);
      let desc = null;
      let descRow = null;
      if (job.description) {
        descRow = CH.el("div", "job-desc-row mt-8");
        desc = CH.el("p", "muted small job-desc is-clamped", job.description);
        descRow.appendChild(desc);
        card.appendChild(descRow);
      }
      jobsListContainer.appendChild(card);
      // Only offer "Show more" when the text really overflows the 1-line clamp; it sits at the end of that line.
      if (desc && desc.scrollHeight > desc.clientHeight + 1) {
        const toggle = CH.el("button", "link-btn", "Show more");
        toggle.type = "button";
        toggle.setAttribute("aria-expanded", "false");
        toggle.addEventListener("click", function () {
          const expanded = desc.classList.toggle("is-clamped") === false;
          descRow.classList.toggle("is-open", expanded);
          toggle.textContent = expanded ? "Show less" : "Show more";
          toggle.setAttribute("aria-expanded", String(expanded));
        });
        descRow.appendChild(toggle);
      }
    });
  }

  document.getElementById("newJobBtn").addEventListener("click", function () {
    openJobForm(null);
  });
  document.getElementById("cancelJobBtn").addEventListener("click", function () {
    jobFormCard.classList.add("hidden");
  });
  document.getElementById("jobReqWeight").addEventListener("input", updateWeightHint);
  document.getElementById("jobPrefWeight").addEventListener("input", updateWeightHint);

  jobForm.addEventListener("submit", async function (ev) {
    ev.preventDefault();
    CH.hideAlert(jobsError);
    CH.hideAlert(jobsSuccess);

    const saveBtn = document.getElementById("saveJobBtn");
    saveBtn.disabled = true;

    const payload = {
      title: document.getElementById("jobTitle").value,
      department: document.getElementById("jobDept").value,
      location: document.getElementById("jobLocation").value,
      employment_type: document.getElementById("jobType").value,
      min_experience_years: Number(document.getElementById("jobMinExp").value),
      required_weight: Number(document.getElementById("jobReqWeight").value),
      preferred_weight: Number(document.getElementById("jobPrefWeight").value),
      required_skills: parseCsvList(document.getElementById("jobReqSkills").value),
      preferred_skills: parseCsvList(document.getElementById("jobPrefSkills").value),
      description: document.getElementById("jobDescription").value,
    };

    try {
      if (editingJobId !== null) {
        await CH.apiFetch("/api/jobs/" + editingJobId, {
          method: "PUT",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        CH.showAlert(jobsSuccess, "Updated job opening and refreshed candidate coverage.", "ok");
      } else {
        await CH.apiFetch("/api/jobs", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(payload),
        });
        CH.showAlert(jobsSuccess, "Created job opening.", "ok");
      }
      jobFormCard.classList.add("hidden");
      await loadJobs();
    } catch (err) {
      CH.showAlert(jobsError, err.detail || "Could not save job opening.", "err");
    } finally {
      saveBtn.disabled = false;
    }
  });

  uploadForm.addEventListener("submit", async function (ev) {
    ev.preventDefault();
    CH.hideAlert(uploadError);

    const jobId = uploadJobSelect.value;
    const fileInput = document.getElementById("uploadFile");
    if (!jobId) {
      CH.showAlert(uploadError, "Please select an open job first.", "err");
      return;
    }
    if (!fileInput.files || fileInput.files.length === 0) {
      CH.showAlert(uploadError, "Please select a .pdf resume file.", "err");
      return;
    }

    const formData = new FormData();
    formData.append("job_id", jobId);
    formData.append("file", fileInput.files[0]);

    uploadSubmitBtn.disabled = true;
    uploadSubmitBtn.textContent = "Analyzing with Gemini...";
    uploadProgressText.textContent = "Extracting resume text and verifying skill evidence...";

    try {
      const created = await CH.apiFetch("/api/candidates/upload", {
        method: "POST",
        body: formData,
      });
      window.location.href = "/candidates/" + created.id;
    } catch (err) {
      CH.showAlert(uploadError, err.detail || "Upload failed.", "err");
      uploadSubmitBtn.disabled = false;
      uploadSubmitBtn.textContent = "Upload & Analyze Resume";
      uploadProgressText.textContent = "";
    }
  });

  document.getElementById("jobFilterStatus").addEventListener("change", loadJobs);
  document.getElementById("jobSearchInput").addEventListener("input", loadJobs);

  loadJobs();
});
