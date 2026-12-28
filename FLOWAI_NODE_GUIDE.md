# FlowAI node and edge reference

Use this specification to create or edit `*.flowai.json` files for FlowAI
0.4.0, format 2. The [user guide](DOCUMENTATION.md) describes the desktop
interface. The [basic QA loop](examples/review_loop.flowai.json) is a
complete example with six of the eight node types.

## Routing rules

1. Set `format_version` to `2`. Give every node and edge a unique, nonempty ID.
2. Ordinary nodes have an `out` port. Result has `true`, `false` and
   `exhausted`. Tasks Manager has `next` and `done`. Work Reviewer has no ports.
3. A cycle must pass through Result. Return rejected work on `false`, complete
   the current task on `true` or record the failure and advance on `exhausted`.
   The last two back edges return to Tasks Manager.
4. **QA is a required gate.** Put Task Reviewer upstream of every Result.
   If work requires review, use `Executor → Task Reviewer → Result`.
   Only the accepted `true` branch can release that work to the next stage.
   A second edge directly from the executor to a later stage would bypass QA.
5. Connect each Tasks Manager's `next` output and return a Result's `true`
   output to it. Give each static task a prompt, or use `input_once` for an
   approved upstream plan.
6. Add at most one Work Reviewer. Leave it disconnected from the graph.
7. To use the previous node's prompt, set `prompt_source: "input"` on the
   receiving agent and send the value to `prompt`.
8. Task Reviewer returns structured JSON with `verdict`, `score`, `reason`,
   `must_fix`, `issues` and `checks`. Include `candidate_path` for a file.
9. Avoid unnecessary parallel edges. Separate input packets can schedule
   separate passes through the receiving node.
10. Give each Flow its own project directory. Store its new files, scripts,
    reports, temporary data and artifacts inside that directory. Treat other
    directories as read-only inputs.

## Project layout

Use the same structure for manually created and AI-generated Flows.

```text
MyProject/
├── MyProject.flowai.json
├── artifacts/   # intermediate and final outputs
├── tools/       # scripts and utilities for this project
├── reports/     # reports that span multiple runs
└── runs/        # logs, checkpoints and reviews for individual runs
```

The directory containing a saved Flow is its write root. Legacy `workspace`
values, `additional_folders` and the corresponding node fields describe
external sources. If an old prompt requests an external output, reproduce
its relevant structure under `artifacts/` and return the path actually used.
Keep helper scripts, masks, crops and diagnostics out of the FlowAI installation
and the source directories.

## File structure

Start with this structure and add nodes and edges before validating it.

```json
{
  "format_version": 2,
  "name": "Example Flow",
  "workspace": "C:/optional/read-only/source/path",
  "additional_folders": [],
  "nodes": [],
  "edges": []
}
```

Each node stores its position in `x` and `y` and its settings in `config`.
Preserve unfamiliar fields when editing existing files. Other versions may
use them for state or compatibility.

## Edge contract

```json
{
  "id": "unique-edge-id",
  "source": "source-node-id",
  "target": "target-node-id",
  "source_port": "out",
  "source_path": "data",
  "target_variable": "input",
  "condition": "",
  "transform": "",
  "label": "",
  "control_points": []
}
```

| Field | Meaning |
| --- | --- |
| `source`, `target` | IDs of the sending and receiving nodes |
| `source_port` | One of the sending node's available ports |
| `source_path` | Value selected from NodeResult, such as `$`, `text`, `data`, `data.improved_prompt` or `data.retry_context` |
| `target_variable` | Input name on the next node, such as `prompt`, `work`, `review`, `criteria`, `attachments` or `input` |
| `condition` | Optional safe expression such as `source.status == "success"` |
| `transform` | Optional template using `{{value}}` |
| `label`, `control_points` | Caption and bend points. They affect only the drawing |

Map the smallest useful field. When connecting Tasks Manager to Prompt
Reviewer, the full `data → input` mapping is useful because the reviewer
recognizes the active task in the structured packet.

### Reuse a verified reference analysis

For an agent using a previously analyzed UI reference library, configure
`reference_cache` on the **node**.

```json
{
  "reference_cache": {
    "mode": "sha256_once",
    "source_dir": "C:/path/to/UI_refs",
    "manifest_path": "C:/path/to/skill/references/reference-manifest.json",
    "analysis_path": "C:/path/to/skill/references/ui-reference-analysis.md",
    "library_sha256": "expected lowercase SHA-256"
  }
}
```

