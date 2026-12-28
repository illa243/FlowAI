# FlowAI reliable task transitions and console-free Codex startup

> **Historical implementation plan.** The original process worked sequentially
> from failing tests, checking each task with focused tests and finishing
> with the full `pytest` suite and `ruff`.

**Goal.** Keep a confirmed `Result TRUE` in sync with the next task
in `Tasks Manager`. Prevent a console window for
`codex.exe` when starting or restarting an agent node on Windows.

**Working directory**
`C:\dev\FlowAI`

**Stack.** Python 3.14, PySide6, `openai-codex` SDK 0.147+, Windows
`CREATE_NO_WINDOW`, pytest, ruff.

## Observed defects

### 1. The next task cannot verify `Result TRUE` as a system fact

Observed in run `20260824-120257-048090`.

1. QA for STEP 01 returned `TRUE` with `score=100`.
2. The user confirmed the result in the Result dialog.
3. The internal checkpoint correctly included the first task in
   `completed_task_ids` and activated STEP 02.
4. The project's `progress.json` retained its old values of
   `selection_status="awaiting_confirmation"`, `confirmed_by_user=false`.
5. The STEP 02 Prompt Reviewer made an outdated project file a hard
   prerequisite. Executor declined to start STEP 02 even though the Flow
   had already confirmed STEP 01.
6. QA correctly returned `FALSE` after detecting stale `cut_order.json` and the SHA-256
   of the old manifest.

The QA verdict was correct. The handoff between tasks lacked evidence of approval.

### 2. The Codex SDK opens a console during startup

`flowai/codex_adapter.py::_start_client()` constructs `openai_codex.Codex`.
In `openai_codex.client.CodexClient.start()`, the SDK calls
`subprocess.Popen([codex.exe, "app-server", ...])` without `creationflags` or
`startupinfo`. With a GUI process as the parent, Windows shows a separate
console. It can appear for the first agent node and during an
automatic `_restart_client()`.

The existing `login_status()` already uses `CREATE_NO_WINDOW`. The main SDK transport
and direct SDK calls in `codex_auth.py` still need this flag.

## Architecture decisions

### Trusted task-transition receipt

The engine cannot safely edit arbitrary project files such as
`progress.json` without knowing their schema. Store a trusted
`task_transition_receipt` in the engine checkpoint instead.

Create the receipt only after Result finishes.

- With `wait_for_confirmation=true`, wait until the user clicks the button to
  continue.
- For an automatic Result, wait until the final branch selection.
- `dismiss`, closing the window, PAUSE and unfinished GrillMe sessions
  leave the receipt absent.
- `FALSE` produces no approval receipt.
- `EXHAUSTED` can generate a separate receipt marked `failed` but never
  `approved`.

Minimum schema

```json
{
  "manager_id": "tasks-node-id",
  "task_id": "completed-task-id",
  "result_node_id": "result-node-id",
  "branch": "true",
  "verdict": true,
  "confirmed_by_user": true,
  "confirmed_at": "2026-08-24T18:00:00+03:00",
  "candidate_path": "C:\\...\\01_selection_review_board.png"
}
```

After `Result TRUE → Tasks Manager`, pass the receipt to the next task as
system context. Give it precedence as evidence of the transition. If
the project progress file still reflects the state before confirmation,
the agent should synchronize it atomically when starting the new task.

The receipt confirms only that the previous task finished.
The next step still requires QA.

### Hidden Codex process launcher

Keep `.venv/Lib/site-packages/openai_codex` unchanged. A dependency update would
overwrite local edits.

Provide an SDK factory in `flowai/codex_process.py`. On Windows, supply the following
settings to the single `Popen` that starts app-server.

```python
creationflags = existing_flags | subprocess.CREATE_NO_WINDOW
startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
startupinfo.wShowWindow = subprocess.SW_HIDE
```

The current `CodexConfig` has no `popen_kwargs`. Use a narrow compatibility
wrapper only while the synchronous `Codex()` constructor runs.

1. Import the `openai_codex.client` transport module.
2. Under a lock, temporarily replace its `subprocess` attribute with a proxy.
3. Delegate constants and classes to the standard `subprocess` module. Have the
   proxy add hidden-window options to `Popen`.
4. Restore the original attribute in `finally`.
5. Preserve the SDK's stdout, stderr, stdin, text mode, cwd and env.

