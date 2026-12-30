/* Candidate human review workspace: edits, skill overrides, safe DOM quote highlighting, and PDF toggle */

document.addEventListener("DOMContentLoaded", function () {
  const CH = window.CandidateHub;
  const dataNode = document.getElementById("candidate-data");
  if (!dataNode) return;

  let candidate = JSON.parse(dataNode.textContent);
  let activeOverrideSkill = null;

  const errorBox = document.getElementById("detailErrorAlert");
  const overridePanel = document.getElementById("overridePanel");

  function parseCsv(raw) {
    return raw
      .split(",")
      .map(function (s) {
        return s.trim();
      })
      .filter(function (s) {
        return s.length > 0;
      });
  }

  function renderHighlightedResume(rawText, verifiedQuotes) {
    const box = document.getElementById("resumeTextBox");
    CH.clearChildren(box);
    const text = rawText || "";
    const lower = text.toLowerCase();
    const ranges = [];

    verifiedQuotes.forEach(function (q) {
      const needle = (q || "").trim().toLowerCase();
      if (needle.length < 3) return;
      const idx = lower.indexOf(needle);
      if (idx !== -1) {
        ranges.push([idx, idx + needle.length]);
      }
    });
    ranges.sort(function (a, b) {
      return a[0] - b[0];
    });

    let cursor = 0;
    ranges.forEach(function (pair) {
      const start = pair[0];
      const end = pair[1];
      if (start < cursor) return;
      if (start > cursor) {
        box.appendChild(document.createTextNode(text.slice(cursor, start)));
      }
      const mark = document.createElement("mark");
      mark.textContent = text.slice(start, end);
      box.appendChild(mark);
      cursor = end;
    });

    if (cursor < text.length) {
      box.appendChild(document.createTextNode(text.slice(cursor)));
    }
  }

  function renderCandidate(data) {
    candidate = data;

    document.getElementById("candidateHeadingName").textContent = data.full_name || data.original_filename;
    const metaParts = [data.email, data.phone, data.location].filter(Boolean);
    document.getElementById("candidateHeaderMeta").textContent = metaParts.join(" · ") || "No contact details extracted";

    const correctedBadge = document.getElementById("humanCorrectedBadge");
    correctedBadge.className = "badge " + (data.human_corrected ? "b-blue" : "b-slate");
    correctedBadge.textContent = data.human_corrected ? "Human Corrected" : "AI Extracted";

    document.getElementById("statusSelect").value = data.application_status;

    // Duplicate warnings banner
    const dupBanner = document.getElementById("duplicateBanner");
    const dupList = document.getElementById("duplicateList");
    CH.clearChildren(dupList);
    if (data.duplicate_warnings && data.duplicate_warnings.length > 0) {
      dupBanner.classList.remove("hidden");
      data.duplicate_warnings.forEach(function (w) {
        const li = CH.el("li");
        const link = CH.el("a", "ext-link", "Candidate #" + w.candidate_id + " (" + w.candidate_name + ")");
        link.setAttribute("href", "/candidates/" + w.candidate_id);
        li.appendChild(link);
        li.appendChild(
          document.createTextNode(
            " — " + w.job_title + " (" + (w.reasons || []).join(", ") + ")"
          )
        );
        dupList.appendChild(li);
      });
    } else {
      dupBanner.classList.add("hidden");
    }

    // Editable profile fields
    document.getElementById("editFullName").value = data.full_name || "";
    document.getElementById("editEmail").value = data.email || "";
    document.getElementById("editPhone").value = data.phone || "";
    document.getElementById("editLocation").value = data.location || "";
    document.getElementById("editExpYears").value =
      data.total_experience_years !== null && data.total_experience_years !== undefined
        ? String(data.total_experience_years)
        : "";
    document.getElementById("editSkills").value = (data.extracted_skills || []).join(", ");
    document.getElementById("editLinks").value = (data.links || []).join(", ");
    document.getElementById("hrNotesInput").value = data.hr_notes || "";

    const linksWrap = document.getElementById("renderedLinks");
    CH.clearChildren(linksWrap);
    (data.links || []).forEach(function (url) {
      if (!CH.isSafeHttpUrl(url)) return;
      const a = CH.el("a", "ext-link", url);
      a.setAttribute("href", url);
      a.setAttribute("target", "_blank");
      a.setAttribute("rel", "noopener noreferrer");
      linksWrap.appendChild(a);
    });

    // Work experience & education
    const expWrap = document.getElementById("experienceList");
    CH.clearChildren(expWrap);
    if (!data.experience_entries || data.experience_entries.length === 0) {
      expWrap.appendChild(CH.el("div", "muted small", "No structured work history extracted."));
    } else {
      data.experience_entries.forEach(function (entry) {
        const box = CH.el("div", "sublist-item");
        const title = [entry.role, entry.company].filter(Boolean).join(" · ") || "Role";
        box.appendChild(CH.el("strong", "", title));
        if (entry.duration) box.appendChild(CH.el("span", "muted", " (" + entry.duration + ")"));
        if (entry.highlights) box.appendChild(CH.el("div", "muted small mt-6", entry.highlights));
        expWrap.appendChild(box);
      });
    }

    const eduWrap = document.getElementById("educationList");
    CH.clearChildren(eduWrap);
    if (!data.education || data.education.length === 0) {
      eduWrap.appendChild(CH.el("div", "muted small", "No education entries extracted."));
    } else {
      data.education.forEach(function (edu) {
        const box = CH.el("div", "sublist-item");
        box.appendChild(CH.el("strong", "", edu.degree || "Degree"));
        const sub = [edu.institution, edu.year].filter(Boolean).join(" · ");
        if (sub) box.appendChild(CH.el("div", "muted small", sub));
        eduWrap.appendChild(box);
      });
    }

    // Evaluation section (always read directly from server response)
    const ev = data.evaluation;
    const matrixBody = document.getElementById("skillMatrixBody");
    const strengthsWrap = document.getElementById("strengthsList");
    const gapsWrap = document.getElementById("gapsList");
    const qWrap = document.getElementById("questionsList");

    CH.clearChildren(matrixBody);
    CH.clearChildren(strengthsWrap);
    CH.clearChildren(gapsWrap);
    CH.clearChildren(qWrap);

    const verifiedQuotes = [];
    if (ev) {
      document.getElementById("coveragePctBadge").textContent = ev.skill_coverage_pct + "% Advisory";
      document.getElementById("coverageFormulaText").textContent =
        (ev.coverage_breakdown && ev.coverage_breakdown.formula_text) || "-";
      document.getElementById("experienceFitText").textContent = "Experience Fit: " + (ev.experience_fit || "-");

      const sourceLabel =
        ev.evaluation_source === "seeded_demo"
          ? "Demo Seed"
          : "AI-Generated (" + ev.evaluation_source + ")";
      document.getElementById("evalSourceBadge").textContent = sourceLabel;
      document.getElementById("evaluationSummaryText").textContent = ev.summary || "No summary generated.";

      (ev.skill_matches || []).forEach(function (item) {
        const isMatched = item.status === "matched" || item.status === "overridden_matched";
        if (item.evidence_verified && item.evidence_quote) {
          verifiedQuotes.push(item.evidence_quote);
        }

        const tr = CH.el("tr");
        const tdSkill = CH.el("td");
        tdSkill.appendChild(CH.el("strong", "", item.skill));
        const metaTxt = item.category + (item.source === "human_verified" ? " · Human verified" : " · AI");
        tdSkill.appendChild(CH.el("div", "muted small", metaTxt));

        const tdStatus = CH.el("td");
        let labelText = isMatched ? "Matched" : "Missing";
        if (item.status === "overridden_matched") labelText = "Matched (HR)";
        if (item.status === "overridden_missing") labelText = "Missing (HR)";
        tdStatus.appendChild(CH.el("span", "badge " + (isMatched ? "b-green" : "b-red"), labelText));

        const tdEv = CH.el("td");
        if (item.evidence_quote) {
          tdEv.appendChild(CH.el("div", "small", '"' + item.evidence_quote + '"'));
          tdEv.appendChild(
            CH.el(
              "span",
              "badge " + (item.evidence_verified ? "b-green" : "b-amber"),
              item.evidence_verified ? "Verified in Resume" : "Unverified Quote"
            )
          );
        } else {
          tdEv.appendChild(CH.el("span", "muted small", "No quote provided"));
        }
        if (item.reviewer_note) {
          tdEv.appendChild(CH.el("div", "muted small mt-6", "Note: " + item.reviewer_note));
        }

        const tdAction = CH.el("td");
        const ovBtn = CH.el("button", "btn btn-sm", "Override");
        ovBtn.type = "button";
        ovBtn.addEventListener("click", function () {
          activeOverrideSkill = item.skill;
          document.getElementById("overrideTitle").textContent = "Override Skill: " + item.skill;
          document.getElementById("overrideStatus").value = isMatched ? "overridden_missing" : "overridden_matched";
          document.getElementById("overrideQuote").value = item.evidence_quote || "";
          document.getElementById("overrideNote").value = item.reviewer_note || "";
          overridePanel.classList.remove("hidden");
        });
        tdAction.appendChild(ovBtn);

        tr.appendChild(tdSkill);
        tr.appendChild(tdStatus);
        tr.appendChild(tdEv);
        tr.appendChild(tdAction);
        matrixBody.appendChild(tr);
      });

      if (!ev.strengths || ev.strengths.length === 0) {
        strengthsWrap.appendChild(CH.el("div", "muted small", "No specific strengths listed."));
      } else {
        ev.strengths.forEach(function (st) {
          if (st.evidence_verified && st.evidence_quote) {
            verifiedQuotes.push(st.evidence_quote);
          }
          const box = CH.el("div", "sublist-item");
          box.appendChild(CH.el("div", "", st.point));
          if (st.evidence_quote) {
            box.appendChild(CH.el("div", "muted small mt-6", '"' + st.evidence_quote + '"'));
            box.appendChild(
              CH.el(
                "span",
                "badge mt-6 " + (st.evidence_verified ? "b-green" : "b-amber"),
                st.evidence_verified ? "Verified in Resume" : "Unverified Quote"
              )
            );
          }
          strengthsWrap.appendChild(box);
        });
      }

      if (!ev.gaps || ev.gaps.length === 0) {
        gapsWrap.appendChild(CH.el("div", "muted small", "No gaps highlighted."));
      } else {
        ev.gaps.forEach(function (g) {
          const box = CH.el("div", "sublist-item");
          if (g.missing_skill) {
            box.appendChild(CH.el("strong", "", g.missing_skill + ": "));
          }
          box.appendChild(document.createTextNode(g.point));
          gapsWrap.appendChild(box);
        });
      }

      if (!ev.interview_questions || ev.interview_questions.length === 0) {
        qWrap.appendChild(CH.el("div", "muted small", "No interview questions generated."));
      } else {
        ev.interview_questions.forEach(function (q, idx) {
          const item = CH.el("div", "q-item");
          const qLine = CH.el("div");
          qLine.appendChild(CH.el("strong", "", idx + 1 + ". "));
          qLine.appendChild(document.createTextNode(q.question));
          item.appendChild(qLine);
          const meta = [q.focus_area ? "Focus: " + q.focus_area : "", q.rationale ? "Rationale: " + q.rationale : ""]
            .filter(Boolean)
            .join(" · ");
          if (meta) item.appendChild(CH.el("div", "muted small", meta));
          qWrap.appendChild(item);
        });
      }
    }

    renderHighlightedResume(data.raw_resume_text, verifiedQuotes);

    // Audit history
    const auditList = document.getElementById("auditLogList");
    CH.clearChildren(auditList);
    if (!data.audit_logs || data.audit_logs.length === 0) {
      auditList.appendChild(CH.el("div", "muted small", "No audit events recorded."));
    } else {
      data.audit_logs.forEach(function (log) {
        const row = CH.el("div", "audit-item");
        row.appendChild(CH.el("strong", "", log.user_name + " "));
        row.appendChild(CH.el("span", "mono", log.action));
        row.appendChild(document.createTextNode(" · " + log.details));
        row.appendChild(CH.el("div", "muted small", CH.formatLocalDate(log.created_at)));
        auditList.appendChild(row);
      });
    }
  }

  async function patchCandidate(payload, toastEl, toastMsg) {
    CH.hideAlert(errorBox);
    try {
      const updated = await CH.apiFetch("/api/candidates/" + candidate.id, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      renderCandidate(updated);
      if (toastEl) CH.showTempToast(toastEl, toastMsg);
    } catch (err) {
      CH.showAlert(errorBox, err.detail || "Could not update candidate.", "err");
    }
  }

  document.getElementById("updateStatusBtn").addEventListener("click", function () {
    patchCandidate(
      { application_status: document.getElementById("statusSelect").value },
      document.getElementById("statusToast"),
      "Status updated"
    );
  });

  document.getElementById("dismissDuplicatesBtn").addEventListener("click", function () {
    patchCandidate({ dismiss_duplicate_warnings: true }, null, "");
  });

  document.getElementById("saveNotesBtn").addEventListener("click", function () {
    patchCandidate(
      { hr_notes: document.getElementById("hrNotesInput").value },
      document.getElementById("notesToast"),
      "HR notes saved."
    );
  });

  document.getElementById("saveProfileBtn").addEventListener("click", function () {
    const rawYears = document.getElementById("editExpYears").value.trim();
    const payload = {
      full_name: document.getElementById("editFullName").value,
      email: document.getElementById("editEmail").value,
      phone: document.getElementById("editPhone").value,
      location: document.getElementById("editLocation").value,
      extracted_skills: parseCsv(document.getElementById("editSkills").value),
      links: parseCsv(document.getElementById("editLinks").value),
    };
    if (rawYears === "") {
      payload.clear_total_experience = true;
    } else {
      payload.total_experience_years = Number(rawYears);
    }
    patchCandidate(payload, document.getElementById("profileToast"), "Profile corrections saved.");
  });

  document.getElementById("cancelOverrideBtn").addEventListener("click", function () {
    overridePanel.classList.add("hidden");
    activeOverrideSkill = null;
  });

  document.getElementById("saveOverrideBtn").addEventListener("click", async function () {
    if (!activeOverrideSkill) return;
    CH.hideAlert(errorBox);
    const saveBtn = document.getElementById("saveOverrideBtn");
    saveBtn.disabled = true;

    const quoteVal = document.getElementById("overrideQuote").value.trim();
    try {
      const updated = await CH.apiFetch("/api/candidates/" + candidate.id + "/evaluation", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          skill_overrides: [
            {
              skill: activeOverrideSkill,
              status: document.getElementById("overrideStatus").value,
              evidence_quote: quoteVal ? quoteVal : null,
              reviewer_note: document.getElementById("overrideNote").value,
            },
          ],
          mark_human_reviewed: true,
        }),
      });
      overridePanel.classList.add("hidden");
      activeOverrideSkill = null;
      renderCandidate(updated);
    } catch (err) {
      CH.showAlert(errorBox, err.detail || "Could not save skill override.", "err");
    } finally {
      saveBtn.disabled = false;
    }
  });

  document.getElementById("reEvaluateBtn").addEventListener("click", async function () {
    if (
      !window.confirm(
        "Re-evaluate with Gemini? This replaces the AI summary and interview questions; human skill overrides are kept."
      )
    ) {
      return;
    }
    CH.hideAlert(errorBox);
    const btn = document.getElementById("reEvaluateBtn");
    btn.disabled = true;
    btn.textContent = "Re-evaluating...";
    try {
      const updated = await CH.apiFetch("/api/candidates/" + candidate.id + "/re-evaluate", {
        method: "POST",
      });
      renderCandidate(updated);
    } catch (err) {
      CH.showAlert(errorBox, err.detail || "Re-evaluation failed.", "err");
    } finally {
      btn.disabled = false;
      btn.textContent = "Re-evaluate with Gemini";
    }
  });

  document.getElementById("deleteCandidateBtn").addEventListener("click", async function () {
    const label = candidate.full_name || candidate.original_filename;
    if (
      !window.confirm(
        "Delete " + label + " permanently?\n\nThis removes the candidate, the AI evaluation and the stored PDF. It cannot be undone."
      )
    ) {
      return;
    }
    CH.hideAlert(errorBox);
    const btn = document.getElementById("deleteCandidateBtn");
    btn.disabled = true;
    btn.textContent = "Deleting...";
    try {
      await CH.apiFetch("/api/candidates/" + candidate.id, { method: "DELETE" });
      window.location.href = "/candidates";
    } catch (err) {
      CH.showAlert(errorBox, err.detail || "Delete failed.", "err");
      btn.disabled = false;
      btn.textContent = "Delete candidate";
    }
  });

  const tabTextBtn = document.getElementById("tabTextBtn");
  const tabPdfBtn = document.getElementById("tabPdfBtn");
  const textPane = document.getElementById("textPane");
  const pdfPane = document.getElementById("pdfPane");
  tabTextBtn.addEventListener("click", function () {
    textPane.classList.remove("hidden");
    pdfPane.classList.add("hidden");
    tabTextBtn.classList.add("btn-primary");
    tabPdfBtn.classList.remove("btn-primary");
  });
  tabPdfBtn.addEventListener("click", function () {
    pdfPane.classList.remove("hidden");
    textPane.classList.add("hidden");
    tabPdfBtn.classList.add("btn-primary");
    tabTextBtn.classList.remove("btn-primary");
  });

  // Large in-page viewer (like Gmail's attachment preview): dark backdrop, top bar, Esc or X to close.
  const viewer = document.getElementById("pdfViewer");
  const viewerFrame = document.getElementById("pdfViewerFrame");
  const viewerCloseBtn = document.getElementById("pdfViewerCloseBtn");
  const fullscreenBtn = document.getElementById("pdfFullscreenBtn");

  function openViewer() {
    if (!viewerFrame.getAttribute("src")) {
      viewerFrame.setAttribute("src", document.getElementById("pdfIframe").getAttribute("src"));
    }
    viewer.classList.remove("hidden");
    document.body.classList.add("no-scroll");
    viewerCloseBtn.focus();
  }

  function closeViewer() {
    viewer.classList.add("hidden");
    document.body.classList.remove("no-scroll");
    fullscreenBtn.focus();
  }

  fullscreenBtn.addEventListener("click", openViewer);
  viewerCloseBtn.addEventListener("click", closeViewer);
  viewer.addEventListener("click", function (event) {
    if (event.target === viewer) closeViewer(); // click on the dark backdrop
  });
  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && !viewer.classList.contains("hidden")) closeViewer();
  });

  renderCandidate(candidate);
});
