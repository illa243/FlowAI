# FlowAI implementation plan for 11 changes and a redesigned interface

> **Historical implementation plan.** The original workflow called for `superpowers:subagent-driven-development` or `superpowers:executing-plans`, working through each task in turn and tracking steps with `- [ ]`.

**Goal.** Extend FlowAI 0.4 with console-free startup, recovery after system sleep, per-task attempt budgets and live agent activity with interactive files. Use a consistent interface with dark native title bars and smooth animations. Support AI-assisted Flow construction and clarification through an integrated MCP server.

**Architecture.** The engine (`flowai/engine.py`) owns run state. Store all new counters in `RunCheckpoint` to survive pauses and interventions. The UI renders `on_event` events. Separate statistics, interviews, MCP, logs and file actions into `flowai/run_stats.py`, `flowai/grill.py`, `flowai/mcp/`, `flowai/ui/log_panel.py` and `flowai/ui/paths.py` to keep `main_window.py` from growing beyond its existing 2,946 lines.

**Stack.** Python ≥3.10, PySide6 6.9–6.x, `openai-codex` 0.147, `mcp` (new dependency) and pytest 9.

## Global constraints

- **Keep `FLOW_FORMAT_VERSION` at `2`.** `Workflow.from_dict` raises `UnsupportedFlowFormat` for earlier versions. Increasing the format version would break existing `!_projects/*.flowai.json` files. Add settings with defaults in `_default_config` so existing projects open unchanged.
- **Consistent interface language.** Use the application's language and tone for all new labels, buttons, errors and log messages. This edition uses English throughout.
- **No new network dependencies.** Codex uses the saved ChatGPT sign-in without an OpenAI API key.
- **Offline tests.** Use `FLOWAI_FAKE_CODEX=1` for engine tests and `QT_QPA_PLATFORM=offscreen` for UI tests.
- **Run tests and make a commit at the end of each task.**
- Run `.venv\Scripts\python -m pytest tests/ -q` from the repository root at `C:\dev\FlowAI`.
- Run `.venv\Scripts\python -m ruff check flowai tests` and resolve lint errors before committing.

## Decisions from the planning interview

| No. | Change | Decision |
|---|---|---|
| 0 | Console at startup | Switch from `python.exe` to `pythonw.exe` and from `[project.scripts]` to `[project.gui-scripts]`. Add `FlowAI.lnk` and remove dead `CREATE_NEW_CONSOLE` code |
| 1 | Per-task attempts | Add `task_attempt_limit` to Result with default 2, count by `active_task_id` and add a yellow `EXHAUSTED` port. Advance automatically and show terminal failures in the summary |
| 2 | Live activity and files | Use `QTextBrowser` and a pinned pulsing row. Read `TurnHandle.stream()`, combine streamed files with `QFileSystemWatcher` observations and append a compact line per finished step |
| 3 | System sleep | Leave agents running on sleep and lock. Never count `TurnStatus.interrupted` as success |
| 4 | GrillMe before running | Interview once per Flow with no fixed question cap. Show a diff and apply prompt changes with normal undo and dirty tracking |
| 5 | Dark Files window | Remove striping, use white text and match headers to node colors |
| 6 | Total task time | Measure activation through completion or failure and show the sum in the node footer |
| 7 | Stats | Show duration, tokens and context percentage for this run or all runs |
| 8 | MCP | Share a file-based stdio server launched with `python -m flowai.mcp` between the built-in agent and external clients |
| 9 | Create a Flow with AI | Give the agent read-only access to the workspace, previous Flows and `guides/*.md`. Allow model selection and enable GrillMe by default |
| 10 | Results on return | Open a Results window when `unread_result` is set |
| UI | Window frames | Apply dark native title bars via DWM to all windows and keep native frames |
| UI | Shared styles | Define design tokens in `design.py` and generate the theme centrally. Remove local `setStyleSheet` calls |
| UI | Motion | Replace the 550 ms blink with a smooth pulse, animate active nodes at 60 fps, move dashes along the active edge and animate buttons and window entrances |
| UI | Fonts | Bundle Inter for UI and JetBrains Mono for prompts, JSON and paths. Use one type scale and one source for sizes |
| UI | Palette | Retain the dark blue base and violet accent. Add surface levels, 8/12/16 px corner radii, shadows and a focus ring |

## File structure

**New files**
- `flowai/run_stats.py` aggregates run events without Qt.
- `flowai/run_history.py` reads `runs/*/flowai-run.json`.
- `flowai/grill.py` handles GrillMe questions, answers and summaries without Qt.
- `flowai/mcp/__init__.py`, `flowai/mcp/__main__.py`, `flowai/mcp/server.py`, `flowai/mcp/drafts.py` and `flowai/mcp/guides.py` implement MCP.
- `flowai/ui/paths.py` opens files and folders, copies paths and images, and builds context menus.
- `flowai/ui/log_panel.py` provides a `QTextBrowser` log with a live row.
- `flowai/ui/file_watch.py` watches workspace folders during execution.
- `flowai/ui/stats_dialog.py` contains the Stats window.
- `flowai/ui/results_dialog.py` contains the Results window.
- `flowai/ui/grill_dialog.py` presents questions and a final diff.
- `flowai/ui/run_start_dialog.py` offers an immediate run or a GrillMe interview.
- `flowai/ui/flow_composer_dialog.py` builds Flows with AI.
- `flowai/ui/design.py` defines palette, type, corner radii, spacing and durations.
- `flowai/ui/platform.py` sets dark native title bars through DWM.
- `flowai/ui/typography.py` loads bundled fonts.
- `flowai/ui/icons.py` colors SVG icons using the theme.
- `flowai/ui/controls.py` provides `AnimatedButton` with three visual levels and smooth hover feedback.
- `flowai/ui/motion.py` handles pulse, window entrances and `AnimatedDialog`.
- `flowai/ui/assets/fonts/` and `flowai/ui/assets/icons/` contain bundled fonts and icons.
- `guides/` contains the Markdown guides served over MCP.

**Files to update**
- `flowai/models.py` adds Result's third port, `task_attempt_limit` and the `failed` task state.
- `flowai/engine.py` adds per-task counters, timing, token usage, a streaming callback and `{{grill_summary}}`.
- `flowai/codex_adapter.py` switches from `turn.run()` to streaming, handles `interrupted` and collects `usage`.
- `flowai/ui/canvas.py` displays the yellow port, red cross and task time.
- `flowai/ui/inspector.py` adds the attempt limit field.
- `flowai/ui/main_window.py` wires up Stats, dialogs, the log panel and sleep handling.
- `flowai/ui/theme.py` will generate all QSS from the tokens in `design.py`.
- `flowai/app.py` loads fonts, enables dark title bars and assembles styles.
- `start-flowai.cmd` and `install.ps1` handle the console-free launch and shortcut.
- `pyproject.toml` adds the `mcp` dependency, `gui-scripts` and package data for fonts and icons.
- `README.md`, `DOCUMENTATION.md` and `FLOWAI_NODE_GUIDE.md` document the new features.

---

# PHASE 0 — Daily annoyances (changes 0 and 3)

### Task 0: Hide the console window on startup

**Files**
- Modify: `start-flowai.cmd`
- Modify: `pyproject.toml:17-18` (`[project.scripts]`)
- Modify `install.ps1` to create a shortcut that opens the GUI directly.
- Modify `flowai/codex_adapter.py:303-313` to remove the unused `start_chatgpt_login` function.
- Test with `tests/test_launcher.py`.

**Interfaces**
- Output is a `FlowAI.lnk` shortcut at the project root that launches `pythonw.exe -m flowai` without a console window.
- This task has no dependencies and can be completed first.

**Three reasons a command prompt opens**

1. `start-flowai.cmd` runs `"%FLOWAI_PYTHON%" -m flowai` with `FLOWAI_PYTHON` set to `python.exe`. This is a **console** application, so the command prompt stays open for the entire session.
2. `pyproject.toml` declares the entry point under `[project.scripts]`. Setuptools builds `flowai.exe` as a console launcher, so starting `.venv\Scripts\flowai.exe` has the same effect.
3. `flowai/codex_adapter.py:303` contains `start_chatgpt_login()`, which starts `cmd.exe /k codex login` with the `CREATE_NEW_CONSOLE` flag. This is **dead code**. ChatGPT sign-in already uses the SDK in `flowai/ui/login_dialog.py:44` (`codex.login_chatgpt()`), and nothing calls `start_chatgpt_login`.

**Diagnostics remain available.** Previously, `if errorlevel 1 pause` in `.cmd` was the only visible indication of a startup failure. `configure_logging()` writes logs, `install_exception_hooks()` records unhandled exceptions and `UiHangWatchdog` captures hangs. **Help → About** lists the file paths. Switching to `pythonw` preserves the records without requiring an open console.

- [ ] **Step 1: Write a failing test**

Create `tests/test_launcher.py` with the following content.

```python
from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_launcher_uses_pythonw() -> None:
    """The console version of python.exe keeps cmd open for the entire session."""
    text = (PROJECT_ROOT / "start-flowai.cmd").read_text(encoding="utf-8")
    assert "pythonw.exe" in text
    assert "python.exe\" -m flowai" not in text
    assert "%FLOWAI_PYTHON%\" -m flowai" not in text


def test_entry_point_is_gui_script() -> None:
    text = (PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "[project.gui-scripts]" in text
    assert "[project.scripts]" not in text


def test_no_new_console_is_spawned() -> None:
    text = (PROJECT_ROOT / "flowai" / "codex_adapter.py").read_text(encoding="utf-8")
    assert "CREATE_NEW_CONSOLE" not in text
    assert "cmd.exe" not in text
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `.venv\Scripts\python -m pytest tests/test_launcher.py -q`
All three tests should fail because the current launcher uses `python.exe`, `[project.scripts]` and `CREATE_NEW_CONSOLE`.

- [ ] **Step 3: Switch `.cmd` to `pythonw` and detach the process**

Replace the contents of `start-flowai.cmd`.

```bat
@echo off
setlocal
set "FLOWAI_ROOT=%~dp0"
set "FLOWAI_PYTHONW=%FLOWAI_ROOT%.venv\Scripts\pythonw.exe"

if not exist "%FLOWAI_PYTHONW%" (
  echo FlowAI is not installed yet. Running install.ps1...
  powershell -NoProfile -ExecutionPolicy Bypass -File "%FLOWAI_ROOT%install.ps1"
  if errorlevel 1 pause & exit /b 1
)

cd /d "%FLOWAI_ROOT%"
rem start detaches the process so the command window can close immediately.
rem pythonw.exe runs without opening a console.
start "" "%FLOWAI_PYTHONW%" -m flowai
exit /b 0
```

- [ ] **Step 4: Declare a GUI entry point**

In `pyproject.toml`, locate this section.

```toml
[project.scripts]
flowai = "flowai.app:main"
```

Replace it with the following section.

```toml
[project.gui-scripts]
flowai = "flowai.app:main"
```

Reinstall the package to regenerate the launcher.

Run: `.venv\Scripts\python -m pip install -e .`
Expected: `Successfully installed flowai-desktop`

- [ ] **Step 5: Remove the unused console code**

Delete `start_chatgpt_login` (lines 303–313) from `flowai/codex_adapter.py`. Remove the `sys` import if it has no remaining uses. Keep `subprocess` for `login_status`.

Check that the removal has no side effects.

Run: `.venv\Scripts\python -m pytest tests/test_auth_ui.py -q`
Expected: PASS.

- [ ] **Step 6: Create a shortcut during installation**

Append the following to `install.ps1`.

```powershell
Write-Host "Creating the FlowAI shortcut..."
$shortcutPath = Join-Path $flowaiRoot "FlowAI.lnk"
$pythonwPath = Join-Path $venvPath "Scripts\pythonw.exe"
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $pythonwPath
$shortcut.Arguments = "-m flowai"
$shortcut.WorkingDirectory = $flowaiRoot
$shortcut.WindowStyle = 7
$shortcut.Description = "FlowAI"
$shortcut.Save()

Write-Host ""
Write-Host "FlowAI is installed. Launch FlowAI.lnk or start-flowai.cmd"
```

Add `FlowAI.lnk` to `.gitignore`. The shortcut uses machine-specific paths and should stay local.

- [ ] **Step 7: Run the tests and linter**

Run: `.venv\Scripts\python -m pytest tests/ -q`
Expected: PASS.
Run: `.venv\Scripts\python -m ruff check flowai tests`
Expected: `All checks passed!`

- [ ] **Step 8: Check manually**

Double-click `FlowAI.lnk`. No console should appear. Launch `start-flowai.cmd` and confirm the command prompt closes as soon as FlowAI starts. Check that the application runs and exits normally.

- [ ] **Step 9: Update the documentation**

Replace step 3 in the installation section of `README.md` with the following text.

```markdown
3. Open **FlowAI.lnk** (created during installation) or
   `start-flowai.cmd`. Both launchers run the app without a persistent console window.
   For startup problems, find the log and crash report paths under
   **Help → About**.
```

- [ ] **Step 10: Commit**

```bash
git add start-flowai.cmd pyproject.toml install.ps1 flowai/codex_adapter.py .gitignore README.md tests/test_launcher.py
git commit -m "fix: launch the GUI with pythonw and a GUI script"
```

---

### Task 1: Handle interrupted agent turns correctly

**Files**
- Modify `flowai/codex_adapter.py` to add an exception and parse turn status.
- Modify: `flowai/engine.py:206-224` (`pause`), `flowai/engine.py:550-600` (`_execute_with_retries`)
- Modify `flowai/ui/main_window.py:2858-2865` to handle `WM_WTSSESSION_CHANGE`.
- Test with `tests/test_core.py`.

**Interfaces**
- Add `codex_adapter.TurnInterrupted(RuntimeError)` and `codex_adapter.agent_run_from_turn(result: Any, thread_id: str) -> AgentRun`. Raise `TurnInterrupted` when `result.status` is `interrupted`. Otherwise return `AgentRun`.
- Use the existing `AgentRun` and `normalize_items`.

**Failure sequence.** Windows sends `PBT_APMSUSPEND` → `MainWindow._set_system_pause_reason("sleep", True)` → `WorkflowRunner.pause()` → `CodexAdapter.cancel_active()` → `turn.interrupt()`. The SDK returns a `TurnResult` with `status == TurnStatus.interrupted` **without raising an exception** (`_raise_for_failed_turn` handles only `failed`). `run_agent` reads `result.final_response or ""`, so the node reports `success` with empty output. Without an exception, the `interrupted_by_system` branch in `_execute_with_retries` never runs.

- [ ] **Step 1: Write a failing test**

Append the following to `tests/test_core.py`.

```python
def test_interrupted_turn_raises_instead_of_returning_empty_text() -> None:
    """An interrupted turn must never silently count as a successful node result."""

    class FakeStatus:
        value = "interrupted"

    class FakeResult:
        status = FakeStatus()
        final_response = ""
        items: list[Any] = []

    with pytest.raises(codex_adapter.TurnInterrupted):
        codex_adapter.agent_run_from_turn(FakeResult(), thread_id="thread-1")


def test_completed_turn_returns_agent_run() -> None:
    class FakeStatus:
        value = "completed"

    class FakeResult:
        status = FakeStatus()
        final_response = "done"
        items: list[Any] = []

    run = codex_adapter.agent_run_from_turn(FakeResult(), thread_id="thread-1")
    assert run.text == "done"
    assert run.thread_id == "thread-1"
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_core.py::test_interrupted_turn_raises_instead_of_returning_empty_text -q`
Expected: FAIL — `AttributeError: module 'flowai.codex_adapter' has no attribute 'TurnInterrupted'`

- [ ] **Step 3: Add an exception and a parsing function in `flowai/codex_adapter.py`**

Insert the following after the `CodexUnavailable` class.

```python
class TurnInterrupted(RuntimeError):
    """An external interruption left this agent turn incomplete."""
```

Insert this after `normalize_items`.

```python
def agent_run_from_turn(result: Any, thread_id: str) -> AgentRun:
    """Convert TurnResult to AgentRun and reject interrupted turns."""
    status = getattr(result, "status", None)
    status_value = str(getattr(status, "value", status) or "")
    if status_value == "interrupted":
        raise TurnInterrupted(
            "The agent turn was interrupted before completion. The result is incomplete."
        )
    return AgentRun(
        text=str(getattr(result, "final_response", "") or ""),
        items=normalize_items(getattr(result, "items", None)),
        thread_id=str(thread_id or ""),
    )
```

- [ ] **Step 4: Use the new function in `run_agent`**

Locate the final block of `run_agent` in `flowai/codex_adapter.py`.

```python
        return AgentRun(
            text=str(result.final_response or ""),
            items=normalize_items(getattr(result, "items", None)),
            thread_id=str(getattr(thread, "id", "") or ""),
        )
```

Replace it with the following section.

```python
        return agent_run_from_turn(result, str(getattr(thread, "id", "") or ""))
```

- [ ] **Step 5: Run the tests and confirm they pass**

Run: `.venv\Scripts\python -m pytest tests/test_core.py -q`
All tests should pass.

- [ ] **Step 6: Keep the active agent turn running during a pause**

In `flowai/engine.py` the `pause` method currently terminates the active turn. Replace its body.

```python
    def pause(self, reason: str = "Run paused") -> None:
        """Pause between nodes and leave the active agent turn alone.
        Codex sleeps with the PC and resumes the turn when the PC wakes."""
        if self._stop.is_set() or not self._resume_event.is_set():
            return
        with self._control_lock:
            self._pause_generation += 1
            self._resume_event.clear()
        self._emit("run_paused", message=reason)
```

Keep `cancel` unchanged. Cancellation should interrupt the active turn.

- [ ] **Step 7: Handle `TurnInterrupted` as a system interruption**

Update the import at the top of `flowai/engine.py`.

```python
from .codex_adapter import CodexAdapter, TurnInterrupted
```

In `_execute_with_retries`, add a specific handler before `except Exception as exc:`.

```python
            except TurnInterrupted:
                if self._stop.is_set():
                    raise RunCancelled("Flow stopped")
                self._wait_until_resumed()
                self._emit(
                    "node_retry",
                    node=node,
                    message="Agent turn interrupted. Retrying in the same thread.",
                )
                continue
```

- [ ] **Step 8: Let the Flow run while the screen is locked**

In `flowai/ui/main_window.py`, remove the `WM_WTSSESSION_CHANGE` branch from `nativeEvent`. Keep only power events.

```python
    def nativeEvent(self, event_type: Any, message: Any) -> tuple[bool, int]:
        if sys.platform == "win32":
            try:
                native = ctypes.wintypes.MSG.from_address(int(message))
                if native.message == 0x0218:  # WM_POWERBROADCAST
                    if native.wParam == 0x0004:  # PBT_APMSUSPEND
                        self._set_system_pause_reason("sleep", True)
                    elif native.wParam in {0x0007, 0x0012}:  # resume variants
                        self._set_system_pause_reason("sleep", False)
            except (TypeError, ValueError, OSError):
                LOGGER.debug("Could not decode native Windows event", exc_info=True)
        return super().nativeEvent(event_type, message)
```

Remove the `WTSRegisterSessionNotification` registration in `showEvent`, its cleanup in `closeEvent` and the unused `_wts_notifications_registered` field. In `_set_system_pause_reason` use `"PC going to sleep — Flow will resume on wake"` for pause and `"PC awake — Flow execution continues"` for resume.

- [ ] **Step 9: Test that pausing preserves the active turn**

Add the following to `tests/test_core.py`.

```python
def test_pause_does_not_interrupt_active_turn(tmp_path: Path) -> None:
    pipeline = Pipeline(tmp_path)
    runner = WorkflowRunner(pipeline.workflow)
    interrupts: list[str] = []

    class FakeCodex:
        def cancel_active(self) -> bool:
            interrupts.append("called")
            return True

    runner._active_codex = FakeCodex()
    runner.pause("test")
    assert interrupts == []
    assert not runner._resume_event.is_set()
    runner.resume("test")
    assert runner._resume_event.is_set()
```

- [ ] **Step 10: Run all tests and the linter**

Run: `.venv\Scripts\python -m pytest tests/ -q`
Expected: PASS.
Run: `.venv\Scripts\python -m ruff check flowai tests`
Expected: `All checks passed!`

- [ ] **Step 11: Update the documentation**

Add the following paragraph to the section on running a Flow in `README.md`.

```markdown
When the PC sleeps during an agent turn, FlowAI leaves the turn open.
The Codex process sleeps with the system and picks up where it left
off after wake-up. The pause applies between nodes, so the next node
waits for the PC to wake. Locking the screen has no effect on execution.
```

- [ ] **Step 12: Commit**

```bash
git add flowai/codex_adapter.py flowai/engine.py flowai/ui/main_window.py tests/test_core.py README.md
git commit -m "fix: preserve agent turns across sleep and handle interrupted status"
```

---

# PHASE 1 — Quick improvements (5, 6, 7 and 10)

### Task 2: Change 5 — Dark theme for the Files dialog

**Files**
- Modify: `flowai/ui/main_window.py:509-638` (`GeneratedFilesDialog`)
- Modify: `flowai/ui/theme.py`
- Test with `tests/test_workspaces_ui.py`.

**Interfaces**
- Read `WorkspaceSession.generated_file_groups`.
- No new dependencies for other tasks. Stats and Results will reuse the `QTreeWidget#generatedFilesTree` style.

**Cause of the stripes.** With `self.tree.setAlternatingRowColors(True)` and no QSS background for the tree, Qt paints every other row with the system light color.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_workspaces_ui.py`.

```python
def test_generated_files_dialog_is_dark_and_not_striped() -> None:
    application()
    session = WorkspaceSession(display_name="Test")
    session.generated_file_groups = [
        {
            "node_id": "abc123",
            "node_title": "Task Executor",
            "iteration": 1,
            "color": "#7C3AED",
            "intermediate": [],
            "result": [],
        }
    ]
    dialog = GeneratedFilesDialog(session)
    assert dialog.tree.alternatingRowColors() is False
    heading = dialog.tree.topLevelItem(0)
    assert heading.foreground(0).color().name() == "#7c3aed"
    child = heading.child(0)
    assert child.foreground(0).color().name() == "#e5e7eb"
    dialog.deleteLater()
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_workspaces_ui.py::test_generated_files_dialog_is_dark_and_not_striped -q`
Expected: FAIL — `assert True is False`.

- [ ] **Step 3: Remove alternating colors and restyle the rows**

In `GeneratedFilesDialog.__init__`, replace `self.tree.setAlternatingRowColors(True)` with `self.tree.setAlternatingRowColors(False)`.

Split the styling into two methods. Replace `_color_item` with the following.

```python
    @staticmethod
    def _color_item(item: QTreeWidgetItem, color: QColor) -> None:
        """Use the node color for the group heading."""
        item.setForeground(0, color)
        item.setForeground(1, color)

    @staticmethod
    def _plain_item(item: QTreeWidgetItem) -> None:
        """Display light text on a dark background for content rows."""
        item.setForeground(0, QColor("#E5E7EB"))
        item.setForeground(1, QColor("#94A3B8"))