Keep the standard library's global `subprocess.Popen` intact to avoid
affecting concurrent FlowAI processes.

If a later SDK supports `popen_kwargs` or `creationflags`, use the public API
and keep the proxy as a fallback for older versions.

## Files

| File | Change |
|---|---|
| `flowai/engine.py` | Model receipts, record them after Result, recover older checkpoints and pass context to the next task. |
| `flowai/codex_process.py` | Centralize console-free SDK startup. |
| `flowai/codex_adapter.py` | Use the factory in `_start_client()` and `_restart_client()`. |
| `flowai/codex_auth.py` | Use the same factory for account, model and sign-out calls. |
| `flowai/models.py` | Clarify default Prompt Reviewer instructions on trusted transitions. |
| `FLOWAI_NODE_GUIDE.md` | Document receipts and the order of project checkpoint synchronization. |
| `tests/test_core.py` | Cover task transitions with regression tests. |
| `tests/test_codex_process.py` | Test Windows launch options and fallback behavior. |
| `tests/test_process_guard.py` | Check compatibility of console-free processes with Job Objects and STOP. |

---

## Task 1 — Write failing tests for a confirmed transition

**Files:**

- Modify: `tests/test_core.py`

- [ ] Create a `Tasks → Executor → QA → Result` Flow with Result configured for
  `wait_for_confirmation=true` and TRUE connected back to Tasks.
- [ ] On the first run, check that there is no receipt before confirmation.
- [ ] Resume with response `{"action": "continue"}`.
- [ ] Check that the first task is complete, the second is active and the
  checkpoint holds an approval receipt for the first task.
- [ ] Verify `branch`, `verdict`, `confirmed_by_user` and `candidate_path`
  along with the ISO timestamp.
- [ ] Verify that `continue_with_feedback` on FALSE creates no approval
  receipt.
- [ ] Check that `dismiss`, STOP and an unfinished GrillMe session create no receipt.
- [ ] Verify EXHAUSTED can never count as approved.

The tests should fail because `RunCheckpoint` has no record of the trusted
transition.

## Task 2 — Persist receipts and recover older checkpoints

**Files:**

- Modify: `flowai/engine.py`
- Test: `tests/test_core.py`

- [ ] Add the following field to `RunCheckpoint`,
  `task_transition_receipts: dict[str, dict[str, Any]]`.
- [ ] Add the field to `to_dict()` and a tolerant `from_dict()` while preserving the format of
  `.flowai.json`.
- [ ] Use `manager_id:task_id` as the key so multiple Tasks Manager nodes
  cannot overwrite one another.
- [ ] In `_execute_result()`, wait for the final branch and record a receipt
  only if the action allowed the run to continue.
- [ ] Save the receipt before dispatch so a crash after Result cannot lose
  the confirmation.
- [ ] Recover old checkpoints from Result history. When a record has
  `branch=true` and `task_id` and the task appears in `completed_task_ids`, create
  a migrated receipt. For Result with `wait_for_confirmation=true`, treat
  the completed record as confirmation by the user.
- [ ] Make recovery idempotent and preserve current receipts.

## Task 3 — Pass the receipt to the next task as system context

**Files:**

- Modify: `flowai/engine.py`
- Modify: `flowai/models.py`
- Test: `tests/test_core.py`

- [ ] Expose the previous task's latest receipt in the Tasks Manager data output as
  `previous_task_transition`.
- [ ] Automatically add a `# Confirmed Flow transition` section to the
  developer instructions for Prompt Reviewer, Executor and Task Reviewer.
- [ ] State that this is authoritative evidence of the previous Result TRUE.
  If the current task requires synchronization, the first atomic operation
  should update the stale project progress file.
- [ ] Keep Prompt Reviewer from turning a pre-confirmation marker into an
  impossible precondition. Preserve instructions in the active task such
  as “Mark the previous step approved at the start.”
- [ ] Exclude receipts from other Tasks Manager nodes or earlier tasks.
- [ ] Include the receipt in the protocol and work review for diagnostics.

## Task 4 — Regression test for the Step 01 → Step 02 failure

**Files:**

- Modify: `tests/test_core.py`

- [ ] Create a temporary `progress.json` containing
  `selection_status="awaiting_confirmation"`.