The first node using this configuration checks the source files and
library SHA-256. The agent receives the path to the verified analysis.
Other nodes with the same configuration reuse the runner's in-memory receipt.
A change to the files or their contents raises `reference_analysis_attention`
and pauses the Flow. Update the manifest and analysis before resuming.
Keep the source folder read-only and write outputs under the project root.

## Node types

### Entry prompt (`entry`)

Provide initial `text`, structured `json` and any shared `attachments` once.
Use `out` to send `text → prompt` to an agent with `prompt_source: "input"`,
or send the whole packet using `data → input`.

When a static Tasks Manager already has self-contained task prompts, start
the Flow at that manager. An Entry prompt is optional in this case.

### Tasks Manager (`tasks_manager`)

The manager issues one task at a time. It waits for a successful result or a
connected exhaustion route before advancing. Each task has a stable ID, a
prompt and optional attachments.

```json
{
  "tasks": [
    {
      "id": "stable-unique-task-id",
      "prompt": "Identify the labeled objects and save their bounds in artifacts/bounds.json.",
      "attachments": ["C:/absolute/path/reference.png"]
    },
    {
      "id": "another-unique-task-id",
      "prompt": "Verify the bounds and save the annotated preview in artifacts/preview.png.",
      "attachments": []
    }
  ]
}
```

For tasks generated by an earlier node, use these settings.

```json
{
  "task_source": "input_once",
  "plan_save_path": "ui_project_spec.json"
}
```

On its first pass, the manager reads `approved_plan` or `ui_project_spec.tasks`
from the inputs, normalizes the tasks and saves a snapshot and its SHA-256 in
the checkpoint. Pause, retry and restart restore the snapshot instead of
reading the upstream plan again. Keep `plan_save_path` inside the project.

**NEXT** (blue) emits the active task. **DONE** (green) emits a queue summary
when no tasks remain. The following packet illustrates `next.data` for a
second task after the first one was accepted.

```json
{
  "branch": "next",
  "prompt": "Verify the bounds",
  "task": {
    "id": "task-id",
    "index": 1,
    "number": 2,
    "title": "Verify the bounds",
    "prompt": "Verify the bounds",
    "attachments": []
  },
  "attachments": [],
  "previous_task_transition": {
    "status": "approved",
    "manager_id": "tasks-manager-id",
    "task_id": "previous-task-id",
    "result_node_id": "result-id",
    "branch": "true",
    "verdict": true,
    "confirmed_by_user": true,
    "confirmed_at": "2026-08-24T18:00:00+03:00",
    "candidate_path": "C:/project/artifacts/review-board.png"
  },
  "tasks": [],
  "completed_count": 1,
  "task_count": 2
}
```

Task attachments travel to agents on the direct route up to Result. They
do not automatically carry over into a different loop.

The engine creates `previous_task_transition` only after the previous task
finishes through a real Result TRUE. It stores this trusted receipt under
`manager_id:task_id` in the checkpoint. For manual confirmation, issuance
waits for **Continue**. Closing a dialog, pausing, stopping, an unfinished
GrillMe interview, FALSE and EXHAUSTED cannot grant approval. Older
checkpoints can reconstruct receipts from completed TRUE events idempotently.

Prompt Reviewer, Task Executor and Task Reviewer receive the receipt in a
**Confirmed Flow transition** section. A configured `transition_adapter`
merges the transition into a project file such as `progress.json` atomically.
On open, reconciliation can safely replay saved receipts. Agents must leave
status and checkpoints to the engine. QA must still check the current task.

The manager card uses a gray dot for a pending task, a moving blue indicator
for the active task, a green check for acceptance and a red cross for failure.
Leave `done` disconnected to finish when the scheduler has no more work,
or connect it to a final report stage. Inspect failed tasks before declaring
the entire run successful.

### Prompt Reviewer (`prompt_reviewer`)

Refine the original request using the downstream graph. Return an executable,
testable prompt with a short list of changes.

```json
{
  "improved_prompt": "string",
  "notes": ["string"]
}
```

```text
Tasks Manager.next: data → Prompt Reviewer: input
```

