# HRS Syntax, Batch Plan, MCP & Word Round-Trip Reference

## 1. Snapshot Hash Discipline & Targeted Reads

`hrs read <action> <project>` returns two digests under `snapshot`:
- `snapshot.file_sha256`: raw file bytes SHA-256 (includes UTF-8 BOM or CRLF if present). **Pass this to `hrs plan --expect-sha256`**.
- `snapshot.text_utf8_sha256`: decoded text UTF-8 SHA-256. **Pass this to `hrs read get-block --expect-sha256`**.

Always re-read `snapshot.file_sha256` (or read `source_sha256` returned by `hrs apply` / `hrs init`) before planning the next edit.

### Minimal-Context Section Reading (`sections` + `get-section`)
On long reports, avoid loading the entire `report.md`:
1. List headings and section boundaries:
   ```powershell
   hrs read sections <project>
   ```
2. Fetch one target section's exact Markdown (`section.source` including heading, `section.body` excluding heading, plus `objectIds` and UTF-16 spans):
   ```powershell
   hrs read get-section <project> --section "实验结果"
   # If duplicate leaf heading exists, pass parent/child path:
   hrs read get-section <project> --section "第二章" --section "实验结果"
   # Same parent and title. Inspect candidateDetails to identify the intended heading.
   hrs read get-section <project> --id sec-results
   hrs read get-section <project> --section-index 2 --expect-sha256 <snapshot.text_utf8_sha256>
   ```
3. Check `unreferenced_objects` returned by `hrs read summary <project> --check-assets` and `hrs check <project> --fast` to catch figures, tables, or equations defined with IDs but never cited in prose.

*(CLI `hrs read` defaults to `check_assets=false` unless `--check-assets` is passed; MCP `hrs_read` defaults to `check_assets=true`.)*

## 2. Batch `hrs plan` & `table-patch` JSON Schema (`--ops-file` / `--ops-stdin`)

Batch planning applies `1..200` non-overlapping operations against one `source_sha256` in a single atomic plan/candidate pair. Always pass a **new** `.json` output path in a writable temp/scratch folder (e.g. `<temp>\batch.plan.json`; do not assume Unix `/tmp/` on Windows).

```json
{
  "operations": [
    {
      "section": ["实验结果与讨论"],
      "operation": "append",
      "text": "如图 @fig:fig-setup 与 @tbl:tbl-summary 所示，峰值效率达到 $88.4\\%$。"
    },
    {
      "id": "tbl-summary",
      "operation": "table-patch",
      "patch": {
        "caption": "更新后的通道效率汇总",
        "set_cells": [
          {"row": 1, "col": 1, "text": "$88.4\\%$"}
        ],
        "append_rows": [
          ["CH-2", "$89.1\\%$"]
        ]
      }
    }
  ]
}
```

Supported `operation` values:
- For `append`, `prepend` or `replace-body` select exactly one of `section` (title path), `id` (unique heading ID), or `section_index` (zero-based ordinal from `sections`). The same fields work in `hrs_read` with action `get-section`. The ordinal requires `expect_sha256` from the read snapshot. Plans always use `snapshot.file_sha256`. `index` is a block index. `replace` on a heading ID edits the heading block, whereas `replace-body` replaces its whole subtree below the heading.
- With `"id"` (stable `fig-*`/`tbl-*`/`eq-*`/`sec-*`) or `"index"` (snapshot-local block index from `hrs read outline`): `"replace"`, `"insert-before"`, `"insert-after"`, `"table-patch"` (for `report-table` or GFM pipe tables).

`table-patch` fields (`patch` object or JSON string in `text`, at least one key required):
- `"caption"`: new table caption string.
- `"set_cells"`: list of `{"row": int, "col": int, "text": str}` (0-based; header is row `0`; merged `null` cells in `report-table` are rejected with their master coordinates).
- `"append_rows"`: list of row lists matching column count.
- `"delete_rows"`: list of 0-based row indices (`0` header and rows intersecting vertical merges are rejected).

Constraints:
- `hrs apply` only commits to an HRS project's `report.md` (not standalone `.md` files).
- If two operations overlap in UTF-16 coordinates or append/prepend at the exact same point, `hrs plan` fails closed with `OVERLAPPING_OPERATIONS` — merge edits targeting the same section/block into one operation.

## 3. Diagnostic Codes & Fast Self-Correction