- [ ] Run Step 01 through QA TRUE and manual confirmation.
- [ ] Check that Step 02 receives the receipt while the file is still stale.
- [ ] Have the simulated Executor atomically update the status to `approved` and
  start Step 02 without returning a self-blocking FALSE.
- [ ] Confirm that the same stale state blocks work in the absence of a
  receipt.
- [ ] Verify that the existing legacy checkpoint recovers after restarting
  FlowAI.

## Task 5 — Write failing tests for console-free Codex startup

**Files:**

- Create: `tests/test_codex_process.py`

- [ ] Verify that the Windows wrapper combines `CREATE_NO_WINDOW` with the existing
  creation flags and preserves their values.
- [ ] Check `STARTF_USESHOWWINDOW` and `SW_HIDE`.
- [ ] Verify that `stdin/stdout/stderr`, `cwd`, `env`, `text`,
  `encoding` and other SDK keyword arguments remain intact.
- [ ] Check that keyword arguments stay unchanged on Linux and macOS.
- [ ] Confirm that `finally` restores the SDK transport module even
  if the Codex constructor raises an exception.
- [ ] Test the lock using two concurrent factory calls.
- [ ] Check the version-specific fallback when the transport module or
  its `subprocess` attribute is unavailable.

## Task 6 — Centralize console-free Codex startup

**Files:**

- Create: `flowai/codex_process.py`
- Modify: `flowai/codex_adapter.py`
- Modify: `flowai/codex_auth.py`
- Test: `tests/test_codex_process.py`

- [ ] Implement `create_codex(config=None)` or a context manager that proxies the
  transport subprocess.
- [ ] Use only this factory in `CodexAdapter._start_client()`.
- [ ] Ensure `_restart_client()` takes the same path without reopening a
  console window.
- [ ] Switch `available_models()`, `read_codex_user()` and
  `logout_codex_user()` to the factory.
- [ ] Keep `login_status()` unchanged unless sharing the flags helper is useful.
  It already sets `CREATE_NO_WINDOW`.
- [ ] Keep the existing `guard_subprocess_tree()` after SDK client creation.
- [ ] Check that STOP still interrupts the turn and closes the full process tree of
  `codex.exe/node_repl.exe`.

## Task 7 — Windows integration checks and documentation

**Files:**

- Modify: `tests/test_process_guard.py`
- Modify: `FLOWAI_NODE_GUIDE.md`

- [ ] On Windows, start a console child through the same launcher and
  verify that its PID has no visible top-level console HWND.
- [ ] Run an agent node, wait for app-server and verify JSON-RPC on stdout
  and receipt of the response.
- [ ] Force a transport restart and check that there is no second flash
  of a console window.
- [ ] Press PAUSE during a turn. The process should stay alive without opening a console.
- [ ] Press STOP during a turn. The full process tree should exit without hanging.
- [ ] Restart FlowAI with a paused Result and check that the transition receipt
  is recovered from the checkpoint.
- [ ] Document how the receipt confirms a transition in the Node Guide.
  Make clear that the active step still requires QA.

## Verification commands

```powershell
.\.venv\Scripts\python.exe -m pytest tests\test_core.py -q
.\.venv\Scripts\python.exe -m pytest tests\test_codex_process.py tests\test_process_guard.py -q
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check flowai tests
```

## Acceptance criteria

- After manual confirmation of Result TRUE, the next task always receives
  the trusted receipt for the previous task.
- A stale `progress.json` cannot block a task that explicitly requires
  synchronization after a confirmed transition.
- FALSE, dismiss, PAUSE, an unfinished GrillMe session and STOP cannot create false
  approval.
- Old checkpoints recover receipts without manual JSON edits.
- When starting an agent, restarting the transport, reading an account or
  listing models, no `codex.exe`, `cmd.exe` or PowerShell window appears.
- JSON-RPC stdio, stderr logging, authentication, PAUSE, STOP and Job Object
  cleanup retain their existing behavior.
- The contents of `.venv/site-packages` stay unchanged.
- The full pytest suite and Ruff checks pass.

## Out of scope

- Automatic engine edits to arbitrary `progress.json` files in user
  projects.
- Hiding a terminal that the user opened explicitly.
- Skipping QA or automatically approving the next task.
- Changing the behavior of PAUSE, STOP or GrillMe.
