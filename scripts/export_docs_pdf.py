"""Export markdown project documentation (TASKS, SPEC, SRE) to clean PDFs."""

from __future__ import annotations

import re
from pathlib import Path

from fpdf import FPDF
from fpdf.enums import XPos, YPos

ROOT_DIR = Path(__file__).resolve().parent.parent
DOCS_DIR = ROOT_DIR / "docs"
WIN_FONTS_DIR = Path(r"C:\Windows\Fonts")

DOC_FILES = [
    ("SRS.md", "SRS.pdf", "CandidateHub - Software Requirements Specification"),
    ("TASKS.md", "TASKS.pdf", "CandidateHub - Task & Build Plan"),
    ("SPEC.md", "SPEC.pdf", "CandidateHub - Technical Specification"),
    ("SRE.md", "SRE.pdf", "CandidateHub - SRE & Operations Guide"),
]


class DocPDF(FPDF):
    """PDF document layout with clean header rule and page numbering."""

    def __init__(self, doc_title: str) -> None:
        super().__init__(orientation="P", unit="mm", format="A4")
        self.doc_title = doc_title
        self.font_family_name = "Helvetica"
        self.mono_font_name = "Courier"
        self.supports_unicode = False
        self._configure_fonts()
        self.set_auto_page_break(auto=True, margin=18)
        self.set_margins(16, 18, 16)

    def _configure_fonts(self) -> None:
        calibri = WIN_FONTS_DIR / "calibri.ttf"
        calibri_b = WIN_FONTS_DIR / "calibrib.ttf"
        calibri_i = WIN_FONTS_DIR / "calibrii.ttf"
        consola = WIN_FONTS_DIR / "consola.ttf"

        if calibri.exists() and calibri_b.exists() and calibri_i.exists():
            self.add_font("Calibri", "", str(calibri))
            self.add_font("Calibri", "B", str(calibri_b))
            self.add_font("Calibri", "I", str(calibri_i))
            self.font_family_name = "Calibri"
            self.supports_unicode = True

        if consola.exists():
            self.add_font("Consolas", "", str(consola))
            self.mono_font_name = "Consolas"

    def safe_text(self, text: str) -> str:
        """Normalize text cleanly and replace unsupported chars if using core fonts."""
        text = text.replace("→", "->").replace("≥", ">=").replace("≤", "<=")
        if self.supports_unicode:
            return text
        replacements = {
            "—": "--",
            "–": "-",
            "“": '"',
            "”": '"',
            "’": "'",
            "×": "x",
            "•": "-",
        }
        for src, dst in replacements.items():
            text = text.replace(src, dst)
        return text.encode("latin-1", errors="replace").decode("latin-1")

    def header(self) -> None:
        if self.page_no() == 1:
            return
        self.set_font(self.font_family_name, "I", 8.5)
        self.set_text_color(110, 118, 129)
        self.cell(0, 6, self.safe_text(self.doc_title), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        self.set_draw_color(220, 225, 232)
        self.line(self.l_margin, self.get_y(), self.w - self.r_margin, self.get_y())
        self.ln(4)

    def footer(self) -> None:
        self.set_y(-13)
        self.set_font(self.font_family_name, "", 8.5)
        self.set_text_color(120, 128, 138)
        self.cell(0, 8, f"Page {self.page_no()} of {{nb}}", align="R")


def normalize_inline(text: str) -> str:
    """Convert inline markdown code/latex expressions into clean readable text."""
    text = re.sub(r"\$\$(.*?)\$\$", lambda m: format_math(m.group(1)), text)
    text = re.sub(r"`([^`]+)`", r"\1", text)
    text = re.sub(r"\*\*(.+?)\*\*", r"**\1**", text)
    return text.strip()


def format_math(expr: str) -> str:
    """Clean simple LaTeX math strings into plain readable formulas."""
    cleaned = expr.replace(r"\text{", "").replace("}", "")
    cleaned = cleaned.replace(r"\%", "%").replace(r"\_", "_").replace(r"\times", "x")
    return cleaned.strip()


def write_rich_paragraph(pdf: DocPDF, text: str, font_size: float = 10.0, indent: float = 0.0) -> None:
    """Write a paragraph supporting simple **bold** spans without raw asterisks."""
    clean = normalize_inline(text)
    parts = re.split(r"(\*\*.+?\*\*)", clean)
    pdf.set_x(pdf.l_margin + indent)

    if len(parts) == 1:
        pdf.set_font(pdf.font_family_name, "", font_size)
        pdf.multi_cell(pdf.epw - indent, 5.4, pdf.safe_text(clean))
        return

    # Use markdown=True only with plain text spans wrapped cleanly
    # Reset x cleanly line by line when indent is small using write()
    line_height = 5.4
    if indent > 0:
        pdf.set_left_margin(pdf.l_margin + indent)
    for part in parts:
        if not part:
            continue
        if part.startswith("**") and part.endswith("**"):
            pdf.set_font(pdf.font_family_name, "B", font_size)
            pdf.write(line_height, pdf.safe_text(part[2:-2]))
        else:
            pdf.set_font(pdf.font_family_name, "", font_size)
            pdf.write(line_height, pdf.safe_text(part))
    pdf.ln(line_height)
    if indent > 0:
        pdf.set_left_margin(pdf.l_margin - indent)


def render_table(pdf: DocPDF, table_lines: list[str]) -> None:
    """Render a markdown table with clean borders and header shading."""
    rows: list[list[str]] = []
    for idx, line in enumerate(table_lines):
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        # Skip markdown separator row (| :--- | :--- |)
        if idx == 1 and all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
            continue
        cleaned_cells = [normalize_inline(c).replace("**", "") for c in cells]
        rows.append(cleaned_cells)

    if not rows:
        return

    col_count = max(len(r) for r in rows)
    normalized_rows = [r + [""] * (col_count - len(r)) for r in rows]

    pdf.ln(1.5)
    pdf.set_font(pdf.font_family_name, "", 9.0)
    pdf.set_text_color(33, 37, 41)
    pdf.set_draw_color(210, 216, 224)

    with pdf.table(
        borders_layout="SINGLE_TOP_LINE",
        cell_fill_color=(244, 247, 251),
        cell_fill_mode="ROWS",
        line_height=5.0,
        padding=2.2,
        text_align="LEFT",
    ) as table:
        for row_idx, rdata in enumerate(normalized_rows):
            row = table.row()
            if row_idx == 0:
                pdf.set_font(pdf.font_family_name, "B", 9.2)
                pdf.set_fill_color(231, 238, 248)
            else:
                pdf.set_font(pdf.font_family_name, "", 8.8)
            for cell_text in rdata:
                row.cell(pdf.safe_text(cell_text))
    pdf.ln(2.5)


def draw_arrow(pdf: DocPDF, x1: float, y1: float, x2: float, y2: float) -> None:
    """Draw a crisp connector line with a small triangular arrowhead at (x2, y2)."""
    pdf.set_draw_color(75, 92, 118)
    pdf.set_fill_color(75, 92, 118)
    pdf.set_line_width(0.35)
    pdf.line(x1, y1, x2, y2)

    dx = x2 - x1
    dy = y2 - y1
    length = (dx * dx + dy * dy) ** 0.5
    if length == 0:
        return
    ux, uy = dx / length, dy / length
    px, py = -uy, ux
    tip_len = 2.2
    half_w = 1.1
    p1 = (x2, y2)
    p2 = (x2 - tip_len * ux + half_w * px, y2 - tip_len * uy + half_w * py)
    p3 = (x2 - tip_len * ux - half_w * px, y2 - tip_len * uy - half_w * py)
    pdf.polygon([p1, p2, p3], style="F")
    pdf.set_line_width(0.2)


def draw_flow_box(
    pdf: DocPDF,
    x: float,
    y: float,
    w: float,
    h: float,
    title: str,
    subtitle: str = "",
    fill: tuple[int, int, int] = (238, 244, 252),
    border: tuple[int, int, int] = (64, 112, 176),
    text_color: tuple[int, int, int] = (24, 48, 82),
) -> None:
    """Draw a clean flowchart node box with centered title and optional subtitle."""
    pdf.set_fill_color(*fill)
    pdf.set_draw_color(*border)
    pdf.set_line_width(0.35)
    pdf.rect(x, y, w, h, style="DF")

    pdf.set_text_color(*text_color)
    if subtitle:
        pdf.set_xy(x + 2, y + 1.8)
        pdf.set_font(pdf.font_family_name, "B", 8.5)
        pdf.multi_cell(w - 4, 3.8, pdf.safe_text(title), align="C")
        pdf.set_xy(x + 2, y + 6.0)
        pdf.set_font(pdf.font_family_name, "", 7.5)
        pdf.multi_cell(w - 4, 3.4, pdf.safe_text(subtitle), align="C")
    else:
        pdf.set_xy(x + 2, y + (h - 4.2) / 2)
        pdf.set_font(pdf.font_family_name, "B", 8.5)
        pdf.multi_cell(w - 4, 4.0, pdf.safe_text(title), align="C")
    pdf.set_line_width(0.2)


def draw_branch_label(pdf: DocPDF, x: float, y: float, label: str, color: tuple[int, int, int] = (75, 92, 118)) -> None:
    """Draw a compact Yes/No branch label next to a flowchart arrow."""
    pdf.set_font(pdf.font_family_name, "B", 7.4)
    pdf.set_text_color(*color)
    pdf.set_xy(x, y)
    pdf.cell(16, 3.6, pdf.safe_text(label), align="C")


def render_srs_flowchart(pdf: DocPDF) -> None:
    """Render the CandidateHub end-to-end decision-support flowchart using vector shapes."""
    # Ensure enough room for the full vertical flowchart (~175mm)
    if pdf.get_y() > 82:
        pdf.add_page()

    start_y = pdf.get_y() + 2
    cx = pdf.l_margin + 54  # Center X for main vertical spine (within 178mm epw)
    bw = 86                 # Main box width
    bh = 11.5               # Main box height
    side_x = cx + bw / 2 + 12
    side_w = (pdf.l_margin + pdf.epw) - side_x

    # 1. Login / Auth Gate
    y = start_y
    draw_flow_box(pdf, cx - bw / 2, y, bw, bh, "1. HR Opens App & Authenticates", "JWT HttpOnly Cookie (/login -> /dashboard)")
    draw_flow_box(
        pdf, side_x, y, side_w, bh,
        "Blocked (401 / Redirect)", "Unauthenticated users cannot view data",
        fill=(253, 240, 240), border=(185, 82, 82), text_color=(125, 34, 34),
    )
    draw_arrow(pdf, cx + bw / 2, y + bh / 2, side_x, y + bh / 2)
    draw_branch_label(pdf, cx + bw / 2 - 2, y + 1.2, "No", (160, 50, 50))
    draw_arrow(pdf, cx, y + bh, cx, y + bh + 6)
    draw_branch_label(pdf, cx + 1, y + bh + 1.0, "Yes")

    # 2. Job Setup
    y += bh + 6
    draw_flow_box(pdf, cx - bw / 2, y, bw, bh, "2. Create or Select Job Opening", "Required/preferred skills + weights (= 100%)")
    draw_arrow(pdf, cx, y + bh, cx, y + bh + 6)

    # 3. PDF Upload & Validation
    y += bh + 6
    draw_flow_box(
        pdf, cx - bw / 2, y, bw, bh,
        "3. Upload PDF & Validate Guardrails", ".pdf + %PDF- header + <=10MB + text present",
        fill=(252, 248, 232), border=(178, 134, 42), text_color=(96, 68, 12),
    )
    draw_flow_box(
        pdf, side_x, y, side_w, bh,
        "Reject (413 / 422)", "Delete temp PDF; zero partial DB writes",
        fill=(253, 240, 240), border=(185, 82, 82), text_color=(125, 34, 34),
    )
    draw_arrow(pdf, cx + bw / 2, y + bh / 2, side_x, y + bh / 2)
    draw_branch_label(pdf, cx + bw / 2 - 2, y + 1.2, "Invalid", (160, 50, 50))
    draw_arrow(pdf, cx, y + bh, cx, y + bh + 6)
    draw_branch_label(pdf, cx + 1, y + bh + 1.0, "Valid")

    # 4. Hashes & Duplicate Check
    y += bh + 6
    draw_flow_box(pdf, cx - bw / 2, y, bw, bh, "4. SHA-256 Hashes & Duplicate Detection", "Check file hash, text hash, email, phone, name")
    draw_arrow(pdf, cx, y + bh, cx, y + bh + 6)

    # 5. Gemini Extraction
    y += bh + 6
    draw_flow_box(
        pdf, cx - bw / 2, y, bw, bh,
        "5. Gemini API Extraction & Evaluation", "Strict JSON schema + verbatim evidence + Qs",
        fill=(252, 248, 232), border=(178, 134, 42), text_color=(96, 68, 12),
    )
    draw_flow_box(
        pdf, side_x, y, side_w, bh,
        "Error (429 / 502 / 503)", "Actionable notice; delete temp PDF safely",
        fill=(253, 240, 240), border=(185, 82, 82), text_color=(125, 34, 34),
    )
    draw_arrow(pdf, cx + bw / 2, y + bh / 2, side_x, y + bh / 2)
    draw_branch_label(pdf, cx + bw / 2 - 2, y + 1.2, "Fail", (160, 50, 50))
    draw_arrow(pdf, cx, y + bh, cx, y + bh + 6)
    draw_branch_label(pdf, cx + 1, y + bh + 1.0, "OK")

    # 6. Deterministic Verification & Save
    y += bh + 6
    draw_flow_box(pdf, cx - bw / 2, y, bw, bh, "6. Verify Quotes & Compute Coverage %", "Python checks quote substrings + deterministic math")
    draw_arrow(pdf, cx, y + bh, cx, y + bh + 6)

    # 7. Save SQLite
    y += bh + 6
    draw_flow_box(pdf, cx - bw / 2, y, bw, bh, "7. Save Candidate & Evaluation (SQLite)", "Status = 'New' | Advisory only (no auto-reject)")
    draw_arrow(pdf, cx, y + bh, cx, y + bh + 6)

    # 8. Human Review Loop
    y += bh + 6
    draw_flow_box(
        pdf, cx - bw / 2, y, bw, bh,
        "8. Human Review Workspace (/candidates/id)", "Inspect PDF/text, edit fields, override skill matches",
        fill=(233, 247, 239), border=(46, 138, 86), text_color=(20, 82, 46),
    )
    draw_flow_box(
        pdf, side_x, y, side_w, bh,
        "Recalculate & Audit Log", "Updates coverage % + logs HR edit",
        fill=(233, 247, 239), border=(46, 138, 86), text_color=(20, 82, 46),
    )
    draw_arrow(pdf, cx + bw / 2, y + bh / 2, side_x, y + bh / 2)
    draw_arrow(pdf, cx, y + bh, cx, y + bh + 6)

    # 9. Final Human Decision
    y += bh + 6
    draw_flow_box(
        pdf, cx - bw / 2, y, bw, bh,
        "9. HR Manually Sets Final Status & Notes", "Shortlisted / Interview / On Hold / Archived",
        fill=(233, 247, 239), border=(46, 138, 86), text_color=(20, 82, 46),
    )

    pdf.set_y(y + bh + 4)


def render_markdown_to_pdf(md_path: Path, pdf_path: Path, doc_title: str) -> None:
    """Parse markdown sections, lists, quotes, and tables into a styled PDF."""
    lines = md_path.read_text(encoding="utf-8").splitlines()
    pdf = DocPDF(doc_title)
    pdf.alias_nb_pages()
    pdf.add_page()

    i = 0
    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()

        if not stripped:
            pdf.ln(2.0)
            i += 1
            continue

        # Horizontal rule
        if stripped in ("---", "***"):
            y = pdf.get_y() + 1.5
            pdf.set_draw_color(214, 220, 228)
            pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)
            pdf.ln(4.0)
            i += 1
            continue

        # Fenced code blocks (render mermaid blocks visually as a vector flowchart)
        if stripped.startswith("```"):
            lang = stripped[3:].strip().lower()
            code_lines: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            i += 1  # consume closing ```
            if lang == "mermaid":
                render_srs_flowchart(pdf)
            else:
                pdf.set_font(pdf.mono_font_name, "", 8.5)
                pdf.set_text_color(33, 37, 41)
                pdf.set_fill_color(245, 247, 250)
                pdf.multi_cell(pdf.epw, 4.8, pdf.safe_text("\n".join(code_lines)), fill=True)
                pdf.ln(2.0)
            continue

        # Table block
        if stripped.startswith("|"):
            table_block: list[str] = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                table_block.append(lines[i])
                i += 1
            render_table(pdf, table_block)
            continue

        # Headings
        if stripped.startswith("# "):
            title = normalize_inline(stripped[2:].strip()).replace("**", "")
            pdf.set_font(pdf.font_family_name, "B", 18)
            pdf.set_text_color(24, 54, 96)
            pdf.multi_cell(pdf.epw, 8.0, pdf.safe_text(title))
            pdf.set_draw_color(42, 98, 168)
            pdf.set_line_width(0.6)
            y = pdf.get_y() + 1.5
            pdf.line(pdf.l_margin, y, pdf.w - pdf.r_margin, y)
            pdf.set_line_width(0.2)
            pdf.ln(4.5)
            i += 1
            continue

        if stripped.startswith("## "):
            heading = normalize_inline(stripped[3:].strip()).replace("**", "")
            pdf.ln(2.0)
            pdf.set_font(pdf.font_family_name, "B", 13.5)
            pdf.set_text_color(30, 64, 110)
            pdf.multi_cell(pdf.epw, 6.8, pdf.safe_text(heading))
            pdf.ln(1.0)
            i += 1
            continue

        if stripped.startswith("### "):
            subheading = normalize_inline(stripped[4:].strip()).replace("**", "")
            pdf.ln(1.0)
            pdf.set_font(pdf.font_family_name, "B", 11.2)
            pdf.set_text_color(45, 55, 72)
            pdf.multi_cell(pdf.epw, 6.0, pdf.safe_text(subheading))
            pdf.ln(0.5)
            i += 1
            continue

        # Blockquote
        if stripped.startswith("> "):
            quote_text = stripped[2:].strip()
            pdf.set_text_color(55, 65, 81)
            start_y = pdf.get_y()
            write_rich_paragraph(pdf, quote_text, font_size=9.8, indent=5.0)
            end_y = pdf.get_y()
            pdf.set_draw_color(42, 98, 168)
            pdf.set_line_width(0.8)
            pdf.line(pdf.l_margin + 1.5, start_y, pdf.l_margin + 1.5, end_y - 0.5)
            pdf.set_line_width(0.2)
            pdf.ln(1.5)
            i += 1
            continue

        # Standalone display math block
        if stripped.startswith("$$") and stripped.endswith("$$"):
            formula = format_math(stripped[2:-2])
            pdf.set_font(pdf.mono_font_name, "", 9.5)
            pdf.set_text_color(33, 37, 41)
            pdf.set_fill_color(245, 247, 250)
            pdf.set_x(pdf.l_margin + 4)
            pdf.multi_cell(pdf.epw - 8, 6.2, pdf.safe_text(formula), fill=True)
            pdf.ln(1.5)
            i += 1
            continue

        # Bullet / checklist items (including nested 2-space indents)
        bullet_match = re.match(r"^(\s*)-\s+(.*)$", raw)
        if bullet_match:
            spaces = len(bullet_match.group(1))
            content = bullet_match.group(2).strip()
            indent = 4.0 + (4.5 if spaces >= 2 else 0.0)
            prefix = "- "
            if content.startswith("[x] "):
                prefix = "[x] "
                content = content[4:]
            elif content.startswith("[ ] "):
                prefix = "[ ] "
                content = content[4:]
            pdf.set_text_color(33, 37, 41)
            pdf.set_font(pdf.font_family_name, "", 9.8)
            pdf.set_x(pdf.l_margin + indent)
            pdf.cell(6.5, 5.4, pdf.safe_text(prefix))
            write_rich_paragraph(pdf, content, font_size=9.8, indent=indent + 6.5)
            i += 1
            continue

        # Numbered items
        num_match = re.match(r"^(\s*)(\d+\.)\s+(.*)$", raw)
        if num_match:
            spaces = len(num_match.group(1))
            marker = num_match.group(2)
            content = num_match.group(3).strip()
            indent = 4.0 + (4.5 if spaces >= 2 else 0.0)
            pdf.set_text_color(33, 37, 41)
            pdf.set_font(pdf.font_family_name, "B", 9.8)
            pdf.set_x(pdf.l_margin + indent)
            pdf.cell(6.5, 5.4, pdf.safe_text(marker))
            write_rich_paragraph(pdf, content, font_size=9.8, indent=indent + 6.5)
            i += 1
            continue

        # Normal paragraph
        pdf.set_text_color(33, 37, 41)
        write_rich_paragraph(pdf, stripped, font_size=10.0, indent=0.0)
        i += 1

    pdf.output(str(pdf_path))


def export_all() -> tuple[list[Path], list[Path]]:
    """Generate PDFs for all project documentation markdown files."""
    generated: list[Path] = []
    locked: list[Path] = []
    for md_name, pdf_name, title in DOC_FILES:
        md_path = DOCS_DIR / md_name
        pdf_path = DOCS_DIR / pdf_name
        if md_path.exists():
            try:
                render_markdown_to_pdf(md_path, pdf_path, title)
                generated.append(pdf_path)
            except PermissionError:
                # Windows locks open PDFs when viewed in a PDF reader; keep going for the rest.
                locked.append(pdf_path)
    return generated, locked


if __name__ == "__main__":
    outputs, locked = export_all()
    for out in outputs:
        print(f"Exported: {out}")
    for path in locked:
        print(f"Skipped (file open in another program): {path}")
