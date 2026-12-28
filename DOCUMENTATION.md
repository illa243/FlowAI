# FlowAI user guide

FlowAI is a Windows desktop editor for Codex agent workflows. A Flow can
coordinate separate tasks, review outputs, request corrections, pause for a
decision and pick up from saved progress. This guide covers package **0.4.0**
and Flow file format **2**.

See the [node and edge reference](FLOWAI_NODE_GUIDE.md) for JSON details and
the [technical archive](docs/README.md) for dated design notes.

## Contents

- [Installation and updates](#installation-and-updates)
- [Sign-in and models](#sign-in-and-models)
- [Canvas and panels](#canvas-and-panels)
- [Projects and files](#projects-and-files)
- [Building a Flow and using GrillMe](#building-a-flow-and-using-grillme)
- [Node types](#node-types)
- [Agent settings](#agent-settings)
- [Edges and templates](#edges-and-templates)
- [QA and retries](#qa-and-retries)
- [Pause, stop and recovery](#pause-stop-and-recovery)
- [Skills and research](#skills-and-research)
- [MCP server](#mcp-server)
- [Logs, files and statistics](#logs-files-and-statistics)
- [Troubleshooting](#troubleshooting)
- [Development](#development)
- [Limitations](#limitations)

## Installation and updates

You need Windows, PowerShell and Python 3.10 or later on `PATH`. Installing
dependencies and calling remote models requires an internet connection.
Sign in to a ChatGPT account with Codex access to run agents.

Open PowerShell in the downloaded or cloned FlowAI folder.

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

The installer creates `.venv`, installs FlowAI and its dependencies, and
adds **FlowAI.lnk** in the application folder and the Start menu. Start
FlowAI from a shortcut or **start-flowai.cmd** for a console-free session.
The CMD launcher runs the installer if the virtual environment is missing.

For diagnostic output, start from PowerShell.

```powershell
.\.venv\Scripts\python.exe -m flowai
```

To update a Git checkout, first save your work and close FlowAI. Back up
your projects separately. The installer does not back them up.

```powershell
git pull --ff-only
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

If Git reports local edits or divergent branches, reconcile those changes
before updating. The package version comes from `pyproject.toml`. Updating
the documentation does not create a release.

## Sign-in and models

Choose **Sign in to ChatGPT**, finish signing in through your browser and
wait for the profile to refresh. **Cancel** stops the current sign-in attempt.
Click a signed-in profile to request sign-out. Confirming ends the shared
Codex session on the computer.

FlowAI uses the local Codex SDK and app server with your saved Codex
sign-in. Model calls run in the cloud without a separate API key field.
The profile indicator shows the smallest remaining quota as a percentage.
Hover over it for individual windows and reset times. The profile refreshes
at startup, after sign-in, after a Flow runs and every five minutes.

### Choose a node model

1. Select Prompt Reviewer, Task Executor, Task Reviewer, Calibration Stop or
   Work Reviewer on the canvas.
2. In **Parameters**, click **Model** or the field beside it. Choose a model
   or enter its exact ID manually. The node card shows your choice.
3. Set **Reasoning** to an effort supported by that model. Save the Flow.

The menu reads visible entries from `models_cache.json` in `CODEX_HOME`
or, by default, `%USERPROFILE%\.codex`. It checks for a changed catalog on
opening and keeps the current selection. Hidden service entries are excluded.
The calibration dialog uses the same list. If the catalog is unavailable,
FlowAI offers the following built-in node choices.

| Family | Model IDs |
| --- | --- |
| GPT-6.3 | `gpt-6.3-astra` |
| GPT-6.2 | `gpt-6.2-astra`, `gpt-6.2-sol` |
| GPT-6.1 | `gpt-6.1-terra`, `gpt-6.1-sol` |
| GPT-6 | `gpt-6-astra`, `gpt-6-sol`, `gpt-6-luna` |
| GPT-5.6 | `gpt-5.6-sol`, `gpt-5.6-terra`, `gpt-5.6-luna` |

Existing Flows retain saved IDs, including custom values. The default for
new agent nodes is `gpt-5.6-terra`. The account determines which models
and effort levels can run. If a model is unavailable, select one your
account supports.

## Canvas and panels

### Toolbar and menus

| Control | Action |
| --- | --- |
| Settings | Edit the Flow name, folders and project settings |
| Edit Flow | Ask AI to modify the current Flow |
| Run | Start a new run or resume saved progress |
| Pause / Resume | Wait at the next node boundary or continue |
| Stop | Interrupt the active turn and save progress |
| Files | Inspect files by node and pass |
| Stats | Compare the current run with saved runs |
| Profile | Sign in, inspect limits or sign out |

Use **File** for project actions, **Edit** for undo, redo, deletion and
fitting the graph, **Run** for execution and recovery, and **Help** to
open logs or **About FlowAI**.

### Show and recover panels

Use **View → Projects**, **Nodes**, **Properties** or **Run log** to toggle
individual panels. **View → Restore project panel to bottom** makes the project
list visible and docks it again. It preserves the list of projects.

Drag panels to any side or detach them as separate windows. FlowAI saves
panel positions, sizes, hidden state and floating state shortly after a
change. The project registry is stored separately.

The project and node lists switch to a horizontal layout in wide, shallow
panels. For top or bottom panels, drag the narrow handle at the right to
adjust width or double-click to restore full width. Side panels use the
divider along the canvas. Floating panels have a native maximize button.
The properties dock has the title **Parameters**. Other panels hide their
title text to save room.

### Edit the graph

Select a node or an edge to edit its properties. Expand a large text field
into a separate editor. **Apply** keeps changes and **Cancel** preserves the
old value. A red outline marks invalid JSON. The last valid configuration
stays in effect.

Node cards show stage, elapsed time per pass, model and reasoning effort.
Execution locks settings that cannot safely change mid-run. You can still
adjust the TRUE and FALSE limits and Result confirmation while it runs.

Choose **View → Animations → Smooth** for animated transitions or **Minimal**
to reduce motion. Minimal mode retains elapsed times and execution status.

| Shortcut or gesture | Action |
| --- | --- |
| `Ctrl+N`, `Ctrl+O`, `Ctrl+S` | New, open or save |
| `Ctrl+Shift+S` | Save as |
| `Ctrl+Z`, `Ctrl+Y` | Undo or redo in the current project |
| `F2` | Rename the selected node or project in the list |
| `Delete` or `Backspace` | Remove selected graph elements |
| Mouse wheel | Zoom around the pointer |
| Drag with the right mouse button | Pan |
| Double-click an edge | Add a draggable control point |

## Projects and files

Every workspace has its own graph, log, node states, checkpoint and edit
history. Gray marks an unloaded project, amber a loaded background project,
and green the selection. A separate icon indicates a run, an unread result,
an error or a pending decision.

Search by project name or path. Right-click to open, rename, save, reveal in
File Explorer, unload from memory or remove from the list. Removing a list
entry leaves the project file on disk. A missing file remains listed with
an error when you try to open it.

On startup, FlowAI restores the list and loads each project when selected.
It checks for unfinished progress at that point. Switching workspaces
preserves any running background Flows.

### One directory per Flow

```text
my-flow/
├── my-flow.flowai.json
├── artifacts/        intermediate and final results
├── tools/            scripts and utilities
├── reports/          reports spanning several runs
├── instructions/     optional Markdown instructions
├── .flowai/runtime/  caches, audits and manifests
└── runs/             logs and checkpoints for individual runs
```

The directory containing the saved `.flowai.json` is the project's write
root. **Save as** can create a matching subdirectory when needed. The
`workspace` and `additional_folders` settings on the Flow or its nodes
identify extra sources. These directories must exist. Treat them as read-only
and save outputs in `artifacts/`. The runner can relocate legacy absolute
output paths into the project. Check the actual path in the node's result.

### Agent access

| Mode | Use |
| --- | --- |
| `read-only` | Inspect files or review work without modifying files |
| `workspace-write` | Create and edit project files |
| `full-access` | Run tools that genuinely require broader access |

All modes receive instructions to stay in the project. Full access removes
technical file-system isolation, so the UI requests confirmation first.
FlowAI itself writes logs and checkpoints even for read-only reviewers.
An agent can return a verdict over an edge without writing a file.

## Building a Flow and using GrillMe

Choose **File → New** and select **Blank**, **Starter Flow** or **Build with
AI**. For AI composition, describe the expected output, folders and
constraints. GrillMe can clarify the request first. The authoring agent uses
the FlowAI MCP server to build and validate the graph.

**Edit Flow** saves your current changes, loads the specific open project
into a draft and edits that draft. The starter route is shown below.

```text
Entry → Prompt Reviewer → Executor → Task Reviewer → Result
                            ↑                         │
                            └──────── FALSE ──────────┘
```

A disconnected Work Reviewer audits the run. For a sequence of independent
tasks, start at Tasks Manager instead of adding another entry. See the
[basic example](examples/review_loop.flowai.json).

Before a new run, choose **Clarify with GrillMe** to answer one question at
a time. Review the proposed edits, apply them or go back to editing. Prompt
changes enter the project's undo history. Save the file to keep them.

## Node types

### Entry prompt

Supply `text`, initial `json` and `attachments` once. Map `text → prompt` for
an executor with `prompt_source: "input"` or `data → input` for the entire
packet. Supported images are sent as local images. The agent receives paths
for other files so its tools can open them.

### Tasks Manager

Define a queue of tasks with stable IDs, prompts and attachments. Add or
remove task sections in Parameters. Empty static prompts fail validation.
The manager sends one active task through **NEXT**. **DONE** signals the end
of the queue and can feed a summary stage.

A common route is `NEXT → Executor → Task Reviewer → Result`. Connect
`TRUE → Tasks Manager` and `FALSE → Executor`. Optionally connect
`EXHAUSTED → Tasks Manager` to record failures and keep working on other tasks.

The effective TRUE limit for a connected manager accounts for the number of
tasks. Use `data.prompt → prompt` when sending a task directly to an executor,
or `data → input` to supply the complete packet to Prompt Reviewer.
See [Tasks Manager](FLOWAI_NODE_GUIDE.md#tasks-manager-tasks_manager) for
approved plans, frozen task snapshots and transition receipts.

### Prompt Reviewer

Refine the task using `{{entry_prompt}}` and a compact downstream description
in `{{flow_chain}}`. The response contains `improved_prompt` and `notes`.
The improved prompt is also available as output `text`.

### Task Executor

Execute the task and return text or JSON. By default this node reads
`prompt` and has workspace-write access. On revision, use `retry_context`
to supply feedback and the preceding result.

### Task Reviewer

Check the work against the **Criteria node**. In a queue, choose Tasks
Manager to evaluate the active task. The default access level is read-only.
The engine checks the verdict for consistency before routing it to Result.

### Result

Choose TRUE or FALSE, track pass counts, and optionally ask for confirmation.
On TRUE, `template` renders the accepted result and `save_path` specifies an
optional destination. Defaults are `true_limit: 1`, `false_limit: 3` and
`task_attempt_limit: 2`.

The yellow **EXHAUSTED** output handles tasks that exhaust their attempt
budget. A connected route records the failure and lets the queue proceed.
Otherwise a dialog offers more attempts. Check for **Completed with failures**
after a queue finishes.

Confirmation modes include `standard`, `plan_approval`, `variant_selection`
and `asset_approval`. Give intermediate Result nodes `final_task_result: false`
so choosing a concept does not finish the entire task. The final Result
creates the accepted transition receipt.

### Calibration Stop

Insert this node between Result.FALSE and Task Executor to diagnose a failed
pass and suggest changes. Set `false_threshold` to choose when the analysis
runs. Use `auto_skip` to skip the model call. Review proposed edits before
applying them. See [Calibration](guides/calibration.md) for the dialog's
actions and cancellation behavior.

### Work Reviewer

Add at most one Work Reviewer and keep it disconnected. The engine logs
selected nodes or all nodes, then requests an analysis after the main route
finishes. Configure `monitor_all`, `monitored_nodes` and `report_path`.
Keep Task Reviewer in the acceptance path even when using Work Reviewer.

## Agent settings

| Field | Use |
| --- | --- |
| `model`, `reasoning_effort` | Model ID and a supported effort level |
| `instructions`, `instruction_files` | Role instructions and additional Markdown files |
| `prompt_source`, `prompt` | Choose `template` or `input` and edit the prompt template |
| `output_format`, `output_schema` | Text or JSON with the expected structure |
| `sandbox` | File access policy |
| `attachments` | Persistent node attachments |
| `skills` | Pinned skill names and local paths |
| `workspace`, `additional_folders` | Additional data sources |
| `retries` | Technical failure retries |
| `memory` | Thread reuse, fresh context or task-scoped history |

**Reuse thread** (`thread`) continues the node's conversation. **New thread
every time** (`fresh`) resets context per call. **Thread per task**
(`task_thread`) separates task IDs and retains the current task's retry history.
When `context_soft_limit` is exceeded, the next turn can start with fresh
context. Files already written remain on disk.

Technical retries, QA JSON corrections and revisions through Result.FALSE
have separate counters. The retired `timeout_seconds` field never limited
SDK calls. Use Stop for a long-running operation or configure iteration and
no-improvement limits.

Text nodes preserve their answer in `data.response` even when a JSON fragment
appears within the prose. Structured nodes parse JSON. Large prompt inputs
may be shortened to fit transport limits. Save full evidence in files and
pass their paths. See [shared agent settings](FLOWAI_NODE_GUIDE.md#shared-agent-settings).

## Edges and templates

Drag an output to an input or click the two ports in order. Select the edge
to edit its mapping under **Parameters**. Double-click to add a bend point.
Bend points change drawing geometry only.

| Edge field | Examples |
| --- | --- |
| `source_port` | `out`, `next`, `done`, `true`, `false`, `exhausted` |
| `source_path` | `text`, `data`, `data.improved_prompt`, `data.retry_context`, `$` |
| `target_variable` | `prompt`, `work`, `review`, `criteria`, `input` |
| `condition` | `source.status == "success"` |
| `transform` | A template containing `{{value}}` |

For reviewed work, connect `Executor.data → QA.work`, `QA.data → Result.review`
and `Result.false:data.retry_context → Executor.prompt`. Only release accepted
work on Result.TRUE. A parallel edge to the next stage could bypass review.

Templates can reference `{{inputs}}`, `{{criteria}}`, `{{work}}`, named
inputs, nested values such as `{{plan.steps}}`, workflow data, the GrillMe
summary and the iteration number. Conditions use the restricted expression
interpreter in `flowai/templating.py`.

The scheduler runs one node at a time inside a Flow. Independent input packets
can schedule separate passes through the same node. An incoming edge does not
automatically wait for every other branch. Route loops through Result.

## QA and retries

### Valid verdicts

New reviewers default to `strict_review_contract: true`, `pass_threshold: 80`
and `qa_correction_attempts: 1`. A passing review might look like this.

```json
{
  "verdict": true,
  "score": 95,
  "reason": "The required checks passed and the sources support the conclusions.",
  "must_fix": [],
  "issues": [],
  "checks": [{"check_id": "sources", "status": "pass"}]
}
```

Use a boolean `verdict` and an integer `score` from 0 through 100. TRUE requires
a passing score, an empty `must_fix`, no failed checks and no blocking issues.
FALSE needs an issue or `system_error`. The engine can normalize older
`reason` and `must_fix` values into structured issues.

An issue blocks acceptance if either of the following applies.

- `severity` is `blocking`, `blocker`, `critical` or `error`.
- `category` is `missing_requirement`, `technical_blocker` or `visual_mismatch`.

A missing requirement blocks the result even at warning severity. Use
`reason` for optional advice when all requirements are met.

### Invalid QA responses

The runner first asks QA to repair its JSON structure and consistency within
`qa_correction_attempts`. If it cannot, the Flow pauses with
`invalid_qa_contract`. The dialog shows validation errors and an excerpt.

**Retry QA** returns to the current reviewer with its saved inputs and a
description of the errors. You may add instructions. The rejected verdict
cannot advance the graph. Close the dialog or press Esc to keep the pause,
or use **Stop Flow** to save resumable progress.

### Retry safeguards

When configured, `retry_context` carries feedback, stable defect IDs, failed
checks and editable files or regions. SHA-256 hashes can protect accepted files.

`retry_guard_enabled` pauses on a repeated defect or the return of a fixed
defect. A lower score alone does not establish a regression.
`operation_intent_required` checks planned iterative operations against the
contract. `operation_policy` defines iteration and no-improvement limits.
Prompt and QA caching and deterministic checks depend on node settings.

The [Game UI example](examples/game_ui_workflow.flowai.json) uses four PNG
variants, concept selection and a Photoshop PSD check. Replace sample paths
under `C:\FlowAI-Resources` with your reference directory and local skill.
Set `source_dir`, `manifest_path`, `analysis_path` and `library_sha256` to match
your own reference cache. Configure Photoshop before the first concept turn.

## Pause, stop and recovery

| Action | Effect |
| --- | --- |
| Pause | Wait at a node boundary after current work finishes |
| Resume | Release a manual pause |
| Stop | Interrupt the active turn, requeue the unfinished node and save the checkpoint |
| Run with saved progress | Offer to resume or start over |
| Restore progress from latest log | Reconstruct available state from the run log |
| Discard saved progress | Remove resume state and keep generated artifacts |

The checkpoint includes the queue, inputs, outputs, task states, counters and
thread IDs. FlowAI writes it at execution boundaries. After restarting, select
the project to recover an outstanding decision or resume from the saved point.
Ordinary resume preserves completed work.

Result may wait for confirmation, additional attempts or a decision about
recurring defects. Closing Result confirmation or Retry Attention with X or
Esc keeps the pause. The limits dialog and Calibration Stop have separate
actions. **Closing or canceling Calibration Stop removes its checkpoint.**
Read the [calibration actions](guides/calibration.md#choose-an-action) first.

Closing FlowAI while Flows are active offers to stop and save them. Windows
sleep or lock suspends progress until wake or unlock. A remote service may
still disconnect or reject a request during that time.

## Skills and research

Use **Skills** to pin local skills. The SDK receives them as `SkillInput`.
FlowAI scans `%USERPROFILE%\.codex\skills` and its system skills. Skills from
a plugin cache may be absent from the local list.

Use **Markdown instructions** (`instruction_files`) to attach a readable
`SKILL.md` or a project copy. Relative paths start at the project directory.
Include any files those instructions depend on. Markdown text alone does not
install tools or grant service access.

For a research Flow, configure ordinary executor and reviewer nodes and check
which tools the Codex environment provides. There is no dedicated Deep Research
switch or API connector. See the [research guide](guides/deep-research.md).

## MCP server

Start the bundled stdio authoring server from the repository root.

```powershell
.\.venv\Scripts\python.exe -m flowai.mcp
```

For a client that uses JSON, adapt the installation path in this configuration.

```json
{
  "mcpServers": {
    "flowai": {
      "command": "C:/tools/FlowAI/.venv/Scripts/python.exe",
      "args": ["-m", "flowai.mcp"]
    }
  }
}
```

Clients can use different configuration formats with the same executable and
arguments. The server communicates over standard input and output. It has no
HTTP control panel.

Discover node schemas, create or load drafts, edit nodes and tasks, connect
edges, lay out the graph and validate it. `save_flow` validates before writing.
Start the resulting Flow from the desktop application.

Use `list_guides` and `read_guide` to access `guides/*.md`. Inspect the tool
list through MCP discovery or `flowai/mcp/server.py`.

## Logs, files and statistics

```text
runs/<start-time>/
├── flowai-run.json          events, results and run status
├── flowai-checkpoint.json   resume state while needed
├── work-review.md           activity log if Work Reviewer is present
├── work-review-report.md    Work Reviewer analysis
└── calibration.json         calibration report when applicable
```

Resuming normally reuses the same run directory. A run can finish, fail,
stop or pause for attention (`paused_attention`). Back up artifacts separately
from the checkpoint and log.

**Files** groups intermediate and final files by node and pass. Input
attachments are excluded from generated outputs. Missing files remain in
history and appear as unavailable.

**Stats** shows passes, duration, tokens and context usage for the current run
or all saved runs of this Flow. Missing SDK figures mean usage is unknown.

Each workspace has a compact on-screen activity log. **Clear** removes the
displayed text and preserves saved logs. Full prompts and data may appear in
the run log or Markdown activity log.

Open **Help → Open log folder** to inspect `flowai.log` and `crash.log` under
`%LOCALAPPDATA%\FlowAI\logs`. The logger rotates files and can capture thread
dumps when the interface stalls. Windows notifications can take you to the
workspace and node that completed or needs attention.

Run data can include prompts, responses and local paths. Inspect these files
before sharing. Saved Flow files do not store Codex credentials.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Projects panel missing | Choose **View → Restore project panel to bottom** and clear the search field |
| `invalid_qa_contract` | Open the marked project or node, review the errors and choose **Retry QA** |
| Unknown request type for a QA contract | Update the code and restart the running application |
| Profile asks you to sign in again | Sign in and check account access and limits |
| A model is missing | Reopen the Model list after Codex updates its catalog or enter a supported ID manually |
| Missing folder or instructions | Resolve relative paths from the project root and check that the files exist |
| Result has no verdict | Check `Task Reviewer.data → Result.review` |
| The next node never starts | Inspect the port, transition condition, source path, input name and preceding result |
| The same defect returns | Check the feedback, attempt budget and Retry Attention. Consider calibration |
| A research skill is missing | Inspect the local skills directory or attach the existing Markdown instructions |
| Game UI asks for references or Photoshop | Replace the sample paths and configure the reference analysis and Photoshop |
| Stop is still in progress | Wait for the active turn to stop and the checkpoint to be saved. A new run is blocked during cleanup |
| Step limit exceeded | Check the Result limits and loops. The runner has a default overall guard of 200 steps |
| A format 1 Flow will not open | Rebuild it using format 2. The old node set has no automatic conversion |

## Development

From an installed checkout, run these commands in a test shell.

```powershell
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
$env:QT_QPA_PLATFORM = "offscreen"
.\.venv\Scripts\python.exe -m pytest -q
```

Use `FLOWAI_FAKE_CODEX=1` with a test responder to simulate agent turns.
A simulated reviewer without a valid JSON response can still trigger an
expected QA pause. Close the test shell or clear the test environment
variables before launching the normal application.

| Module | Responsibility |
| --- | --- |
| `models.py`, `persistence.py` | Flow format, settings, validation and persistence |
| `engine.py` | Scheduling, execution, routing and checkpoints |
| `quality_control.py`, `runtime_state.py` | QA contracts, caching, hashes, audits and atomic writes |
| `run_history.py`, `work_review.py` | Run logs, recovery and Markdown activity records |
| `codex_adapter.py`, `codex_auth.py` | SDK calls, models, profile and rate limits |
| `codex_process.py`, `process_guard.py` | Console-free launch and child process cleanup |
| `calibration.py`, `grill.py`, `skills.py` | Calibration, interviews and skill management |
| `ui_workflow.py` | PNG variants, reference analysis and Photoshop |
| `mcp/` | Draft editing and guides for external agents |
| `ui/` | Canvas, motion, Parameters, panels and dialogs |

## Limitations

- Live models require a network connection and an authorized Codex profile.
- Branches run sequentially within a Flow. There is no global queue limiting
  concurrent background Flows.
- The current file format is 2. Format 1 requires a new graph.
- Configure third-party tools, references, local skills and Photoshop separately.
  Opening an example does not install them.
- Recovery requires saved state and accessible files. It cannot restore deleted
  artifacts or reconstruct remote service state.
- FlowAI does not include a secrets manager. Review the instructions and tools
  carefully before allowing full access.
