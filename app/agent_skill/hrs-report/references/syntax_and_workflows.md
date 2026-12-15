# HRS Syntax, Batch Plan, MCP & Word Round-Trip Reference

## 1. Snapshot Hash Discipline (`file_sha256` vs `text_utf8_sha256`)

`hrs read <action> <project>` returns two digests under `snapshot`:
- `snapshot.file_sha256`: raw file bytes SHA-256 (includes UTF-8 BOM or CRLF if present). **Pass this to `hrs plan --expect-sha256`**.
- `snapshot.text_utf8_sha256`: decoded text UTF-8 SHA-256. **Pass this to `hrs read get-block --expect-sha256`**.

Always re-read `snapshot.file_sha256` (or read `source_sha256` returned by `hrs apply` / `hrs init`) before planning the next edit.

## 2. Batch `hrs plan` JSON Schema (`--ops-file` / `--ops-stdin`)

Batch planning applies `1..200` non-overlapping operations against one `source_sha256` in a single atomic plan/candidate pair:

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
      "operation": "replace",
      "text": "```report-table\n{\n  \"schema\": \"report-table-v1\",\n  \"id\": \"tbl-summary\",\n  \"caption\": \"更新后的通道效率汇总\",\n  \"rows\": [\n    [{\"text\": \"通道\", \"rowspan\": 1, \"colspan\": 1}, {\"text\": \"效率\", \"rowspan\": 1, \"colspan\": 1}],\n    [{\"text\": \"CH-1\", \"rowspan\": 1, \"colspan\": 1}, {\"text\": \"$88.4\\\\%$\", \"rowspan\": 1, \"colspan\": 1}]\n  ]\n}\n```"
    }
  ]
}
```

Supported `operation` values:
- With `"section"` (`list[str]` of exact heading titles, full path if duplicate leaf title exists): `"append"`, `"prepend"`, `"replace-body"`.
- With `"id"` (stable `fig-*`/`tbl-*`/`eq-*`/`sec-*`) or `"index"` (snapshot-local block index from `hrs read outline`): `"replace"`, `"insert-before"`, `"insert-after"`.

If two operations overlap in UTF-16 coordinates or append/prepend at the exact same point, `hrs plan` fails closed with `OVERLAPPING_OPERATIONS` — merge edits targeting the same section/block into one operation.

## 3. Diagnostic Codes & Fast Self-Correction

| Code | Severity | Meaning & Immediate Fix |
| :--- | :--- | :--- |
| `INVALID_OBJECT` | error | Malformed `report-table` / `report-figure` JSON or missing field (e.g. missing `"alt": ""` on image figure, unequal row widths, or unescaped `\` in JSON). Run `hrs schema figure` or `hrs schema table`. |
| `INVALID_EQUATION` | error | `<!-- hrs:eq id=eq-... -->` is not immediately followed by `$$` / `\[` on the next line, or display math is unclosed. |
| `MISSING_ASSET` | error | Referenced `assets/...` file does not exist. Run `hrs asset add <project> <file>` first. |
| `MISSING_REFERENCE` | error | `@fig:`/`@tbl:`/`@sec:`/`@eq:` points to an unregistered ID. Check `hrs read objects <project>`. |
| `WRONG_REFERENCE_KIND` | error | Prefix mismatch (e.g. `@fig:tbl-one`). Match `@fig:`->`fig-*`, `@tbl:`->`tbl-*`, `@sec:`->`sec-*`, `@eq:`->`eq-*`. |
| `MULTIPLE_H1` | error | More than one `#` heading in `engineering` profile. Demote body chapters to `##`..`######`. |
| `HEADING_LEVEL_GAP` | error | Skipped heading depth (e.g. `##` directly to `####`). Use consecutive levels. |
| `HEADING_SOURCE_PREFIX` | info/gate | Manual chapter number in heading text (`## 1.1 概述`). Strip manual number so HRS numbers cleanly, or pass `--accept-numbered-headings` when intentional. |
| `UNESCAPED_CURRENCY` | warning | Unescaped `$100` in prose/table. Escape currency as `\$100`. |
| `UNDEFINED_FOOTNOTE` / `DUPLICATE_FOOTNOTE` | error | Missing or duplicated `[^key]: ...` footnote definition. |

## 4. Word (`.docx`) Import / Export Boundary

- Run `hrs word status` to inspect the selected Python and Word component. `native_available` reports whether that interpreter can load the component and its libraries. Headless export also needs a local Chromium browser and Node.js with `playwright-core`. Check `available` before exporting. Select Pandoc when native Word equations are required.
- Compile HRS -> Word:
  ```bash
  hrs check <project> --render-profile engineering
  hrs word to-docx <project> --out /path/to/new_output.docx
  ```
  - Authoring note for clean Word output: prefer flat single-level lists and avoid nested lists where possible (split complex hierarchies into subsections, paragraphs, or a table). Top-level ordinary Markdown lists unify to `1.` / `2.` (`0 cm` / `0 cm` / space) in Word; nested lists retain source markers at `0.5 cm` / `0.6 cm` / space. Numbered display equations compile into symmetric 3-column borderless display-math tables so formulas stay centered and wrap cleanly alongside right-aligned `（N）` numbers.
- Import Word -> HRS:
  ```bash
  hrs word analyze-word /path/to/input.docx
  hrs word from-docx /path/to/input.docx --out /path/to/new_hrs_project --mode editable
  ```
  - When `from-docx` emits `NEEDS_REVIEW` diagnostics (such as ambiguous caption attachment, front-matter metadata candidates, or legacy OLE equations), inspect them explicitly and confirm with the user rather than silently deleting content.

## 5. STDIO MCP Configuration (`hrs mcp`)

Any MCP-capable Agent host (Claude Code, Codex, Antigravity, Cursor) can attach HRS as a zero-dependency local STDIO server:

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
Or from source checkout without global installation:
```json
{
  "mcpServers": {
    "hrs": {
      "command": "python",
      "args": ["/path/to/HRS/app/cli.py", "mcp"]
    }
  }
}
```
Note: `hrs_plan` (read-only dry-run) and `hrs_apply` (mutating commit requiring `expect_plan_sha256`) are intentionally exposed as separate MCP tools so hosts can auto-approve inspection/planning while gating writes if desired.
