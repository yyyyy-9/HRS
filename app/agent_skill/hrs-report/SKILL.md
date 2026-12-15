---
name: hrs-report
description: Author, inspect, edit, validate, and export engineering/scientific reports in HTML Report Studio (HRS). Activate whenever working with an HRS project (`report.md` + `assets/` + `meta.json`), `report-table` / `report-figure` / `hrs:eq` blocks, `@fig:` / `@tbl:` / `@sec:` / `@eq:` cross-references, `hrs` CLI commands, `hrs mcp` tools, or HRS <-> Word (`.docx`) round-trip workflows.
---

# HTML Report Studio (`hrs-report`) Agent Guide

 HRS maintains **one authoritative source**: UTF-8 `report.md` + sibling `assets/` + `meta.json`.
- **Never** invent numbers, physical units, formula meanings, or image contents.
- **Never** silently drop unrecognized structures (`NEEDS_REVIEW` items must remain explicit for human confirmation).
- Prefer structured `hrs` CLI / `hrs mcp` commands over blind full-file rewrites on existing reports: `hrs plan` + `hrs apply` enforces UTF-16 range boundaries, SHA-256 preconditions, contract checks, and automatic backups.

## 1. Standard Closed-Loop Workflow

1. **Discover capabilities & templates**:
   - `hrs capabilities` — verify installed CLI commands and release version.
   - `hrs schema [all|figure|mermaid|image-group|table|pipe-table|equation|references|units]` — retrieve exact JSON/fence syntax before authoring structured objects.
2. **Create or inspect a project**:
   - New report: `hrs init <empty_dir> --title "报告标题" --profile engineering [--equation-numbers]`
   - Existing report:
     - `hrs read summary <project>` — snapshot `file_sha256` (`source_sha256` for `plan`), `text_utf8_sha256` (for `get-block`), object/reference counts.
     - `hrs read sections <project>` — hierarchical heading paths (`["引言"]`, `["实验","温控"]`), UTF-16 body spans, and enclosed `objectIds`.
     - `hrs read objects <project>` / `hrs read get <project> --id <obj_id>` — inspect stable figures, tables, equations, and sections.
3. **Ingest visual assets before referencing them**:
   - `hrs asset add <project> <image_or_svg_or_pdf_or_emf> --id fig-setup --caption "实验光路示意"`
   - Validates magic bytes/dimensions (and renders `.pdf`/`.emf` PNG previews automatically), copies into `assets/`, and returns a ready-to-paste `report-figure` block with `"alt"` pre-filled.
4. **Plan & apply controlled edits (single or multi-operation batch)**:
   - Single section/object edit (via `--text-file` or `--stdin`):
     ```bash
     hrs plan <project> --section "实验结果" --operation append \
       --expect-sha256 <file_sha256> --stdin --output /tmp/edit.plan.json
     ```
   - Multi-block / multi-section atomic batch edit (including row/cell-level `table-patch` on `report-table` or GFM pipe tables) on one snapshot (`--ops-file` or `--ops-stdin`):
     ```json
     [
       {"section": ["引言与问题定义"], "operation": "replace-body", "text": "更新后的引言正文。"},
       {"id": "tbl-results", "operation": "table-patch", "patch": {"set_cells": [{"row": 1, "col": 1, "text": "$89.1\\%$"}], "append_rows": [["新工况", "$90.2\\%$", "合格"]]}}
     ]
     ```
     ```bash
     hrs plan <project> --expect-sha256 <file_sha256> --ops-file /tmp/ops.json --output /tmp/batch.plan.json
     ```
   - Review `diff` in the plan receipt, then commit atomically:
     ```bash
     hrs apply /tmp/batch.plan.json --expect-plan-sha256 <plan_sha256>
     ```
5. **Fast preflight & final delivery**:
   - During editing, run `hrs check <project> --fast`. Its exit code and `fast_check_passed` describe the source and asset checks.
   - Before Word delivery, run `hrs check <project> --render-profile engineering` with a local browser. Use this result's `word_compile_ready` to decide whether to proceed with export.
   - Recompilable single-file HTML export: `hrs html export <project> --output <new_file.html>`
   - Word `.docx` compile / import: `hrs word status`, `hrs word to-docx <project> --out <new.docx>`, `hrs word from-docx <in.docx> --out <new_project_dir>`

## 2. Canonical Object & Reference Rules

### Headings & Sections (`engineering` profile)
- Exactly **one** `# 主标题` (H1) at document top; body sections start at `##` (H2) with **no skipped levels** (`H2 -> H4` triggers `HEADING_LEVEL_GAP`).
- **Do not** manually prefix section numbers (`## 1.1 引言` triggers `HEADING_SOURCE_PREFIX` because HRS numbers headings automatically; only pass `--accept-numbered-headings` when preserving legacy numbered headings intentionally).
- Optional stable anchor: `## 实验装置 {#sec-setup}` -> cite as `@sec:sec-setup`.

### Lists (Avoid Nested Lists)
- **Avoid nested lists whenever possible.** Prefer flat single-level lists (`1. ...` / `2. ...` or `- ...`), or split multi-level details into child headings (`###` / `####`), concise paragraphs, or a compact table instead of nesting a sub-list inside a list item.
- In Word (`.docx`) export, top-level ordinary Markdown lists unify to `1.` / `2.` numbering (`0 cm` number indent, `0 cm` text indent, space after number); if nested lists are unavoidable, they keep their Markdown list markers at `0.5 cm` / `0.6 cm` with a space after the marker.

### Figures & Image Groups
- Single image (`report-figure`): `"alt"` is optional (defaults to `""`; when provided, must be a string <= 300 chars; recommended for accessibility), `"src"` MUST point to local `assets/...` (external URLs trigger `EXTERNAL_IMAGE`).
- Multi-panel group (`2..12` local images, shared figure number):
  ```markdown
  ::: {#fig-compare layout-ncol=2 subfig-labels=on}

  ![工况 A](assets/a.png)

  ![工况 B](assets/b.png)

  不同工况稳态响应对比

  :::
  ```

### Tables (`pipe-table` vs `report-table`)
- Simple unmerged table: GFM pipe table with adjacent `: 表题 {#tbl-spec}` on the line immediately after the last row.
- Merged cells (`rowspan`/`colspan`) or fixed column width ratios (`columnWidths` summing to `100`): use ```` ```report-table ```` JSON. Covered cells MUST be `null`; every row array MUST have identical length; escape LaTeX backslashes twice inside JSON strings (`"\\pm"`, `"\\mathrm{nm}"`).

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

## 3. Checking figures

Inspect the original figure when verifying axis labels or legends. A locally available OCR tool such as RapidOCR can help read text in a raster image. Check uncertain values against the source figure.

For detailed schemas, batch JSON formats, and Word round-trip recovery rules, read `references/syntax_and_workflows.md`.