| Code | Severity | Meaning & Immediate Fix |
| :--- | :--- | :--- |
| `INVALID_OBJECT` | error | Malformed `report-table` / `report-figure` JSON, invalid field value, unequal row widths, `columnWidths` not summing to 100, or unescaped `\` in JSON (`alt` on image figures is optional, default `""`, max 300 chars). Run `hrs schema figure` or `hrs schema table`. |
| `INVALID_IMAGE_GROUP` | error | Malformed `::: {#fig-xxx layout-ncol=2} ... :::` group (`2..12` local images, valid `layout-ncol=1..4`, single-line caption at end). Run `hrs schema image-group`. |
| `INVALID_EQUATION` | error | `<!-- hrs:eq id=eq-... -->` is not immediately followed by `$$` / `\[` on the next line, or display math is unclosed. |
| `MISSING_ASSET` | error | Referenced `assets/...` file does not exist. Run `hrs asset add <project> <file>` first. |
| `EXTERNAL_IMAGE` | error | Image `src` uses an external URL (`https://...`) instead of local `assets/...`. Download locally and import via `hrs asset add`. |
| `DUPLICATE_ID` | error | Same `fig-*`/`tbl-*`/`sec-*`/`eq-*` ID appears more than once. Give each object a unique ID suffix. |
| `MISSING_REFERENCE` | error | `@fig:`/`@tbl:`/`@sec:`/`@eq:` points to an unregistered ID. Check `hrs read objects <project>`. |
| `WRONG_REFERENCE_KIND` | error | Prefix mismatch (e.g. `@fig:tbl-one`). Match `@fig:`->`fig-*`, `@tbl:`->`tbl-*`, `@sec:`->`sec-*`, `@eq:`->`eq-*`. |
| `MULTIPLE_H1` | error | More than one `#` heading in `engineering` profile. Demote body chapters to `##`..`######`. |
| `HEADING_LEVEL_GAP` | error | Skipped heading depth (e.g. `##` directly to `####`). Use consecutive levels. |
| `HEADING_SOURCE_PREFIX` | info/gate | Manual chapter number in heading text (`## 1.1 概述`). Strip manual number so HRS numbers cleanly, or pass `--accept-numbered-headings` when intentional. |
| `UNESCAPED_CURRENCY` | warning | Unescaped `$100` in prose/table. Escape currency as `\$100`. |
| `UNDEFINED_FOOTNOTE` / `DUPLICATE_FOOTNOTE` | error | Missing or duplicated `[^key]: ...` footnote definition. |
| `ENGINEERING_HTML_LITERAL` | warning | Non-decorative HTML tag renders literally in `engineering` profile; use HRS structured objects instead. |
| `MULTIPLE_ABSTRACTS` | warning | More than one `> 摘要：...` block before the first `##`; keep at most one abstract blockquote. |
| `AMBIGUOUS_SECTION` / `MISSING_SECTION` | error | `--section` matched multiple headings (inspect `candidateDetails` and identify by unique path, ID or snapshot ordinal) or matched no heading (check `hrs read sections`). |

## 4. Word (`.docx`) & HTML Export Boundary

Final HTML/PDF/Word exports are normally triggered manually by the user in the HRS editor so the user can choose templates, quality, and inspect output directly. PDF export is available in the editor only. For CLI HTML export/recovery or full `hrs check`, use an interpreter with Python Playwright and a local browser. The portable `hrs.cmd` does not bundle Python Playwright. For CLI Word export/import:

- Run `hrs word status` to inspect the selected Python and Word component. `native_available` reports whether that interpreter can load the component and its libraries. Headless export also needs a local Chromium browser and Node.js with `playwright-core`. Check `available` before exporting. Select Pandoc when native Word equations are required.
- Compile HRS -> Word:
  ```powershell
  hrs check <project> --render-profile engineering --browser <chrome.exe>
  hrs word to-docx <project> --out <new_output.docx>
  ```
  - Authoring note for clean Word output: prefer flat single-level lists and avoid nested lists where possible (split complex hierarchies into subsections, paragraphs, or a table). Top-level ordinary Markdown lists unify to `1.` / `2.` (`0 cm` / `0 cm` / space) in Word; nested lists retain source markers at `0.5 cm` / `0.6 cm` / space. Numbered display equations compile into symmetric 3-column borderless display-math tables so formulas stay centered and wrap cleanly alongside right-aligned `（N）` numbers.
- Import Word -> HRS:
  ```powershell
  hrs word analyze-word <input.docx>
  hrs word from-docx <input.docx> --out <new_hrs_project> --mode editable
  ```
  - When `from-docx` emits `NEEDS_REVIEW` diagnostics (such as ambiguous caption attachment, front-matter metadata candidates, or legacy OLE equations), inspect them explicitly and confirm with the user rather than silently deleting content.

## 5. STDIO MCP Configuration (`hrs mcp`)

Any MCP-capable Agent host (Claude Code, Codex, Antigravity, Cursor) can attach HRS as a zero-dependency pure-Python local STDIO server.

### Option A: Windows Portable Package (recommended for offline/intranet Windows users)
```json
{
  "mcpServers": {
    "hrs": {
      "command": "C:\\path\\to\\HTMLReportStudio_Portable\\runtime\\python.exe",
      "args": ["-X", "utf8", "-B", "C:\\path\\to\\HTMLReportStudio_Portable\\app\\cli.py", "mcp"],
      "env": {
        "HRS_MCP_ALLOWED_ROOTS": "D:\\Reports"
      }
    }
  }
}
```
*(In interactive shells or scripts, you can also invoke `C:\path\to\HTMLReportStudio_Portable\hrs.cmd <subcommand>` directly.)*

### Option B: Standard Python Install (`pip install hrstudio`)
```json
{
  "mcpServers": {
    "hrs": {
      "command": "hrs",
      "args": ["mcp"]
    }
  }
}
```

### Option C: Source Checkout
```json
{
  "mcpServers": {
    "hrs": {
      "command": "python",
      "args": ["-X", "utf8", "-B", "/path/to/HRS/app/cli.py", "mcp"]
    }
  }
}
```

### MCP Tools, Resources & Security Boundary
- **10 pure-Python tools**: `hrs_capabilities`, `hrs_schema`, `hrs_init`, `hrs_read` (supports `get-section`), `hrs_asset_list`, `hrs_asset_add`, `hrs_check_fast`, `hrs_plan`, `hrs_apply`, `hrs_word_status`.
- **3 MCP Resources**: `hrs://skill/hrs-report`, `hrs://skill/hrs-report/syntax_and_workflows`, `hrs://schemas/all`.
- **Path confinement**: set `HRS_MCP_ALLOWED_ROOTS` (OS path-separated list of directories) to restrict every MCP file read/write to approved workspace roots; symlinks/junctions are always rejected.
- **Separation of concerns**: `hrs_plan` (dry-run) and `hrs_apply` (mutating commit requiring `expect_plan_sha256`) are separate tools so hosts can auto-approve inspection/planning while gating commits. HTML/PDF/Word exports are intentionally kept out of MCP and remain manual editor or explicit CLI actions.
