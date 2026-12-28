# FlowAI context and performance audit

This audit covered `!_projects/ai-flow-20260821-162833`, the approved plan for sequential extraction of 23 logical groups.
On August 25, 2026, **519 tests passed** and `ruff check` was clean.

The measurements, configuration and run status below refer to that investigation. They describe why the run failed, the changes made and the safeguards introduced.

## 1. Incident

```text
22:10:41  ERROR flowai.engine  Node failed: node='QA' iteration=8
openai_codex.errors.InvalidParamsError: JSON-RPC error -32602:
Input exceeds the maximum length of 1048576 characters.
```

FlowAI sent QA a **3,378,767-character** prompt. It contained 15 KB of useful text and two copies of the `_file_ledger` JSON dump. The ledger listed 2,735 files with sizes, modification times and SHA-256 hashes.

Counting occurrences confirmed the duplication. The prompt contained 2,729 copies of `"kind": "generated",` at an indentation of 26 spaces and another 2,729 at 28 spaces. The same array appeared at two nesting levels.

Three problems combined.

1. Node `data` carried `_file_ledger` without a consumer. It propagated into prompts, events and the run log.
2. The node context used `{"inputs": inputs, **inputs}`. Both `{{work}}` and the “Input data” section inserted the same content.
3. Template substitutions had no size limit.

This was the eighth occurrence. Six appeared in `flowai.log.1` from August 24 and two in the active log.

## 2. Safeguards for all nodes and templates

| Safeguard | Location | Effect |
|---|---|---|
| `PROMPT_VALUE_CHARACTER_LIMIT = 120_000` | `engine.py` | Caps a single substituted value so it cannot consume the entire transport budget. |
| `stringify(value, limit=…)` and `render_template(…, value_limit=…)` | `templating.py` | Apply the limit only when assembling prompts. |
| `_compact_review_inputs` for all agent nodes | `engine.py` | Reduce long file lists to a count and sample. Previously this applied only to QA. |
| Remove `_file_ledger` from `data` | `engine.py` | Retain the full audit trail in the checkpoint and keep it out of prompts, events and run logs. |
| Replace prior entries in `_record_file_ledger` | `engine.py` | Prevent checkpoint growth on repeated passes over thousands of files. |
| `context_budget_warning` and counters in `agent_prompt` | `engine.py` | Expose input size before a transport failure. |

The limit is optional in `stringify`. Edge transforms use the same function to pass data between nodes. A universal limit would silently truncate those transfers. Prompt rendering uses the compact view while data transfers retain the complete value. A dedicated test covers this distinction.

The audit included 12 tests in `tests/test_context_hygiene.py`.

## 3. Other defects addressed

### 3.1. Lost evidence on `data.response`

The engine attempted to parse every node response as JSON, including `output_format: text`. An embedded fragment such as `{"element_id": "E19"}` could replace the whole report. The `response` key disappeared and the `data.response` edge returned `None`. QA then issued a verdict despite an empty “What to review” section.

Parsing now follows the same condition that requests JSON in the prompt. The affected Flow reported `QA expects json: True` and `Executor expects json: False`.

See `tests/test_agent_output_shape.py`.

### 3.2. Quadratic fallback in `extract_json`

A single pass now balances brackets while respecting strings and escapes. The previous implementation tried every possible ending position.

| Input | Before | After |
|---|---:|---:|
| 200 KB with an unmatched opening bracket | 26.1 s | **0.06 s** |

The 10 tests in `tests/test_json_extraction.py` included nine cases with no previous coverage.

### 3.3. File watcher overhead in the UI

The main Qt thread scanned the directory tree twice every 900 ms, made a redundant `stat` call for each file and included `.uv-cache`.

| Measurement | Before | After |
|---|---:|---:|
| Time per scan | 422 ms | **31 ms** |
| Share of one CPU core | 47% | **1.5%** |

At 19:57 the watchdog recorded `[FlowAI-UI-Watchdog] Qt event loop did not respond for 1230.4 seconds`. The process accumulated 7,242 CPU seconds during the active run (74% of a core) and just **9 seconds** in the 35 minutes of idle time after the crash. These observations were consistent with the scanning overhead.

`tests/test_file_watch_cost.py` counts directory traversals directly (8 → 4).

### 3.4. Agent environments in the artifact list

