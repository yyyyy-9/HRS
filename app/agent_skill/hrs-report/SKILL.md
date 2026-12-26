---
name: hrs-report
description: Author, inspect, edit, and validate engineering/scientific reports in HTML Report Studio (HRS). Activate whenever working with an HRS project (`report.md` + `assets/` + `meta.json`), `report-table` / `report-figure` / `hrs:eq` blocks, `@fig:` / `@tbl:` / `@sec:` / `@eq:` cross-references, `hrs` / `hrs.cmd` CLI commands, `hrs mcp` tools, or HRS <-> Word (`.docx`) workflows.
---

# HTML Report Studio (`hrs-report`) Agent Guide

HRS maintains **one authoritative source**: UTF-8 `report.md` + sibling `assets/` + `meta.json`.
- **Never** invent numbers, physical units, formula meanings, or image contents.
- **Never** silently drop unrecognized structures (`NEEDS_REVIEW` items must remain explicit for human confirmation).
- Prefer structured `hrs` CLI / `hrs mcp` commands over blind full-file rewrites on existing reports: `hrs plan` + `hrs apply` enforces UTF-16 range boundaries, SHA-256 preconditions, contract checks, and automatic `.history/` backups.
- **Human-in-the-loop boundary**: `hrs mcp` intentionally exposes pure-Python, zero-browser tools (`read`/`init`/`asset`/`check-fast`/`plan`/`apply`/`word-status`). Use the editor for PDF. HTML and Word have optional CLI paths with additional drivers. MCP has no export tools. If the user has the project open in HRS when `hrs apply` commits, the editor displays **「外部已更新 · 对照」** without silently overwriting unsaved UI edits.

## 1. Invocation Entry Points

Use the entry available in the local environment. A listed command does not guarantee its optional drivers are installed.
- **Standard Python install** (`pip install hrstudio`): `hrs <command> ...`
- **Windows portable package** (zero extra Python install; automatically reuses bundled Python 3.13 + `word_support`):
  - `"<portable_dir>\hrs.cmd" <command> ...`
  - or `"<portable_dir>\runtime\python.exe" -X utf8 -B "<portable_dir>\app\cli.py" <command> ...`
- **Source checkout**: `python -X utf8 -B "<hrs_repo>/app/cli.py" <command> ...`

## 2. Standard Closed-Loop Workflow

1. **Discover capabilities & templates**:
   - `hrs capabilities` — verify installed CLI commands and release version.
   - `hrs schema [all|figure|mermaid|image-group|table|pipe-table|equation|references|units]` — retrieve exact JSON/fence syntax before authoring structured objects.
2. **Create or inspect a project (minimal-context reads for long reports)**:
   - New report: `hrs init <empty_dir> --title "报告标题" --profile engineering [--equation-numbers]`
   - Existing report (prefer targeted reads instead of loading a huge `report.md` whole):
     - `hrs read summary <project> --check-assets` — snapshot `file_sha256` (`--expect-sha256` for `plan`), `text_utf8_sha256` (for `get-block`), object/reference counts, and `unreferenced_objects` (orphan figures/tables/equations). *(Note: CLI `hrs read` defaults to `check_assets=false` unless `--check-assets` is passed; MCP `hrs_read` defaults to `check_assets=true`.)*
     - `hrs read sections <project>` — hierarchical heading paths (`["引言"]`, `["实验","温控"]`), UTF-16 body spans, and enclosed `objectIds`.
     - `hrs read get-section <project> --section "实验" --section "温控"` — read one section's exact Markdown `source`, `body`, UTF-16 span, and `objectIds` without sending the entire file to the model. On `AMBIGUOUS_SECTION` inspect `candidateDetails` (path, line, id, index). If paths repeat, use `--id sec-results` for a unique heading ID or `--section-index 2 --expect-sha256 <snapshot.text_utf8_sha256>`. On a miss, check the echoed `sectionPath`, `id` or `sectionIndex`. Never use a block index for a section.
     - For `append`, `prepend` and `replace-body`, pass the same section selector to `hrs plan` with `snapshot.file_sha256`. Re-read on a stale snapshot. Never choose the first duplicate by default.
     - `hrs read objects <project>` / `hrs read get <project> --id <obj_id>` — inspect stable figures, tables, equations, and sections.
3. **Ingest visual assets before referencing them**:
   - `hrs asset add <project> <image_or_svg_or_pdf_or_emf> --id fig-setup --caption "实验光路示意"`
   - Validates magic bytes/dimensions (and renders `.pdf`/`.emf` PNG previews automatically), copies into `assets/`, and returns a ready-to-paste `report-figure` block with `"alt"` pre-filled.