The reviewer can derive `entry_prompt` from `task.prompt` or `data.prompt`.
Send `data.improved_prompt → prompt` to Task Executor.

### Task Executor (`executor`)

Set `prompt_source: "input"` and supply `prompt`. Use `workspace-write`
when the task creates files. Use `thread` to refine work in one thread or
`task_thread` to isolate consecutive tasks. Check the project directory
before starting.

Send `Result.false: data.retry_context → Task Executor: prompt` on revision.
The packet carries specific `must_fix` items, the reason for rejection and
the candidate path.

### Task Reviewer (`task_reviewer`)

Check the work independently against the task. Send the executor output to
`work` and the original or refined task to `criteria`. A structured packet
can also arrive as `input`. With `sandbox: "read-only"` the reviewer can
return its verdict through the graph while leaving files unchanged.

```json
{
  "verdict": true,
  "score": 100,
  "candidate_path": "C:/absolute/path/result.png",
  "reason": "All required layers and exports are present.",
  "must_fix": [],
  "issues": [],
  "checks": []
}
```

New reviewers default to `strict_review_contract: true`, `pass_threshold: 80`
and `qa_correction_attempts: 1`. Require a boolean verdict and an integer
score from 0 through 100. TRUE requires a score at or above the threshold,
empty `must_fix`, no failed checks and no blocking issues. FALSE requires an
issue or `system_error`. Older `reason` and `must_fix` feedback is normalized
for compatibility.

An issue blocks acceptance if either condition holds.

- Its severity is `blocking`, `blocker`, `critical` or `error`.
- Its category is `missing_requirement`, `technical_blocker` or
  `visual_mismatch`, even at severity `warning` or `info`.

Keep genuine requirements in their original category. Put optional advice
in `reason`. If JSON repair fails, `invalid_qa_contract` saves the current
reviewer and inputs in the checkpoint. The UI shows errors and an excerpt.
**Retry QA** sends `retry_task` with an explanation. Closing the window or
pressing Esc keeps the Flow paused. **Stop Flow** preserves resumable progress.

### Result (`result`)

Consume the Task Reviewer's verdict, save an accepted result when requested,
and route execution according to the branch limits.

| Setting | Behavior |
| --- | --- |
| `template`, `save_path` | Render the final text and optionally write it on TRUE |
| `true_limit`, `false_limit` | Allowed passes on each branch. Defaults are 1 and 3 |
| `task_attempt_limit` | Attempts per task before a connected EXHAUSTED route fires. Default 2 |
| `wait_for_confirmation` | Wait for a user decision before proceeding |
| `confirmation_mode` | `standard`, `plan_approval`, `variant_selection` or `asset_approval` |
| `confirmation_ports` | Outputs requiring manual confirmation. Defaults to TRUE and FALSE |
| `final_task_result` | Allow this Result to complete the active task and issue a transition receipt |
| `retry_guard_enabled`, `retry_guard_threshold` | Pause on repeated stable defect IDs or the return of a fixed defect |
| `retry_contract_enabled` | Track failed checks, protected passes, editable files and regions, and hashes of immutable files |
| `transition_adapter` | Atomically update a domain-specific state file after TRUE |
| `learning_enabled` | Add QA and user feedback to the project's local learning files |

A `json_merge` adapter can refer to the pre-merge state with `{state.<field>}`
and to the trusted receipt with `{receipt.<field>}`. Exact substitutions
preserve value types. `default_append_unique` supplies common additions to
lists and `task_append_unique` supplies per-task additions.

Use `plan_approval` for editable JSON. The `variant_selection` dialog offers
V01–V04 and returns `selected_variant_ids`, `selection_mode`, `note` and
`approved_artifact_hash`. In `asset_approval`, the user may override only
subjective `visual_preference` findings. Technical blockers, missing
requirements and visual mismatches require correction.

In the UI example, intermediate Result nodes have `final_task_result: false`.
Only the Result after PSD QA completes a task. Choosing a concept or approving
a synthesis does not complete it prematurely.

- Route `false` back to Task Executor for corrections.
- Route `true` to Tasks Manager for the next task or to a final stage for a
  one-off Flow. A manager connection raises the effective TRUE limit to at
  least the queue length even if Parameters shows 1.
- Optionally connect the yellow `exhausted` output to Tasks Manager. At the
  task attempt limit the manager records `failed` and advances. Without
  this edge the user can add attempts through the limits dialog.