`snapshot_workspace` previously lacked an ignore list. It treated `tools/.venv` and `tools/.uv-cache` as project material. Their files entered `_generated_files` and normal `uv pip` activity in a read-only node appeared to violate the sandbox. Filtering the snapshot reduced the count from **4,437 to 1,812 files**.

### 3.5. Content-based `packet_hash`

The hash excludes `mtime_ns` and `attempt_id` because they describe metadata. Byte-identical results can now reuse deterministic QA cache entries. A separate test verifies that changing the bytes changes the hash.

See `tests/test_workspace_scan_cost.py`.

## 4. Configuration of the affected Flow

The backup was `ai-flow-20260821-162833.flowai.backup-20260825-232225.json`.

| Node | Setting | Before | After | Reason |
|---|---|---|---|---|
| Executor | `context_soft_limit` | 80,000 | **180,000** | With a measured 192,027 tokens, the thread reset after every pass. The logs showed 430 repeated reads of the same `SKILL.md` files and 60 `uv pip` invocations. |
| QA | `reasoning_effort` | `xhigh` | `high` | QA compares files and hashes. |
| QA | `skills` / `instruction_files` | 0 / 2 | **2 / 0** | The engine inserted 12.4 KB each turn despite QA instructions to leave these files unopened. |
| Prompt | `skills` / `instruction_files` | 0 / 3 | **3 / 0** | Avoided 31.9 KB of repeated instructions per turn. |
| Audit | `skills` / `instruction_files` | 0 / 2 | **2 / 0** | Avoided 12.4 KB per turn. |
| Prompt, Audit | `attachments` | `final.png` (19.5 MB) | **None** | Prompt rewrites text and Audit reads the protocol. Neither inspects pixels. |

The audit recorded the following standing instruction sizes per turn.

```text
Prompt     31,920 B  →  1,350 characters
QA        ~20,000    →  4,514
Audit      12,404    →    874
Executor    4,618    →  4,618   (skills were already pinned)
```

Executor and QA retained the full-resolution `final.png` for visual review. Reducing it could make defects harder to see.

## 5. Investigated alternatives

**Snapshot hashing.** The initial estimate was 8.3 s → about 0.5 s. Measurements were **8.28 s → 7.48 s**. The 2,625 excluded files totaled 344 MB, while 1.3 GB of PNGs in `artifacts/` dominated the cost. Caching hashes could obscure the mutations this audit is designed to detect. The investigation left the check in place. Other options considered were setting `read_only_audit: false` for QA or moving accepted positions out of `artifacts/`.

**226 MB run log.** An earlier diagnosis incorrectly attributed parsing to opening a project. The Recover progress action reads the newest logs first and stops at the first candidate. Recovery of a failed node depends on an event array, so the log format stayed unchanged.

**Compaction within a turn.** One node invocation corresponds to one Codex turn. The SDK handled all 316 steps within that turn and emitted 30 `contextCompaction` events. FlowAI cannot control compaction within that turn. The `context_soft_limit` setting determines whether the next pass reuses the thread. Section 4 describes the configuration change.

## 6. Remaining Executor time

The investigated Executor run lasted approximately 45 minutes, from 21:25:32 to 22:10:15. The audit recorded 2,684 seconds across **316 steps averaging about 8.5 seconds each**. FlowAI code accounted for about 8 seconds. The model ran at `xhigh`.

Thread reuse may prevent some of the 430 repeated reads and 60 `uv pip` calls. The audit did not yet have a follow-up measurement of that effect.

## 7. Run status at the time of the audit

The latest QA pass (`qa_run_id … :9`) completed normally.

```text
verdict = False, score = 68 / 80, issues = 3, must_fix = 3
```

The Flow was waiting at Result in `attention` for a user decision. Error `-32602` did not recur.

The 9 MB checkpoint at `runs/20260825-104146-478698/flowai-checkpoint.json` still contained legacy `outputs` with `_file_ledger` and 2,820 entries in `file_ledgers`. The next Executor pass on the updated code was expected to replace that state.

## Appendix. Verification methods

- Measured node durations from `flowai.log` using `node_started`, `agent_prompt` and `node_finished`.
- Examined 957 engine events between 21:25:30 and 22:10:20, including 316 `agent_step` events.
- Streamed `runs/20260825-104146-478698/flowai-run.json` (216 MB) and the checkpoint to inspect prompt contents.
- Timed each operation on the same machine before and after the change.
- Reproduced each defect with a failing test, applied a focused fix and ran the entire suite.