```

In `_add_section`, keep the heading color (`self._color_item(section, color)`). Use `self._plain_item(...)` for `placeholder` and each `item` in place of `self._color_item(...)`.

- [ ] **Step 4: Style the tree in `flowai/ui/theme.py`**

Add this before the closing delimiter of `APP_STYLE`.

```css
QTreeWidget, QTreeView {
    background: #0B1220;
    alternate-background-color: #0B1220;
    border: 1px solid #263247;
    border-radius: 5px;
    color: #E5E7EB;
}
QTreeWidget::item { padding: 3px; }
QTreeWidget::item:selected, QTreeView::item:selected { background: #4C3AC7; }
QHeaderView::section {
    background: #172033;
    color: #F9FAFB;
    border: none;
    border-right: 1px solid #263247;
    padding: 5px;
    font-weight: 600;
}
```

- [ ] **Step 5: Run the test and confirm it passes**

Run: `.venv\Scripts\python -m pytest tests/test_workspaces_ui.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add flowai/ui/main_window.py flowai/ui/theme.py tests/test_workspaces_ui.py
git commit -m "fix: use a consistent dark background in Files"
```

---

### Task 3: Change 6 — Individual and total task times in the Tasks block

**Files**
- Modify: `flowai/engine.py:636-726` (`_execute_tasks_manager`)
- Modify `flowai/ui/main_window.py:1602-1613` to handle `task_states` in `_handle_run_event`.
- Modify: `flowai/ui/canvas.py:502-553` (`_paint_tasks`), `766-790` (`set_task_states`)
- Test with `tests/test_core.py` and `tests/test_workspaces_ui.py`.

**Interfaces**
- In `tasks_progress`, add `seconds: float` to each entry in `task_states` and `total_seconds: float` to the event itself. Use the same keys in `NodeItem.task_states`.
- Add a `"times"` key to `RunCheckpoint.task_progress[node_id]`.

**Timing rules.** A task runs from activation by Tasks Manager until it becomes `completed` or `failed`. This covers every Executor → Reviewer → Result pass for that task. Total time is the sum of task times, excluding time spent waiting for answers in dialogs.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_core.py`.

```python
def test_tasks_manager_measures_time_per_task(tmp_path: Path) -> None:
    workflow = Workflow(name="Queue", workspace=str(tmp_path))
    manager = FlowNode.create("tasks_manager")
    manager.config["tasks"] = [
        {"id": "t1", "prompt": "First", "attachments": []},
        {"id": "t2", "prompt": "Second", "attachments": []},
    ]
    workflow.nodes = [manager]
    runner = WorkflowRunner(workflow)

    first = runner._execute_tasks_manager(manager)
    assert first.data["task"]["id"] == "t1"
    assert first.data["tasks"][0]["seconds"] == 0.0

    time.sleep(0.05)
    second = runner._execute_tasks_manager(manager)
    states = {item["id"]: item for item in second.data["tasks"]}
    assert states["t1"]["status"] == "completed"
    assert states["t1"]["seconds"] >= 0.05
    assert states["t2"]["status"] == "running"
    assert second.data["total_seconds"] >= 0.05
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_core.py::test_tasks_manager_measures_time_per_task -q`
Expected: FAIL — `KeyError: 'seconds'`.

- [ ] **Step 3: Track time in `_execute_tasks_manager`**

At the start of `_execute_tasks_manager` in `flowai/engine.py`, normalize the timing dictionary after reading `progress`.

```python
        times: dict[str, dict[str, float]] = progress.setdefault("times", {})
        now = time.time()

        def _close_task(task_id: str) -> None:
            record = times.get(task_id)
            if not record or record.get("finished"):
                return
            record["finished"] = now
            record["seconds"] = max(0.0, now - float(record.get("started", now)))
```

Call `_close_task(active_id)` immediately after adding the active task to `completed`. After calculating the new `active_id`, add the following.

```python
        if active_id and active_id not in times:
            times[active_id] = {"started": now, "finished": 0.0, "seconds": 0.0}
```

When building `states`, add a duration to each entry. Compute the active task's duration on the fly.

```python
            record = times.get(task_id, {})
            if status == "running" and record:
                seconds = max(0.0, now - float(record.get("started", now)))
            else:
                seconds = float(record.get("seconds", 0.0))
            states.append(
                {
                    "id": task_id,
                    "title": managed_task_title(task, index),
                    "status": status,
                    "seconds": round(seconds, 3),
                }
            )
```

Before `self._emit("tasks_progress", ...)`, calculate the total for the event and both `data` branches.

```python
        total_seconds = round(sum(item["seconds"] for item in states), 3)
```

Pass `total_seconds=total_seconds` to `self._emit("tasks_progress", ...)` and include `"total_seconds": total_seconds` in both `data` dictionaries.

- [ ] **Step 4: Run the test and confirm it passes**

Run: `.venv\Scripts\python -m pytest tests/test_core.py::test_tasks_manager_measures_time_per_task -q`
Expected: PASS.

- [ ] **Step 5: Pass timing data to the UI session**

In `flowai/ui/main_window.py`, add the duration when `_handle_run_event` normalizes `task_states`.

```python
            clean_states = [
                {
                    "id": str(item.get("id", "")),
                    "title": str(item.get("title", "")),
                    "status": str(item.get("status", "pending")),
                    "seconds": float(item.get("seconds", 0.0) or 0.0),
                }
                for item in task_states
                if isinstance(item, dict)
            ]
```

In the `elif event_type == "tasks_progress":` branch, include the total time in the log.

```python
        elif event_type == "tasks_progress":
            total = float(event.get("total_seconds", 0.0) or 0.0)
            self._append_session_log(
                session,
                f"{prefix}: {message} "
                f"({event.get('completed_count', 0)}/{event.get('task_count', 0)}"
                f" · total {total:.1f} s)",
                color=color,
            )
```

- [ ] **Step 6: Display durations on the canvas**

In `flowai/ui/canvas.py`, add `"seconds": 0.0` to the dictionary that `_configured_task_states` builds from the configuration. Preserve `seconds` when `set_task_states` merges states.

In `_paint_tasks`, draw the duration on the right after drawing the task title.

```python
            seconds = float(task.get("seconds", 0.0) or 0.0)
            if seconds > 0:
                painter.setPen(QColor("#94A3B8"))
                painter.drawText(
                    QRectF(self.node_width - 76, y, 62, 18),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                    self._format_seconds(seconds),
                )
```

Shorten the title to make room. In `metrics.elidedText(...)`, change the width from `round(self.node_width - 48)` to `round(self.node_width - 116)`.

Display the total task time in place of `self._time_lines()[-1]` in the footer.

```python
        total = sum(float(task.get("seconds", 0.0) or 0.0) for task in self.task_states)
        painter.setPen(QColor("#CBD5E1"))
        painter.drawText(
            QRectF(self.node_width - 116, footer_y, 102, 18),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            f"Σ {self._format_seconds(total)}" if total > 0 else "Σ —",
        )
```

- [ ] **Step 7: Test the canvas**

Add the following to `tests/test_workspaces_ui.py`.

```python
def test_tasks_node_keeps_seconds_in_states() -> None:
    application()
    scene = FlowScene()
    workflow = Workflow(name="Queue")
    manager = FlowNode.create("tasks_manager")
    manager.config["tasks"] = [{"id": "t1", "prompt": "First", "attachments": []}]
    workflow.nodes = [manager]
    scene.set_workflow(workflow)
    scene.set_task_states(
        manager.id,
        [{"id": "t1", "title": "First", "status": "completed", "seconds": 12.5}],
    )
    item = scene.node_items[manager.id]
    assert item.task_states[0]["seconds"] == 12.5
```

- [ ] **Step 8: Run the tests and linter**

Run: `.venv\Scripts\python -m pytest tests/ -q`
Expected: PASS.
Run: `.venv\Scripts\python -m ruff check flowai tests`
Expected: `All checks passed!`

- [ ] **Step 9: Commit**

```bash
git add flowai/engine.py flowai/ui/main_window.py flowai/ui/canvas.py tests/
git commit -m "feat: track individual and total durations in the Tasks block"
```

---

### Task 4: Change 7 — Collect token usage and context size in the engine

**Files**
- Modify: `flowai/codex_adapter.py` (`AgentRun`, `agent_run_from_turn`, `_fake_run`)
- Modify `flowai/engine.py` so `_execute_agent` adds `usage` to `result.data`.
- Test with `tests/test_core.py`.

**Interfaces**
- Add `AgentRun.usage: dict[str, int]` with the keys `input_tokens`, `cached_input_tokens`, `output_tokens`, `reasoning_output_tokens` and `total_tokens`. Set `AgentRun.context_window: int` to 0 when unknown. Add `"usage"` to `NodeResult.data` with the same fields plus `"context_window"`.
- The SDK already provides `TurnResult.usage` (`ThreadTokenUsage`) through `turn.run()`, so streaming is optional.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_core.py`.

```python
def test_agent_run_collects_token_usage() -> None:
    class FakeStatus:
        value = "completed"

    class FakeBreakdown:
        input_tokens = 100
        cached_input_tokens = 20
        output_tokens = 30
        reasoning_output_tokens = 10
        total_tokens = 160

    class FakeUsage:
        last = FakeBreakdown()
        model_context_window = 400000

    class FakeResult:
        status = FakeStatus()
        final_response = "done"
        items: list[Any] = []
        usage = FakeUsage()

    run = codex_adapter.agent_run_from_turn(FakeResult(), thread_id="t")
    assert run.usage["total_tokens"] == 160
    assert run.usage["reasoning_output_tokens"] == 10
    assert run.context_window == 400000
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_core.py::test_agent_run_collects_token_usage -q`
Expected: FAIL — `AttributeError: 'AgentRun' object has no attribute 'usage'`.

- [ ] **Step 3: Extend `AgentRun` and parse turn details**

Add fields to the data class in `flowai/codex_adapter.py`.

```python
@dataclass(slots=True)
class AgentRun:
    """Result of a single agent turn with the steps it actually took."""

    text: str
    items: list[dict[str, Any]] = field(default_factory=list)
    thread_id: str = ""
    usage: dict[str, int] = field(default_factory=dict)
    context_window: int = 0
```

Insert a parser before `agent_run_from_turn`.

```python
USAGE_FIELDS = (
    "input_tokens",
    "cached_input_tokens",
    "output_tokens",
    "reasoning_output_tokens",
    "total_tokens",
)


def usage_from_turn(result: Any) -> tuple[dict[str, int], int]:
    """Extract last-turn token usage and the context window size."""
    usage = getattr(result, "usage", None)
    if usage is None:
        return {}, 0
    breakdown = getattr(usage, "last", None)
    values: dict[str, int] = {}
    for name in USAGE_FIELDS:
        raw = getattr(breakdown, name, None)
        try:
            values[name] = int(raw)
        except (TypeError, ValueError):
            values[name] = 0
    try:
        window = int(getattr(usage, "model_context_window", 0) or 0)
    except (TypeError, ValueError):
        window = 0
    return values, window
```

In `agent_run_from_turn`, add this after checking the status.

```python
    values, window = usage_from_turn(result)
    return AgentRun(
        text=str(getattr(result, "final_response", "") or ""),
        items=normalize_items(getattr(result, "items", None)),
        thread_id=str(thread_id or ""),
        usage=values,
        context_window=window,
    )
```

Provide realistic values in `_fake_run` for UI tests.

```python
        return AgentRun(
            text=text,
            items=[{"kind": "fake", "summary": "Test step", "detail": {}}],
            thread_id=thread_id,
            usage={
                "input_tokens": len(prompt),
                "cached_input_tokens": 0,
                "output_tokens": len(text),
                "reasoning_output_tokens": 0,
                "total_tokens": len(prompt) + len(text),
            },
            context_window=400000,
        )
```

- [ ] **Step 4: Include tokens in the node result**

In `flowai/engine.py`, locate the agent `NodeResult` in `_execute_agent` and add this to `data` before returning.

```python
        if run.usage:
            data["usage"] = {**run.usage, "context_window": run.context_window}
```

Here `data` is the dictionary being built for the node result. If several branches build the result from `text` and `data`, add this block before each `return`.

- [ ] **Step 5: Test token reporting from end to end**

Add the following to `tests/test_core.py`.

```python
def test_node_result_carries_usage(tmp_path: Path) -> None:
    pipeline = Pipeline(tmp_path)
    runner = WorkflowRunner(pipeline.workflow)
    checkpoint = runner.run()
    executor_output = checkpoint.outputs[pipeline.executor.id]
    assert executor_output["data"]["usage"]["total_tokens"] > 0
    assert executor_output["data"]["usage"]["context_window"] == 400000
```

- [ ] **Step 6: Run the tests**

Run: `.venv\Scripts\python -m pytest tests/test_core.py -q`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add flowai/codex_adapter.py flowai/engine.py tests/test_core.py
git commit -m "feat: collect tokens and context window size for each agent turn"
```

---

### Task 5: Change 7 — Aggregate statistics in a standalone module

**Files**
- Create: `flowai/run_stats.py`
- Create: `flowai/run_history.py`
- Test with `tests/test_run_stats.py`.

**Interfaces**
- This task provides the following interfaces.
  - `NodeStat` is a data class with fields `node_id: str`, `title: str`, `kind: str`, `color: str`, `runs: int`, `attempts: list[float]`, `total_seconds: float`, `average_seconds: float`, `total_tokens: int`, `reasoning_tokens: int`, `context_percent: float` and `failures: int`.
  - `RunStats` is a data class with fields `nodes: list[NodeStat]`, `total_seconds: float`, `tasks_total_seconds: float` and `run_count: int`.
  - `collect_stats(events: list[dict], colors: dict[str, str]) -> RunStats` aggregates events from one run.
  - `merge_stats(items: list[RunStats]) -> RunStats` combines multiple runs into a single report.
  - `flowai/run_history.py::load_runs(directory: Path) -> list[list[dict]]` reads `*/flowai-run.json` and returns event lists, most recent first.
- Use the existing engine events `node_finished`, `node_failed`, `work_review_finished` and `tasks_progress`.

- [ ] **Step 1: Write a failing test**

Create `tests/test_run_stats.py` with the following tests.

```python
from __future__ import annotations

import json
from pathlib import Path

from flowai.run_history import load_runs
from flowai.run_stats import collect_stats, merge_stats


def _finished(node_id: str, title: str, seconds: float, tokens: int) -> dict:
    return {
        "type": "node_finished",
        "node_id": node_id,
        "node_title": title,
        "result": {
            "duration_seconds": seconds,
            "status": "success",
            "data": {
                "usage": {
                    "total_tokens": tokens,
                    "reasoning_output_tokens": 5,
                    "context_window": 1000,
                }
            },
        },
    }


def test_collect_stats_aggregates_attempts() -> None:
    events = [
        _finished("n1", "Task Executor", 2.0, 100),
        _finished("n1", "Task Executor", 3.0, 300),
        _finished("n2", "Task Reviewer", 1.0, 50),
    ]
    stats = collect_stats(events, {"n1": "#7C3AED", "n2": "#D97706"})
    executor = next(item for item in stats.nodes if item.node_id == "n1")
    assert executor.runs == 2
    assert executor.attempts == [2.0, 3.0]
    assert executor.total_seconds == 5.0
    assert executor.average_seconds == 2.5
    assert executor.total_tokens == 400
    assert executor.context_percent == 30.0
    assert stats.total_seconds == 6.0


def test_merge_stats_sums_runs() -> None:
    first = collect_stats([_finished("n1", "Executor", 2.0, 100)], {})
    second = collect_stats([_finished("n1", "Executor", 4.0, 100)], {})
    merged = merge_stats([first, second])
    node = merged.nodes[0]
    assert node.runs == 2
    assert node.total_seconds == 6.0
    assert merged.run_count == 2


def test_load_runs_reads_newest_first(tmp_path: Path) -> None:
    for name, workflow in (("20260101-000000", "A"), ("20260102-000000", "B")):
        directory = tmp_path / name
        directory.mkdir()
        (directory / "flowai-run.json").write_text(
            json.dumps({"workflow": workflow, "status": "success", "events": []}),
            encoding="utf-8",
        )
    runs = load_runs(tmp_path)
    assert len(runs) == 2
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_run_stats.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'flowai.run_stats'`.

- [ ] **Step 3: Create `flowai/run_stats.py`**

```python
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

FINISH_EVENTS = frozenset({"node_finished", "work_review_finished"})
FAIL_EVENTS = frozenset({"node_failed", "work_review_failed"})


@dataclass(slots=True)
class NodeStat:
    node_id: str
    title: str = ""
    kind: str = ""
    color: str = "#CBD5E1"
    runs: int = 0
    attempts: list[float] = field(default_factory=list)
    total_seconds: float = 0.0
    total_tokens: int = 0
    reasoning_tokens: int = 0
    context_window: int = 0
    peak_tokens: int = 0
    failures: int = 0

    @property
    def average_seconds(self) -> float:
        if not self.attempts:
            return 0.0
        return round(self.total_seconds / len(self.attempts), 3)

    @property
    def context_percent(self) -> float:
        if not self.context_window:
            return 0.0
        return round(self.peak_tokens / self.context_window * 100, 1)


@dataclass(slots=True)
class RunStats:
    nodes: list[NodeStat] = field(default_factory=list)
    total_seconds: float = 0.0
    tasks_total_seconds: float = 0.0
    run_count: int = 1


def _stat_for(bucket: dict[str, NodeStat], node_id: str) -> NodeStat:
    if node_id not in bucket:
        bucket[node_id] = NodeStat(node_id=node_id)
    return bucket[node_id]


def collect_stats(
    events: list[dict[str, Any]], colors: dict[str, str] | None = None
) -> RunStats:
    """Summarize a single run's events by node."""
    palette = colors or {}
    bucket: dict[str, NodeStat] = {}
    tasks_total = 0.0
    for event in events:
        if not isinstance(event, dict):
            continue
        event_type = str(event.get("type", ""))
        node_id = str(event.get("node_id") or "")
        if event_type == "tasks_progress":
            try:
                tasks_total = max(tasks_total, float(event.get("total_seconds", 0.0)))
            except (TypeError, ValueError):
                pass
            continue
        if not node_id or event_type not in FINISH_EVENTS | FAIL_EVENTS:
            continue
        stat = _stat_for(bucket, node_id)
        stat.title = str(event.get("node_title") or stat.title or node_id[:6])
        stat.color = palette.get(node_id, stat.color)
        result = event.get("result")
        result = result if isinstance(result, dict) else {}
        try:
            seconds = float(result.get("duration_seconds", 0.0) or 0.0)
        except (TypeError, ValueError):
            seconds = 0.0
        stat.runs += 1
        stat.attempts.append(round(seconds, 3))
        stat.total_seconds = round(stat.total_seconds + seconds, 3)
        if event_type in FAIL_EVENTS:
            stat.failures += 1
        data = result.get("data")
        usage = data.get("usage") if isinstance(data, dict) else None
        if isinstance(usage, dict):
            stat.total_tokens += int(usage.get("total_tokens", 0) or 0)
            stat.reasoning_tokens += int(usage.get("reasoning_output_tokens", 0) or 0)
            stat.peak_tokens = max(
                stat.peak_tokens, int(usage.get("total_tokens", 0) or 0)
            )
            stat.context_window = max(
                stat.context_window, int(usage.get("context_window", 0) or 0)
            )
    nodes = sorted(bucket.values(), key=lambda item: item.total_seconds, reverse=True)
    return RunStats(
        nodes=nodes,
        total_seconds=round(sum(item.total_seconds for item in nodes), 3),
        tasks_total_seconds=round(tasks_total, 3),
    )


def merge_stats(items: list[RunStats]) -> RunStats:
    """Combine several runs into one report."""
    bucket: dict[str, NodeStat] = {}
    for stats in items:
        for node in stats.nodes:
            target = _stat_for(bucket, node.node_id)
            target.title = node.title or target.title
            target.color = node.color if node.color != "#CBD5E1" else target.color
            target.runs += node.runs
            target.attempts.extend(node.attempts)
            target.total_seconds = round(target.total_seconds + node.total_seconds, 3)
            target.total_tokens += node.total_tokens
            target.reasoning_tokens += node.reasoning_tokens
            target.failures += node.failures
            target.peak_tokens = max(target.peak_tokens, node.peak_tokens)
            target.context_window = max(target.context_window, node.context_window)
    nodes = sorted(bucket.values(), key=lambda item: item.total_seconds, reverse=True)
    return RunStats(
        nodes=nodes,
        total_seconds=round(sum(item.total_seconds for item in nodes), 3),
        tasks_total_seconds=round(
            sum(item.tasks_total_seconds for item in items), 3
        ),
        run_count=len(items),
    )
```

- [ ] **Step 4: Create `flowai/run_history.py`**

```python
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

LOGGER = logging.getLogger(__name__)
RUN_FILE = "flowai-run.json"
MAX_RUNS = 50


def load_runs(directory: Path, limit: int = MAX_RUNS) -> list[list[dict[str, Any]]]:
    """Read saved runs, newest first."""
    if not directory.is_dir():
        return []
    files = sorted(
        directory.glob(f"*/{RUN_FILE}"),
        key=lambda path: path.parent.name,
        reverse=True,
    )
    runs: list[list[dict[str, Any]]] = []
    for path in files[:limit]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            LOGGER.warning("Could not read run log %s", path)
            continue
        events = payload.get("events")
        if isinstance(events, list):
            runs.append([item for item in events if isinstance(item, dict)])
    return runs
```

- [ ] **Step 5: Run the tests**

Run: `.venv\Scripts\python -m pytest tests/test_run_stats.py -q`
All three tests should pass.

- [ ] **Step 6: Commit**

```bash
git add flowai/run_stats.py flowai/run_history.py tests/test_run_stats.py
git commit -m "feat: aggregate statistics across workflow runs"
```

---

### Task 6: Change 7 — Stats dialog and toolbar button

**Files**
- Create: `flowai/ui/stats_dialog.py`
- Modify: `flowai/ui/main_window.py:925-983` (`_build_toolbar`), `flowai/ui/main_window.py:2511-2528` (`_update_workspace_actions`)
- Modify `flowai/ui/theme.py` to style `statsButton`.
- Test with `tests/test_workspaces_ui.py`.

**Interfaces**
- Use `collect_stats`, `merge_stats`, `load_runs`, `WorkspaceSession.run_events` and `NODE_COLORS`.
- Provide `StatsDialog(session: WorkspaceSession, parent: QWidget | None)` with public attributes `tree: QTreeWidget` and `scope: QComboBox` and method `refresh() -> None`. Add `MainWindow.show_run_stats() -> None` and `MainWindow.stats_action: QAction`.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_workspaces_ui.py`.

```python
def test_stats_dialog_lists_nodes_with_time_and_tokens() -> None:
    application()
    session = WorkspaceSession(display_name="Test")
    session.run_events = [
        {
            "type": "node_finished",
            "node_id": "n1",
            "node_title": "Task Executor",
            "result": {
                "duration_seconds": 4.0,
                "data": {"usage": {"total_tokens": 200, "context_window": 1000}},
            },
        }
    ]
    dialog = StatsDialog(session)
    heading = dialog.tree.topLevelItem(0)
    assert heading.text(0).startswith("Task Executor")
    assert heading.text(1) == "1"
    assert "4.0" in heading.text(2)
    assert "200" in heading.text(4)
    dialog.deleteLater()
```

Import `StatsDialog` from `flowai.ui.stats_dialog` at the top of the test file.

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_workspaces_ui.py::test_stats_dialog_lists_nodes_with_time_and_tokens -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'flowai.ui.stats_dialog'`.

- [ ] **Step 3: Create `flowai/ui/stats_dialog.py`**

```python
from __future__ import annotations

from pathlib import Path

from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..models import NODE_COLORS
from ..run_history import load_runs
from ..run_stats import NodeStat, RunStats, collect_stats, merge_stats
from ..workspaces import WorkspaceSession

HEADERS = [
    "Node",
    "Runs",
    "Total",
    "Average",
    "Tokens",
    "Context %",
]


def format_seconds(seconds: float) -> str:
    if seconds < 60:
        return f"{seconds:.1f} s"
    minutes, remainder = divmod(seconds, 60)
    if minutes < 60:
        return f"{int(minutes):02d}:{remainder:04.1f}"
    hours, minutes = divmod(int(minutes), 60)
    return f"{hours}:{minutes:02d}:{int(remainder):02d}"


class StatsDialog(QDialog):
    """Show run counts, time and token usage for each block."""

    def __init__(
        self, session: WorkspaceSession, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.setWindowTitle(f"Stats — {session.display_name}")
        self.setMinimumSize(880, 540)

        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.scope = QComboBox()
        self.scope.addItem("This run", "current")
        self.scope.addItem("All runs for this Flow", "history")
        self.scope.currentIndexChanged.connect(self.refresh)
        controls.addWidget(QLabel("Scope:"))
        controls.addWidget(self.scope)
        controls.addStretch()
        layout.addLayout(controls)

        self.tree = QTreeWidget()
        self.tree.setObjectName("generatedFilesTree")
        self.tree.setColumnCount(len(HEADERS))
        self.tree.setHeaderLabels(HEADERS)
        self.tree.setColumnWidth(0, 300)
        self.tree.setAlternatingRowColors(False)
        layout.addWidget(self.tree, 1)

        self.summary = QLabel("")
        self.summary.setObjectName("mutedLabel")
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.refresh()

    def _colors(self) -> dict[str, str]:
        workflow = self.session.workflow
        if workflow is None:
            return {}
        return {
            node.id: NODE_COLORS.get(node.kind, "#CBD5E1") for node in workflow.nodes
        }

    def _stats(self) -> RunStats:
        colors = self._colors()
        if self.scope.currentData() == "history":
            directory = self.session.run_directory
            root = Path(directory).parent if directory else None
            runs = load_runs(root) if root else []
            if not runs:
                return collect_stats(self.session.run_events, colors)
            return merge_stats([collect_stats(events, colors) for events in runs])
        return collect_stats(self.session.run_events, colors)

    def refresh(self) -> None:
        stats = self._stats()
        self.tree.clear()
        if not stats.nodes:
            empty = QTreeWidgetItem(["No run data yet", "", "", "", "", ""])
            empty.setForeground(0, QColor("#94A3B8"))
            self.tree.addTopLevelItem(empty)
            self.summary.setText("")
            return
        for node in stats.nodes:
            self.tree.addTopLevelItem(self._node_item(node))
        parts = [f"Total node time: {format_seconds(stats.total_seconds)}"]
        if stats.tasks_total_seconds:
            parts.append(f"task time: {format_seconds(stats.tasks_total_seconds)}")
        if stats.run_count > 1:
            parts.append(f"runs included: {stats.run_count}")
        self.summary.setText(" · ".join(parts))

    def _node_item(self, node: NodeStat) -> QTreeWidgetItem:
        heading = QTreeWidgetItem(
            [
                node.title,
                str(node.runs),
                format_seconds(node.total_seconds),
                format_seconds(node.average_seconds),
                f"{node.total_tokens:,}".replace(",", " "),
                f"{node.context_percent:.1f}%" if node.context_window else "—",
            ]
        )
        color = QColor(node.color)
        font = heading.font(0)
        font.setBold(True)
        heading.setFont(0, font)
        heading.setForeground(0, color)
        for column in range(1, len(HEADERS)):
            heading.setForeground(column, QColor("#E5E7EB"))
        if node.failures:
            heading.setToolTip(0, f"Errors: {node.failures}")
        for index, seconds in enumerate(node.attempts, start=1):
            attempt = QTreeWidgetItem(
                [f"Attempt {index}", "", format_seconds(seconds), "", "", ""]
            )
            attempt.setForeground(0, QColor("#E5E7EB"))
            attempt.setForeground(2, QColor("#94A3B8"))
            heading.addChild(attempt)
        heading.setExpanded(True)
        return heading
```

- [ ] **Step 4: Add a Stats button to the toolbar**

In `flowai/ui/main_window.py`, import the dialog with `from .stats_dialog import StatsDialog`.

In `_build_toolbar`, add the following after the `files_action` block.

```python
        self.stats_action = QAction("Stats", self)
        self.stats_action.setEnabled(False)
        self.stats_action.triggered.connect(self.show_run_stats)
        toolbar.addAction(self.stats_action)
        self.stats_button = toolbar.widgetForAction(self.stats_action)
        if self.stats_button is not None:
            self.stats_button.setObjectName("statsButton")
```

Add a method next to `show_generated_files`.

```python
    def show_run_stats(self) -> None:
        session = self.current_workspace
        if session is None:
            return
        dialog = StatsDialog(session, self)
        dialog.exec()
```

In `_update_workspace_actions`, enable `stats_action` alongside `files_action` when the session has run events.

- [ ] **Step 5: Style the button**

In `flowai/ui/theme.py`, add the following after the `QToolButton#filesButton` block.

```css
QToolButton#statsButton {
    background: #312E81;
    border-color: #6366F1;
    color: #E0E7FF;
    font-weight: 600;
}
QToolButton#statsButton:hover { background: #4338CA; color: #FFFFFF; }
QToolButton#statsButton:disabled {
    background: #374151;
    border-color: #4B5563;
    color: #9CA3AF;
}
```

- [ ] **Step 6: Run the tests**

Run: `.venv\Scripts\python -m pytest tests/ -q`
Expected: PASS.

- [ ] **Step 7: Documentation**

In `README.md`, add the following after the paragraph about **Files**.

```markdown
The adjacent **Stats** button shows how often each block ran, how long
each attempt took, the total and average times, token usage and the
percentage of the model's context window used. Use the selector at the
top to switch between the current run and all saved runs for this Flow.
```

- [ ] **Step 8: Commit**

```bash
git add flowai/ui/stats_dialog.py flowai/ui/main_window.py flowai/ui/theme.py tests/test_workspaces_ui.py README.md
git commit -m "feat: show durations, token usage and run history in Stats"
```

---

### Task 7: Change 10 — Open Results on return to a completed Flow

**Files**
- Create: `flowai/ui/results_dialog.py`
- Modify: `flowai/ui/main_window.py:1922-1987` (`select_workspace`)
- Test with `tests/test_workspaces_ui.py`.

**Interfaces**
- Use `WorkspaceSession.unread_result` (set by `_run_completed` when a Flow finishes in a background workspace), `WorkspaceSession.generated_file_groups`, `WorkspaceSession.checkpoint` and `WorkspaceSession.task_states`.
- Provide `ResultsDialog(session, parent)` with attribute `files: QTreeWidget` and method `result_paths() -> list[str]`. Add `MainWindow.show_run_results() -> None`.

**When to display results.** In `select_workspace`, save `session.unread_result` before clearing it to `False`. If it was `True` and `run_state` is in `{"completed", "completed_with_failures", "failed"}`, use `QTimer.singleShot(0, ...)` to open the dialog after the canvas repaints.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_workspaces_ui.py`.

```python
def test_results_dialog_shows_final_files_only() -> None:
    application()
    session = WorkspaceSession(display_name="Test")
    session.generated_file_groups = [
        {
            "node_id": "n1",
            "node_title": "Task Executor",
            "iteration": 1,
            "color": "#7C3AED",
            "intermediate": ["C:/tmp/step.png"],
            "result": ["C:/tmp/final.md"],
        }
    ]
    dialog = ResultsDialog(session)
    assert dialog.result_paths() == ["C:/tmp/final.md"]
    dialog.deleteLater()
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_workspaces_ui.py::test_results_dialog_shows_final_files_only -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'flowai.ui.results_dialog'`.

- [ ] **Step 3: Create `flowai/ui/results_dialog.py`**

```python
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..workspaces import WorkspaceSession

IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"})
THUMBNAIL_HEIGHT = 46


class ResultsDialog(QDialog):
    """Summarize a completed Flow and the locations of its outputs."""

    def __init__(
        self, session: WorkspaceSession, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.session = session
        self.setWindowTitle(f"Results — {session.display_name}")
        self.setMinimumSize(760, 520)

        layout = QVBoxLayout(self)
        layout.addWidget(self._headline())

        self.files = QTreeWidget()
        self.files.setObjectName("generatedFilesTree")
        self.files.setColumnCount(2)
        self.files.setHeaderLabels(["File", "Full path"])
        self.files.setColumnWidth(0, 300)
        self.files.setAlternatingRowColors(False)
        self.files.setIconSize(self.files.iconSize().expandedTo(
            self.files.iconSize().scaled(THUMBNAIL_HEIGHT, THUMBNAIL_HEIGHT,
                                         Qt.AspectRatioMode.KeepAspectRatio)
        ))
        layout.addWidget(self.files, 1)

        self.all_files_button = QPushButton("All files from this run")
        self.stats_button = QPushButton("Statistics")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.addButton(
            self.all_files_button, QDialogButtonBox.ButtonRole.ActionRole
        )
        buttons.addButton(self.stats_button, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self._fill()

    def _headline(self) -> QLabel:
        tasks = [
            state
            for states in self.session.task_states.values()
            for state in states
        ]
        done = sum(1 for item in tasks if item.get("status") == "completed")
        failed = sum(1 for item in tasks if item.get("status") == "failed")
        seconds = sum(float(item.get("seconds", 0.0) or 0.0) for item in tasks)
        parts = [f"Flow “{self.session.display_name}” completed"]
        if tasks:
            parts.append(f"completed {done}/{len(tasks)}")
            if failed:
                parts.append(f"failed {failed}")
            parts.append(f"task time {seconds:.1f} s")
        label = QLabel(" · ".join(parts))
        label.setObjectName("sectionTitle")
        label.setWordWrap(True)
        return label

    def result_paths(self) -> list[str]:
        paths: list[str] = []
        for group in self.session.generated_file_groups:
            for raw in group.get("result", []):
                text = str(raw)
                if text and text not in paths:
                    paths.append(text)
        return paths

    def _fill(self) -> None:
        self.files.clear()
        paths = self.result_paths()
        if not paths:
            empty = QTreeWidgetItem(["No final files", ""])
            empty.setForeground(0, QColor("#94A3B8"))
            self.files.addTopLevelItem(empty)
            return
        for raw in paths:
            path = Path(raw)
            item = QTreeWidgetItem([path.name or raw, raw])
            item.setData(0, Qt.ItemDataRole.UserRole, raw)
            item.setForeground(0, QColor("#E5E7EB"))
            item.setForeground(1, QColor("#94A3B8"))
            if path.suffix.casefold() in IMAGE_SUFFIXES and path.is_file():
                pixmap = QPixmap(str(path))
                if not pixmap.isNull():
                    item.setIcon(
                        0,
                        pixmap.scaledToHeight(
                            THUMBNAIL_HEIGHT, Qt.TransformationMode.SmoothTransformation
                        ),
                    )
            self.files.addTopLevelItem(item)
```

- [ ] **Step 4: Open the dialog when switching workspaces**

In `flowai/ui/main_window.py`, add `from .results_dialog import ResultsDialog`.

In `select_workspace`, replace `session.unread_result = False` with the following.

```python
        had_unread_result = session.unread_result
        session.unread_result = False
```

At the end of the method, add this alongside `_show_pending_intervention`.

```python
        if had_unread_result and session.run_state in {
            "completed",
            "completed_with_failures",
            "failed",
        }:
            QTimer.singleShot(0, self.show_run_results)
```

Add the following method.

```python
    def show_run_results(self) -> None:
        session = self.current_workspace
        if session is None:
            return
        dialog = ResultsDialog(session, self)
        dialog.all_files_button.clicked.connect(dialog.accept)
        dialog.all_files_button.clicked.connect(self.show_generated_files)
        dialog.stats_button.clicked.connect(dialog.accept)
        dialog.stats_button.clicked.connect(self.show_run_stats)
        dialog.exec()
```

- [ ] **Step 5: Test automatic display**

In `tests/test_workspaces_ui.py`, verify that the flag is read before it is cleared.

```python
def test_switching_to_finished_workspace_requests_results(monkeypatch) -> None:
    application()
    window = MainWindow()
    session = window.current_workspace
    assert session is not None
    session.run_state = "completed"
    session.unread_result = True
    shown: list[str] = []
    monkeypatch.setattr(
        MainWindow, "show_run_results", lambda self: shown.append("shown")
    )
    window.select_workspace(session.id)
    QApplication.processEvents()
    assert shown == ["shown"]
    window.close()
```

- [ ] **Step 6: Run the tests and linter**

Run: `.venv\Scripts\python -m pytest tests/ -q`
Expected: PASS.
Run: `.venv\Scripts\python -m ruff check flowai tests`
Expected: `All checks passed!`

- [ ] **Step 7: Commit**

```bash
git add flowai/ui/results_dialog.py flowai/ui/main_window.py tests/test_workspaces_ui.py
git commit -m "feat: show Results when returning to a completed Flow"
```

---

# PHASE 2 — Change 1. Give each task its own attempt limit

### Task 8: Model — A third Result port, an attempt limit and a failed state

**Files**
- Modify `flowai/models.py:47-49` (`RESULT_PORTS`), `flowai/models.py:167-173` (`result` settings) and `flowai/models.py` (`validate` and `result_port_limit`).
- Modify: `flowai/ui/canvas.py:47-53` (`PORT_COLORS`)
- Test with `tests/test_core.py`.

**Interfaces**
- Set `RESULT_PORTS = ("true", "false", "exhausted")` and add `task_attempt_limit: int = 2` to the `result` configuration. `Workflow.exhausted_target(node_id: str) -> FlowNode | None` returns the Tasks Manager connected to the yellow port, or `None`.
- Use the existing `normalize_managed_tasks`.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_core.py`.

```python
def test_result_has_exhausted_port_and_attempt_limit() -> None:
    result = FlowNode.create("result")
    assert result.config["task_attempt_limit"] == 2
    workflow = Workflow(nodes=[result])
    assert workflow.ports_of(result.id) == ("true", "false", "exhausted")


def test_exhausted_edge_must_target_tasks_manager() -> None:
    workflow = Workflow()
    result = FlowNode.create("result")
    executor = FlowNode.create("executor")
    workflow.nodes = [result, executor]
    workflow.edges = [FlowEdge.create(result.id, executor.id, "exhausted")]
    errors = workflow.validate()
    assert any("EXHAUSTED" in error for error in errors)


def test_exhausted_target_returns_manager() -> None:
    workflow = Workflow()
    result = FlowNode.create("result")
    manager = FlowNode.create("tasks_manager")
    workflow.nodes = [result, manager]
    workflow.edges = [FlowEdge.create(result.id, manager.id, "exhausted")]
    assert workflow.exhausted_target(result.id) is manager
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `.venv\Scripts\python -m pytest tests/test_core.py -k exhausted -q`
Expected: FAIL — `KeyError: 'task_attempt_limit'`.

- [ ] **Step 3: Extend the model**

Update `flowai/models.py` as follows.

```python
RESULT_PORTS = ("true", "false", "exhausted")
```

Update the `"result"` block in `_default_config`.

```python
        "result": {
            "template": "{{work}}",
            "save_path": "",
            "true_limit": 1,
            "false_limit": 3,
            "task_attempt_limit": 2,
            "wait_for_confirmation": False,
        },
```

Add this at the start of `result_port_limit`.

```python
        if node.kind == "result" and port == "exhausted":
            # The yellow output handles exhausted limits and has no limit of its own.
            return 10**6
```

Add this method to `Workflow`.

```python
    def exhausted_target(self, node_id: str) -> FlowNode | None:
        """Tasks Manager connected to the yellow Result output, if any."""
        for edge in self.outgoing(node_id, "exhausted"):
            target = self.find(edge.target)
            if target is not None and target.kind == "tasks_manager":
                return target
        return None
```

In `validate`, add the following after the edge validation loop.

```python
        for edge in self.edges:
            if edge.source_port != "exhausted":
                continue
            target = self.find(edge.target)
            if target is None or target.kind != "tasks_manager":
                errors.append(
                    "EXHAUSTED can connect only to a Tasks Manager node"
                )
```

- [ ] **Step 4: Color the port yellow**

Update `flowai/ui/canvas.py` as follows.

```python
PORT_COLORS = {
    DEFAULT_PORT: "#A78BFA",
    "true": "#22C55E",
    "false": "#EF4444",
    "exhausted": "#EAB308",
    "next": "#3B82F6",
    "done": "#22C55E",
}
```

- [ ] **Step 5: Run the tests**

Run: `.venv\Scripts\python -m pytest tests/test_core.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add flowai/models.py flowai/ui/canvas.py tests/test_core.py
git commit -m "feat: add an EXHAUSTED output to Result and limit attempts per task"
```

---

### Task 9: Engine — Count attempts per task and route through the yellow port

**Files**
- Modify: `flowai/engine.py:636-726` (`_execute_tasks_manager`), `flowai/engine.py:726-860` (`_execute_result`)
- Modify `flowai/engine.py:93-150` to add a dictionary to `RunCheckpoint`.
- Test with `tests/test_core.py`.

**Interfaces**
- Add `RunCheckpoint.task_attempts: dict[str, int]` keyed by `f"{result_node_id}:{task_id}"`. Add the `"failed_task_ids"` list to `task_progress[manager_id]`. In the Result node's `NodeResult.data`, include `"task_outcome": "failed"` and `"failed_task_id"`.
- Use `Workflow.exhausted_target` and `RunCheckpoint.task_progress`.

**Important detail.** `_execute_tasks_manager` currently adds the active task to `completed_task_ids` on every visit. Exclude failed tasks to avoid marking them with a check.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_core.py`.

```python
def test_task_exhausts_own_attempt_budget(tmp_path: Path) -> None:
    """Route a second failure of the same task to EXHAUSTED without a dialog."""
    pipeline = Pipeline(tmp_path, with_tasks_manager=True)
    pipeline.result.config["task_attempt_limit"] = 2
    pipeline.result.config["false_limit"] = 99
    pipeline.workflow.edges.append(
        FlowEdge.create(pipeline.result.id, pipeline.manager.id, "exhausted")
    )

    def always_reject(call: dict[str, Any]) -> str:
        if "reviewer-model" == call["model"]:
            return json.dumps(
                {"verdict": False, "score": 1, "reason": "no", "must_fix": ["fix"]}
            )
        return "work"

    codex_adapter.FAKE_RESPONDER = always_reject
    runner = WorkflowRunner(pipeline.workflow)
    checkpoint = runner.run()

    progress = checkpoint.task_progress[pipeline.manager.id]
    assert progress["failed_task_ids"], "The task should have been marked as failed"
    assert checkpoint.task_attempts[
        f"{pipeline.result.id}:{progress['failed_task_ids'][0]}"
    ] == 2
```

Extend `Pipeline` in the same file with a `with_tasks_manager` flag. Add a `tasks_manager` node with two tasks, the edges `manager --next--> executor` and `result --true--> manager`, and make the manager the entry point.

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_core.py::test_task_exhausts_own_attempt_budget -q`
Expected: FAIL — `AttributeError: 'RunCheckpoint' object has no attribute 'task_attempts'`.

- [ ] **Step 3: Add the counter to the checkpoint**

In `flowai/engine.py`, add a field to `RunCheckpoint` and include it in serialization.

```python
    task_attempts: dict[str, int] = field(default_factory=dict)
```

In `to_dict` add `"task_attempts": dict(self.task_attempts),`.
In `from_dict` add `task_attempts=dict(raw.get("task_attempts") or {}),`.

- [ ] **Step 4: Count attempts in `_execute_result`**

In `flowai/engine.py`, identify the active task in `_execute_result` after `port = "true" if verdict else "false"`.

```python
        with self._control_lock:
            manager = self.workflow.exhausted_target(node.id)
        active_task_id = ""
        if manager is not None:
            progress = self.checkpoint.task_progress.get(manager.id, {})
            active_task_id = str(progress.get("active_task_id", ""))
```

Check the task's remaining attempts after processing user decisions (`add_attempts` or `force_branch`) and **before** testing the global limit.

```python
        failed_task_id = ""
        if port == "false" and manager is not None and active_task_id and not forced:
            attempt_key = f"{node.id}:{active_task_id}"
            used_attempts = self.checkpoint.task_attempts.get(attempt_key, 0) + 1
            self.checkpoint.task_attempts[attempt_key] = used_attempts
            with self._control_lock:
                attempt_limit = max(1, int(node.config.get("task_attempt_limit", 2)))
            if used_attempts >= attempt_limit:
                port = "exhausted"
                failed_task_id = active_task_id
                progress = self.checkpoint.task_progress.setdefault(
                    manager.id,
                    {"active_task_id": "", "completed_task_ids": []},
                )
                failed_ids = progress.setdefault("failed_task_ids", [])
                if active_task_id not in failed_ids:
                    failed_ids.append(active_task_id)
                self._emit(
                    "task_exhausted",
                    node=node,
                    message=(
                        f"The task used all {attempt_limit} attempts. "
                        "Moving to the next task"
                    ),
                    task_id=active_task_id,
                    attempts=used_attempts,
                )
```

Guard the global limit check (`if not forced and used + 1 > limit:`) so it skips the yellow port.

```python
        key = f"{node.id}:{port}"
        used = self.checkpoint.port_counts.get(key, 0)
        with self._control_lock:
            configured_limit = self.workflow.result_port_limit(node, port)
        limit = configured_limit + self.checkpoint.limit_grants.get(key, 0)
        if port != "exhausted" and not forced and used + 1 > limit:
            raise InterventionRequired(...)   # Keep the existing block.
```

Include the following in the final `data` dictionary.

```python
        if failed_task_id:
            data["task_outcome"] = "failed"
            data["failed_task_id"] = failed_task_id
```

Extend the text branch as follows.

```python
        if port == "true":
            ...
        elif port == "exhausted":
            text = reason or "The task reached its attempt limit"
        else:
            text = reason or "Result returned for revision"
```

- [ ] **Step 5: Keep failed tasks out of the completed list**

In `flowai/engine.py`, replace the start of `_execute_tasks_manager`.

```python
        progress = self.checkpoint.task_progress.setdefault(
            node.id,
            {"active_task_id": "", "completed_task_ids": [], "failed_task_ids": []},
        )
        failed = [
            str(task_id)
            for task_id in progress.get("failed_task_ids", [])
            if str(task_id) in valid_ids
        ]
        completed = [
            str(task_id)
            for task_id in progress.get("completed_task_ids", [])
            if str(task_id) in valid_ids and str(task_id) not in failed
        ]
        active_id = str(progress.get("active_task_id", ""))
        if active_id in valid_ids and active_id not in completed and active_id not in failed:
            completed.append(active_id)
```

When selecting the next task, skip both completed and failed tasks.

```python
        finished = set(completed) | set(failed)
        active_task: dict[str, Any] | None = next(
            (task for task in tasks if str(task["id"]) not in finished),
            None,
        )
```

Store `progress["failed_task_ids"] = failed` alongside the existing progress entries.

Determine the status in `states` as follows.

```python
            status = (
                "failed"
                if task_id in failed
                else "completed"
                if task_id in completed
                else "running"
                if task_id == active_id
                else "pending"
            )
```

Add `failed_count=len(failed)` to the `tasks_progress` event and both `data` dictionaries.

- [ ] **Step 6: Run the test and confirm it passes**

Run: `.venv\Scripts\python -m pytest tests/test_core.py::test_task_exhausts_own_attempt_budget -q`
Expected: PASS.

- [ ] **Step 7: Test fallback behavior without a yellow edge**

Add the following to `tests/test_core.py`.

```python
def test_without_exhausted_edge_old_dialog_still_fires(tmp_path: Path) -> None:
    pipeline = Pipeline(tmp_path, with_tasks_manager=True)
    pipeline.result.config["task_attempt_limit"] = 1
    pipeline.result.config["false_limit"] = 1

    codex_adapter.FAKE_RESPONDER = lambda call: (
        json.dumps({"verdict": False, "score": 1, "reason": "no", "must_fix": []})
        if call["model"] == "reviewer-model"
        else "work"
    )
    runner = WorkflowRunner(pipeline.workflow)
    checkpoint = runner.run()
    waiting = [
        item
        for item in checkpoint.outputs.values()
        if item.get("status") == "waiting"
    ]
    assert waiting, "Without the yellow edge, the original limit dialog should open"
```

- [ ] **Step 8: Run all tests and the linter**

Run: `.venv\Scripts\python -m pytest tests/ -q`
Expected: PASS.
Run: `.venv\Scripts\python -m ruff check flowai tests`
Expected: `All checks passed!`

- [ ] **Step 9: Commit**

```bash
git add flowai/engine.py tests/test_core.py
git commit -m "feat: track per-task attempts and route exhausted tasks to EXHAUSTED"
```

---

### Task 10: Canvas and Inspector — Failure marker, yellow port and attempt limit

**Files**
- Modify: `flowai/ui/canvas.py:363-399` (`_layout_ports`, `refresh_port_labels`), `502-553` (`_paint_tasks`)
- Modify: `flowai/ui/inspector.py:66-71`, `505-515`, `547-549`, `576-578`, `702-705`, `786-789`, `840-845`
- Modify `flowai/ui/main_window.py` so `_handle_run_event` handles `task_exhausted`.
- Test with `tests/test_workspaces_ui.py`.

**Interfaces**
- Use `PORT_COLORS["exhausted"]`, the `"failed"` task state and the `task_attempt_limit` setting.
- Add `Inspector.task_attempt_limit: NoWheelSpinBox`.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_workspaces_ui.py`.

```python
def test_result_node_has_three_ports_and_attempt_field() -> None:
    application()
    scene = FlowScene()
    workflow = Workflow(name="Test")
    result = FlowNode.create("result")
    workflow.nodes = [result]
    scene.set_workflow(workflow)
    item = scene.node_items[result.id]
    assert set(item.output_ports) == {"true", "false", "exhausted"}

    inspector = Inspector()
    inspector.set_workflow(workflow)
    inspector.show_node(result)
    assert inspector.task_attempt_limit.value() == 2
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_workspaces_ui.py::test_result_node_has_three_ports_and_attempt_field -q`
The test should fail because the ports differ.

- [ ] **Step 3: Lay out three ports**

In `flowai/ui/canvas.py`, replace the `result` branch of `_layout_ports`.

```python
        elif self.model.kind == "result":
            for index, name in enumerate(("true", "false", "exhausted"), start=1):
                port = self.output_ports.get(name)
                if port is not None:
                    port.setPos(self.node_width, self.node_height * index / 4)
```

In `refresh_port_labels`, keep the `for name in ("true", "false"):` loop. The yellow port has no counter. Add the following after the loop.

```python
        exhausted = self.output_ports.get("exhausted")
        if exhausted is not None:
            limit = int(self.model.config.get("task_attempt_limit", 2))
            exhausted.set_label(f"EXHAUSTED {limit}")
```

In `_minimum_height`, raise the minimum height for `result` nodes from `max(150.0, ...)` to `max(170.0, ...)` to keep the three ports apart.

- [ ] **Step 4: Mark failed tasks with a red cross**

In `flowai/ui/canvas.py`, add a branch before `else` in the status checks in `_paint_tasks`.

```python
            elif status == "failed":
                painter.setPen(QPen(QColor("#EF4444"), 2.4))
                painter.drawLine(QPointF(14, y + 4), QPointF(24, y + 13))
                painter.drawLine(QPointF(24, y + 4), QPointF(14, y + 13))
```

Tint the title text red for failed tasks as well.

```python
            if status == "running":
                painter.setPen(QColor("#E5E7EB"))
            elif status == "failed":
                painter.setPen(QColor("#FCA5A5"))
            else:
                painter.setPen(QColor("#CBD5E1"))
```

Include failures in the footer.

```python
        failed = sum(1 for task in self.task_states if task.get("status") == "failed")
        summary = f"Completed {completed}/{len(self.task_states)}"
        if failed:
            summary += f" · failed {failed}"
```

- [ ] **Step 5: Add the limit field to the Inspector**

Update `flowai/ui/inspector.py` as follows.
- Add `"task_attempt_limit"` to the allowed fields for `"result"` (lines 66–71).
- Create the widget after `self.false_limit`.

```python
        self.task_attempt_limit = NoWheelSpinBox()
        self.task_attempt_limit.setRange(1, 99)
        self.task_attempt_limit.setToolTip(
            "How many times a Tasks Manager task can be sent back for revision "
            "before the yellow EXHAUSTED output fires"
        )
        self.node_form.addRow("Attempts per task", self.task_attempt_limit)
```

- Add `"task_attempt_limit": self.task_attempt_limit` to the field map.
- Connect the signal with `self.task_attempt_limit.valueChanged.connect(self._save_node)`.
- Enable the widget alongside the other Result fields using `self.task_attempt_limit.setEnabled(True)`.
- Load the value with `self.task_attempt_limit.setValue(int(node.config.get("task_attempt_limit", 2)))`.
- Save the value with `node.config["task_attempt_limit"] = self.task_attempt_limit.value()`.

- [ ] **Step 6: Log the event**

In `flowai/ui/main_window.py`, add a branch in `_handle_run_event` before `elif message:`.

```python
        elif event_type == "task_exhausted":
            self._append_session_log(session, f"{prefix}: ✖ {message}", color=color)
```

- [ ] **Step 7: Run the tests and linter**

Run: `.venv\Scripts\python -m pytest tests/ -q`
Expected: PASS.
Run: `.venv\Scripts\python -m ruff check flowai tests`
Expected: `All checks passed!`

- [ ] **Step 8: Commit**

```bash
git add flowai/ui/canvas.py flowai/ui/inspector.py flowai/ui/main_window.py tests/test_workspaces_ui.py
git commit -m "feat: show a yellow EXHAUSTED port, failure marks and an attempt limit field"
```

---

### Task 11: Summarize runs with failed tasks

**Files**
- Modify: `flowai/workspaces.py` (`status_text`)
- Modify: `flowai/ui/main_window.py:1675-1723` (`_run_completed`)
- Modify `flowai/work_review.py` to record failed tasks in the protocol.
- Test with `tests/test_workspaces_ui.py` and `tests/test_core.py`.

**Interfaces**
- Add `"completed_with_failures"` as a `run_state` value and display `"Completed with failures"` in `status_text`.
- Read `session.task_states`, which already includes `failed` states.

- [ ] **Step 1: Write a failing test**

```python
def test_run_with_failed_tasks_reports_partial_success() -> None:
    application()
    window = MainWindow()
    session = window.current_workspace
    assert session is not None
    session.task_states = {
        "n1": [
            {"id": "t1", "title": "First", "status": "completed", "seconds": 1.0},
            {"id": "t2", "title": "Second", "status": "failed", "seconds": 2.0},
        ]
    }
    window._run_completed(session.id, None)
    assert session.run_state == "completed_with_failures"
    assert session.status_text == "Completed with failures"
    window.close()
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_workspaces_ui.py::test_run_with_failed_tasks_reports_partial_success -q`
Expected: FAIL — `assert 'completed' == 'completed_with_failures'`.

- [ ] **Step 3: Add the status**

In `flowai/workspaces.py`, add this before the `completed` check in `status_text`.

```python
        if self.run_state == "completed_with_failures":
            return "Completed with failures"
```

In `flowai/ui/main_window.py`, update the success branch of `_run_completed`.

```python
        else:
            failed_tasks = [
                state
                for states in session.task_states.values()
                for state in states
                if state.get("status") == "failed"
            ]
            if failed_tasks:
                session.run_state = "completed_with_failures"
                status = "completed_with_failures"
                message = f"■ Completed with {len(failed_tasks)} failed tasks"
            else:
                session.run_state = "completed"
                status, message = "success", "■ Run completed"
            session.unread_result = session.id != self.current_workspace_id
```

Extend the notification condition to `if status in {"success", "failed", "completed_with_failures"}:`.

- [ ] **Step 4: Record failures in the Work Reviewer protocol**

In `flowai/work_review.py`, include a task summary when `finish` closes the protocol. Add an optional argument alongside the run status.

```python
    def finish(self, status: str, failed_tasks: list[str] | None = None) -> None:
```

When the list is nonempty, append the following to the protocol.

```markdown
## Failed tasks

- <task title> — attempt limit reached
```

In `flowai/engine.py`, collect failed task titles from `self.checkpoint.task_progress` and pass them to `self.protocol.finish(status)`.

- [ ] **Step 5: Run the tests and linter**

Run: `.venv\Scripts\python -m pytest tests/ -q`
Expected: PASS.
Run: `.venv\Scripts\python -m ruff check flowai tests`
Expected: `All checks passed!`

- [ ] **Step 6: Documentation**

Document the new output in `README.md` and `FLOWAI_NODE_GUIDE.md`.

```markdown
The **Result** block has a third output, **EXHAUSTED** (yellow). It fires when
a Tasks Manager task reaches its attempt limit. The default for “Attempts per
task” is 2. A red cross marks the failed task. The Flow moves straight to the
next task without opening a dialog and ends with the status “Completed
with failures.” If the yellow port is disconnected, the Flow still pauses
and asks whether to add attempts.
```

- [ ] **Step 7: Commit**

```bash
git add flowai/workspaces.py flowai/ui/main_window.py flowai/work_review.py flowai/engine.py README.md FLOWAI_NODE_GUIDE.md tests/
git commit -m "feat: report completed runs with failures and log failed tasks"
```

---

# PHASE 3 — Modernize the interface

**Why now.** Phases 4 and 5 add seven chat and AI windows. Defining styles first avoids styling them twice. The phase 1 dialogs (Stats, Results and Files) inherit theme changes through their object names.

**Issues identified during code review**
- All eight windows show a light system title bar above a dark interface.
- Two places define font size, `app.setFont(QFont("Segoe UI", 10))` in `flowai/app.py:31` and `font-size: 13px` in `flowai/ui/theme.py`.
- Local `setStyleSheet` calls bypass the theme in `main_window.py:1018`, `main_window.py:1033`, `workspace_sidebar.py:118`, `workspace_sidebar.py:157`, `workspace_sidebar.py:193`, `attachments.py:34` and `inspector.py:936-939`.
- The flat palette lacks visual hierarchy. Radii vary between 3, 4, 5, 6, 7 and 18 without a pattern. Borders have high contrast (`#344259` on `#1F2937`).
- `_blink_timer` switches abruptly every 550 ms. `_running_timer` repaints at 10 fps, making the pulse jerky. Qt QSS lacks `transition`, and the app has no smooth transitions.

**Design decisions.** Keep native title bars and use DWM for dark mode. Define shared tokens and bundle Inter and JetBrains Mono. Keep the dark blue base, add layered surfaces, radii of 8/12/16, shadows and focus rings. Use animation for interaction feedback and on the canvas.

**Assumption.** Bundle a small set of Lucide-style SVG icons (MIT) in `flowai/ui/assets/icons/`. Render with `QtSvg` and tint them using the palette. Bundling icons alongside fonts supports the three button levels.

---

### Task 12: Dark title bars and bundled fonts

**Files**
- Create: `flowai/ui/platform.py`
- Create: `flowai/ui/assets/fonts/` — `Inter-Regular.ttf`, `Inter-Medium.ttf`, `Inter-SemiBold.ttf`, `Inter-Bold.ttf`, `JetBrainsMono-Regular.ttf`
- Create: `flowai/ui/typography.py`
- Modify: `flowai/app.py:22-34`
- Modify: `pyproject.toml` (package-data)
- Test with `tests/test_theme_ui.py`.

**Interfaces**
- This task provides the following interfaces.
  - `flowai/ui/platform.py::apply_dark_titlebar(widget: QWidget) -> bool` sets the dark title bar on one window and returns `True` on success.
  - `flowai/ui/platform.py::DarkTitleBarFilter(QObject)` is an application-wide event filter for new top-level windows. Install it with `install_dark_titlebar(app: QApplication) -> DarkTitleBarFilter`.
  - `flowai/ui/typography.py::load_fonts() -> tuple[str, str]` returns `(ui_family, mono_family)` and falls back to `("Segoe UI", "Consolas")` if the TTF files are missing.
- This task has no dependencies on earlier tasks.

- [ ] **Step 1: Add fonts to the repository**

Get Inter (github.com/rsms/inter, OFL) and JetBrains Mono (github.com/JetBrains/JetBrainsMono, OFL). Store the static `.ttf` files in `flowai/ui/assets/fonts/` using the names above. Include both OFL licenses in `flowai/ui/assets/fonts/LICENSE.txt`.

- [ ] **Step 2: Write a failing test**

Create `tests/test_theme_ui.py` with these tests.

```python
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QWidget

from flowai.ui.platform import apply_dark_titlebar
from flowai.ui.typography import load_fonts


def application() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_fonts_load_and_report_families() -> None:
    application()
    ui_family, mono_family = load_fonts()
    assert ui_family in {"Inter", "Segoe UI"}
    assert mono_family in {"JetBrains Mono", "Consolas"}


def test_apply_dark_titlebar_never_raises() -> None:
    application()
    widget = QWidget()
    widget.show()
    assert apply_dark_titlebar(widget) in {True, False}
    widget.close()
```

- [ ] **Step 3: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_theme_ui.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'flowai.ui.platform'`.

- [ ] **Step 4: Create `flowai/ui/platform.py`**

```python
from __future__ import annotations

import ctypes
import logging
import sys
from ctypes import wintypes

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QApplication, QWidget

LOGGER = logging.getLogger(__name__)

# Use attribute 20 on Windows 10 1903+ and 19 on early 1809–1903 builds.
DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_USE_IMMERSIVE_DARK_MODE_LEGACY = 19


def apply_dark_titlebar(widget: QWidget) -> bool:
    """Enable a dark native title bar. Do nothing outside Windows."""
    if sys.platform != "win32":
        return False
    try:
        handle = wintypes.HWND(int(widget.winId()))
    except (RuntimeError, TypeError, ValueError):
        return False
    value = ctypes.c_int(1)
    applied = False
    for attribute in (
        DWMWA_USE_IMMERSIVE_DARK_MODE,
        DWMWA_USE_IMMERSIVE_DARK_MODE_LEGACY,
    ):
        try:
            status = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                handle,
                ctypes.c_int(attribute),
                ctypes.byref(value),
                ctypes.sizeof(value),
            )
        except (AttributeError, OSError):
            LOGGER.debug("DwmSetWindowAttribute is unavailable", exc_info=True)
            return False
        if status == 0:
            applied = True
            break
    return applied


class DarkTitleBarFilter(QObject):
    """Apply the dark title bar when each top-level window first appears."""

    def __init__(self) -> None:
        super().__init__()
        self._done: set[int] = set()

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if event.type() == QEvent.Type.Show and isinstance(watched, QWidget):
            if watched.isWindow():
                key = id(watched)
                if key not in self._done:
                    self._done.add(key)
                    apply_dark_titlebar(watched)
        return super().eventFilter(watched, event)


def install_dark_titlebar(app: QApplication) -> DarkTitleBarFilter:
    dark_filter = DarkTitleBarFilter()
    app.installEventFilter(dark_filter)
    return dark_filter
```

**Implementation note.** On some Windows builds, DWM may delay repainting after `DwmSetWindowAttribute`. Call `apply_dark_titlebar` in `showEvent` **before the first paint** by filtering `QEvent.Show`. Avoid `hide()/show()`, which causes visible flicker.

- [ ] **Step 5: Create `flowai/ui/typography.py`**

```python
from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtGui import QFontDatabase

LOGGER = logging.getLogger(__name__)

FONTS_DIR = Path(__file__).parent / "assets" / "fonts"
UI_FALLBACK = "Segoe UI"
MONO_FALLBACK = "Consolas"


def _load_family(file_names: list[str]) -> str:
    families: list[str] = []
    for name in file_names:
        path = FONTS_DIR / name
        if not path.is_file():
            continue
        font_id = QFontDatabase.addApplicationFont(str(path))
        if font_id < 0:
            LOGGER.warning("Could not load font %s", path)
            continue
        families.extend(QFontDatabase.applicationFontFamilies(font_id))
    return families[0] if families else ""


def load_fonts() -> tuple[str, str]:
    """Load bundled fonts and return the UI and code font families."""
    ui_family = _load_family(
        [
            "Inter-Regular.ttf",
            "Inter-Medium.ttf",
            "Inter-SemiBold.ttf",
            "Inter-Bold.ttf",
        ]
    )
    mono_family = _load_family(["JetBrainsMono-Regular.ttf"])
    return ui_family or UI_FALLBACK, mono_family or MONO_FALLBACK
```

- [ ] **Step 6: Integrate the changes in `flowai/app.py`**

Replace the application setup block.

```python
    app = QApplication(sys.argv)
    app.setApplicationName("FlowAI")
    app.setOrganizationName("FlowAI")
    app.setStyle("Fusion")
    ui_family, mono_family = load_fonts()
    base_font = QFont(ui_family, 10)
    base_font.setHintingPreference(QFont.HintingPreference.PreferFullHinting)
    app.setFont(base_font)
    app.setStyleSheet(build_style(ui_family, mono_family))
    install_dark_titlebar(app)
```

Include these imports.

```python
from .ui.platform import install_dark_titlebar
from .ui.theme import build_style
from .ui.typography import load_fonts
```

The next task implements `build_style`. Add a temporary wrapper to `theme.py` to keep this step runnable. Use `def build_style(ui_family: str, mono_family: str) -> str: return APP_STYLE`.

- [ ] **Step 7: Package the assets**

In `pyproject.toml`, insert this after `[tool.setuptools.packages.find]`.

```toml
[tool.setuptools.package-data]
"flowai.ui" = ["assets/fonts/*.ttf", "assets/fonts/LICENSE.txt", "assets/icons/*.svg"]
```

- [ ] **Step 8: Run the tests**

Run: `.venv\Scripts\python -m pytest tests/test_theme_ui.py -q`
Both tests should pass.

- [ ] **Step 9: Check manually**

Launch `start-flowai.cmd` and open **File → New**, **Settings** and **Files**. Confirm the main window and each dialog have dark title bars.

- [ ] **Step 10: Commit**

```bash
git add flowai/ui/platform.py flowai/ui/typography.py flowai/ui/assets flowai/app.py flowai/ui/theme.py pyproject.toml tests/test_theme_ui.py
git commit -m "feat: enable dark native title bars and bundle Inter and JetBrains Mono"
```

---

### Task 13: Design tokens and a new theme

**Files**
- Create: `flowai/ui/design.py`
- Rewrite `flowai/ui/theme.py`.
- Modify: `flowai/ui/main_window.py:1018`, `1033`; `flowai/ui/workspace_sidebar.py:118`, `157`, `193`; `flowai/ui/attachments.py:34`; `flowai/ui/inspector.py:936-939`
- Test with `tests/test_theme_ui.py`.

**Interfaces**
- This task provides the following interfaces.
  - `flowai/ui/design.py::COLORS: dict[str, str]` defines `bg`, `surface`, `surface_raised`, `surface_sunken`, `border`, `border_strong`, `text`, `text_muted`, `text_dim`, `accent`, `accent_hover`, `accent_text`, `success`, `danger`, `warning` and `focus`.
  - `RADII: dict[str, int]` — `sm=8`, `md=12`, `lg=16`, `pill=999`.
  - `SPACE: dict[str, int]` — `xs=4`, `sm=8`, `md=12`, `lg=16`, `xl=24`.
  - `TYPE: dict[str, tuple[int, int]]` maps a name to `(size_px, weight)` with `caption=(11,500)`, `body=(13,400)`, `label=(13,600)`, `title=(15,600)` and `heading=(20,700)`.
  - `DURATION: dict[str, int]` — `fast=120`, `base=180`, `slow=260`.
  - `flowai/ui/theme.py::build_style(ui_family: str, mono_family: str) -> str`.
- Use `load_fonts` from task 12.

**Surface hierarchy.** Use `bg` for the darkest window background, `surface` for panels and dialogs, `surface_raised` for cards, pop-up menus and focused inputs, and `surface_sunken` for text fields and the log. Keep border brightness within 12% of the surface brightness and indicate focus with a separate ring.

- [ ] **Step 1: Write a failing test**

Add these tests to `tests/test_theme_ui.py`.

```python
from flowai.ui.design import COLORS, DURATION, RADII, TYPE
from flowai.ui.theme import build_style


def test_design_tokens_cover_required_keys() -> None:
    for key in ("bg", "surface", "surface_raised", "border", "text", "accent", "focus"):
        assert key in COLORS and COLORS[key].startswith("#")
    assert RADII["sm"] == 8 and RADII["md"] == 12 and RADII["lg"] == 16
    assert DURATION["fast"] < DURATION["base"] < DURATION["slow"]
    assert TYPE["body"][0] == 13


def test_build_style_uses_given_families_and_tokens() -> None:
    style = build_style("Inter", "JetBrains Mono")
    assert "Inter" in style
    assert "JetBrains Mono" in style
    assert COLORS["accent"] in style
    assert "border-radius: 12px" in style
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_theme_ui.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'flowai.ui.design'`.

- [ ] **Step 3: Create `flowai/ui/design.py`**

```python
from __future__ import annotations

# Retain the familiar dark blue base and violet accent.
# Distinguish surfaces by depth to give panels and controls a visual hierarchy.
COLORS: dict[str, str] = {
    "bg": "#0B1017",
    "surface": "#121A26",
    "surface_raised": "#18222F",
    "surface_sunken": "#080D14",
    "border": "#1F2B3A",
    "border_strong": "#2C3B4E",
    "text": "#EDF1F7",
    "text_muted": "#9AA9BD",
    "text_dim": "#64748B",
    "accent": "#6D4AFF",
    "accent_hover": "#8067FF",
    "accent_text": "#FFFFFF",
    "success": "#22C55E",
    "danger": "#EF4444",
    "warning": "#EAB308",
    "focus": "#8B7BFF",
}

RADII: dict[str, int] = {"sm": 8, "md": 12, "lg": 16, "pill": 999}

SPACE: dict[str, int] = {"xs": 4, "sm": 8, "md": 12, "lg": 16, "xl": 24}

# Name → (size in px, weight)
TYPE: dict[str, tuple[int, int]] = {
    "caption": (11, 500),
    "body": (13, 400),
    "label": (13, 600),
    "title": (15, 600),
    "heading": (20, 700),
}

DURATION: dict[str, int] = {"fast": 120, "base": 180, "slow": 260}

CONTROL_HEIGHT = 34
SHADOW_BLUR = 28
SHADOW_ALPHA = 110
```

- [ ] **Step 4: Rewrite `flowai/ui/theme.py`**

Replace the file with a function that builds QSS from tokens. Cover every existing `APP_STYLE` selector plus `QTreeWidget` and `QHeaderView` from task 2. Start with this structure.

```python
from __future__ import annotations

from .design import COLORS, CONTROL_HEIGHT, RADII, SPACE, TYPE


def build_style(ui_family: str = "Segoe UI", mono_family: str = "Consolas") -> str:
    c = COLORS
    return f"""
QMainWindow, QDialog, QWidget {{
    background: {c["bg"]};
    color: {c["text"]};
    font-family: "{ui_family}";
    font-size: {TYPE["body"][0]}px;
}}
QToolBar {{
    background: {c["surface"]};
    border: none;
    border-bottom: 1px solid {c["border"]};
    spacing: {SPACE["sm"]}px;
    padding: {SPACE["sm"]}px {SPACE["md"]}px;
}}
QLabel#sectionTitle {{
    color: {c["text"]};
    font-size: {TYPE["heading"][0]}px;
    font-weight: {TYPE["heading"][1]};
    padding: {SPACE["xs"]}px 0;
}}
QLabel#mutedLabel {{ color: {c["text_muted"]}; font-size: {TYPE["caption"][0]}px; }}
QLineEdit, QPlainTextEdit, QTextEdit, QTextBrowser, QComboBox, QSpinBox {{
    background: {c["surface_sunken"]};
    border: 1px solid {c["border"]};
    border-radius: {RADII["sm"]}px;
    color: {c["text"]};
    padding: {SPACE["sm"]}px;
    selection-background-color: {c["accent"]};
    min-height: {CONTROL_HEIGHT - 16}px;
}}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus,
QComboBox:focus, QSpinBox:focus {{
    border: 1px solid {c["focus"]};
    background: {c["surface_raised"]};
}}
QPlainTextEdit#promptEditor, QTextBrowser#logView, QPlainTextEdit#schemaEditor {{
    font-family: "{mono_family}";
    font-size: {TYPE["body"][0]}px;
}}
QListWidget, QTreeWidget, QTreeView {{
    background: {c["surface_sunken"]};
    alternate-background-color: {c["surface_sunken"]};
    border: 1px solid {c["border"]};
    border-radius: {RADII["md"]}px;
    color: {c["text"]};
}}
QListWidget::item {{ padding: {SPACE["sm"]}px; border-radius: {RADII["sm"]}px; }}
QListWidget::item:selected, QTreeWidget::item:selected {{
    background: {c["accent"]};
    color: {c["accent_text"]};
}}
QHeaderView::section {{
    background: {c["surface"]};
    color: {c["text"]};
    border: none;
    border-right: 1px solid {c["border"]};
    padding: {SPACE["sm"]}px;
    font-weight: {TYPE["label"][1]};
}}
QDockWidget {{ color: {c["text"]}; font-weight: {TYPE["label"][1]}; }}
QDockWidget::title {{
    background: {c["surface"]};
    padding: {SPACE["xs"]}px;
    border-bottom: 1px solid {c["border"]};
}}
QDockWidget::close-button {{
    background: {c["danger"]};
    border: none;
    border-radius: {RADII["sm"] // 2}px;
}}
QWidget#dockWidthHandle {{ background: {c["border_strong"]}; }}
QWidget#dockWidthHandle:hover {{ background: {c["focus"]}; }}
QMenu {{
    background: {c["surface_raised"]};
    color: {c["text"]};
    border: 1px solid {c["border"]};
    border-radius: {RADII["md"]}px;
    padding: {SPACE["xs"]}px;
}}
QMenu::item {{ padding: {SPACE["sm"]}px {SPACE["md"]}px; border-radius: {RADII["sm"]}px; }}
QMenu::item:selected {{ background: {c["accent"]}; color: {c["accent_text"]}; }}
QToolTip {{
    background: {c["surface_raised"]};
    color: {c["text"]};
    border: 1px solid {c["border_strong"]};
    border-radius: {RADII["sm"]}px;
    padding: {SPACE["xs"]}px {SPACE["sm"]}px;
}}
QProgressBar {{
    background: {c["surface_sunken"]};
    border: none;
    border-radius: {RADII["sm"] // 2}px;
    max-height: 4px;
}}
QProgressBar::chunk {{ background: {c["accent"]}; border-radius: {RADII["sm"] // 2}px; }}
QStatusBar {{
    background: {c["surface"]};
    color: {c["text_muted"]};
    border-top: 1px solid {c["border"]};
}}
QScrollArea {{ border: none; }}
QScrollBar:vertical {{
    background: transparent;
    width: 10px;
    margin: 0;
}}
QScrollBar::handle:vertical {{
    background: {c["border_strong"]};
    border-radius: 5px;
    min-height: 32px;
}}
QScrollBar::handle:vertical:hover {{ background: {c["text_dim"]}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QSplitter::handle {{ background: {c["border"]}; }}
"""


# Keep the old name until every import uses build_style.
APP_STYLE = build_style()
```

Leave button styles out of QSS. The custom class in task 14 paints them.

- [ ] **Step 5: Remove local `setStyleSheet` calls**

Replace local calls with theme selectors based on `objectName`.

| File and line | Change |
|---|---|
| `main_window.py:1018` (`node_list`) | Remove the call, use `self.node_list.setObjectName("paletteList")` and style the selector in the theme. |
| `main_window.py:1033` (palette buttons) | Remove the call and use `AnimatedButton` from task 14. |
| `workspace_sidebar.py:118` (`WorkspaceCard`) | Remove the call, apply `setObjectName("workspaceCard")` and style it in the theme. |
| `workspace_sidebar.py:157` (`status_icon`) | Use the dynamic property `setProperty("state", "running"/"idle"/...)` and selectors such as `QLabel#workspaceStatus[state="running"]`. |
| `workspace_sidebar.py:193` (`list_widget`) | Remove the call. The `QListWidget` selector covers this list. |
| `attachments.py:34` | Use `setObjectName("imagePreview")` and a theme selector. |
| `inspector.py:936-939` (error highlighting) | Use `editor.setProperty("invalid", True/False)`, `style().unpolish/polish` and the `QPlainTextEdit[invalid="true"]` selector. |

- [ ] **Step 6: Run the tests**

Run: `.venv\Scripts\python -m pytest tests/ -q`
Tests should pass. For UI tests that check old colors, update the expectations to use the tokens from `design.py`.

- [ ] **Step 7: Check manually**

Open every window. Check for dark backgrounds, inset inputs, raised panels and consistent corner radii.

- [ ] **Step 8: Commit**

```bash
git add flowai/ui/design.py flowai/ui/theme.py flowai/ui/main_window.py flowai/ui/workspace_sidebar.py flowai/ui/attachments.py flowai/ui/inspector.py tests/test_theme_ui.py
git commit -m "feat: build the theme from design tokens and remove local styles"
```

---

### Task 14: Three levels of buttons with smooth hover transitions and icons

**Files**
- Create: `flowai/ui/controls.py`
- Create: `flowai/ui/assets/icons/` — `play.svg`, `square.svg`, `folder.svg`, `chart.svg`, `settings.svg`, `plus.svg`, `trash.svg`, `sparkles.svg`, `check.svg`, `x.svg`, `refresh.svg`, `external-link.svg`
- Create: `flowai/ui/icons.py`
- Modify: `flowai/ui/main_window.py:925-983` (`_build_toolbar`), `1002-1061` (`_build_palette`)
- Test with `tests/test_theme_ui.py`.

**Interfaces**
- This task provides the following interfaces.
  - `flowai/ui/icons.py::icon(name: str, color: str | None = None, size: int = 18) -> QIcon` renders an SVG as a `QIcon`, replacing `currentColor` with the requested color.
  - `flowai/ui/controls.py::AnimatedButton(QToolButton)` has constructor `AnimatedButton(text: str = "", variant: str = "secondary", icon_name: str = "", parent: QWidget | None = None)` and variants `"primary"`, `"secondary"`, `"ghost"`, `"success"` and `"danger"`. Animate the Qt properties `hover_progress: float` and `press_progress: float` from 0 to 1 with `QPropertyAnimation` over `DURATION["fast"]`.
- Use `COLORS`, `RADII`, `TYPE`, `DURATION` and `CONTROL_HEIGHT` from `design.py`.

**Why a custom class helps.** Qt Style Sheets lack `transition`, so `:hover` changes colors abruptly. A custom `paintEvent` with animated progress produces a gradual transition and consistent geometry across windows.

- [ ] **Step 1: Write a failing test**

Add these tests to `tests/test_theme_ui.py`.

```python
from PySide6.QtCore import QEvent, QPoint
from PySide6.QtGui import QEnterEvent

from flowai.ui.controls import AnimatedButton
from flowai.ui.icons import icon


def test_icon_renders_non_null() -> None:
    application()
    result = icon("play", "#FFFFFF", 18)
    assert not result.isNull()


def test_animated_button_animates_hover() -> None:
    application()
    button = AnimatedButton("Run", variant="primary", icon_name="play")
    assert button.hover_progress == 0.0
    button.enterEvent(
        QEnterEvent(QPoint(1, 1), QPoint(1, 1), QPoint(1, 1))
    )
    assert button._hover_animation.endValue() == 1.0
    assert button.minimumHeight() == 34
    button.deleteLater()
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_theme_ui.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'flowai.ui.icons'`.

- [ ] **Step 3: Add the icons**

Create Lucide-style files (MIT) under `flowai/ui/assets/icons/`. Use this example for `play.svg`.

```svg
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none"
     stroke="currentColor" stroke-width="2" stroke-linecap="round"
     stroke-linejoin="round"><polygon points="6 3 20 12 6 21 6 3"/></svg>
```

Use `stroke="currentColor"` for the other icons so string substitution can tint them. Place the Lucide MIT license in `flowai/ui/assets/icons/LICENSE.txt`.

- [ ] **Step 4: Create `flowai/ui/icons.py`**

```python
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from .design import COLORS

ICONS_DIR = Path(__file__).parent / "assets" / "icons"


@lru_cache(maxsize=256)
def icon(name: str, color: str | None = None, size: int = 18) -> QIcon:
    """An SVG icon tinted with the theme color."""
    path = ICONS_DIR / f"{name}.svg"
    if not path.is_file():
        return QIcon()
    markup = path.read_text(encoding="utf-8").replace(
        "currentColor", color or COLORS["text"]
    )
    renderer = QSvgRenderer(QByteArray(markup.encode("utf-8")))
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    renderer.render(painter)
    painter.end()
    return QIcon(pixmap)
```

- [ ] **Step 5: Create `flowai/ui/controls.py`**

```python
from __future__ import annotations

from PySide6.QtCore import Property, QEasingCurve, QPropertyAnimation, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath
from PySide6.QtWidgets import QToolButton, QWidget

from .design import COLORS, CONTROL_HEIGHT, DURATION, RADII, SPACE, TYPE
from .icons import icon as load_icon

VARIANTS: dict[str, dict[str, str]] = {
    "primary": {
        "bg": COLORS["accent"],
        "hover": COLORS["accent_hover"],
        "text": COLORS["accent_text"],
        "border": COLORS["accent_hover"],
    },
    "secondary": {
        "bg": COLORS["surface_raised"],
        "hover": COLORS["border_strong"],
        "text": COLORS["text"],
        "border": COLORS["border"],
    },
    "ghost": {
        "bg": "transparent",
        "hover": COLORS["surface_raised"],
        "text": COLORS["text_muted"],
        "border": "transparent",
    },
    "success": {
        "bg": COLORS["success"],
        "hover": "#16A34A",
        "text": "#04140A",
        "border": COLORS["success"],
    },
    "danger": {
        "bg": COLORS["danger"],
        "hover": "#DC2626",
        "text": "#FFFFFF",
        "border": COLORS["danger"],
    },
}


def _blend(start: str, end: str, amount: float) -> QColor:
    first, second = QColor(start), QColor(end)
    if not first.isValid():
        return second
    ratio = max(0.0, min(1.0, amount))
    return QColor(
        round(first.red() + (second.red() - first.red()) * ratio),
        round(first.green() + (second.green() - first.green()) * ratio),
        round(first.blue() + (second.blue() - first.blue()) * ratio),
        round(first.alpha() + (second.alpha() - first.alpha()) * ratio),
    )


class AnimatedButton(QToolButton):
    """Animate hover and press transitions beyond the capabilities of Qt QSS."""

    def __init__(
        self,
        text: str = "",
        variant: str = "secondary",
        icon_name: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.variant = variant if variant in VARIANTS else "secondary"
        self._hover = 0.0
        self._press = 0.0
        self._icon_name = icon_name
        self.setText(text)
        self.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon
            if text
            else Qt.ToolButtonStyle.ToolButtonIconOnly
        )
        self.setMinimumHeight(CONTROL_HEIGHT)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoRaise(True)
        self._apply_icon()

        self._hover_animation = QPropertyAnimation(self, b"hover_progress", self)
        self._hover_animation.setDuration(DURATION["fast"])
        self._hover_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._press_animation = QPropertyAnimation(self, b"press_progress", self)
        self._press_animation.setDuration(DURATION["fast"])
        self._press_animation.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _apply_icon(self) -> None:
        if self._icon_name:
            self.setIcon(load_icon(self._icon_name, VARIANTS[self.variant]["text"]))

    def get_hover_progress(self) -> float:
        return self._hover

    def set_hover_progress(self, value: float) -> None:
        self._hover = float(value)
        self.update()

    hover_progress = Property(float, get_hover_progress, set_hover_progress)

    def get_press_progress(self) -> float:
        return self._press

    def set_press_progress(self, value: float) -> None:
        self._press = float(value)
        self.update()

    press_progress = Property(float, get_press_progress, set_press_progress)

    def _animate(self, animation: QPropertyAnimation, target: float) -> None:
        animation.stop()
        animation.setStartValue(
            self._hover if animation is self._hover_animation else self._press
        )
        animation.setEndValue(target)
        animation.start()

    def enterEvent(self, event: object) -> None:
        self._animate(self._hover_animation, 1.0)
        super().enterEvent(event)

    def leaveEvent(self, event: object) -> None:
        self._animate(self._hover_animation, 0.0)
        super().leaveEvent(event)

    def mousePressEvent(self, event: object) -> None:
        self._animate(self._press_animation, 1.0)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: object) -> None:
        self._animate(self._press_animation, 0.0)
        super().mouseReleaseEvent(event)

    def paintEvent(self, event: object) -> None:
        palette = VARIANTS[self.variant]
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = QPainterPath()
        path.addRoundedRect(rect, RADII["sm"], RADII["sm"])

        if self.isEnabled():
            background = _blend(palette["bg"], palette["hover"], self._hover)
            background = _blend(
                background.name(), COLORS["surface_sunken"], self._press * 0.35
            )
            text_color = QColor(palette["text"])
            border_color = QColor(palette["border"])
        else:
            background = QColor(COLORS["surface"])
            text_color = QColor(COLORS["text_dim"])
            border_color = QColor(COLORS["border"])

        painter.fillPath(path, background)
        painter.setPen(border_color)
        painter.drawPath(path)

        content = self.rect().adjusted(SPACE["md"], 0, -SPACE["md"], 0)
        if not self.icon().isNull():
            size = self.iconSize()
            icon_rect = content.adjusted(0, 0, 0, 0)
            icon_rect.setWidth(size.width())
            icon_rect.moveTop(content.center().y() - size.height() // 2 + 1)
            self.icon().paint(painter, icon_rect)
            content.setLeft(icon_rect.right() + SPACE["sm"])

        if self.text():
            font = painter.font()
            font.setPixelSize(TYPE["label"][0])
            font.setWeight(TYPE["label"][1])
            painter.setFont(font)
            painter.setPen(text_color)
            painter.drawText(
                content,
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
                if not self.icon().isNull()
                else Qt.AlignmentFlag.AlignCenter,
                self.text(),
            )
        painter.end()
```

- [ ] **Step 6: Use the new buttons in the toolbar**

In `_build_toolbar`, replace `toolbar.addAction(...)` and `widgetForAction` with custom widgets. Keep the existing `QAction` objects for shortcuts and tests of `run_action`.

```python
        self.run_button = AnimatedButton("Run", variant="success", icon_name="play")
        self.run_button.setDefaultAction(self.run_action)
        self.stop_button = AnimatedButton("Stop", variant="danger", icon_name="square")
        self.stop_button.setDefaultAction(self.stop_action)
        self.files_button = AnimatedButton(
            "Files", variant="secondary", icon_name="folder"
        )
        self.files_button.setDefaultAction(self.files_action)
        self.stats_button = AnimatedButton(
            "Stats", variant="secondary", icon_name="chart"
        )
        self.stats_button.setDefaultAction(self.stats_action)
        for button in (
            self.run_button,
            self.stop_button,
            self.files_button,
            self.stats_button,
        ):
            toolbar.addWidget(button)
```

Use `AnimatedButton("", variant="ghost", icon_name="settings")` for Settings in place of `settings_gear_icon()` and delete `settings_gear_icon`.

In `_build_palette`, use `AnimatedButton(NODE_LABELS[kind], variant="secondary", icon_name="plus")` for node buttons and remove the local `setStyleSheet`.

- [ ] **Step 7: Update tests that use `widgetForAction`**

In `tests/test_workspaces_ui.py`, replace lookups such as `window.main_toolbar.widgetForAction(window.run_action)` with `window.run_button`.

- [ ] **Step 8: Run the tests and linter**

Run: `.venv\Scripts\python -m pytest tests/ -q`
Expected: PASS.
Run: `.venv\Scripts\python -m ruff check flowai tests`
Expected: `All checks passed!`

- [ ] **Step 9: Commit**

```bash
git add flowai/ui/controls.py flowai/ui/icons.py flowai/ui/assets/icons flowai/ui/main_window.py tests/
git commit -m "feat: add three levels of animated buttons with icons"
```

---

### Task 15: Animate dialogs and smooth the pulse

**Files**
- Create: `flowai/ui/motion.py`
- Modify `flowai/ui/canvas.py:1049-1055` (timers) and `1340-1390` (`_toggle_blink` and `_sync_running_timer`).
- Modify `flowai/ui/main_window.py`, `flowai/ui/stats_dialog.py` and `flowai/ui/results_dialog.py` to animate window entry.
- Test with `tests/test_theme_ui.py`.

**Interfaces**
- This task provides the following interfaces.
  - `flowai/ui/motion.py::fade_in(widget: QWidget, duration: int | None = None) -> QPropertyAnimation` fades a window from opacity 0 to 1 and moves it up 8 px.
  - `flowai/ui/motion.py::AnimatedDialog(QDialog)` is a base class for dialogs with dark title bars and an entrance animation in `showEvent`.
  - `flowai/ui/motion.py::pulse(value: float) -> float` provides a smooth shared waveform between 0 and 1.
- Use `DURATION` from `design.py`.

**Timer changes.** `FlowScene._blink_timer` toggles `_blink` every 550 ms, producing a sharp blink. Use the continuous phase already available in `NodeItem._running_pulse`. Increase repaint frequency from 10 to 60 fps **only while there are active nodes** to avoid consuming CPU on an idle canvas.

- [ ] **Step 1: Write a failing test**

Add these tests to `tests/test_theme_ui.py`.

```python
from flowai.ui.motion import pulse


def test_pulse_is_continuous_and_bounded() -> None:
    values = [pulse(step / 10) for step in range(30)]
    assert all(0.0 <= value <= 1.0 for value in values)
    # Smoothness: adjacent samples should differ by at most 0.35.
    assert all(
        abs(second - first) < 0.35 for first, second in zip(values, values[1:])
    )
```

Add the following to `tests/test_workspaces_ui.py`.

```python
def test_canvas_uses_high_fps_only_while_running() -> None:
    application()
    scene = FlowScene()
    workflow = Workflow(name="Test")
    node = FlowNode.create("executor")
    workflow.nodes = [node]
    scene.set_workflow(workflow)
    assert not scene._running_timer.isActive()
    scene.set_node_status(node.id, "running")
    assert scene._running_timer.isActive()
    assert scene._running_timer.interval() <= 17
    scene.set_node_status(node.id, "success")
    assert not scene._running_timer.isActive()
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `.venv\Scripts\python -m pytest tests/test_theme_ui.py tests/test_workspaces_ui.py -k "pulse or high_fps" -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'flowai.ui.motion'`.

- [ ] **Step 3: Create `flowai/ui/motion.py`**

```python
from __future__ import annotations

import math
import time

from PySide6.QtCore import (
    QEasingCurve,
    QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
    Qt,
)
from PySide6.QtWidgets import QDialog, QGraphicsOpacityEffect, QWidget

from .design import DURATION

PULSE_PERIOD = 1.6
RISE_PIXELS = 8


def pulse(moment: float | None = None) -> float:
    """Return a smooth 0–1 wave with a 1.6 s period for nodes and the live row."""
    value = time.monotonic() if moment is None else moment
    return (math.sin(value * math.tau / PULSE_PERIOD) + 1.0) / 2.0


def fade_in(widget: QWidget, duration: int | None = None) -> QParallelAnimationGroup:
    """Fade a window from opacity 0 to 1 and move it up 8 px."""
    span = duration or DURATION["base"]
    effect = QGraphicsOpacityEffect(widget)
    widget.setGraphicsEffect(effect)
    effect.setOpacity(0.0)

    opacity = QPropertyAnimation(effect, b"opacity", widget)
    opacity.setDuration(span)
    opacity.setStartValue(0.0)
    opacity.setEndValue(1.0)
    opacity.setEasingCurve(QEasingCurve.Type.OutCubic)

    end = widget.pos()
    start = QPoint(end.x(), end.y() + RISE_PIXELS)
    move = QPropertyAnimation(widget, b"pos", widget)
    move.setDuration(span)
    move.setStartValue(start)
    move.setEndValue(end)
    move.setEasingCurve(QEasingCurve.Type.OutCubic)

    group = QParallelAnimationGroup(widget)
    group.addAnimation(opacity)
    group.addAnimation(move)
    group.finished.connect(lambda: widget.setGraphicsEffect(None))
    group.start(QParallelAnimationGroup.DeletionPolicy.DeleteWhenStopped)
    return group


class AnimatedDialog(QDialog):
    """A dialog with a smooth entrance."""

    def showEvent(self, event: object) -> None:
        super().showEvent(event)
        if not getattr(self, "_appeared", False):
            self._appeared = True
            fade_in(self)
```

- [ ] **Step 4: Replace blinking with a continuous pulse**

Update `flowai/ui/canvas.py` as follows.
- Remove `self._blink_timer`, the `_toggle_blink` method and all its callers.
- Set the `self._running_timer` interval to `16` ms (60 fps).
- In `_sync_running_timer`, start the timer if any node is `running`, has an active task or needs `attention`.
- Use `from .motion import pulse` in `NodeItem._running_pulse` to synchronize the pulse of the node, live row and edge.
- Replace reads of `_blink` with `pulse()` and blend colors with `_blend_color(base, highlight, pulse())`.

- [ ] **Step 5: Adopt `AnimatedDialog` in dialogs**

Use `AnimatedDialog` as the base for `GeneratedFilesDialog`, `ResultLimitDialog`, `ResultConfirmationDialog`, `WorkflowSettingsDialog` (`main_window.py`), `StatsDialog`, `ResultsDialog`, `FullScreenTextEditorDialog` (`inspector.py`), `ImagePreviewDialog` (`attachments.py`) and `ChatGPTLoginDialog` (`login_dialog.py`).

- [ ] **Step 6: Run the test suite**

Run: `.venv\Scripts\python -m pytest tests/ -q`
Expected: PASS.

- [ ] **Step 7: Check CPU usage manually**

Launch FlowAI with an empty Flow. In Task Manager, verify that idle CPU usage is near zero and the 60 fps timer stops without active nodes. Start a Flow and check that active nodes pulse smoothly.

- [ ] **Step 8: Commit**

```bash
git add flowai/ui/motion.py flowai/ui/canvas.py flowai/ui/main_window.py flowai/ui/inspector.py flowai/ui/attachments.py flowai/ui/login_dialog.py flowai/ui/stats_dialog.py flowai/ui/results_dialog.py tests/
git commit -m "feat: smooth the running pulse and animate window entry"
```

---

### Task 16: Apply the new canvas palette and animate dashes on active edges

**Files**
- Modify: `flowai/ui/canvas.py:403-501` (`NodeItem.paint`), `862-940` (`EdgeItem`)
- Test with `tests/test_workspaces_ui.py`.

**Interfaces**
- Use `EdgeItem.set_active(active: bool) -> None` to toggle moving dashes and expose `FlowScene.set_active_edge(edge_id: str) -> None`.
- Use `pulse` from `motion.py` and the tokens from `design.py`.

- [ ] **Step 1: Write a failing test**

```python
def test_active_edge_animates_dashes() -> None:
    application()
    scene = FlowScene()
    workflow = Workflow(name="Test")
    first = FlowNode.create("executor")
    second = FlowNode.create("task_reviewer")
    edge = FlowEdge.create(first.id, second.id)
    workflow.nodes = [first, second]
    workflow.edges = [edge]
    scene.set_workflow(workflow)
    item = scene.edge_items[edge.id]
    assert item.is_active is False
    scene.set_active_edge(edge.id)
    assert item.is_active is True
    assert scene._running_timer.isActive()
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_workspaces_ui.py::test_active_edge_animates_dashes -q`
Expected: FAIL — `AttributeError: 'EdgeItem' object has no attribute 'is_active'`.

- [ ] **Step 3: Animate dashes on edges**

In `flowai/ui/canvas.py`, add `self.is_active = False` in `EdgeItem.__init__` and define this method.

```python
    def set_active(self, active: bool) -> None:
        if self.is_active != active:
            self.is_active = active
            self.update()
```

In `EdgeItem.paint`, add this before drawing the line.

```python
        if self.is_active:
            pen = QPen(self._color().lighter(130), 2.6)
            pen.setStyle(Qt.PenStyle.CustomDashLine)
            pen.setDashPattern([6, 5])
            # Offset the pattern to move the dashes along the route.
            pen.setDashOffset((time.monotonic() * 14) % 11)
            painter.setPen(pen)
```

Add the following to `FlowScene`.

```python
    def set_active_edge(self, edge_id: str) -> None:
        for identifier, item in self.edge_items.items():
            item.set_active(identifier == edge_id)
        self._sync_running_timer()
```

Include active edges in `_sync_running_timer` to keep the 60 fps timer running while dashes move. In `_update_running_nodes`, call `item.update()` on active edges.

- [ ] **Step 4: Highlight the route during execution**

In `flowai/ui/main_window.py`, have `_handle_run_event` handle `node_started` by selecting the edge in `workflow.incoming(node_id)` whose source finished most recently, using `session.node_statuses`. Call `self.scene.set_active_edge(edge.id)`. On `run_finished`, `run_failed` or `run_cancelled`, call `self.scene.set_active_edge("")`.

- [ ] **Step 5: Apply the palette to nodes**

In `NodeItem.paint`, use `COLORS["surface_raised"]` for the background and `COLORS["border"]` for the border. In the `running` state, use `_blend_color(COLORS["border"], NODE_COLORS[kind], pulse())`. Increase the corner radius to `RADII["md"]` and add a soft `QGraphicsDropShadowEffect` with `SHADOW_BLUR` and `SHADOW_ALPHA`. Keep the familiar `NODE_COLORS` palette for node types.

- [ ] **Step 6: Run the tests and linter**

Run: `.venv\Scripts\python -m pytest tests/ -q`
Expected: PASS.
Run: `.venv\Scripts\python -m ruff check flowai tests`
Expected: `All checks passed!`

- [ ] **Step 7: Documentation**

Add this section to `README.md`.

```markdown
## View

FlowAI uses a consistent dark theme with bundled Inter and JetBrains Mono
fonts, native dark title bars, three levels of buttons and smooth
transitions. Active nodes pulse gently while moving dashes highlight
the path the data is taking.
```

- [ ] **Step 8: Commit**

```bash
git add flowai/ui/canvas.py flowai/ui/main_window.py README.md tests/
git commit -m "feat: update the canvas palette and animate active routes"
```

---

# PHASE 4 — Change 2. Show live agent actions and interactive files in chat

### Task 17: Stream agent activity during a turn

**Files**
- Modify: `flowai/codex_adapter.py` (`run_agent`)
- Modify `flowai/engine.py` to pass the callback through `_execute_agent`.
- Test with `tests/test_core.py`.

**Interfaces**
- Expose `CodexAdapter.run_agent(..., on_activity: Callable[[dict[str, Any]], None] | None = None)`. Each callback receives a dictionary of the form `{"kind": str, "summary": str, "paths": list[str], "phase": "started"|"completed"}`. The engine converts it to an `agent_activity` event with `node_id`, `node_title`, `kind`, `message` and `paths`.
- Use `TurnHandle.stream()` from the SDK and `agent_run_from_turn` and `usage_from_turn` from tasks 1 and 4.

**How it works.** The SDK implements `TurnHandle.run()` through `_collect_turn_result(self.stream(), ...)`. Collect the same result while forwarding each `ItemCompletedNotification`. The stream comes from the public `stream()` method.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_core.py`.

```python
def test_stream_activity_reaches_engine(tmp_path: Path) -> None:
    pipeline = Pipeline(tmp_path)
    events: list[dict[str, Any]] = []
    runner = WorkflowRunner(
        pipeline.workflow, on_event=lambda event: events.append(event)
    )
    runner.run()
    activity = [item for item in events if item["type"] == "agent_activity"]
    assert activity, "The engine must emit an agent turn"
    assert activity[0]["node_id"]
    assert activity[0]["message"]
```

Call the callback in `codex_adapter._fake_run` to keep the test independent of the network.

```python
        if on_activity is not None:
            on_activity(
                {
                    "kind": "fake",
                    "summary": "Test step",
                    "paths": [],
                    "phase": "completed",
                }
            )
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_core.py::test_stream_activity_reaches_engine -q`
Expected: FAIL — `TypeError: _fake_run() got an unexpected keyword argument 'on_activity'`.

- [ ] **Step 3: Use streaming in `run_agent`**

In `flowai/codex_adapter.py`, parse file paths from each item.

```python
def paths_from_item(data: dict[str, Any]) -> list[str]:
    """Extract file paths touched by the agent from one item."""
    found: list[str] = []
    changes = data.get("changes")
    if isinstance(changes, list):
        for change in changes:
            if not isinstance(change, dict):
                continue
            for key in ("path", "file_path", "filePath"):
                value = change.get(key)
                if isinstance(value, str) and value.strip():
                    found.append(value.strip())
    for key in ("path", "file_path", "filePath"):
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            found.append(value.strip())
    return list(dict.fromkeys(found))
```

Add `on_activity: Callable[[dict[str, Any]], None] | None = None` to the `run_agent` signature and replace the turn execution block.

```python
        start_turn = getattr(thread, "turn", None)
        if callable(start_turn):
            turn = start_turn(run_input)
            with self._active_turn_lock:
                self._active_turn = turn
            try:
                result = self._consume_turn(turn, on_activity)
            finally:
                with self._active_turn_lock:
                    if self._active_turn is turn:
                        self._active_turn = None
        else:
            result = thread.run(run_input)
        return agent_run_from_turn(result, str(getattr(thread, "id", "") or ""))
```

Add a method that collects the SDK result and forwards each step.

```python
    def _consume_turn(
        self, turn: Any, on_activity: Callable[[dict[str, Any]], None] | None
    ) -> Any:
        """Read a turn stream and report each step as it arrives."""
        from openai_codex._run import TurnResult  # Local import because the SDK is optional.

        stream = turn.stream()
        items: list[Any] = []
        usage = None
        completed = None
        try:
            for event in stream:
                payload = event.payload
                kind = type(payload).__name__
                if kind == "ItemStartedNotification" and on_activity is not None:
                    normalized = normalize_items([payload.item])
                    if normalized:
                        entry = normalized[0]
                        on_activity(
                            {
                                "kind": entry["kind"],
                                "summary": entry["summary"],
                                "paths": paths_from_item(entry["detail"]),
                                "phase": "started",
                            }
                        )
                elif kind == "ItemCompletedNotification":
                    items.append(payload.item)
                    normalized = normalize_items([payload.item])
                    if normalized and on_activity is not None:
                        entry = normalized[0]
                        on_activity(
                            {
                                "kind": entry["kind"],
                                "summary": entry["summary"],
                                "paths": paths_from_item(entry["detail"]),
                                "phase": "completed",
                            }
                        )
                elif kind == "ThreadTokenUsageUpdatedNotification":
                    usage = payload.token_usage
                elif kind == "TurnCompletedNotification":
                    completed = payload
        finally:
            stream.close()
        if completed is None:
            raise CodexUnavailable("The turn ended without a turn/completed event")
        turn_data = completed.turn
        return TurnResult(
            id=turn_data.id,
            status=turn_data.status,
            error=turn_data.error,
            started_at=turn_data.started_at,
            completed_at=turn_data.completed_at,
            duration_ms=turn_data.duration_ms,
            final_response=_final_response(items),
            items=items,
            usage=usage,
        )
```

Here `_final_response` mirrors SDK logic. Use the last `AgentMessageThreadItem` with phase `final_answer`, falling back to the last message without a phase.

**Important.** A `failed` status no longer raises automatically. Previously `_raise_for_failed_turn` handled this within `run()`. Add a check to `agent_run_from_turn`.

```python
    if status_value == "failed":
        error = getattr(result, "error", None)
        message = str(getattr(error, "message", "") or "The agent turn failed")
        raise CodexUnavailable(message)
```

- [ ] **Step 4: Pass the callback through the engine**

In `flowai/engine.py`, define the callback in `_execute_agent` and pass it to `codex.run_agent(...)`.

```python
        def report(activity: dict[str, Any]) -> None:
            summary = str(activity.get("summary", "")).strip()
            if not summary:
                return
            self._emit(
                "agent_activity",
                node=node,
                message=summary,
                kind=str(activity.get("kind", "")),
                phase=str(activity.get("phase", "")),
                paths=[str(item) for item in activity.get("paths", [])],
            )

        run = codex.run_agent(..., on_activity=report)
```

- [ ] **Step 5: Run the tests**

Run: `.venv\Scripts\python -m pytest tests/test_core.py -q`
Expected: PASS.

- [ ] **Step 6: Check manually with live Codex**

Run a real Flow and confirm action entries appear in the log **during** node execution.

- [ ] **Step 7: Commit**

```bash
git add flowai/codex_adapter.py flowai/engine.py tests/test_core.py
git commit -m "feat: stream live agent activity from the Codex SDK"
```

---

### Task 18: Interactive paths — Open files, reveal them in Explorer and copy them

**Files**
- Create: `flowai/ui/paths.py`
- Modify `flowai/ui/main_window.py` (context menu in `GeneratedFilesDialog`) and `flowai/ui/results_dialog.py`.
- Test with `tests/test_paths_ui.py`.

**Interfaces**
- This task provides the following interfaces.
  - `open_file(path: str) -> bool` opens the file with its default application.
  - `reveal_in_explorer(path: str) -> bool` opens Explorer with the file **selected**.
  - `copy_path(path: str) -> None` copies the path to the clipboard.
  - `copy_image(path: str) -> bool` copies the image itself to the clipboard.
  - `path_menu(path: str, parent: QWidget | None = None) -> QMenu` builds a Windows-style context menu.
- Use the `folder` and `external-link` icons from task 14.

**Windows behavior.** `explorer /select,"path"` can return 1 on success. Avoid relying on the `subprocess` exit code. Set `CREATE_NO_WINDOW` to prevent a console from flashing.

- [ ] **Step 1: Write a failing test**

Create `tests/test_paths_ui.py` with the following tests.

```python
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from flowai.ui.paths import copy_path, path_menu


def application() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_copy_path_puts_text_in_clipboard(tmp_path: Path) -> None:
    application()
    target = tmp_path / "file.txt"
    target.write_text("data", encoding="utf-8")
    copy_path(str(target))
    assert QGuiApplication.clipboard().text() == str(target)


def test_path_menu_has_expected_actions(tmp_path: Path) -> None:
    application()
    image = tmp_path / "picture.png"
    image.write_bytes(b"")
    menu = path_menu(str(image))
    titles = [action.text() for action in menu.actions() if action.text()]
    assert "Open" in titles
    assert "Show in File Explorer" in titles
    assert "Copy path" in titles
    assert "Copy image" in titles
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_paths_ui.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'flowai.ui.paths'`.

- [ ] **Step 3: Create `flowai/ui/paths.py`**

```python
from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication, QImage
from PySide6.QtWidgets import QMenu, QWidget

from .icons import icon

LOGGER = logging.getLogger(__name__)
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp"})


def is_image(path: str) -> bool:
    return Path(path).suffix.casefold() in IMAGE_SUFFIXES


def open_file(path: str) -> bool:
    target = Path(path)
    if not target.exists():
        return False
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))


def reveal_in_explorer(path: str) -> bool:
    """Open the parent folder with the file selected."""
    target = Path(path)
    if not target.exists():
        return False
    if sys.platform == "win32":
        try:
            # Explorer can return 1 on success. Ignore the exit code.
            subprocess.Popen(
                ["explorer", f"/select,{target}"],
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except OSError:
            LOGGER.warning("Could not open File Explorer for %s", target)
            return False
        return True
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(target.parent)))


def copy_path(path: str) -> None:
    QGuiApplication.clipboard().setText(str(path))


def copy_image(path: str) -> bool:
    image = QImage(str(path))
    if image.isNull():
        return False
    QGuiApplication.clipboard().setImage(image)
    return True


def path_menu(path: str, parent: QWidget | None = None) -> QMenu:
    """Build a Windows-style context menu for a path."""
    menu = QMenu(parent)
    exists = Path(path).exists()

    open_action = QAction(icon("external-link"), "Open", menu)
    open_action.setEnabled(exists)
    open_action.triggered.connect(lambda: open_file(path))
    menu.addAction(open_action)

    reveal_action = QAction(icon("folder"), "Show in File Explorer", menu)
    reveal_action.setEnabled(exists)
    reveal_action.triggered.connect(lambda: reveal_in_explorer(path))
    menu.addAction(reveal_action)

    menu.addSeparator()

    copy_action = QAction("Copy path", menu)
    copy_action.triggered.connect(lambda: copy_path(path))
    menu.addAction(copy_action)

    if is_image(path):
        image_action = QAction("Copy image", menu)
        image_action.setEnabled(exists)
        image_action.triggered.connect(lambda: copy_image(path))
        menu.addAction(image_action)
    return menu
```

- [ ] **Step 4: Add the menu to Files and Results**

In `GeneratedFilesDialog.__init__` and `ResultsDialog.__init__`, add the following.

```python
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
```

Add this method to both classes.

```python
    def _context_menu(self, position: QPoint) -> None:
        item = self.tree.itemAt(position)
        if item is None:
            return
        raw_path = str(item.data(0, Qt.ItemDataRole.UserRole) or "")
        if not raw_path:
            return
        path_menu(raw_path, self).exec(self.tree.viewport().mapToGlobal(position))
```

Use `self.files` for the tree in `ResultsDialog`.

- [ ] **Step 5: Run the test suite**

Run: `.venv\Scripts\python -m pytest tests/ -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add flowai/ui/paths.py flowai/ui/main_window.py flowai/ui/results_dialog.py tests/test_paths_ui.py
git commit -m "feat: add file context menus with a Show in Explorer action"
```

---

### Task 19: Log panel — Live activity, links and images in chat

**Files**
- Create: `flowai/ui/log_panel.py`
- Modify `flowai/ui/main_window.py:855-865` (creation of `log_view`), `1076-1099` (`_build_log`) and `2559-2641` (log rendering).
- Test with `tests/test_log_panel_ui.py`.

**Interfaces**
- Provide `LogPanel(QWidget)` with these members.
  - `append_entry(entry: dict[str, Any]) -> None` accepts an `entry` with keys `timestamp`, `text`, `color`, `file_paths` and optional `image_paths`.
  - `render_entries(entries: list[dict[str, Any]]) -> None`
  - `clear() -> None`
  - `set_activity(text: str, color: str) -> None` updates the activity row. Empty text hides it.
  - Expose `view: QTextBrowser` as a public attribute.
- Use `path_menu` and `open_file` from task 18, and `pulse` and `DURATION` from tasks 15 and 13.

**Implementation decisions**
- Insert paths as anchors such as `<a href="flowai-file:///absolute/path">`. Combine `setOpenLinks(False)` and `anchorClicked` to open on left-click. Use `anchorAt(pos)` in `contextMenuEvent` for a right-click menu.
- Insert images via `document().addResource(QTextDocument.ImageResource, ...)`, scale them to 120 px high and wrap each in the same anchor for the same context menu.
- Place a separate `QLabel` below the log. Animate its `QGraphicsOpacityEffect` with `QPropertyAnimation` in a loop from 0.55 to 1.0 and back using `DURATION["slow"]` and `QEasingCurve.InOutSine`. This gives the activity row a gentle pulse without repainting the document.
- Limit updates to **10 per second**. Store each `agent_activity` event in a field and use a 100 ms `QTimer` to update the label. This prevents a fast stream of deltas from overwhelming the UI event loop.

- [ ] **Step 1: Write a failing test**

Create `tests/test_log_panel_ui.py` with the following tests.

```python
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from flowai.ui.log_panel import LogPanel


def application() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_paths_become_clickable_anchors(tmp_path: Path) -> None:
    application()
    target = tmp_path / "report-Ω.md"
    target.write_text("data", encoding="utf-8")
    panel = LogPanel()
    panel.append_entry(
        {
            "timestamp": "12:00:00",
            "text": f"Done: {target}",
            "color": "#7C3AED",
            "file_paths": [str(target)],
        }
    )
    html = panel.view.toHtml()
    assert "flowai-file:" in html
    panel.deleteLater()


def test_activity_line_shows_and_hides() -> None:
    application()
    panel = LogPanel()
    assert panel.activity_label.isVisible() is False
    panel.set_activity("Running: python gen.py", "#7C3AED")
    panel.flush_activity()
    assert panel.activity_label.text().endswith("python gen.py")
    panel.set_activity("", "")
    panel.flush_activity()
    assert panel.activity_label.isVisible() is False
    panel.deleteLater()
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_log_panel_ui.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'flowai.ui.log_panel'`.

- [ ] **Step 3: Create `flowai/ui/log_panel.py`**

```python
from __future__ import annotations

import html
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QEasingCurve,
    QPropertyAnimation,
    QTimer,
    QUrl,
    Qt,
)
from PySide6.QtGui import QImage, QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QGraphicsOpacityEffect,
    QLabel,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .design import COLORS, DURATION, SPACE
from .paths import IMAGE_SUFFIXES, open_file, path_menu

FILE_SCHEME = "flowai-file"
THUMBNAIL_HEIGHT = 120
ACTIVITY_INTERVAL_MS = 100


class LogView(QTextBrowser):
    """Display each path as a link with a context menu in the log."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("logView")
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setReadOnly(True)
        self.anchorClicked.connect(self._anchor_clicked)

    @staticmethod
    def _path_from(url: QUrl) -> str:
        if url.scheme() != FILE_SCHEME:
            return ""
        return url.path().lstrip("/")

    def _anchor_clicked(self, url: QUrl) -> None:
        path = self._path_from(url)
        if path:
            open_file(path)

    def contextMenuEvent(self, event: Any) -> None:
        anchor = self.anchorAt(event.pos())
        if anchor:
            path = self._path_from(QUrl(anchor))
            if path:
                path_menu(path, self).exec(event.globalPos())
                return
        super().contextMenuEvent(event)


class LogPanel(QWidget):
    """Show the execution log and a pinned row for the current activity."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(SPACE["xs"])

        self.view = LogView(self)
        layout.addWidget(self.view, 1)

        self.activity_label = QLabel("", self)
        self.activity_label.setObjectName("activityLine")
        self.activity_label.setWordWrap(False)
        self.activity_label.setTextFormat(Qt.TextFormat.PlainText)
        self.activity_label.hide()
        layout.addWidget(self.activity_label)

        self._effect = QGraphicsOpacityEffect(self.activity_label)
        self.activity_label.setGraphicsEffect(self._effect)
        self._breath = QPropertyAnimation(self._effect, b"opacity", self)
        self._breath.setDuration(DURATION["slow"] * 4)
        self._breath.setStartValue(0.55)
        self._breath.setKeyValueAt(0.5, 1.0)
        self._breath.setEndValue(0.55)
        self._breath.setEasingCurve(QEasingCurve.Type.InOutSine)
        self._breath.setLoopCount(-1)

        self._pending_activity: tuple[str, str] | None = None
        self._activity_timer = QTimer(self)
        self._activity_timer.setInterval(ACTIVITY_INTERVAL_MS)
        self._activity_timer.timeout.connect(self.flush_activity)
        self._activity_timer.start()

    # ------------------------------------------------------------------
    # Current activity
    # ------------------------------------------------------------------

    def set_activity(self, text: str, color: str) -> None:
        """Cache the action and update the display at most 10 times per second."""
        self._pending_activity = (text, color)

    def flush_activity(self) -> None:
        if self._pending_activity is None:
            return
        text, color = self._pending_activity
        self._pending_activity = None
        if not text:
            self._breath.stop()
            self._effect.setOpacity(1.0)
            self.activity_label.hide()
            return
        self.activity_label.setText(f"⟳  {text}")
        self.activity_label.setStyleSheet(
            f"color: {color or COLORS['text_muted']};"
        )
        if not self.activity_label.isVisible():
            self.activity_label.show()
        if self._breath.state() != QPropertyAnimation.State.Running:
            self._breath.start()

    # ------------------------------------------------------------------
    # Log
    # ------------------------------------------------------------------

    def clear(self) -> None:
        self.view.clear()

    def render_entries(self, entries: list[dict[str, Any]]) -> None:
        self.view.clear()
        for entry in entries:
            self.append_entry(entry)

    def append_entry(self, entry: dict[str, Any]) -> None:
        color = str(entry.get("color") or COLORS["text_muted"])
        timestamp = html.escape(str(entry.get("timestamp", "")))
        text = str(entry.get("text", ""))
        file_paths = [str(item) for item in entry.get("file_paths", []) if str(item)]
        body = self._linkify(html.escape(text), file_paths)
        block = (
            f'<div style="color:{color}; margin:2px 0;">'
            f'<span style="color:{COLORS["text_dim"]};">[{timestamp}]</span> '
            f"{body}</div>"
        )
        cursor = self.view.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertHtml(block)
        for raw_path in file_paths:
            self._insert_thumbnail(raw_path)
        self.view.moveCursor(QTextCursor.MoveOperation.End)

    @staticmethod
    def _linkify(escaped_text: str, file_paths: list[str]) -> str:
        """Turn paths into links, processing the longest paths first."""
        for raw_path in sorted(file_paths, key=len, reverse=True):
            needle = html.escape(raw_path)
            if needle not in escaped_text:
                continue
            href = QUrl.fromLocalFile(raw_path).toString().replace("file://", "")
            anchor = (
                f'<a href="{FILE_SCHEME}://{href}" '
                f'style="color:{COLORS["focus"]}; text-decoration:underline;">'
                f"{html.escape(Path(raw_path).name)}</a>"
            )
            escaped_text = escaped_text.replace(needle, anchor)
        return escaped_text.replace("\n", "<br/>")

    def _insert_thumbnail(self, raw_path: str) -> None:
        path = Path(raw_path)
        if path.suffix.casefold() not in IMAGE_SUFFIXES or not path.is_file():
            return
        image = QImage(str(path))
        if image.isNull():
            return
        if image.height() > THUMBNAIL_HEIGHT:
            image = image.scaledToHeight(
                THUMBNAIL_HEIGHT, Qt.TransformationMode.SmoothTransformation
            )
        url = QUrl(f"{FILE_SCHEME}://{raw_path}")
        self.view.document().addResource(
            QTextDocument.ResourceType.ImageResource, url, image
        )
        cursor = self.view.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.insertHtml(
            f'<div style="margin:4px 0 8px 0;">'
            f'<a href="{FILE_SCHEME}://{raw_path}">'
            f'<img src="{FILE_SCHEME}://{raw_path}"/></a></div>'
        )
```

- [ ] **Step 4: Style the activity row**

Append this block to the f-string in `build_style` in `flowai/ui/theme.py`. Use the function's local names (`c`, `RADII`, `SPACE`, `TYPE` and `mono_family`).

```python
QLabel#activityLine {{
    background: {c["surface_raised"]};
    border: 1px solid {c["border"]};
    border-radius: {RADII["sm"]}px;
    padding: {SPACE["sm"]}px {SPACE["md"]}px;
    font-family: "{mono_family}";
    font-size: {TYPE["caption"][0]}px;
}}
```

- [ ] **Step 5: Replace `log_view` with `LogPanel` in the main window**

Update `flowai/ui/main_window.py` as follows.
- Replace `self.log_view = QPlainTextEdit()` with `self.log_panel = LogPanel()`.
- Add `self.log_panel` to the layout in `_build_log`.
- `_clear_current_log` → `self.log_panel.clear()`;
- `_render_session_log` → `self.log_panel.render_entries(session.log_entries)`;
- Remove `_insert_log_entry` and replace its calls with `self.log_panel.append_entry(entry)`.
- Remove the `session.log_text = self.log_view.toPlainText()` assignment from `_capture_current_workspace`. `_append_session_log` already accumulates `log_text`.

- [ ] **Step 6: Show live activity**

Add a branch to `_handle_run_event`.

```python
        elif event_type == "agent_activity":
            paths = [str(item) for item in event.get("paths", []) if str(item)]
            if session.id == self.current_workspace_id:
                self.log_panel.set_activity(message, color)
            if str(event.get("phase")) == "completed":
                self._append_session_log(
                    session, f"{prefix}: {message}", color=color, file_paths=paths
                )
```

Clear the row on `node_finished`, `node_failed`, `node_cancelled` and `run_*` events.

```python
            if session.id == self.current_workspace_id:
                self.log_panel.set_activity("", "")
```

- [ ] **Step 7: Run the tests and linter**

Run: `.venv\Scripts\python -m pytest tests/ -q`
Tests should pass. Change tests of `window.log_view` to check `window.log_panel.view`.
Run: `.venv\Scripts\python -m ruff check flowai tests`
Expected: `All checks passed!`

- [ ] **Step 8: Commit**

```bash
git add flowai/ui/log_panel.py flowai/ui/main_window.py flowai/ui/theme.py tests/
git commit -m "feat: show live actions, file links and images in chat"
```

---

### Task 20: Detect intermediate files on disk

**Files**
- Create: `flowai/ui/file_watch.py`
- Modify `flowai/ui/main_window.py` to control the watcher and update file groups.
- Test with `tests/test_file_watch_ui.py`.

**Interfaces**
- Provide `RunFileWatcher(QObject)` with signal `file_ready = Signal(str)` and methods `start(roots: list[Path]) -> None` and `stop() -> None`. Ignore `.git`, `__pycache__`, `.venv`, `runs`, `node_modules`, `.ruff_cache`, `.pytest_cache` and files over 64 MB.
- This task has no dependencies on earlier tasks.

**Why use a watcher?** The `FileChange` stream reports direct patches by the agent but misses files such as PNG images generated by scripts. The SDK has a notification model for `fs/watch` but exposes no watch method. Use a local `QFileSystemWatcher`.

- [ ] **Step 1: Write a failing test**

Create `tests/test_file_watch_ui.py` with the following tests.

```python
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from flowai.ui.file_watch import RunFileWatcher, is_interesting


def application() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_ignores_service_folders(tmp_path: Path) -> None:
    assert is_interesting(tmp_path / "image-Ω.png") is True
    assert is_interesting(tmp_path / ".git" / "index") is False
    assert is_interesting(tmp_path / "__pycache__" / "a.pyc") is False
    assert is_interesting(tmp_path / "runs" / "flowai-run.json") is False


def test_watcher_reports_new_file(tmp_path: Path) -> None:
    application()
    watcher = RunFileWatcher()
    seen: list[str] = []
    watcher.file_ready.connect(seen.append)
    watcher.start([tmp_path])
    (tmp_path / "new-Ω.png").write_bytes(b"x")
    watcher.rescan()
    assert any("new-Ω.png" in item for item in seen)
    watcher.stop()
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_file_watch_ui.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'flowai.ui.file_watch'`.

- [ ] **Step 3: Create `flowai/ui/file_watch.py`**

```python
from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal

LOGGER = logging.getLogger(__name__)

IGNORED_PARTS = frozenset(
    {
        ".git",
        ".venv",
        ".ruff_cache",
        ".pytest_cache",
        "__pycache__",
        "node_modules",
        "runs",
    }
)
MAX_SIZE_BYTES = 64 * 1024 * 1024
MAX_WATCHED_DIRECTORIES = 400
RESCAN_INTERVAL_MS = 900


def is_interesting(path: Path) -> bool:
    """Return whether this file is useful as an intermediate result."""
    if any(part in IGNORED_PARTS for part in path.parts):
        return False
    if path.name.startswith("~") or path.suffix in {".tmp", ".part", ".lock"}:
        return False
    try:
        if path.is_file() and path.stat().st_size > MAX_SIZE_BYTES:
            return False
    except OSError:
        return False
    return True


class RunFileWatcher(QObject):
    """Watch working directories while a Flow runs."""

    file_ready = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._watcher = QFileSystemWatcher(self)
        self._watcher.directoryChanged.connect(lambda _path: self._schedule())
        self._known: set[str] = set()
        self._roots: list[Path] = []
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(RESCAN_INTERVAL_MS)
        self._timer.timeout.connect(self.rescan)

    def start(self, roots: list[Path]) -> None:
        self.stop()
        self._roots = [Path(root) for root in roots if Path(root).is_dir()]
        directories: list[str] = []
        for root in self._roots:
            directories.append(str(root))
            for child in root.rglob("*"):
                if len(directories) >= MAX_WATCHED_DIRECTORIES:
                    break
                if child.is_dir() and is_interesting(child):
                    directories.append(str(child))
        if directories:
            self._watcher.addPaths(directories)
        self._known = {str(path) for path in self._collect()}

    def stop(self) -> None:
        self._timer.stop()
        for group in (self._watcher.files(), self._watcher.directories()):
            if group:
                self._watcher.removePaths(group)
        self._known.clear()
        self._roots = []

    def _schedule(self) -> None:
        self._timer.start()

    def _collect(self) -> list[Path]:
        found: list[Path] = []
        for root in self._roots:
            try:
                for path in root.rglob("*"):
                    if path.is_file() and is_interesting(path):
                        found.append(path)
            except OSError:
                LOGGER.debug("Could not scan %s", root, exc_info=True)
        return found

    def rescan(self) -> None:
        for path in self._collect():
            text = str(path)
            if text in self._known:
                continue
            self._known.add(text)
            self.file_ready.emit(text)
```

- [ ] **Step 4: Start and stop the watcher with the run**

Update `flowai/ui/main_window.py` as follows.
- In `run_workflow`, create a watcher for the session after starting the thread.

```python
        watcher = RunFileWatcher(self)
        watcher.file_ready.connect(
            lambda path, session_id=session.id: self._intermediate_file(session_id, path)
        )
        workflow = session.workflow
        roots = [workflow.resolved_workspace(session.project_path)]
        roots.extend(workflow.resolved_additional_folders(session.project_path))
        watcher.start(roots)
        session.file_watcher = watcher
```

Add `file_watcher: Any = None` to `WorkspaceSession`.

- Stop it in `_run_thread_finished` with `if session.file_watcher is not None: session.file_watcher.stop(); session.file_watcher = None`.
- Add this method.

```python
    def _intermediate_file(self, session_id: str, path: str) -> None:
        session = self._workspace(session_id)
        if session is None or not session.generated_file_groups:
            return
        group = session.generated_file_groups[-1]
        intermediate = group.setdefault("intermediate", [])
        if path in intermediate:
            return
        intermediate.append(path)
        self._append_session_log(
            session,
            f"Intermediate file: {path}",
            color=str(group.get("color") or ""),
            file_paths=[path],
        )
```

- [ ] **Step 5: Run the test suite**

Run: `.venv\Scripts\python -m pytest tests/ -q`
Expected: PASS.

- [ ] **Step 6: Documentation**

Add the following in the log section of `README.md`.

```markdown
While an agent works, the bottom row of the log shows its current
action. The row pulses gently and updates in real time. Intermediate
files, including generated images, appear in the log. Left-click to
open a file. Right-click to show it selected in Explorer, copy its
path or copy the image itself.
```

- [ ] **Step 7: Commit**

```bash
git add flowai/ui/file_watch.py flowai/ui/main_window.py flowai/workspaces.py README.md tests/test_file_watch_ui.py
git commit -m "feat: show intermediate files from working directories in chat"
```

---

# PHASE 5 — Changes 8, 9 and 4. MCP and AI-assisted Flow creation

### Task 21: MCP server skeleton and node reference

**Files**
- Create: `flowai/mcp/__init__.py`, `flowai/mcp/__main__.py`, `flowai/mcp/server.py`, `flowai/mcp/schema.py`
- Modify `pyproject.toml` to add the `mcp` dependency.
- Test with `tests/test_mcp.py`.

**Interfaces**
- This task provides the following interfaces.
  - `flowai/mcp/schema.py::node_kinds() -> list[dict[str, Any]]` describes each node type with `kind`, `label`, `color`, `ports`, `is_agent`, `config_fields` (name → type and default) and `description`.
  - `flowai/mcp/schema.py::describe_kind(kind: str) -> dict[str, Any]`.
  - `flowai/mcp/server.py::build_server() -> FastMCP` builds the server with all tools registered.
  - Run `python -m flowai.mcp` over stdio.
- Use `NODE_LABELS`, `NODE_COLORS`, `AGENT_KINDS`, `_default_config` and `Workflow.ports_of` from `flowai.models`.

- [ ] **Step 1: Add the dependency**

Add `"mcp>=1.2,<2"` to `dependencies` in `pyproject.toml` and run `.venv\Scripts\python -m pip install -e .`.

- [ ] **Step 2: Write a failing test**

Create `tests/test_mcp.py` with the following tests.

```python
from __future__ import annotations

from flowai.mcp.schema import describe_kind, node_kinds


def test_node_kinds_cover_all_blocks() -> None:
    kinds = {item["kind"] for item in node_kinds()}
    assert kinds == {
        "entry",
        "tasks_manager",
        "prompt_reviewer",
        "executor",
        "task_reviewer",
        "result",
        "work_reviewer",
    }


def test_result_description_includes_exhausted_port() -> None:
    described = describe_kind("result")
    assert described["ports"] == ["true", "false", "exhausted"]
    assert "task_attempt_limit" in described["config_fields"]
```

- [ ] **Step 3: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_mcp.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'flowai.mcp'`.

- [ ] **Step 4: Create `flowai/mcp/schema.py`**

```python
from __future__ import annotations

from typing import Any

from ..models import (
    AGENT_KINDS,
    NODE_COLORS,
    NODE_LABELS,
    FlowNode,
    Workflow,
)

DESCRIPTIONS: dict[str, str] = {
    "entry": "User input and attachments. This node starts the route.",
    "tasks_manager": (
        "Queue of sequential tasks. NEXT emits the active task. "
        "DONE fires when no tasks remain. Connect the "
        "TRUE output of Result back to this node."
    ),
    "prompt_reviewer": "Agent that clarifies the prompt before execution.",
    "executor": "Agent that completes the task and creates files.",
    "task_reviewer": (
        "Reviewer agent. Return JSON with a verdict field that determines "
        "which branch the Result block takes."
    ),
    "result": (
        "Branch on the review outcome. TRUE accepts the work. FALSE requests revision. "
        "EXHAUSTED (yellow) indicates that the active task ran out of attempts "
        "and must be marked as failed."
    ),
    "work_reviewer": "Analyzes the activity log. It has no ports and stays outside the route.",
}


def _config_fields(kind: str) -> dict[str, Any]:
    node = FlowNode.create(kind)
    return {
        name: {"type": type(value).__name__, "default": value}
        for name, value in node.config.items()
    }


def describe_kind(kind: str) -> dict[str, Any]:
    if kind not in NODE_LABELS:
        raise ValueError(f"Unknown node type: {kind}")
    node = FlowNode.create(kind)
    workflow = Workflow(nodes=[node])
    return {
        "kind": kind,
        "label": NODE_LABELS[kind],
        "color": NODE_COLORS[kind],
        "is_agent": kind in AGENT_KINDS,
        "ports": list(workflow.ports_of(node.id)),
        "description": DESCRIPTIONS[kind],
        "config_fields": _config_fields(kind),
    }


def node_kinds() -> list[dict[str, Any]]:
    return [describe_kind(kind) for kind in NODE_LABELS]
```

- [ ] **Step 5: Build the server skeleton**

`flowai/mcp/__init__.py`:

```python
from .server import build_server

__all__ = ["build_server"]
```

`flowai/mcp/__main__.py`:

```python
from .server import build_server


def main() -> None:
    build_server().run()


if __name__ == "__main__":
    main()
```

In `flowai/mcp/server.py`, add the reference tools first. The next task adds Flow creation.

```python
from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from .schema import describe_kind, node_kinds


def build_server() -> FastMCP:
    server = FastMCP("flowai")

    @server.tool()
    def list_node_kinds() -> list[dict[str, Any]]:
        """List all FlowAI node types with their ports, configuration fields and purpose."""
        return node_kinds()

    @server.tool()
    def describe_node_kind(kind: str) -> dict[str, Any]:
        """Describe a single block type in detail."""
        return describe_kind(kind)

    return server
```

- [ ] **Step 6: Run the tests**

Run: `.venv\Scripts\python -m pytest tests/test_mcp.py -q`
Expected: PASS.

- [ ] **Step 7: Check server startup**

Run: `.venv\Scripts\python -c "from flowai.mcp import build_server; print(build_server().name)"`
Expected: `flowai`

- [ ] **Step 8: Commit**

```bash
git add flowai/mcp pyproject.toml tests/test_mcp.py
git commit -m "feat: add a FlowAI MCP server with a node type reference"
```

---

### Task 22: MCP tools for building and saving Flows

**Files**
- Create: `flowai/mcp/drafts.py`
- Modify: `flowai/mcp/server.py`
- Test with `tests/test_mcp.py`.

**Interfaces**
- Provide `DraftStore` with methods `create(name: str) -> str`, `get(draft_id: str) -> Workflow`, `drop(draft_id: str) -> None` and `auto_layout(draft_id: str) -> None`. Register `create_flow`, `add_node`, `set_node_config`, `set_tasks`, `connect_nodes`, `auto_layout`, `validate_flow`, `save_flow`, `list_flows` and `read_flow` on the server.
- Use `flowai.models.Workflow/FlowNode/FlowEdge`, `flowai.persistence.save_workflow/load_workflow` and `describe_kind` from task 21.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_mcp.py`.

```python
from pathlib import Path

from flowai.mcp.drafts import DraftStore
from flowai.persistence import load_workflow


def test_draft_store_builds_valid_flow(tmp_path: Path) -> None:
    store = DraftStore()
    draft_id = store.create("Test Flow")
    manager = store.add_node(draft_id, "tasks_manager")
    executor = store.add_node(draft_id, "executor")
    reviewer = store.add_node(draft_id, "task_reviewer")
    result = store.add_node(draft_id, "result")
    store.set_tasks(draft_id, manager, ["First task", "Second task"])
    store.connect(draft_id, manager, executor, "next")
    store.connect(draft_id, executor, reviewer)
    store.connect(draft_id, reviewer, result)
    store.connect(draft_id, result, manager, "true")
    store.connect(draft_id, result, manager, "exhausted")
    store.auto_layout(draft_id)

    assert store.validate(draft_id) == []
    target = tmp_path / "new-Ω.flowai.json"
    store.save(draft_id, str(target))
    saved = load_workflow(target)
    assert len(saved.nodes) == 4
    assert saved.nodes[0].x != saved.nodes[1].x
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_mcp.py::test_draft_store_builds_valid_flow -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'flowai.mcp.drafts'`.

- [ ] **Step 3: Create `flowai/mcp/drafts.py`**

```python
from __future__ import annotations

from pathlib import Path
from typing import Any
from uuid import uuid4

from ..models import DEFAULT_PORT, FlowEdge, FlowNode, Workflow, new_managed_task
from ..persistence import load_workflow, save_workflow

COLUMN_WIDTH = 320.0
ROW_HEIGHT = 210.0


class DraftStore:
    """Store Flow drafts that the agent assembles step by step before saving."""

    def __init__(self) -> None:
        self._drafts: dict[str, Workflow] = {}

    def create(self, name: str, workspace: str = "") -> str:
        draft_id = uuid4().hex
        self._drafts[draft_id] = Workflow(name=name or "New Flow", workspace=workspace)
        return draft_id

    def get(self, draft_id: str) -> Workflow:
        if draft_id not in self._drafts:
            raise ValueError(f"Draft {draft_id} not found")
        return self._drafts[draft_id]

    def drop(self, draft_id: str) -> None:
        self._drafts.pop(draft_id, None)

    def add_node(self, draft_id: str, kind: str, title: str = "") -> str:
        workflow = self.get(draft_id)
        node = FlowNode.create(kind)
        if title:
            node.title = title
        workflow.nodes.append(node)
        return node.id

    def set_config(self, draft_id: str, node_id: str, values: dict[str, Any]) -> None:
        workflow = self.get(draft_id)
        node = workflow.node(node_id)
        allowed = set(node.config)
        unknown = set(values) - allowed
        if unknown:
            raise ValueError(
                f"Node “{node.title}” has no fields named: {', '.join(sorted(unknown))}"
            )
        node.config.update(values)

    def set_tasks(self, draft_id: str, node_id: str, prompts: list[str]) -> None:
        workflow = self.get(draft_id)
        node = workflow.node(node_id)
        if node.kind != "tasks_manager":
            raise ValueError("Only a Tasks Manager node can have a task list")
        node.config["tasks"] = [new_managed_task(prompt) for prompt in prompts]

    def connect(
        self,
        draft_id: str,
        source: str,
        target: str,
        source_port: str = DEFAULT_PORT,
        target_variable: str = "input",
    ) -> str:
        workflow = self.get(draft_id)
        edge = FlowEdge.create(source, target, source_port)
        edge.target_variable = target_variable
        workflow.edges.append(edge)
        return edge.id

    def auto_layout(self, draft_id: str) -> None:
        """Arrange nodes in columns in topological order."""
        workflow = self.get(draft_id)
        try:
            order = workflow.topological_order()
        except ValueError:
            order = [node.id for node in workflow.nodes]
        depth: dict[str, int] = {}
        for node_id in order:
            incoming = [
                edge.source
                for edge in workflow.incoming(node_id)
                if (source := workflow.find(edge.source)) is not None
                and source.kind != "result"
            ]
            depth[node_id] = (
                0 if not incoming else max(depth.get(item, 0) for item in incoming) + 1
            )
        rows: dict[int, int] = {}
        for node in workflow.nodes:
            column = depth.get(node.id, 0)
            row = rows.get(column, 0)
            rows[column] = row + 1
            node.x = 80.0 + column * COLUMN_WIDTH
            node.y = 80.0 + row * ROW_HEIGHT

    def validate(self, draft_id: str) -> list[str]:
        return self.get(draft_id).validate()

    def save(self, draft_id: str, path: str) -> str:
        workflow = self.get(draft_id)
        errors = workflow.validate()
        if errors:
            raise ValueError("Invalid Flow:\n" + "\n".join(errors))
        target = Path(path).expanduser()
        if target.suffix != ".json":
            target = target.with_suffix(".flowai.json")
        target.parent.mkdir(parents=True, exist_ok=True)
        save_workflow(workflow, target)
        return str(target)

    @staticmethod
    def read(path: str) -> dict[str, Any]:
        return load_workflow(Path(path)).to_dict()
```

- [ ] **Step 4: Add tools to the server**

In `flowai/mcp/server.py`, initialize `store = DraftStore()` inside `build_server`. Register a tool for each store method and add the following tools.

```python
    @server.tool()
    def list_flows(directory: str) -> list[dict[str, str]]:
        """List finished Flows in the folder as style references."""
        root = Path(directory).expanduser()
        found = []
        for path in sorted(root.glob("*.flowai.json")):
            try:
                workflow = load_workflow(path)
            except Exception:  # noqa: BLE001 - A corrupt file should not break the list.
                continue
            found.append(
                {
                    "path": str(path),
                    "name": workflow.name,
                    "nodes": str(len(workflow.nodes)),
                }
            )
        return found
```

Write each tool's docstring in English. The agent sees it as the tool description.

- [ ] **Step 5: Run the tests**

Run: `.venv\Scripts\python -m pytest tests/test_mcp.py -q`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add flowai/mcp tests/test_mcp.py
git commit -m "feat: build, validate and save Flows through MCP"
```

---

### Task 23: Automatically index the `guides/` directory

**Files**
- Create: `flowai/mcp/guides.py`
- Create `guides/README.md` to explain the contents of this folder.
- Modify: `flowai/mcp/server.py`
- Test with `tests/test_mcp.py`.

**Interfaces**
- Expose `guides_root() -> Path`, `list_guides() -> list[dict[str, str]]` (`name`, `title`, `summary`, `path`) and `read_guide(name: str, section: str = "") -> str`. Always include `FLOWAI_NODE_GUIDE.md` from the project root as `node-guide`.
- This task has no dependencies on earlier tasks.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_mcp.py`.

```python
from flowai.mcp.guides import list_guides, read_guide


def test_node_guide_is_always_available() -> None:
    names = {item["name"] for item in list_guides()}
    assert "node-guide" in names
    text = read_guide("node-guide")
    assert "Tasks Manager" in text


def test_read_guide_can_return_single_section() -> None:
    text = read_guide("node-guide", section="Result")
    assert text.strip().startswith("#")
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_mcp.py -k guide -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'flowai.mcp.guides'`.

- [ ] **Step 3: Create `flowai/mcp/guides.py`**

```python
from __future__ import annotations

import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
GUIDES_DIR = PROJECT_ROOT / "guides"
ALWAYS = {"node-guide": PROJECT_ROOT / "FLOWAI_NODE_GUIDE.md"}


def _title_and_summary(text: str, fallback: str) -> tuple[str, str]:
    title = fallback
    summary = ""
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if stripped.startswith("#") and title == fallback:
            title = stripped.lstrip("#").strip()
            continue
        if not stripped.startswith("#"):
            summary = stripped[:200]
            break
    return title, summary


def _files() -> dict[str, Path]:
    found = dict(ALWAYS)
    if GUIDES_DIR.is_dir():
        for path in sorted(GUIDES_DIR.glob("*.md")):
            found.setdefault(path.stem, path)
    return {name: path for name, path in found.items() if path.is_file()}


def list_guides() -> list[dict[str, str]]:
    """List Markdown guides covering node behavior and usage advice."""
    entries: list[dict[str, str]] = []
    for name, path in _files().items():
        text = path.read_text(encoding="utf-8", errors="replace")
        title, summary = _title_and_summary(text, name)
        entries.append(
            {"name": name, "title": title, "summary": summary, "path": str(path)}
        )
    return entries


def read_guide(name: str, section: str = "") -> str:
    """Read a whole guide or a single section."""
    path = _files().get(name)
    if path is None:
        raise ValueError(f"Guide “{name}” not found")
    text = path.read_text(encoding="utf-8", errors="replace")
    if not section:
        return text
    pattern = re.compile(
        rf"^#{{1,6}}\s*.*{re.escape(section)}.*$", re.IGNORECASE | re.MULTILINE
    )
    match = pattern.search(text)
    if match is None:
        raise ValueError(f"Section “{section}” not found in guide “{name}”")
    level = len(text[match.start() : match.end()].split()[0])
    tail = text[match.start() :]
    following = re.compile(rf"^#{{1,{level}}}\s", re.MULTILINE)
    next_match = following.search(tail, pos=len(match.group(0)))
    return tail[: next_match.start()] if next_match else tail
```

- [ ] **Step 4: Create `guides/README.md`**

```markdown
# Guides for AI agents

The Flow builder automatically discovers every `*.md` file in this
directory through the `list_guides` and `read_guide` MCP tools. Add a guide here
without making any code changes.

The first `#` heading becomes the guide title and the first paragraph
its summary. Use `read_guide(name, section)` to read individual `##` sections.

Useful topics include choosing the right block, writing task prompts
and avoiding common mistakes when building a Flow.
```

- [ ] **Step 5: Register the tools**

In `flowai/mcp/server.py`, add two tools with English docstrings that delegate to `guides.list_guides` and `guides.read_guide`.

- [ ] **Step 6: Run the tests**

Run: `.venv\Scripts\python -m pytest tests/test_mcp.py -q`
Expected: PASS.

- [ ] **Step 7: Commit**

```bash
git add flowai/mcp/guides.py flowai/mcp/server.py guides tests/test_mcp.py
git commit -m "feat: automatically index Markdown guides for MCP"
```

---

### Task 24: Connect MCP to a Codex thread (feasibility check and integration)

**Files**
- Modify `flowai/codex_adapter.py` to add the `mcp_servers` parameter to `run_agent`.
- Create: `flowai/mcp/client_config.py`
- Test with `tests/test_mcp.py`.

**Interfaces**
- Provide `flowai/mcp/client_config.py::flowai_server_config() -> dict[str, Any]` for the Codex configuration and `CodexAdapter.run_agent(..., mcp_servers: dict[str, Any] | None = None)`.
- Use the existing `config` mechanism in `thread_start`, already used for `model_reasoning_effort` and `sandbox_workspace_write`.

**Check feasibility first.** `Codex.thread_start(config=...)` accepts an arbitrary dictionary that app-server overlays on `config.toml`. Codex CLI supports `mcp_servers.<name>.command/args/env`. Verify that this approach works. A fallback is described below.

- [ ] **Step 1: Check whether Codex picks up MCP through `config`**

Create a temporary `scratch_mcp_spike.py` file at the project root and keep it out of Git.

```python
import openai_codex

with openai_codex.Codex() as codex:
    thread = codex.thread_start(
        model="gpt-5.6-terra",
        sandbox=openai_codex.Sandbox.read_only,
        config={
            "mcp_servers": {
                "flowai": {
                    "command": "python",
                    "args": ["-m", "flowai.mcp"],
                }
            }
        },
    )
    turn = thread.turn("List the tools available to you from the flowai MCP server.")
    for event in turn.stream():
        print(type(event.payload).__name__)
    print("---")
```

Run: `.venv\Scripts\python scratch_mcp_spike.py`
Expect `McpServerStatusUpdatedNotification` in the stream and a final response listing `list_node_kinds`, `create_flow` and other tools.

**If this check fails**, record the outcome and include the node reference and examples in the prompt. Serialize `list_node_kinds()` to JSON in the instructions. The agent can write `.flowai.json` with regular file tools. After the turn, FlowAI runs `Workflow.validate()` and displays errors. Both approaches support change 9 but may produce different numbers of structural errors.

- [ ] **Step 2: Write a configuration test**

Add the following to `tests/test_mcp.py`.

```python
import sys

from flowai.mcp.client_config import flowai_server_config


def test_server_config_points_at_current_interpreter() -> None:
    config = flowai_server_config()
    server = config["mcp_servers"]["flowai"]
    assert server["command"] == sys.executable
    assert server["args"] == ["-m", "flowai.mcp"]
```

- [ ] **Step 3: Create `flowai/mcp/client_config.py`**

```python
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def flowai_server_config() -> dict[str, Any]:
    """Register the FlowAI MCP server with Codex for the lifetime of a thread."""
    return {
        "mcp_servers": {
            "flowai": {
                "command": sys.executable,
                "args": ["-m", "flowai.mcp"],
                "env": {"PYTHONPATH": str(PROJECT_ROOT)},
            }
        }
    }
```

- [ ] **Step 4: Pass the settings to the adapter**

Add `mcp_servers: dict[str, Any] | None = None` to `run_agent`. When building `config`, include the following.

```python
            if mcp_servers:
                config.update(mcp_servers)
```

- [ ] **Step 5: Run the tests and remove the experiment**

Run: `.venv\Scripts\python -m pytest tests/test_mcp.py -q`
Expected: PASS.
Delete `scratch_mcp_spike.py`.

- [ ] **Step 6: Documentation**

Add this section to `README.md`.

```markdown
## MCP server

FlowAI includes an MCP server that runs with `python -m flowai.mcp`. It exposes a
block type reference, lets you build a Flow step by step, validates it with
the same checks as the app, lays out nodes and saves `.flowai.json`. It also
provides access to all Markdown guides in `guides/`.

To connect an external agent such as Claude Code or Codex CLI, register
a standard stdio server with the command `python -m flowai.mcp`.
```

- [ ] **Step 7: Commit**

```bash
git add flowai/mcp/client_config.py flowai/codex_adapter.py README.md tests/test_mcp.py
git commit -m "feat: register the FlowAI MCP server on Codex threads"
```

---

### Task 25: GrillMe engine

**Files**
- Create: `flowai/grill.py`
- Test with `tests/test_grill.py`.

**Interfaces**
- This task provides the following interfaces.
  - `GrillQuestion` is a data class with fields `text: str`, `options: list[str]` and `rationale: str`.
  - `GrillOutcome` is a data class with `summary: str`, `rewritten_tasks: dict[str, str]` (task ID → new prompt) and `rewritten_entry: str`.
  - `GrillSession` has constructor `GrillSession(workflow: Workflow, codex: CodexAdapter, model: str, workspace: Path)`, methods `next_question() -> GrillQuestion | None` (returns `None` when the agent reports `done`), `answer(text: str) -> None` and `finish() -> GrillOutcome`, and property `history: list[tuple[str, str]]`.
- Use `CodexAdapter.run_agent` and `extract_json` from `flowai/templating.py`.

**Design decision.** Ask questions until the agent sets `done: true`. The user can select “Finish and build prompt” to call `finish()` at any time. There is no automatic question limit.

- [ ] **Step 1: Write a failing test**

Create `tests/test_grill.py` with the following tests.

```python
from __future__ import annotations

import json
from pathlib import Path

import pytest

from flowai import codex_adapter
from flowai.codex_adapter import CodexAdapter
from flowai.grill import GrillSession
from flowai.models import FlowNode, Workflow


@pytest.fixture(autouse=True)
def _fake_codex(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLOWAI_FAKE_CODEX", "1")
    codex_adapter.FAKE_CALLS.clear()


def _workflow() -> tuple[Workflow, FlowNode]:
    workflow = Workflow(name="Test")
    manager = FlowNode.create("tasks_manager")
    manager.config["tasks"] = [
        {"id": "t1", "prompt": "Analyze the market", "attachments": []}
    ]
    workflow.nodes = [manager]
    return workflow, manager


def test_session_asks_then_finishes(tmp_path: Path) -> None:
    replies = [
        json.dumps(
            {
                "done": False,
                "question": "Which market should we analyze?",
                "options": ["Mobile games", "Web"],
                "rationale": "The target market is unclear",
            }
        ),
        json.dumps({"done": True, "question": "", "options": [], "rationale": ""}),
        json.dumps(
            {
                "summary": "Market: mobile games",
                "tasks": {"t1": "Analyze the market for mobile games"},
                "entry": "",
            }
        ),
    ]
    codex_adapter.FAKE_RESPONDER = lambda call: replies.pop(0)

    workflow, manager = _workflow()
    with CodexAdapter() as codex:
        session = GrillSession(workflow, codex, "gpt-5.6-terra", tmp_path)
        question = session.next_question()
        assert question is not None
        assert question.options[-1] == "Custom answer"
        session.answer("Mobile games")
        assert session.next_question() is None
        outcome = session.finish()
    assert outcome.rewritten_tasks["t1"].endswith("mobile games")
    assert "mobile games" in outcome.summary.lower()
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_grill.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'flowai.grill'`.

- [ ] **Step 3: Create `flowai/grill.py`**

```python
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .codex_adapter import CodexAdapter
from .models import Workflow, normalize_managed_tasks
from .templating import extract_json

OWN_ANSWER = "Custom answer"

INSTRUCTIONS = (
    "Interview the user before starting a chain of agents. "
    "Find out what is missing so each task is unambiguous "
    "and verifiable. Ask EXACTLY ONE question at a time. "
    "Offer 2–4 specific answers for each question. "
    "Each option must make a real difference to the outcome. "
    "Skip questions already answered by the tasks or the conversation. "
    "When you have enough information, return done=true."
)

QUESTION_SCHEMA = {
    "done": False,
    "question": "string",
    "options": ["string"],
    "rationale": "string",
}

SUMMARY_SCHEMA = {
    "summary": "string",
    "tasks": {"task ID": "updated prompt"},
    "entry": "string",
}


@dataclass(slots=True)
class GrillQuestion:
    text: str
    options: list[str] = field(default_factory=list)
    rationale: str = ""


@dataclass(slots=True)
class GrillOutcome:
    summary: str = ""
    rewritten_tasks: dict[str, str] = field(default_factory=dict)
    rewritten_entry: str = ""


class GrillSession:
    """Clarify Flow prompts before starting a run."""

    def __init__(
        self,
        workflow: Workflow,
        codex: CodexAdapter,
        model: str,
        workspace: Path,
    ) -> None:
        self.workflow = workflow
        self.codex = codex
        self.model = model
        self.workspace = workspace
        self.history: list[tuple[str, str]] = []
        self._thread_id = ""
        self._done = False

    # ------------------------------------------------------------------
    # Context
    # ------------------------------------------------------------------

    def _flow_context(self) -> str:
        lines: list[str] = [f"# Flow “{self.workflow.name}”"]
        for node in self.workflow.nodes:
            lines.append(f"\n## Node {node.title} ({node.kind}, ID {node.id})")
            if node.kind == "tasks_manager":
                for index, task in enumerate(
                    normalize_managed_tasks(node.config.get("tasks")), start=1
                ):
                    lines.append(f"\n### Task {index} (ID {task['id']})")
                    lines.append(str(task.get("prompt", "")))
                continue
            if node.kind == "entry":
                lines.append(str(node.config.get("text", "")))
                continue
            instructions = str(node.config.get("instructions", "")).strip()
            if instructions:
                lines.append(f"Instructions: {instructions}")
        return "\n".join(lines)

    def _history_text(self) -> str:
        if not self.history:
            return "No questions yet."
        return "\n".join(
            f"- Question: {question}\n  Answer: {answer}"
            for question, answer in self.history
        )

    def _ask(self, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        run = self.codex.run_agent(
            prompt=prompt,
            developer_instructions=INSTRUCTIONS
            + "\n\nReply only with JSON matching this schema:\n"
            + json.dumps(schema, ensure_ascii=False, indent=2),
            model=self.model,
            sandbox="read-only",
            workspace=self.workspace,
            resume_thread_id=self._thread_id,
        )
        self._thread_id = run.thread_id or self._thread_id
        parsed = extract_json(run.text)
        if not isinstance(parsed, dict):
            raise ValueError("GrillMe did not return JSON")
        return parsed

    # ------------------------------------------------------------------
    # Loop
    # ------------------------------------------------------------------

    def next_question(self) -> GrillQuestion | None:
        if self._done:
            return None
        prompt = (
            f"{self._flow_context()}\n\n"
            f"# What we know so far\n{self._history_text()}\n\n"
            "Ask the next question or return done=true."
        )
        parsed = self._ask(prompt, QUESTION_SCHEMA)
        if bool(parsed.get("done")) or not str(parsed.get("question", "")).strip():
            self._done = True
            return None
        options = [
            str(item).strip()
            for item in parsed.get("options", [])
            if str(item).strip()
        ]
        options.append(OWN_ANSWER)
        return GrillQuestion(
            text=str(parsed["question"]).strip(),
            options=options,
            rationale=str(parsed.get("rationale", "")).strip(),
        )

    def answer(self, text: str) -> None:
        question = self.history[-1][0] if self.history else ""
        self.history.append((question, text))

    def record(self, question: str, answer: str) -> None:
        self.history.append((question, answer))

    def finish(self) -> GrillOutcome:
        prompt = (
            f"{self._flow_context()}\n\n"
            f"# Decisions agreed with the user\n{self._history_text()}\n\n"
            "Rewrite the prompts of tasks affected by the agreed decisions. "
            "Omit unrelated tasks from tasks and leave them unchanged. "
            "Keep the original language and structure. Add specific details. "
            "Summarize the decisions briefly in summary."
        )
        parsed = self._ask(prompt, SUMMARY_SCHEMA)
        tasks = parsed.get("tasks")
        rewritten = (
            {str(key): str(value) for key, value in tasks.items()}
            if isinstance(tasks, dict)
            else {}
        )
        return GrillOutcome(
            summary=str(parsed.get("summary", "")).strip(),
            rewritten_tasks=rewritten,
            rewritten_entry=str(parsed.get("entry", "")).strip(),
        )
```

**Note.** `answer` reads its question from history and would require a prior `record(question_text, "")` call. In the dialog, use only `record(question.text, answer_text)`. Keep `answer` for test compatibility and previously recorded questions.

- [ ] **Step 4: Run the test**

Run: `.venv\Scripts\python -m pytest tests/test_grill.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add flowai/grill.py tests/test_grill.py
git commit -m "feat: clarify prompts with the GrillMe engine before a run"
```

---

### Task 26: GrillMe dialog and final comparison

**Files**
- Create: `flowai/ui/grill_dialog.py`
- Test with `tests/test_grill_ui.py`.

**Interfaces**
- This task provides the following interfaces.
  - `GrillWorker(QObject)` runs `GrillSession` in a separate thread. Its signals are `question_ready(object)`, `outcome_ready(object)` and `failed(str)`. Its slots are `request_question()`, `submit_answer(str)` and `request_finish()`.
  - `GrillDialog(AnimatedDialog)` has constructor `GrillDialog(workflow, model, workspace, parent=None)`. It returns `outcome: GrillOutcome | None` and `decision: str`, which can be `"run"`, `"edit"` or `""` for cancellation.
- Use `GrillSession`, `AnimatedButton`, `AnimatedDialog` and the design tokens.

**Question layout.** Start with “Question N” and optional `rationale` in small text. Display the question in a larger font, followed by a **vertical stack** of full-width answer buttons. The last option, “Custom answer,” reveals a field and a “Submit” button. Place “Finish and build prompt” and “Cancel” at the bottom.

**Final page.** Show “Ready,” the `summary` text and a list of changed tasks. Display the old and new prompts in adjacent read-only `QPlainTextEdit` widgets. Offer **Run** (primary) and **Edit**.

- [ ] **Step 1: Write a failing test**

Create `tests/test_grill_ui.py` with the following tests.

```python
from __future__ import annotations

import os
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from flowai.grill import GrillOutcome, GrillQuestion
from flowai.models import FlowNode, Workflow
from flowai.ui.grill_dialog import GrillDialog


def application() -> QApplication:
    return QApplication.instance() or QApplication([])


def _workflow() -> Workflow:
    workflow = Workflow(name="Test")
    manager = FlowNode.create("tasks_manager")
    manager.config["tasks"] = [{"id": "t1", "prompt": "Old task", "attachments": []}]
    workflow.nodes = [manager]
    return workflow


def test_question_options_are_vertical_buttons(tmp_path: Path) -> None:
    application()
    dialog = GrillDialog(_workflow(), "gpt-5.6-terra", tmp_path)
    dialog.show_question(
        GrillQuestion(
            text="Which market?",
            options=["Mobile games", "Web", "Custom answer"],
            rationale="More detail needed",
        )
    )
    assert [button.text() for button in dialog.option_buttons] == [
        "Mobile games",
        "Web",
        "Custom answer",
    ]
    dialog.deleteLater()


def test_ready_page_shows_diff(tmp_path: Path) -> None:
    application()
    dialog = GrillDialog(_workflow(), "gpt-5.6-terra", tmp_path)
    dialog.show_outcome(
        GrillOutcome(
            summary="Market: mobile games",
            rewritten_tasks={"t1": "New task"},
        )
    )
    assert "Old task" in dialog.diff_text()
    assert "New task" in dialog.diff_text()
    dialog.deleteLater()
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_grill_ui.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'flowai.ui.grill_dialog'`.

- [ ] **Step 3: Create `flowai/ui/grill_dialog.py`**

Implement the interfaces above. Tests and the main window rely on `option_buttons: list[AnimatedButton]`, `show_question(question: GrillQuestion) -> None`, `show_outcome(outcome: GrillOutcome) -> None`, `diff_text() -> str`, `outcome` and `decision`. Use a `QStackedWidget` with waiting, question and ready pages. While waiting, show “The agent is preparing a question…” in a pulsing row like the one in the log.

Clicking an answer calls `session.record(question.text, selected_text)` and requests the next question from the worker. When `next_question()` returns `None` or the user selects Finish, the worker calls `finish()` and the dialog switches to the Ready page.

- [ ] **Step 4: Run the tests**

Run: `.venv\Scripts\python -m pytest tests/test_grill_ui.py -q`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add flowai/ui/grill_dialog.py tests/test_grill_ui.py
git commit -m "feat: present GrillMe options vertically and compare final prompts"
```

---

### Task 27: Offer Run or GrillMe and pass the agreed changes to the Flow

**Files**
- Create: `flowai/ui/run_start_dialog.py`
- Modify: `flowai/ui/main_window.py:1311-1398` (`run_workflow`)
- Modify `flowai/engine.py` to expose the `{{grill_summary}}` template variable.
- Modify `flowai/models.py` to update the default Prompt Reviewer prompt.
- Test with `tests/test_workspaces_ui.py` and `tests/test_core.py`.

**Interfaces**
- Add `RunStartDialog(AnimatedDialog)` with `choice: str` set to `"run"` or `"grill"`. The “Don't ask again” checkbox calls `QSettings("FlowAI", "FlowAI").setValue("run/skip_start_dialog", True)`. Save `Workflow.grill_summary: str` in the Flow file and expose it as `{{grill_summary}}` to templates.
- Use `GrillDialog` and `GrillOutcome`.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_core.py`.

```python
def test_grill_summary_reaches_prompt_reviewer(tmp_path: Path) -> None:
    pipeline = Pipeline(tmp_path)
    pipeline.workflow.grill_summary = "Market: mobile games"
    pipeline.improver.config["prompt"] = "{{entry_prompt}}\n{{grill_summary}}"
    runner = WorkflowRunner(pipeline.workflow)
    runner.run()
    improver_call = next(
        call for call in codex_adapter.FAKE_CALLS if call["model"] == "improver-model"
    )
    assert "Market: mobile games" in improver_call["prompt"]
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_core.py::test_grill_summary_reaches_prompt_reviewer -q`
Expected: FAIL — `AttributeError: 'Workflow' object has no attribute 'grill_summary'`.

- [ ] **Step 3: Add the model field**

In `flowai/models.py`, add `grill_summary: str = ""` to `Workflow` and include it in `to_dict` and `from_dict`.

Add the following block to the default `prompt_reviewer` prompt.

```python
            prompt=(
                "# User prompt\n{{entry_prompt}}\n\n"
                "# Decisions agreed with the user (GrillMe)\n{{grill_summary}}\n"
                "These are user decisions. Preserve them exactly. "
                "Clarify the prompt around them.\n\n"
                "# Downstream nodes\n{{flow_chain}}\n\n"
                "Return the improved prompt and a list of your changes."
            ),
```

- [ ] **Step 4: Expose the template variable**

In `flowai/engine.py`, add this key when building `context` to render node templates.

```python
            "grill_summary": self.workflow.grill_summary
            or "No specific agreements were made.",
```

- [ ] **Step 5: Create `flowai/ui/run_start_dialog.py`**

Use two large buttons, **Run now** (`success` variant, `play` icon) and **GrillMe — clarify before running** (`primary` variant, `sparkles` icon). Below them, add “Always run immediately without asking” and explain how GrillMe asks questions and revises task prompts.

- [ ] **Step 6: Integrate with `run_workflow`**

At the start of `run_workflow`, only when `resume is False`, add the following.

```python
        settings = QSettings("FlowAI", "FlowAI")
        if not bool(settings.value("run/skip_start_dialog", False, type=bool)):
            starter = RunStartDialog(self)
            if starter.exec() != QDialog.DialogCode.Accepted:
                return
            if starter.choice == "grill" and not self._run_grill(session):
                return
```

Add a method for the Run/Edit cycle.

```python
    def _run_grill(self, session: WorkspaceSession) -> bool:
        """Run a GrillMe session. Return True when the Flow can start."""
        workflow = session.workflow
        if workflow is None:
            return False
        while True:
            dialog = GrillDialog(
                workflow,
                self._grill_model(workflow),
                workflow.resolved_workspace(session.project_path),
                self,
            )
            dialog.exec()
            if dialog.decision == "run" and dialog.outcome is not None:
                self._apply_grill_outcome(session, dialog.outcome)
                return True
            if dialog.decision == "edit" and dialog.outcome is not None:
                self._apply_grill_outcome(session, dialog.outcome)
                self.inspector.focus_first_task()
                if (
                    QMessageBox.question(
                        self,
                        "Continue clarification?",
                        "Prompts updated. Run GrillMe again "
                        "with your revisions?",
                    )
                    != QMessageBox.StandardButton.Yes
                ):
                    return False
                continue
            return False
```

`_apply_grill_outcome` writes new task prompts and `entry.text` to the nodes, sets `workflow.grill_summary` and calls `self._mark_dirty()` and `self._commit_current_history()`. This records the changes as a regular edit with `Ctrl+Z` support.

`_grill_model` uses the Prompt Reviewer model when available and otherwise falls back to `"gpt-5.6-terra"`.

- [ ] **Step 7: Run the tests and linter**

Run: `.venv\Scripts\python -m pytest tests/ -q`
Expected: PASS.
Run: `.venv\Scripts\python -m ruff check flowai tests`
Expected: `All checks passed!`

- [ ] **Step 8: Documentation**

In the Quick start section of `README.md`, expand the Run step.

```markdown
Select **Run** to start immediately or go through **GrillMe** first.
GrillMe asks one question at a time with suggested answers and an
option to write your own. After the last answer, it shows the proposed
changes to each task. You can run the Flow or select **Edit** to
adjust the prompts and go through GrillMe again with those edits.
These changes behave like ordinary edits. You can undo them with `Ctrl+Z`,
and the file changes only when you select Save.
```

- [ ] **Step 9: Commit**

```bash
git add flowai/ui/run_start_dialog.py flowai/ui/main_window.py flowai/engine.py flowai/models.py README.md tests/
git commit -m "feat: offer GrillMe before a run and carry decisions into the Flow"
```

---

### Task 28: Create a Flow with AI

**Files**
- Create: `flowai/ui/flow_composer_dialog.py`
- Modify: `flowai/ui/main_window.py:1191-1203` (`new_workflow`)
- Modify `flowai/codex_auth.py` to list models.
- Test with `tests/test_flow_composer_ui.py`.

**Interfaces**
- This task provides the following interfaces.
  - `flowai/codex_auth.py::available_models() -> list[str]` reads `Codex.models()` with a fallback of `["gpt-5.6-terra", "gpt-5.6-terra-max", "gpt-5.6-flex"]`.
  - `FlowComposerDialog(AnimatedDialog)` has fields `prompt: QPlainTextEdit`, `model: QComboBox`, `grill: QCheckBox` (checked by default) and `workspace: QLineEdit`. It uses `log: LogPanel` and returns `saved_path: str`.
- Use `flowai_server_config` (task 24), `GrillDialog` (task 26), `LogPanel` (task 19) and `DraftStore` through MCP.

**User flow.** New offers three options, Blank, Starter (the existing `starter_workflow`) and Build with AI. The last opens this dialog. The user enters a request, chooses a model, leaves GrillMe enabled and selects Build. With GrillMe enabled, the agent clarifies the request before building. It uses `sandbox="read-only"` for the selected working directory and the FlowAI MCP server to access the node reference, `guides/*.md` and existing Flows via `list_flows`. `LogPanel` shows progress just like the main log. Open the finished file in a new workspace.

- [ ] **Step 1: Write a failing test**

Create `tests/test_flow_composer_ui.py` with the following tests.

```python
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from flowai.ui.flow_composer_dialog import FlowComposerDialog


def application() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_composer_defaults_to_grill_enabled() -> None:
    application()
    dialog = FlowComposerDialog()
    assert dialog.grill.isChecked() is True
    assert dialog.model.count() > 0
    dialog.deleteLater()
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `.venv\Scripts\python -m pytest tests/test_flow_composer_ui.py -q`
Expected: FAIL — `ModuleNotFoundError: No module named 'flowai.ui.flow_composer_dialog'`.

- [ ] **Step 3: Add the model list**

Update `flowai/codex_auth.py` as follows.

```python
FALLBACK_MODELS = ("gpt-5.6-terra", "gpt-5.6-terra-max", "gpt-5.6-flex")


def available_models() -> list[str]:
    """List models available to this account, falling back to a known minimum."""
    try:
        import openai_codex

        with openai_codex.Codex() as codex:
            response = codex.models()
            names = [
                str(getattr(item, "id", "") or getattr(item, "name", ""))
                for item in getattr(response, "models", [])
            ]
            cleaned = [name for name in names if name]
            if cleaned:
                return cleaned
    except Exception:  # noqa: BLE001 - Model listing is optional.
        LOGGER.info("Could not retrieve the model list", exc_info=True)
    return list(FALLBACK_MODELS)
```

- [ ] **Step 4: Create `flowai/ui/flow_composer_dialog.py`**

Implement the interfaces above. Pass the following builder instructions as `developer_instructions`.

```python
COMPOSER_INSTRUCTIONS = (
    "Build a Flow for FlowAI using the MCP server “flowai”. "
    "Follow this sequence: "
    "1) Call list_guides and read all guides to understand how "
    "nodes work and which connections are valid. "
    "2) Call list_node_kinds for the exact configuration fields. "
    "3) call list_flows on !_projects and read one or two existing "
    "Flows as examples of the wording to use. "
    "4) Inspect the user's workspace so tasks refer to "
    "real paths and files. "
    "5) Build the Flow with create_flow / add_node / set_node_config / "
    "set_tasks / connect_nodes. Call auto_layout, then validate_flow, and "
    "fix all errors. "
    "6) call save_flow only when validation passes. "
    "Use detailed, specific tasks like those in the reference Flows. Explain what to do, "
    "which files to use and how to determine whether the result is acceptable."
)
```

Use a `QThread` worker and connect `on_activity` to `LogPanel.set_activity` to keep the dialog responsive and show what the agent is doing.

- [ ] **Step 5: Integrate with `new_workflow`**

`new_workflow` presents three options. Build with AI opens `FlowComposerDialog`. On success, use the existing file-opening logic with `dialog.saved_path` to create a workspace.

- [ ] **Step 6: Run the tests and linter**

Run: `.venv\Scripts\python -m pytest tests/ -q`
Expected: PASS.
Run: `.venv\Scripts\python -m ruff check flowai tests`
Expected: `All checks passed!`

- [ ] **Step 7: Check the complete scenario manually**

Launch FlowAI → **New** → **Build with AI**. Enter “Build a Flow that reviews my levels in D:/Work/PixelFlow and writes a report.” Keep GrillMe enabled, answer the questions, wait for the build and confirm that the new Flow opens, validates and contains meaningful tasks.

- [ ] **Step 8: Documentation**

Add this to `README.md`.

```markdown
## Build a Flow with AI

Open **File → New → Build with AI**. Describe what you want, select
a GPT model and leave **GrillMe** enabled (the default). The agent
clarifies your request, then uses FlowAI's MCP server to read the
guides in `guides/`, consult existing projects for examples and inspect
the selected working directory. It builds and validates the Flow.
```

- [ ] **Step 9: Commit**

```bash
git add flowai/ui/flow_composer_dialog.py flowai/ui/main_window.py flowai/codex_auth.py README.md tests/test_flow_composer_ui.py
git commit -m "feat: build a new Flow with AI through MCP"
```

---

## Plan review

**Coverage**

| Change | Tasks |
|---|---|
| 0 — Console-free startup | 0 |
| 1 — Per-task attempt limit, yellow port and failure marker | 8, 9, 10, 11 |
| 2 — Live activity, intermediate files and interactive paths | 17, 18, 19, 20 |
| 3 — PC sleep | 1 |
| 4 — GrillMe at startup | 25, 26, 27 |
| 5 — Dark Files dialog | 2 |
| 6 — Total task time | 3 |
| 7 — Stats dialog | 4, 5, 6 |
| 8 — MCP | 21, 22, 23, 24 |
| 9 — Create a Flow with AI | 28 |
| 10 — Results dialog | 7 |
| Interface — Title bars, text, buttons and animations | 12, 13, 14, 15, 16 |

**Risks to track**

1. **MCP feasibility (task 24, step 1).** If `thread_start(config={"mcp_servers": ...})` fails to register the server, use the task 28 fallback with the reference in the prompt and validation afterward. Other tasks can proceed.
2. **Streaming (task 17) bypasses `TurnHandle.run()`.** Handle the SDK's `failed` check in `agent_run_from_turn`. Otherwise a failed turn could silently produce empty output, as in change 3.
3. **`QFileSystemWatcher` has a handle limit.** Task 20 caps directories at `MAX_WATCHED_DIRECTORIES = 400` and performs a full scan every 900 ms instead of watching each file.
4. **60 fps canvas updates (task 15)** run only with active nodes or an active edge. Step 7 verifies that idle CPU consumption remains low.
5. **Task 14 changes toolbar button creation.** Update tests that use `toolbar.widgetForAction` as described in step 7.

**Out of scope**
- Raising `FLOW_FORMAT_VERSION`. The global constraint requires keeping the format version.
- Rearranging the main window. The design discussion retained the existing layout.
- Mica and Acrylic glass effects because of Windows 10 compatibility.
- A question limit for GrillMe. The chosen design leaves the count open.