### Calibration Stop (`calibrator`)

The rose-colored node (`#E11D48`) accepts only Result's FALSE output.
Connect its `out` port to an executor with `data.retry_context → prompt`.
Do not place a direct FALSE edge to the executor alongside this path.

The node analyzes a rejection once the configured count is reached. Use
`memory: "fresh"` for an independent analysis thread.

| Field | Meaning |
| --- | --- |
| `false_threshold` | Rejection at which to stop for analysis. Default 2 |
| `auto_skip` | Bypass model call, report and intervention. Default false |
| `reviewed_nodes` | Node IDs for individual `node_reviews` and edit sections |
| `skills` | Pinned skill entries with `name` and `path` |
| `thread_source` | Engine-supplied ID of the node whose thread is resumed |

See the [calibration guide](guides/calibration.md) for review actions and
what happens if you close the dialog.

### Work Reviewer (`work_reviewer`)

The engine records a Markdown activity log during execution and invokes the
reviewer after the main route finishes. It has no ports. Set `monitor_all`
to true or provide `monitored_nodes`. Set `report_path` or use the current
run directory.

In [Game UI](examples/game_ui_workflow.flowai.json), this node acts as
UI Knowledge Curator. Structured Result nodes update
`learnings/ui_learnings.jsonl` and `learnings/ui_project_profile.md`. After
the run, the curator can propose a diff under `learnings/skill-proposals/`.
FlowAI leaves the global `modern-ui` skill unchanged.

### Photoshop and four UI concepts

Set `variant_contract_enabled: true` to require exactly V01–V04. The engine
checks the PNGs and their hashes, a fresh `round_id` and preservation of
`frozen_variants`. Set `enforce_project_outputs: true` to reject outputs
declared outside the workspace.

Use `photoshop_preflight: true` for concept nodes that need Photoshop before
their first turn. Use `photoshop_required: true` for PSD Builder. This also
validates the actual candidate by reopening it in Photoshop. FlowAI runs
COM/JSX without a console, stores scripts and validation reports under
`.flowai/runtime/photoshop/`, and pauses for attention if Photoshop fails.
An earlier report cannot validate the current candidate.

## Shared agent settings

Prompt Reviewer, Task Executor, Task Reviewer, Calibration Stop and Work
Reviewer share these settings. Individual roles add their own instructions
and execution rules.

| Field | Purpose |
| --- | --- |
| `model` | Codex model ID. The picker refreshes from the local catalog and accepts a custom ID |
| `reasoning_effort` | `none`, `low`, `medium`, `high`, `xhigh` or `max`. Check model support |
| `instructions`, `instruction_files` | Persistent text and Markdown files included with each request |
| `prompt`, `prompt_source` | Prompt template and choice of `template` or `input` |
| `sandbox` | `read-only`, `workspace-write` or `full-access` |
| `workspace`, `additional_folders` | Additional sources. The saved Flow's directory remains its write root |
| `output_format`, `output_schema` | `text` or `json` and the expected JSON response structure |
| `attachments` | Files attached to the node |
| `retries` | Technical failures only. QA corrections and FALSE passes have separate counters |
| `memory` | `thread` for reuse, `fresh` for each turn, `task_thread` to separate task IDs while retaining retry context |
| `context_soft_limit` | Start a fresh task thread on a later retry if the context grew beyond the limit |
| `prompt_cache_enabled`, `qa_cache_enabled` | Reuse results keyed by relevant prompts, schemas and input content |
| `operation_policy` | Iteration budget, patience, minimum improvement and checkpoint interval |
| `operation_intent_required` | Check target, files, metric and budget against the retry contract before an iterative Python command |

The retired `timeout_seconds` option never limited SDK calls. Omit it.
Use read-only for reviews and analysis. Give generators workspace-write
for files in the project. Reserve full access for an explicit, reviewed need.

Instruction files must be readable `.md` or `.markdown` files. Use absolute
paths or paths relative to the Flow. Avoid adding the same `SKILL.md` as both
a pinned skill and a Markdown instruction. See [Deep research](guides/deep-research.md)
for tool availability.

On Windows, the shared Codex launcher uses `CREATE_NO_WINDOW`,
`STARTF_USESHOWWINDOW` and `SW_HIDE` for SDK startup, transport restart,
login, logout and account or model queries. Stdio JSON-RPC, pause, stop and
job-object cleanup continue to work without a separate console.