4. **Plan & apply controlled edits (single or atomic multi-operation batch)**:
   - `hrs apply` commits **only** to an HRS project's `report.md` (not arbitrary standalone `.md` files; initialize a project via `hrs init` first if needed).
   - Always write plan outputs to a **new** `.json` path in a writable temporary/scratch directory (e.g. `<temp>/edit_01.plan.json` — do not assume Unix `/tmp/` exists on Windows).
   - Single section/object edit (via `--text-file` or `--stdin`):
     ```powershell
     hrs plan <project> --section "实验结果" --operation append `
       --expect-sha256 <file_sha256> --stdin --output <temp>\edit_01.plan.json
     ```
   - Multi-block / multi-section atomic batch edit (including row/cell-level `table-patch` on `report-table` or GFM pipe tables) on one snapshot (`--ops-file` or `--ops-stdin`):
     ```json
     [
       {"section": ["引言与问题定义"], "operation": "replace-body", "text": "更新后的引言正文。"},
       {"id": "tbl-results", "operation": "table-patch", "patch": {"set_cells": [{"row": 1, "col": 1, "text": "$89.1\\%$"}], "append_rows": [["新工况", "$90.2\\%$", "合格"]]}}
     ]
     ```
     ```powershell
     hrs plan <project> --expect-sha256 <file_sha256> --ops-file <temp>\ops.json --output <temp>\batch.plan.json
     ```
   - Review `diff` in the plan receipt, then commit atomically:
     ```powershell
     hrs apply <temp>\batch.plan.json --expect-plan-sha256 <plan_sha256>
     ```
5. **Fast preflight & optional CLI delivery**:
   - After editing, run `hrs check <project> --fast` (or MCP `hrs_check_fast`). Verify exit code `0`, `fast_check_passed: true`, and review `unreferenced_objects`.
   - The portable runtime supports read, plan, apply, MCP and `check --fast` directly. Use the editor for PDF. For explicit CLI delivery, check dependencies first. Full `check` and `html export/recover` require Python Playwright and a local browser. Word export requires `hrs word status` to report `available: true`, including the browser driver. If an engine is unavailable, keep the project intact and report which step needs the editor or a configured CLI.
     - Full browser preflight before Word: `hrs check <project> --render-profile engineering --browser <chrome.exe>` (check `word_compile_ready`).
     - HTML export: `hrs html export <project> --output <new_file.html> --browser <chrome.exe>`
     - Word compile / import: `hrs word status`, `hrs word to-docx <project> --out <new.docx>`, `hrs word from-docx <in.docx> --out <new_project_dir>`

## 3. Canonical Object & Authoring Rules

### Headings, Abstract & Sections (`engineering` profile)
- Exactly **one** `# 主标题` (H1) at document top; body sections start at `##` (H2) with **no skipped levels** (`H2 -> H4` triggers `HEADING_LEVEL_GAP`).
- **Abstract**: place a single top-level blockquote starting with `> 摘要：` immediately after `# 主标题` and before the first `##`. Do **not** create a `## 摘要` heading; omit the blockquote if no abstract is needed.
- **Do not** manually prefix chapter numbers (`## 1.1 引言` triggers `HEADING_SOURCE_PREFIX` because HRS numbers headings automatically; only pass `--accept-numbered-headings` when intentionally preserving legacy numbered headings).
- Optional stable anchor: `## 实验装置 {#sec-setup}` -> cite as `@sec:sec-setup`.

### Lists (Avoid Nested Lists)
- **Avoid nested lists whenever possible.** Prefer flat single-level lists (`1. ...` / `2. ...` or `- ...`), or split multi-level details into child headings (`###` / `####`), concise paragraphs, or a compact table instead of nesting a sub-list inside a list item.
- In Word (`.docx`) export, top-level ordinary Markdown lists unify to `1.` / `2.` numbering (`0 cm` number indent, `0 cm` text indent, space after number); if nested lists are unavoidable, they keep their Markdown list markers at `0.5 cm` / `0.6 cm` with a space after the marker.

### Figures & Image Groups
- Single image (`report-figure`): `"alt"` is optional (defaults to `""`; when provided, must be a string <= 300 chars; recommended for accessibility), `"src"` MUST point to local `assets/...` (external URLs trigger `EXTERNAL_IMAGE`). Optional `"displayWidth"` is integer `10..100`.
- Multi-panel group (`2..12` local images, shared figure number):
  ```markdown
  ::: {#fig-compare layout-ncol=2 subfig-labels=on}

  ![工况 A](assets/a.png)

  ![工况 B](assets/b.png)

  不同工况稳态响应对比

  :::
  ```

### Tables (`pipe-table` vs `report-table`)
- Simple unmerged table: GFM pipe table with adjacent `: 表题 {#tbl-spec}` on the line immediately after the last row. Pipe-table cells cannot contain literal newlines (use `report-table` for multi-line cells); inside cell math, keep `\|` or `\lVert ... \rVert` for absolute-value/norm bars.
- Merged cells (`rowspan`/`colspan`), multi-line cells, or fixed column width ratios (`columnWidths` summing to `100`): use ```` ```report-table ```` JSON. Covered cells MUST be `null`; every row array MUST have identical length; escape LaTeX backslashes twice inside JSON strings (`"\\pm"`, `"\\mathrm{nm}"`).
- When updating existing table values, captions, or appending/deleting rows, prefer `operation: "table-patch"` over rewriting the entire table block.

### Equations, Units & Currency
- Numberable/citable display equation (`<!-- hrs:eq id=eq-xxx -->` MUST sit on the line immediately above `$$` with **no blank line**):
  ```markdown
  <!-- hrs:eq id=eq-gain -->
  $$
  G(\omega) = \frac{K_0}{1 + \mathrm{j}\omega\tau}
  $$
  ```
- **Do not** write `\tag{1}` manually; enable `show_equation_numbers` in `meta.json` or `hrs init --equation-numbers`.
- **Units & currency**: plain numbers + units stay prose (`532 nm`, `25 °C`) or upright math (`$\lambda = 532\,\mathrm{nm}$`). Escape literal US dollar amounts as `\$1,200` so `$` never collides with inline math (`UNESCAPED_CURRENCY`).
- **Cross-references**: write `@fig:fig-setup`, `@tbl:tbl-spec`, `@sec:sec-setup`, `@eq:eq-gain` directly without repeating `图`/`表`/`式` before `@` (HRS renders the localized prefix + number).

## 4. Checking Figures

Inspect the original figure when verifying axis labels or legends. A locally available OCR tool such as RapidOCR can help read text in a raster image. Check uncertain values against the source figure.

For detailed schemas, batch `table-patch` JSON, diagnostic codes, portable `hrs.cmd` MCP config, and Word round-trip rules, read `references/syntax_and_workflows.md`.