## Recommended graphs

### One output with a correction loop

```text
Entry prompt → Prompt Reviewer → Task Executor → Task Reviewer → Result
                                        ▲                          │
                                        └──────── FALSE ───────────┘
```

```text
Entry.text → Prompt Reviewer: entry_prompt
Prompt Reviewer.data.improved_prompt → Task Executor: prompt
Task Executor.data → Task Reviewer: work
Task Reviewer.data → Result: review
Result.data.retry_context → Task Executor: prompt
```

### Tasks Manager queue

```text
Tasks Manager.NEXT → Prompt Reviewer → Task Executor → Task Reviewer → Result
       ▲                                                          │
       └────────────────────── TRUE ───────────────────────────────┘

Tasks Manager.DONE → optional summary or end
Result.FALSE       → Task Executor to revise the current task
```

```text
Tasks Manager.next.data → Prompt Reviewer: input
Prompt Reviewer.data.improved_prompt → Task Executor: prompt
Task Executor.data → Task Reviewer: work
Task Reviewer.data → Result: review
Result.false.data.retry_context → Task Executor: prompt
Result.true.data → Tasks Manager: input
```

Set `criteria_node` on Task Reviewer to the ID of Prompt Reviewer or Tasks
Manager. A separate edge from the manager solely for criteria can schedule
QA before the executor produces its result. Keep the same task active on
FALSE. Use TRUE to signal acceptance to the manager.

### File generation with visual QA

```text
Entry/Tasks Manager → Generator → Visual QA (Task Reviewer) → Result
                           ▲                              │
                           └────────── FALSE ─────────────┘
```

Give the generator workspace-write and Visual QA read-only access. Supply the
absolute `candidate_path` and attach the references. On rejection, return a
structured `retry_context` with the actual corrections.

A direct `Generator → Result` edge or an edge from Generator to a later
stage can dispatch unreviewed work. Always route accepted work through
`Result.true` and rejected work through `Result.false`.

### Execution audit

Add a single unconnected Work Reviewer and enable monitoring of all nodes
to analyze the full execution at the end of the main route.

## Before saving

- Check unique IDs, existing endpoints and valid source ports.
- Confirm each Result has an upstream reviewer and each Tasks Manager has a
  NEXT edge and a TRUE return. Use unique task IDs and complete prompts.
- Supply `prompt` when using `prompt_source: "input"`.
- Give file generators the correct project and workspace-write access.
- Ensure QA receives criteria, work and references. Eliminate routes around QA.
- Set a finite FALSE limit that allows useful revisions.
- Leave at most one disconnected Work Reviewer.
- Check that `Workflow.validate()` returns an empty list.

## Edge geometry and line crossings

Treat legibility as part of the finished Flow.

1. Arrange the main path left to right in topological order. Keep parallel
   branches on separate rows and reorder nodes vertically to remove crossings.
2. Route FALSE and TRUE loops separately above or below the main path.
   Keep return edges clear of nodes and the middle of the graph.
3. After `auto_layout`, inspect all coordinates. Use `set_node_position` and
   `set_edge_control_points` to correct remaining crossings.
4. Leave visible space between parallel routes. Avoid long overlapping lines.
5. If crossings are unavoidable, group them in a small area. Never let the
   same two edges cross repeatedly across the canvas.
6. Verify that edges clear the cards, labels remain readable and
   `control_points` create short paths without unnecessary bends.

## Editing an existing Flow

Read the full JSON and identify roles by `kind`. Titles can be arbitrary.
Preserve IDs, positions and control points outside the requested changes.
Give each node instructions relevant to its own role. Use `attachments` for
files and edge data for paths and conclusions. Specify deliverable paths,
formats, acceptance criteria and protected inputs.

Load the resulting file with `flowai.persistence.load_workflow(Path(...))`
and call `workflow.validate()`. This checks the graph. Tool availability,
access and the quality of generated files require separate checks.

## Pinned skills

Each agent node can provide skills through `SkillInput` before its first
step. FlowAI looks in `%USERPROFILE%\.codex\skills` and its `.system`
directory. A plugin-cached skill may be missing from the list. You can
supply a readable `SKILL.md` via `instruction_files`. Its text alone cannot
grant permissions or install tools.
