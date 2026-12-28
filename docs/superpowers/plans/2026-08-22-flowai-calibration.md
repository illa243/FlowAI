# FlowAI Calibration Implementation Plan

> **Historical implementation plan.** The original workflow called for `superpowers:subagent-driven-development` or `superpowers:executing-plans`, working through each task in turn and tracking steps with `- [ ]`.

**Goal.** Calibrate a Flow for a task in one iteration. The reviewer identifies the skills the agent used, explains each shortfall and proposes specific skill and prompt changes. A new node pauses the Flow, sends a Windows notification and opens a dialog with diffs and a Regenerate Prompt button.

**Architecture.** Connect a `calibrator` node to the FALSE port of Result. On the Kth failed review (default 1), start a **second turn in the same Task Reviewer Codex thread**. The reviewer already knows the task, output and verdict and can focus on the skills and proposed edits. The engine identifies opened skills from recorded agent steps and provides the full catalog. Save the report and checkpoint to disk, display two tabs and restart the task with its attempt counter reset when the user selects Apply.

**Stack.** Python 3.14, PySide6 6.9+, the `openai-codex` SDK (`skills/list`, `skills/config/write` and `SkillInput`), the standard library's `difflib`, Windows toast notifications via WinRT `ToastNotificationManager` and pytest.

## Global Constraints

- **Keep `FLOW_FORMAT_VERSION` at 2.** `Workflow.from_dict` rejects lower versions, so increasing the version would break existing `!_projects/*.flowai.json` files. Add the node and configuration fields within the existing format. `_default_config` supplies missing values for older files.
- **Use English for UI text, comments and docstrings.** Follow the conventions in `flowai/`. Keep identifiers in English.
- **Keep technical node names in English.** Follow the existing labels in `NODE_LABELS`, including `"Task Reviewer"` and `"Result"`.
- **Keep tests offline.** The `_fake_codex` fixture sets `FLOWAI_FAKE_CODEX=1`. UI tests set `QT_QPA_PLATFORM=offscreen` before importing PySide6.
- **Leave skill `scripts/` and `assets/` directories untouched.** Reviewer edits are limited to `SKILL.md` and `references/*.md`.
- **Protect skills with `scope == "system"`.** Codex installs them. They can be disabled but must remain intact.
- **Require an explicit user action before writing changes to disk.** Back up a skill before every write.
- **Run `ruff check flowai tests` after each task.** Keep the default Ruff line length of 88 characters.
- Run commands from `C:\dev\FlowAI` using `.venv\Scripts\python.exe`.

## Decisions from the planning interview

| Question | Decision |
|---|---|
| When does the node pause the Flow? | Set threshold K on the node, default 1. |
| How are skills identified? | Detect them in the agent steps and provide the full skill catalog. |
| Who writes recommendations? | A new agent node continues the Task Reviewer Codex thread. |
| What can change? | `SKILL.md`, `references/*.md`, the task prompt and the node's `prompt` and `instructions`. |
| Where do skill edits go? | Apply selected hunks to the global skill after creating a backup. |
| Dialog layout | One window with two tabs. |
| After Apply | Reset the attempt counter and restart this task. |
| Regenerate Prompt scope | Always revise the failed task. Update others only if affected by the decisions. |
| Start over and old files | Leave files intact and add the instruction to the prompt. |
| Notification | Use a native Windows toast with buttons and a tray balloon fallback. |
| Skill categories | Keep a FlowAI file and support one-click categorization with AI. |
| Skills tab actions | Read, enable or disable, move to the Recycle Bin and import from a folder, ZIP or AI. |
| Pinning skills | Use the Skills field on the node or the Pin button in the changes dialog. |
| What survives a restart? | Save the rejection and checkpoint to disk. |
| Two counters | Calibration handles its own K threshold first. EXHAUSTED is a safeguard. |
| When to display results | Finish analysis first, then send one notification and open the complete report. |

## File Structure

**New modules**

| File | Responsibility |
|---|---|
| `flowai/skills.py` | Read Codex skills through the SDK or disk fallback, categorize them, enable or disable, delete, import, back up and detect usage in agent steps. |
| `flowai/calibration.py` | Represent findings, images and proposals, define the agent JSON schema, parse responses tolerantly and read and write reports. |
| `flowai/ui/diff_view.py` | Show an SVN/GitHub-style split diff with originals on the left, changes on the right, line and word highlighting and a checkbox per hunk. |
| `flowai/ui/calibration_dialog.py` | Display two tabs, Why rejected and Proposed changes. |
| `flowai/ui/skills_page.py` | Group skills by category in Settings, with controls for viewing, disabling, deleting and importing. |
| `flowai/ui/toast.py` | Send a WinRT toast with buttons and a `QSystemTrayIcon` fallback. |
| `tests/test_skills.py` | Test the skill catalog. |
| `tests/test_calibration.py` | Test the report model and calibration engine. |
| `tests/test_calibration_ui.py` | Test the calibration dialog and diff widget. |
| `tests/test_skills_ui.py` | Test the Skills tab. |

**Modified files**

| File | Changes |
|---|---|
| `flowai/models.py` | Add the `calibrator` label, color, ports, configuration and validation. Add the `skills` field to agent nodes. |
| `flowai/codex_adapter.py` | Add `SkillInput` to `_build_input` and wrap `client.request` in `list_skills` and `set_skill_enabled`. |
| `flowai/engine.py` | Add `_execute_calibrator`, `calibration_attempts`, `thread_source` and protocol skill detection. Fix initial queue selection. |
| `flowai/run_history.py` | `save_checkpoint` / `load_checkpoint` / `find_pending_run` |
| `flowai/ui/inspector.py` | Add Skills and calibration fields and warn about unreachable EXHAUSTED branches. |
| `flowai/ui/canvas.py` | Draw a node with no output ports. |
| `flowai/ui/main_window.py` | Add settings tabs, calibration dialog, notification and checkpoint persistence and recovery. |
| `flowai/grill.py` | Add calibration context and a required first question. |
| `flowai/ui/grill_dialog.py` | Accept calibration context and select a model and reasoning effort. |
| `flowai/mcp/schema.py` | Describe the new node to MCP. |
| `FLOWAI_NODE_GUIDE.md` | Document the calibration node and Skills field. |
| `install.ps1` | Add a Start menu shortcut with `System.AppUserModel.ID`. |

---

## Phase 0 — Skill catalog

This phase delivers a usable Skills tab on its own.

### Task 1: Read the skill catalog

**Files:**
- Create: `flowai/skills.py`
- Test: `tests/test_skills.py`

**Interfaces:**
- No dependencies.
- Produces:
  - `SKILLS_ROOT: Path` — `Path.home() / ".codex" / "skills"`
  - `FLOWAI_DIR: Path`, `CATEGORIES_FILE: Path`, `BACKUPS_DIR: Path`
  - `DEFAULT_CATEGORY: str = "Uncategorized"`
  - `class SkillEntry` has fields `name: str`, `description: str`, `path: Path`, `scope: str = "user"`, `enabled: bool = True` and `error: str = ""` and properties `skill_file -> Path`, `reference_files -> list[Path]`, `markdown_files -> list[Path]` and `editable -> bool`.
  - `read_frontmatter(text: str) -> tuple[str, str]`
  - `scan_skills(root: Path = SKILLS_ROOT) -> list[SkillEntry]`
  - `catalogue_text(entries: list[SkillEntry]) -> str`

- [ ] **Step 1: Write a failing test for front matter parsing and directory scanning**

Create `tests/test_skills.py` with the following tests.

```python
from __future__ import annotations

from pathlib import Path

from flowai.skills import (
    DEFAULT_CATEGORY,
    SkillEntry,
    catalogue_text,
    read_frontmatter,
    scan_skills,
)


def make_skill(root: Path, name: str, description: str, *, body: str = "") -> Path:
    directory = root / name
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n\n# {name}\n{body}\n",
        encoding="utf-8",
    )
    return directory


def test_read_frontmatter_extracts_name_and_description() -> None:
    text = "---\nname: birds-map\ndescription: Arranges the map\n---\n\n# Birds\n"
    assert read_frontmatter(text) == ("birds-map", "Arranges the map")


def test_read_frontmatter_survives_quoted_values() -> None:
    text = '---\nname: "figma-use"\ndescription: "**MANDATORY** prerequisite"\n---\n'
    assert read_frontmatter(text) == ("figma-use", "**MANDATORY** prerequisite")


def test_read_frontmatter_returns_empty_without_frontmatter() -> None:
    assert read_frontmatter("# Just a heading\n") == ("", "")


def test_scan_skills_finds_every_skill_folder(tmp_path: Path) -> None:
    make_skill(tmp_path, "image-cutout", "Removes backgrounds")
    make_skill(tmp_path, "birds-map", "Arranges the map")
    entries = scan_skills(tmp_path)
    assert [entry.name for entry in entries] == ["birds-map", "image-cutout"]
    assert entries[0].description == "Arranges the map"
    assert entries[0].scope == "user"


def test_scan_skills_marks_system_folder(tmp_path: Path) -> None:
    make_skill(tmp_path / ".system", "imagegen", "Generates images")
    entries = scan_skills(tmp_path)
    assert [(entry.name, entry.scope) for entry in entries] == [
        ("imagegen", "system")
    ]
    assert entries[0].editable is False


def test_scan_skills_reports_broken_skill(tmp_path: Path) -> None:
    (tmp_path / "broken").mkdir(parents=True)
    entries = scan_skills(tmp_path)
    assert entries[0].name == "broken"
    assert "SKILL.md" in entries[0].error


def test_reference_files_are_listed(tmp_path: Path) -> None:
    directory = make_skill(tmp_path, "birds-map", "Arranges the map")
    (directory / "references").mkdir()
    (directory / "references" / "grammar.md").write_text("text", encoding="utf-8")
    (directory / "scripts").mkdir()
    (directory / "scripts" / "run.py").write_text("print(1)", encoding="utf-8")
    entry = scan_skills(tmp_path)[0]
    assert [path.name for path in entry.reference_files] == ["grammar.md"]
    assert [path.name for path in entry.markdown_files] == [
        "SKILL.md",
        "grammar.md",
    ]


def test_catalogue_text_is_compact_and_named(tmp_path: Path) -> None:
    make_skill(tmp_path, "image-cutout", "Removes photo backgrounds")
    text = catalogue_text(scan_skills(tmp_path))
    assert "image-cutout" in text
    assert "Removes photo backgrounds" in text
    assert text.startswith("- ")


def test_default_category_is_named() -> None:
    assert DEFAULT_CATEGORY == "Uncategorized"


def test_skill_entry_defaults() -> None:
    entry = SkillEntry(name="x", description="y", path=Path("z"))
    assert entry.enabled is True
    assert entry.scope == "user"
    assert entry.editable is True
```

- [ ] **Step 2: Run the test and confirm it fails**

```bash
.venv/Scripts/python.exe -m pytest tests/test_skills.py -v
```

Expected: `ModuleNotFoundError: No module named 'flowai.skills'`.

- [ ] **Step 3: Implement `flowai/skills.py`**

```python
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

SKILLS_ROOT = Path.home() / ".codex" / "skills"
FLOWAI_DIR = SKILLS_ROOT / ".flowai"
CATEGORIES_FILE = FLOWAI_DIR / "categories.json"
BACKUPS_DIR = FLOWAI_DIR / "backups"
DEFAULT_CATEGORY = "Uncategorized"
SYSTEM_FOLDER = ".system"

# Maximum length of skill descriptions in the agent's catalog.
DESCRIPTION_LIMIT = 240

_FRONTMATTER = re.compile(r"\A---\s*\n(.*?)\n---\s*(?:\n|\Z)", re.DOTALL)
_FIELD = re.compile(r"^(name|description)\s*:\s*(.+?)\s*$", re.MULTILINE)


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
        return value[1:-1]
    return value


def read_frontmatter(text: str) -> tuple[str, str]:
    """Read `name` and `description` from the YAML header of SKILL.md.

    These two fields always occupy one line each in a skill.
    Avoid a full YAML parser dependency for two lines.
    """
    match = _FRONTMATTER.match(text)
    if match is None:
        return "", ""
    values = {key: _unquote(value) for key, value in _FIELD.findall(match.group(1))}
    return values.get("name", ""), values.get("description", "")


@dataclass(slots=True)
class SkillEntry:
    """One Codex skill as seen by FlowAI."""

    name: str
    description: str
    path: Path
    scope: str = "user"
    enabled: bool = True
    error: str = ""
    category: str = ""
    tools: list[str] = field(default_factory=list)

    @property
    def skill_file(self) -> Path:
        return self.path / "SKILL.md"

    @property
    def reference_files(self) -> list[Path]:
        """Markdown from `references/` that the Reviewer may edit."""
        directory = self.path / "references"
        if not directory.is_dir():
            return []
        return sorted(directory.glob("*.md"))

    @property
    def markdown_files(self) -> list[Path]:
        found = [self.skill_file] if self.skill_file.is_file() else []
        found.extend(self.reference_files)
        return found

    @property
    def editable(self) -> bool:
        """Codex manages system skills. Editing and deletion are disabled."""
        return self.scope != "system"


def _entry_from_directory(directory: Path, scope: str) -> SkillEntry:
    skill_file = directory / "SKILL.md"
    if not skill_file.is_file():
        return SkillEntry(
            name=directory.name,
            description="",
            path=directory,
            scope=scope,
            error=f"No SKILL.md in directory: {directory}",
        )
    try:
        text = skill_file.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        return SkillEntry(
            name=directory.name,
            description="",
            path=directory,
            scope=scope,
            error=str(exc),
        )
    name, description = read_frontmatter(text)
    return SkillEntry(
        name=name or directory.name,
        description=description,
        path=directory,
        scope=scope,
    )


def scan_skills(root: Path = SKILLS_ROOT) -> list[SkillEntry]:
    """Read skills from disk as a fallback when the SDK fails to respond."""
    if not root.is_dir():
        return []
    entries: list[SkillEntry] = []
    for directory in sorted(root.iterdir()):
        if not directory.is_dir():
            continue
        if directory.name == SYSTEM_FOLDER:
            for nested in sorted(directory.iterdir()):
                if nested.is_dir():
                    entries.append(_entry_from_directory(nested, "system"))
            continue
        if directory.name.startswith("."):
            continue
        entries.append(_entry_from_directory(directory, "user"))
    return sorted(entries, key=lambda entry: entry.name.casefold())


def catalogue_text(entries: list[SkillEntry]) -> str:
    """Format one skill per line for the reviewer's prompt."""
    lines: list[str] = []
    for entry in entries:
        if not entry.enabled or entry.error:
            continue
        description = entry.description.strip().replace("\n", " ")
        if len(description) > DESCRIPTION_LIMIT:
            description = description[:DESCRIPTION_LIMIT] + "…"
        lines.append(f"- `{entry.name}` — {description}")
    return "\n".join(lines)
```

- [ ] **Step 4: Run the tests**

```bash
.venv/Scripts/python.exe -m pytest tests/test_skills.py -v
```

Expected: 9 passed.

- [ ] **Step 5: Run the linter and commit**

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

```bash
git add flowai/skills.py tests/test_skills.py && git commit -m "feat(skills): read the Codex skill catalogue from disk"
```

---

### Task 2: Read the skill catalog through the SDK and add categories

**Files:**
- Modify: `flowai/skills.py`
- Modify: `flowai/codex_adapter.py`
- Test: `tests/test_skills.py`

**Interfaces:**
- Use `SkillEntry` and `scan_skills` from task 1 and `CodexAdapter` from `flowai/codex_adapter.py`.
- Produces:
  - `CodexAdapter.list_skills(cwd: Path | None = None) -> list[dict[str, Any]]` returns raw `SkillMetadata` records as dictionaries or an empty list if unavailable.
  - `CodexAdapter.set_skill_enabled(name: str, enabled: bool) -> bool`
  - `flowai.skills.list_skills(codex: Any | None = None, root: Path = SKILLS_ROOT) -> list[SkillEntry]`
  - `flowai.skills.load_categories(path: Path = CATEGORIES_FILE) -> dict[str, str]`
  - `flowai.skills.save_categories(mapping: dict[str, str], path: Path = CATEGORIES_FILE) -> None`
  - `flowai.skills.categorized(entries: list[SkillEntry], mapping: dict[str, str]) -> dict[str, list[SkillEntry]]`

- [ ] **Step 1: Write failing tests**

Add the following to `tests/test_skills.py`.

```python
import json

import pytest

from flowai.codex_adapter import CodexAdapter
from flowai.skills import (
    categorized,
    list_skills,
    load_categories,
    save_categories,
)


class FakeClient:
    def __init__(self, payload: object, *, fail: bool = False) -> None:
        self.payload = payload
        self.fail = fail
        self.calls: list[tuple[str, object]] = []

    def request(self, method: str, params: object = None) -> object:
        self.calls.append((method, params))
        if self.fail:
            raise RuntimeError("method unavailable")
        return self.payload


def test_adapter_lists_skills_through_the_sdk() -> None:
    adapter = CodexAdapter()
    adapter._client = object()
    adapter._client_handle = FakeClient(
        {
            "data": [
                {
                    "cwd": "d:/proj",
                    "errors": [],
                    "skills": [
                        {
                            "name": "image-cutout",
                            "description": "Removes backgrounds",
                            "path": "C:/skills/image-cutout",
                            "scope": "user",
                            "enabled": True,
                        }
                    ],
                }
            ]
        }
    )
    assert adapter.list_skills() == [
        {
            "name": "image-cutout",
            "description": "Removes backgrounds",
            "path": "C:/skills/image-cutout",
            "scope": "user",
            "enabled": True,
        }
    ]


def test_adapter_returns_nothing_when_the_method_is_missing() -> None:
    adapter = CodexAdapter()
    adapter._client = object()
    adapter._client_handle = FakeClient({}, fail=True)
    assert adapter.list_skills() == []


def test_adapter_writes_the_enabled_flag() -> None:
    adapter = CodexAdapter()
    adapter._client = object()
    handle = FakeClient({"effectiveEnabled": False})
    adapter._client_handle = handle
    assert adapter.set_skill_enabled("birds-map", False) is True
    assert handle.calls == [
        ("skills/config/write", {"name": "birds-map", "enabled": False})
    ]


class StubCodex:
    def __init__(self, records: list[dict[str, object]]) -> None:
        self.records = records

    def list_skills(self, cwd: object = None) -> list[dict[str, object]]:
        return self.records


def test_list_skills_prefers_the_sdk(tmp_path: Path) -> None:
    make_skill(tmp_path, "on-disk-only", "Irrelevant")
    codex = StubCodex(
        [
            {
                "name": "image-cutout",
                "description": "Removes backgrounds",
                "path": str(tmp_path / "image-cutout"),
                "scope": "user",
                "enabled": False,
            }
        ]
    )
    entries = list_skills(codex, root=tmp_path)
    assert [entry.name for entry in entries] == ["image-cutout"]
    assert entries[0].enabled is False


def test_list_skills_falls_back_to_disk(tmp_path: Path) -> None:
    make_skill(tmp_path, "birds-map", "Arranges the map")
    entries = list_skills(None, root=tmp_path)
    assert [entry.name for entry in entries] == ["birds-map"]


def test_categories_round_trip(tmp_path: Path) -> None:
    target = tmp_path / "categories.json"
    save_categories({"image-cutout": "Images"}, path=target)
    assert load_categories(path=target) == {"image-cutout": "Images"}
    assert json.loads(target.read_text(encoding="utf-8")) == {
        "image-cutout": "Images"
    }


def test_load_categories_survives_broken_file(tmp_path: Path) -> None:
    target = tmp_path / "categories.json"
    target.write_text("not json", encoding="utf-8")
    assert load_categories(path=target) == {}


def test_categorized_groups_and_sorts(tmp_path: Path) -> None:
    make_skill(tmp_path, "image-cutout", "Background")
    make_skill(tmp_path, "steam-image", "Steam")
    make_skill(tmp_path, "develop-web-game", "Game")
    entries = scan_skills(tmp_path)
    groups = categorized(
        entries, {"image-cutout": "Images", "steam-image": "Images"}
    )
    assert list(groups) == ["Images", DEFAULT_CATEGORY]
    assert [entry.name for entry in groups["Images"]] == [
        "image-cutout",
        "steam-image",
    ]
    assert [entry.name for entry in groups[DEFAULT_CATEGORY]] == [
        "develop-web-game"
    ]
```

- [ ] **Step 2: Run the tests and confirm they fail**

```bash
.venv/Scripts/python.exe -m pytest tests/test_skills.py -v
```

Expect `AttributeError: 'CodexAdapter' object has no attribute 'list_skills'` and `ImportError: cannot import name 'list_skills'`.

- [ ] **Step 3: Expose the client and skill methods in `flowai/codex_adapter.py`**

In `CodexAdapter.__init__`, add a field after `self._module: Any = None`.

```python
        self._client_handle: Any = None
```

In `CodexAdapter.__enter__`, add this immediately after `self._client.__enter__()`.

```python
        # The low-level client can call arbitrary JSON-RPC methods.
        # The SDK supports skills/* but has no typed wrappers for them yet.
        self._client_handle = getattr(self._client, "_client", None)
```

In `CodexAdapter.__exit__`, add `self._client_handle = None` when clearing `self._client`.

Add two methods after `cancel_active`.

```python
    def list_skills(self, cwd: Path | None = None) -> list[dict[str, Any]]:
        """Get the skill catalog as seen by Codex.

        The file system cannot report `enabled` status or plugin skills.
        Ask the SDK first. When the method is unavailable, return an empty
        list so the caller can fall back to a disk scan.
        """
        handle = self._client_handle
        if handle is None or not hasattr(handle, "request"):
            return []
        params: dict[str, Any] = {}
        if cwd is not None:
            params["cwds"] = [str(cwd)]
        try:
            payload = handle.request("skills/list", params)
        except Exception:  # noqa: BLE001 - Older SDKs may lack this method.
            LOGGER.info("SDK does not support skills/list. Reading skills from disk.")
            return []
        records: list[dict[str, Any]] = []
        entries = payload.get("data") if isinstance(payload, dict) else None
        for entry in entries or []:
            if not isinstance(entry, dict):
                continue
            for skill in entry.get("skills") or []:
                if isinstance(skill, dict):
                    records.append(skill)
        return records

    def set_skill_enabled(self, name: str, enabled: bool) -> bool:
        """Enable or disable a skill using the built-in Codex mechanism."""
        handle = self._client_handle
        if handle is None or not hasattr(handle, "request"):
            return False
        try:
            handle.request(
                "skills/config/write", {"name": name, "enabled": enabled}
            )
        except Exception:  # noqa: BLE001 - Report errors in the interface.
            LOGGER.exception("Could not change the enabled state of skill %s", name)
            return False
        return True
```

- [ ] **Step 4: Add categories and `list_skills` to `flowai/skills.py`**

Add imports at the top of the file.

```python
import json
import logging
from typing import Any
```

Place `LOGGER = logging.getLogger(__name__)` after the constants.

Append the following functions.

```python
def _entry_from_record(record: dict[str, Any]) -> SkillEntry:
    raw_path = str(record.get("path") or "")
    return SkillEntry(
        name=str(record.get("name") or Path(raw_path).name),
        description=str(record.get("description") or ""),
        path=Path(raw_path),
        scope=str(record.get("scope") or "user"),
        enabled=bool(record.get("enabled", True)),
    )


def list_skills(codex: Any | None = None, root: Path = SKILLS_ROOT) -> list[SkillEntry]:
    """Get skills from the SDK, falling back to disk."""
    records: list[dict[str, Any]] = []
    if codex is not None and hasattr(codex, "list_skills"):
        try:
            records = codex.list_skills()
        except Exception:  # noqa: BLE001 - Keep the UI usable if the catalog fails.
            LOGGER.exception("Could not load the skill catalog from the SDK")
            records = []
    if not records:
        return scan_skills(root)
    entries = [_entry_from_record(record) for record in records]
    return sorted(entries, key=lambda entry: entry.name.casefold())


def load_categories(path: Path = CATEGORIES_FILE) -> dict[str, str]:
    """Map skill names to categories and ignore malformed entries."""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    return {
        str(key): str(value)
        for key, value in payload.items()
        if str(key) and str(value)
    }


def save_categories(
    mapping: dict[str, str], path: Path = CATEGORIES_FILE
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(mapping, ensure_ascii=False, indent=2, sort_keys=True),
        encoding="utf-8",
    )


def categorized(
    entries: list[SkillEntry], mapping: dict[str, str]
) -> dict[str, list[SkillEntry]]:
    """Group skills by category, with uncategorized entries last."""
    groups: dict[str, list[SkillEntry]] = {}
    for entry in entries:
        name = mapping.get(entry.name, "").strip() or DEFAULT_CATEGORY
        entry.category = name
        groups.setdefault(name, []).append(entry)
    ordered = sorted(
        (name for name in groups if name != DEFAULT_CATEGORY),
        key=str.casefold,
    )
    result = {name: groups[name] for name in ordered}
    if DEFAULT_CATEGORY in groups:
        result[DEFAULT_CATEGORY] = groups[DEFAULT_CATEGORY]
    for items in result.values():
        items.sort(key=lambda entry: entry.name.casefold())
    return result
```

- [ ] **Step 5: Run the tests**

```bash
.venv/Scripts/python.exe -m pytest tests/test_skills.py -v
```

Expected: 17 passed.

- [ ] **Step 6: Run the linter and commit**

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

```bash
git add flowai/skills.py flowai/codex_adapter.py tests/test_skills.py && git commit -m "feat(skills): read the catalogue through the SDK and group it by category"
```

---

### Task 3: Back up, remove and import skills and detect their use

**Files:**
- Modify: `flowai/skills.py`
- Modify: `pyproject.toml`
- Test: `tests/test_skills.py`

**Interfaces:**
- Use `SkillEntry` and `BACKUPS_DIR` from task 1.
- Produces:
  - `backup_skill(entry: SkillEntry, root: Path = BACKUPS_DIR) -> Path`
  - `list_backups(name: str, root: Path = BACKUPS_DIR) -> list[Path]`
  - `restore_skill(backup: Path, entry: SkillEntry) -> None`
  - `delete_skill(entry: SkillEntry) -> None` raises `PermissionError` for `scope == "system"`.
  - `import_skill(source: Path, root: Path = SKILLS_ROOT) -> SkillEntry` accepts a folder or a `.zip` archive.
  - `skills_used(steps: list[dict[str, Any]], root: Path = SKILLS_ROOT) -> list[str]`

- [ ] **Step 1: Add the `send2trash` dependency**

Add `"send2trash>=1.8",` to `dependencies` in `pyproject.toml`.

```bash
.venv/Scripts/python.exe -m pip install "send2trash>=1.8"
```

- [ ] **Step 2: Write failing tests**

Add the following to `tests/test_skills.py`.

```python
import zipfile

from flowai.skills import (
    backup_skill,
    delete_skill,
    import_skill,
    list_backups,
    restore_skill,
    skills_used,
)


def test_backup_copies_the_whole_skill(tmp_path: Path) -> None:
    directory = make_skill(tmp_path / "skills", "birds-map", "Map")
    (directory / "references").mkdir()
    (directory / "references" / "grammar.md").write_text("before", encoding="utf-8")
    entry = scan_skills(tmp_path / "skills")[0]
    backup = backup_skill(entry, root=tmp_path / "backups")
    assert (backup / "SKILL.md").is_file()
    assert (backup / "references" / "grammar.md").read_text(
        encoding="utf-8"
    ) == "before"
    assert list_backups("birds-map", root=tmp_path / "backups") == [backup]


def test_restore_puts_the_old_text_back(tmp_path: Path) -> None:
    directory = make_skill(tmp_path / "skills", "birds-map", "Map")
    entry = scan_skills(tmp_path / "skills")[0]
    backup = backup_skill(entry, root=tmp_path / "backups")
    (directory / "SKILL.md").write_text("corrupted", encoding="utf-8")
    restore_skill(backup, entry)
    assert "corrupted" not in (directory / "SKILL.md").read_text(encoding="utf-8")
    assert "birds-map" in (directory / "SKILL.md").read_text(encoding="utf-8")


def test_delete_refuses_system_skills(tmp_path: Path) -> None:
    make_skill(tmp_path / ".system", "imagegen", "Images")
    entry = scan_skills(tmp_path)[0]
    with pytest.raises(PermissionError):
        delete_skill(entry)
    assert entry.path.is_dir()


def test_import_copies_a_folder(tmp_path: Path) -> None:
    source = make_skill(tmp_path / "source", "new-skill", "New")
    target_root = tmp_path / "skills"
    target_root.mkdir()
    entry = import_skill(source, root=target_root)
    assert entry.name == "new-skill"
    assert (target_root / "new-skill" / "SKILL.md").is_file()


def test_import_unpacks_a_zip(tmp_path: Path) -> None:
    source = make_skill(tmp_path / "source", "zipped-skill", "From archive")
    archive = tmp_path / "zipped-skill.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.write(source / "SKILL.md", "zipped-skill/SKILL.md")
    target_root = tmp_path / "skills"
    target_root.mkdir()
    entry = import_skill(archive, root=target_root)
    assert entry.name == "zipped-skill"
    assert (target_root / "zipped-skill" / "SKILL.md").is_file()


def test_import_refuses_a_folder_without_skill_md(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    target_root = tmp_path / "skills"
    target_root.mkdir()
    with pytest.raises(ValueError, match="SKILL.md"):
        import_skill(source, root=target_root)


def test_import_refuses_to_overwrite(tmp_path: Path) -> None:
    source = make_skill(tmp_path / "source", "birds-map", "New version")
    target_root = tmp_path / "skills"
    make_skill(target_root, "birds-map", "Old version")
    with pytest.raises(FileExistsError):
        import_skill(source, root=target_root)


def test_skills_used_reads_command_steps(tmp_path: Path) -> None:
    make_skill(tmp_path, "birds-map", "Map")
    make_skill(tmp_path, "image-cutout", "Background")
    steps = [
        {
            "kind": "commandExecution",
            "summary": "powershell",
            "detail": {
                "command": (
                    "powershell.exe -Command \"Get-Content -LiteralPath "
                    f"'{tmp_path}\\\\birds-map\\\\SKILL.md' -Raw\""
                )
            },
        },
        {
            "kind": "commandExecution",
            "summary": "powershell",
            "detail": {
                "command": (
                    f"Get-Content '{tmp_path}\\\\birds-map\\\\references"
                    "\\\\grammar.md'"
                )
            },
        },
        {"kind": "agentMessage", "summary": "Writing code", "detail": {}},
    ]
    assert skills_used(steps, root=tmp_path) == ["birds-map"]


def test_skills_used_is_case_insensitive_and_slash_agnostic(tmp_path: Path) -> None:
    make_skill(tmp_path, "image-cutout", "Background")
    steps = [
        {
            "kind": "fileRead",
            "summary": "",
            "detail": {
                "path": str(tmp_path).upper().replace("\\", "/")
                + "/Image-Cutout/SKILL.md"
            },
        }
    ]
    assert skills_used(steps, root=tmp_path) == ["image-cutout"]


def test_skills_used_returns_empty_for_no_steps(tmp_path: Path) -> None:
    assert skills_used([], root=tmp_path) == []
```

- [ ] **Step 3: Run the tests and confirm they fail**

```bash
.venv/Scripts/python.exe -m pytest tests/test_skills.py -v
```

Expected: `ImportError: cannot import name 'backup_skill'`.

- [ ] **Step 4: Extend `flowai/skills.py`**

Add these imports.

```python
import shutil
import zipfile
from datetime import datetime
```

Append the following.

```python
def backup_skill(entry: SkillEntry, root: Path = BACKUPS_DIR) -> Path:
    """Back up the entire skill before making changes."""
    stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-%f")
    target = root / entry.name / stamp
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(entry.path, target)
    return target


def list_backups(name: str, root: Path = BACKUPS_DIR) -> list[Path]:
    """List the backups of one skill, newest last."""
    directory = root / name
    if not directory.is_dir():
        return []
    return sorted(path for path in directory.iterdir() if path.is_dir())


def restore_skill(backup: Path, entry: SkillEntry) -> None:
    """Replace the current skill with a saved copy."""
    if not backup.is_dir():
        raise FileNotFoundError(f"Backup not found: {backup}")
    if entry.path.exists():
        shutil.rmtree(entry.path)
    shutil.copytree(backup, entry.path)


def delete_skill(entry: SkillEntry) -> None:
    """Send a skill to the Windows Recycle Bin for recoverable removal."""
    if not entry.editable:
        raise PermissionError(
            f"Codex manages “{entry.name}”. Deletion is disabled."
        )
    from send2trash import send2trash

    send2trash(str(entry.path))


def import_skill(source: Path, root: Path = SKILLS_ROOT) -> SkillEntry:
    """Add a skill from an existing folder or .zip archive."""
    root.mkdir(parents=True, exist_ok=True)
    if source.is_file() and source.suffix.casefold() == ".zip":
        return _import_archive(source, root)
    if not source.is_dir():
        raise ValueError(f"Expected a skill folder or .zip archive: {source}")
    if not (source / "SKILL.md").is_file():
        raise ValueError(f"No SKILL.md in directory: {source}")
    target = root / source.name
    if target.exists():
        raise FileExistsError(f"Skill “{source.name}” is already in the catalog")
    shutil.copytree(source, target)
    return _entry_from_directory(target, "user")


def _import_archive(archive: Path, root: Path) -> SkillEntry:
    with zipfile.ZipFile(archive) as bundle:
        names = [name for name in bundle.namelist() if not name.endswith("/")]
        roots = {name.split("/", 1)[0] for name in names}
        if len(roots) != 1:
            raise ValueError(
                "The archive must contain exactly one top-level skill directory"
            )
        skill_name = roots.pop()
        if f"{skill_name}/SKILL.md" not in names:
            raise ValueError(f"The archive does not contain {skill_name}/SKILL.md")
        target = root / skill_name
        if target.exists():
            raise FileExistsError(f"Skill “{skill_name}” is already in the catalog")
        bundle.extractall(root)
    return _entry_from_directory(target, "user")


def _step_text(step: dict[str, Any]) -> str:
    """Possible locations of a path, including commands, file paths and step text."""
    detail = step.get("detail")
    parts: list[str] = [str(step.get("summary", ""))]
    if isinstance(detail, dict):
        for key in ("command", "path", "file_path", "filePath", "text"):
            value = detail.get(key)
            if isinstance(value, str):
                parts.append(value)
        for change in detail.get("changes") or []:
            if isinstance(change, dict):
                parts.append(str(change.get("path", "")))
    return " ".join(parts)


def skills_used(
    steps: list[dict[str, Any]], root: Path = SKILLS_ROOT
) -> list[str]:
    """Identify skills the agent actually opened during its turn.

    The agent uses `Get-Content` to read skills, so paths appear in
    the recorded steps. This is more reliable than self-reporting.
    """
    known = {entry.name.casefold(): entry.name for entry in scan_skills(root)}
    if not known:
        return []
    prefix = str(root).casefold().replace("\\", "/").rstrip("/") + "/"
    found: list[str] = []
    for step in steps:
        haystack = _step_text(step).casefold().replace("\\\\", "\\")
        haystack = haystack.replace("\\", "/")
        start = 0
        while True:
            position = haystack.find(prefix, start)
            if position < 0:
                break
            start = position + len(prefix)
            tail = haystack[start:]
            candidate = tail.split("/", 1)[0].strip("'\"` ")
            real = known.get(candidate)
            if real is not None and real not in found:
                found.append(real)
    return found
```

- [ ] **Step 5: Run the tests**

```bash
.venv/Scripts/python.exe -m pytest tests/test_skills.py -v
```

Expected: 26 passed.

- [ ] **Step 6: Run the linter and commit**

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

```bash
git add flowai/skills.py tests/test_skills.py pyproject.toml && git commit -m "feat(skills): back up, delete, import skills and detect which ones an agent used"
```

---
### Task 4: Skills tab in Settings

**Files:**
- Create: `flowai/ui/skills_page.py`
- Modify: `flowai/ui/main_window.py:429-521` (`WorkflowSettingsDialog`)
- Test: `tests/test_skills_ui.py`

**Interfaces:**
- Consumes: `flowai.skills.list_skills`, `load_categories`, `save_categories`, `categorized`, `delete_skill`, `import_skill`, `list_backups`, `restore_skill`, `SkillEntry`, `DEFAULT_CATEGORY`
- Produces:
  - `class SkillsPage(QWidget)` exposes signal `changed = Signal()` and methods `refresh() -> None`, `current_entry() -> SkillEntry | None` and `set_category(name: str, category: str) -> None`.
  - Give `WorkflowSettingsDialog` a `self.tabs: QTabWidget` with Flow and Skills tabs.

- [ ] **Step 1: Write a failing test**

Create `tests/test_skills_ui.py` with the following tests.

```python
from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QTabWidget

from flowai.models import Workflow
from flowai.skills import DEFAULT_CATEGORY, scan_skills
from flowai.ui.main_window import WorkflowSettingsDialog
from flowai.ui.skills_page import SkillsPage


@pytest.fixture(autouse=True)
def _application() -> QApplication:
    return QApplication.instance() or QApplication([])


def make_skill(root: Path, name: str, description: str) -> Path:
    directory = root / name
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\n\n# {name}\n",
        encoding="utf-8",
    )
    return directory


def test_page_groups_skills_into_sections(tmp_path: Path) -> None:
    make_skill(tmp_path, "image-cutout", "Removes backgrounds")
    make_skill(tmp_path, "develop-web-game", "Builds a game")
    page = SkillsPage(root=tmp_path, categories_path=tmp_path / "cat.json")
    page.set_category("image-cutout", "Images")
    page.refresh()
    headings = [
        page.tree.topLevelItem(index).text(0)
        for index in range(page.tree.topLevelItemCount())
    ]
    assert headings == ["Images", DEFAULT_CATEGORY]


def test_page_shows_the_skill_text_when_selected(tmp_path: Path) -> None:
    make_skill(tmp_path, "birds-map", "Arranges the map")
    page = SkillsPage(root=tmp_path, categories_path=tmp_path / "cat.json")
    page.refresh()
    section = page.tree.topLevelItem(0)
    page.tree.setCurrentItem(section.child(0))
    assert "birds-map" in page.viewer.toPlainText()
    assert page.current_entry() is not None
    assert page.current_entry().name == "birds-map"


def test_page_refuses_to_delete_a_system_skill(tmp_path: Path) -> None:
    make_skill(tmp_path / ".system", "imagegen", "Images")
    page = SkillsPage(root=tmp_path, categories_path=tmp_path / "cat.json")
    page.refresh()
    section = page.tree.topLevelItem(0)
    page.tree.setCurrentItem(section.child(0))
    assert page.delete_button.isEnabled() is False


def test_page_enables_delete_for_a_user_skill(tmp_path: Path) -> None:
    make_skill(tmp_path, "birds-map", "Map")
    page = SkillsPage(root=tmp_path, categories_path=tmp_path / "cat.json")
    page.refresh()
    section = page.tree.topLevelItem(0)
    page.tree.setCurrentItem(section.child(0))
    assert page.delete_button.isEnabled() is True


def test_category_is_persisted(tmp_path: Path) -> None:
    make_skill(tmp_path, "image-cutout", "Background")
    target = tmp_path / "cat.json"
    page = SkillsPage(root=tmp_path, categories_path=target)
    page.set_category("image-cutout", "Images")
    assert "Images" in target.read_text(encoding="utf-8")


def test_settings_dialog_has_two_tabs(tmp_path: Path) -> None:
    dialog = WorkflowSettingsDialog(Workflow(name="Test"))
    assert isinstance(dialog.tabs, QTabWidget)
    assert [
        dialog.tabs.tabText(index) for index in range(dialog.tabs.count())
    ] == ["Flow", "Skills"]


def test_settings_dialog_still_saves_the_workflow_name() -> None:
    dialog = WorkflowSettingsDialog(Workflow(name="Test"))
    dialog.name_edit.setText("New name")
    assert dialog.name_edit.text() == "New name"
    assert dialog.additional_folders() == []


def test_broken_skill_is_shown_with_its_error(tmp_path: Path) -> None:
    (tmp_path / "broken").mkdir(parents=True)
    page = SkillsPage(root=tmp_path, categories_path=tmp_path / "cat.json")
    page.refresh()
    section = page.tree.topLevelItem(0)
    child = section.child(0)
    assert "SKILL.md" in child.toolTip(0)
    assert scan_skills(tmp_path)[0].error
```

- [ ] **Step 2: Run the test and confirm it fails**

```bash
.venv/Scripts/python.exe -m pytest tests/test_skills_ui.py -v
```

Expected: `ModuleNotFoundError: No module named 'flowai.ui.skills_page'`.

- [ ] **Step 3: Implement `flowai/ui/skills_page.py`**

```python
from __future__ import annotations

from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPlainTextEdit,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..skills import (
    CATEGORIES_FILE,
    DEFAULT_CATEGORY,
    SKILLS_ROOT,
    SkillEntry,
    categorized,
    delete_skill,
    import_skill,
    list_backups,
    list_skills,
    load_categories,
    restore_skill,
    save_categories,
)
from .controls import AnimatedButton
from .design import COLORS
from .paths import path_menu


class SkillsPage(QWidget):
    """Browse, categorize, disable and remove Codex skills."""

    changed = Signal()

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        root: Path = SKILLS_ROOT,
        categories_path: Path = CATEGORIES_FILE,
        codex: Any | None = None,
    ) -> None:
        super().__init__(parent)
        self.root = root
        self.categories_path = categories_path
        self.codex = codex
        self.entries: list[SkillEntry] = []

        layout = QVBoxLayout(self)
        hint = QLabel(
            "Skills are stored in "
            f"{root}. FlowAI stores categories separately and leaves skill files "
            "unchanged."
        )
        hint.setWordWrap(True)
        hint.setObjectName("mutedLabel")
        layout.addWidget(hint)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.tree = QTreeWidget()
        self.tree.setObjectName("skillsTree")
        self.tree.setHeaderLabels(["Skill", "Description"])
        self.tree.setColumnWidth(0, 220)
        self.tree.setAlternatingRowColors(False)
        self.tree.setUniformRowHeights(True)
        self.tree.currentItemChanged.connect(self._selection_changed)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        splitter.addWidget(self.tree)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        self.file_picker = QComboBox()
        self.file_picker.currentIndexChanged.connect(self._show_selected_file)
        right_layout.addWidget(self.file_picker)
        self.viewer = QPlainTextEdit()
        self.viewer.setReadOnly(True)
        self.viewer.setFont(QFont("Cascadia Mono", 10))
        right_layout.addWidget(self.viewer, 1)
        splitter.addWidget(right)
        splitter.setSizes([320, 520])
        layout.addWidget(splitter, 1)

        buttons = QHBoxLayout()
        self.category_button = AnimatedButton("Category…", "secondary")
        self.category_button.clicked.connect(self._ask_category)
        self.enable_button = AnimatedButton("Disable", "secondary")
        self.enable_button.clicked.connect(self._toggle_enabled)
        self.import_button = AnimatedButton("Add folder or ZIP", "secondary")
        self.import_button.clicked.connect(self._import)
        self.restore_button = AnimatedButton("Restore backup", "ghost")
        self.restore_button.clicked.connect(self._restore)
        self.delete_button = AnimatedButton("Delete", "ghost")
        self.delete_button.clicked.connect(self._delete)
        for button in (
            self.category_button,
            self.enable_button,
            self.import_button,
            self.restore_button,
        ):
            buttons.addWidget(button)
        buttons.addStretch()
        buttons.addWidget(self.delete_button)
        layout.addLayout(buttons)

        self.refresh()

    # ------------------------------------------------------------------
    # Data
    # ------------------------------------------------------------------

    def refresh(self) -> None:
        """Reload the catalog and rebuild the tree while preserving selection."""
        selected = self.current_entry()
        wanted = selected.name if selected is not None else ""
        self.entries = list_skills(self.codex, root=self.root)
        groups = categorized(self.entries, load_categories(self.categories_path))
        self.tree.clear()
        restore_item: QTreeWidgetItem | None = None
        for category, items in groups.items():
            heading = QTreeWidgetItem([category, ""])
            font = heading.font(0)
            font.setBold(True)
            heading.setFont(0, font)
            heading.setForeground(0, QColor(COLORS["accent"]))
            self.tree.addTopLevelItem(heading)
            for entry in items:
                label = entry.name if entry.enabled else f"{entry.name} (disabled)"
                child = QTreeWidgetItem([label, entry.description])
                child.setData(0, Qt.ItemDataRole.UserRole, entry.name)
                child.setToolTip(0, entry.error or str(entry.path))
                if entry.error:
                    child.setForeground(0, QColor(COLORS["danger"]))
                elif not entry.enabled:
                    child.setForeground(0, QColor(COLORS["text_dim"]))
                heading.addChild(child)
                if entry.name == wanted:
                    restore_item = child
            heading.setExpanded(True)
        if restore_item is not None:
            self.tree.setCurrentItem(restore_item)
        self._update_buttons()

    def current_entry(self) -> SkillEntry | None:
        item = self.tree.currentItem()
        if item is None:
            return None
        name = str(item.data(0, Qt.ItemDataRole.UserRole) or "")
        return next(
            (entry for entry in self.entries if entry.name == name), None
        )

    def set_category(self, name: str, category: str) -> None:
        mapping = load_categories(self.categories_path)
        if category.strip():
            mapping[name] = category.strip()
        else:
            mapping.pop(name, None)
        save_categories(mapping, self.categories_path)
        self.refresh()
        self.changed.emit()

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    def _selection_changed(self, *args: object) -> None:
        entry = self.current_entry()
        self.file_picker.blockSignals(True)
        self.file_picker.clear()
        if entry is not None:
            for path in entry.markdown_files:
                self.file_picker.addItem(path.name, str(path))
        self.file_picker.blockSignals(False)
        self._show_selected_file()
        self._update_buttons()

    def _show_selected_file(self, *args: object) -> None:
        path = str(self.file_picker.currentData() or "")
        if not path:
            entry = self.current_entry()
            self.viewer.setPlainText(entry.error if entry else "")
            return
        try:
            self.viewer.setPlainText(
                Path(path).read_text(encoding="utf-8-sig", errors="replace")
            )
        except OSError as exc:
            self.viewer.setPlainText(str(exc))

    def _update_buttons(self) -> None:
        entry = self.current_entry()
        editable = entry is not None and entry.editable
        self.delete_button.setEnabled(bool(editable))
        self.category_button.setEnabled(entry is not None)
        self.enable_button.setEnabled(entry is not None)
        self.restore_button.setEnabled(
            entry is not None and bool(list_backups(entry.name))
        )
        if entry is not None:
            self.enable_button.setText(
                "Disable" if entry.enabled else "Enable"
            )

    def _ask_category(self) -> None:
        entry = self.current_entry()
        if entry is None:
            return
        known = sorted(
            {value for value in load_categories(self.categories_path).values()}
        )
        current = entry.category if entry.category != DEFAULT_CATEGORY else ""
        name, accepted = QInputDialog.getItem(
            self,
            "Skill category",
            f"Choose a category for “{entry.name}”?",
            known or ["Images", "Code", "Design", "Data"],
            known.index(current) if current in known else 0,
            True,
        )
        if accepted:
            self.set_category(entry.name, name)

    def _toggle_enabled(self) -> None:
        entry = self.current_entry()
        if entry is None:
            return
        if self.codex is None or not self.codex.set_skill_enabled(
            entry.name, not entry.enabled
        ):
            QMessageBox.information(
                self,
                "Codex unavailable",
                "Changing a skill's state requires an active Codex "
                "connection. Start any Flow and try again.",
            )
            return
        self.refresh()
        self.changed.emit()

    def _import(self) -> None:
        path, _filter = QFileDialog.getOpenFileName(
            self, "Skill archive", str(Path.home()), "Archives (*.zip)"
        )
        if not path:
            path = QFileDialog.getExistingDirectory(
                self, "Skill folder", str(Path.home())
            )
        if not path:
            return
        try:
            entry = import_skill(Path(path), root=self.root)
        except (OSError, ValueError, FileExistsError) as exc:
            QMessageBox.warning(self, "Could not add skill", str(exc))
            return
        self.refresh()
        self.changed.emit()
        QMessageBox.information(
            self, "Skill added", f"“{entry.name}” is now in the catalog"
        )

    def _restore(self) -> None:
        entry = self.current_entry()
        if entry is None:
            return
        backups = list_backups(entry.name)
        if not backups:
            return
        names = [path.name for path in backups]
        name, accepted = QInputDialog.getItem(
            self,
            "Restore backup",
            f"Which backup of “{entry.name}” do you want to restore?",
            names,
            len(names) - 1,
            False,
        )
        if not accepted:
            return
        restore_skill(backups[names.index(name)], entry)
        self.refresh()
        self.changed.emit()

    def _delete(self) -> None:
        entry = self.current_entry()
        if entry is None:
            return
        answer = QMessageBox.question(
            self,
            "Delete skill?",
            f"The folder “{entry.path}” will move to the Windows Recycle Bin.\n"
            "The skill will disappear from all your projects and the Codex CLI.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            delete_skill(entry)
        except (OSError, PermissionError) as exc:
            QMessageBox.warning(self, "Could not delete", str(exc))
            return
        self.refresh()
        self.changed.emit()

    def _context_menu(self, position: Any) -> None:
        entry = self.current_entry()
        if entry is None:
            return
        path_menu(str(entry.skill_file), self).exec(
            self.tree.viewport().mapToGlobal(position)
        )
```

- [ ] **Step 4: Add tabs to `WorkflowSettingsDialog`**

In `flowai/ui/main_window.py`, import `QTabWidget` from `PySide6.QtWidgets` and add `from .skills_page import SkillsPage`.

In `WorkflowSettingsDialog.__init__`, replace the last lines.

```python
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)
```

Replace it with the following section.

```python
        flow_tab = QWidget()
        flow_layout = QVBoxLayout(flow_tab)
        flow_layout.setContentsMargins(0, 0, 0, 0)
        flow_layout.addLayout(form)
        flow_layout.addStretch()

        self.skills_page = SkillsPage(self, codex=codex)
        self.tabs = QTabWidget()
        self.tabs.addTab(flow_tab, "Flow")
        self.tabs.addTab(self.skills_page, "Skills")

        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs, 1)
        layout.addWidget(buttons)
        self.setMinimumSize(880, 620)
```

Extend the constructor signature.

```python
    def __init__(
        self,
        workflow: Workflow,
        parent: QWidget | None = None,
        *,
        codex: Any | None = None,
    ) -> None:
```

- [ ] **Step 5: Run the tests**

```bash
.venv/Scripts/python.exe -m pytest tests/test_skills_ui.py -v
```

Expected: 8 passed.

- [ ] **Step 6: Run the full suite, lint and commit**

```bash
.venv/Scripts/python.exe -m pytest -q
```

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

```bash
git add flowai/ui/skills_page.py flowai/ui/main_window.py tests/test_skills_ui.py && git commit -m "feat(ui): add a Skills tab to the settings dialog"
```

---

## Phase 1 — Pin skills to a node

Pinning a skill saves the agent 5–10 steps spent looking for it.

### Task 5: Add a `skills` field to node configuration and `SkillInput` to the adapter

**Files:**
- Modify: `flowai/models.py:65-82` (`_agent_defaults`)
- Modify: `flowai/codex_adapter.py` (`_build_input`, `run_agent`)
- Test: `tests/test_core.py`

**Interfaces:**
- Consumes: `flowai.skills.SkillEntry`
- Produces:
  - In `_agent_defaults`, add `"skills": []` as a list of `{"name": str, "path": str}` dictionaries.
  - `CodexAdapter.run_agent(..., skills: list[dict[str, str]] | None = None)`
  - `CodexAdapter._build_input(prompt, attachments, skills)` inserts `SkillInput` before the text.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_core.py`.

```python
def test_agent_defaults_carry_an_empty_skill_list() -> None:
    node = FlowNode.create("executor")
    assert node.config["skills"] == []


def test_old_flow_files_get_the_skill_field(tmp_path: Path) -> None:
    raw = {
        "format_version": 2,
        "name": "Legacy",
        "nodes": [
            {"id": "a" * 32, "kind": "executor", "title": "Executor", "config": {}}
        ],
        "edges": [],
    }
    workflow = Workflow.from_dict(raw)
    assert workflow.nodes[0].config["skills"] == []


def test_build_input_prepends_pinned_skills() -> None:
    import openai_codex

    adapter = codex_adapter.CodexAdapter()
    adapter._module = openai_codex
    items = adapter._build_input(
        "text",
        [],
        [{"name": "image-cutout", "path": "C:/skills/image-cutout"}],
    )
    assert isinstance(items, list)
    assert type(items[0]).__name__ == "SkillInput"
    assert items[0].name == "image-cutout"
    assert type(items[-1]).__name__ == "TextInput"


def test_build_input_without_skills_is_a_plain_string() -> None:
    import openai_codex

    adapter = codex_adapter.CodexAdapter()
    adapter._module = openai_codex
    assert adapter._build_input("text", [], []) == "text"


def test_fake_run_records_pinned_skills(tmp_path: Path) -> None:
    pipeline = Pipeline(tmp_path)
    pipeline.executor.config["skills"] = [
        {"name": "birds-map", "path": str(tmp_path / "birds-map")}
    ]
    pipeline.run()
    call = next(
        item
        for item in codex_adapter.FAKE_CALLS
        if item["model"] == "executor-model"
    )
    assert call["skills"] == ["birds-map"]
```

- [ ] **Step 2: Run the tests and confirm they fail**

```bash
.venv/Scripts/python.exe -m pytest tests/test_core.py -k "skill" -v
```

Expected: `KeyError: 'skills'`.

- [ ] **Step 3: Add the field in `flowai/models.py`**

In `_agent_defaults`, insert the following after `"attachments": [],` in `base`.

```python
        "skills": [],
```

- [ ] **Step 4: Pass skills through `flowai/codex_adapter.py`**

Replace `_build_input` as follows.

```python
    def _build_input(
        self,
        prompt: str,
        attachments: list[Path],
        skills: list[dict[str, str]] | None = None,
    ) -> Any:
        """Build multimodal input, falling back to text for older SDKs.

        Pass pinned skills first so Codex loads them automatically and
        the agent can skip locating and reading SKILL.md manually.
        """
        text_input = getattr(self._module, "TextInput", None)
        image_input = getattr(self._module, "LocalImageInput", None)
        skill_input = getattr(self._module, "SkillInput", None)
        if text_input is None:
            return prompt
        items: list[Any] = []
        if skill_input is not None:
            for skill in skills or []:
                name = str(skill.get("name", "")).strip()
                path = str(skill.get("path", "")).strip()
                if name and path:
                    items.append(skill_input(name=name, path=path))
        items.append(text_input(prompt))
        if image_input is not None:
            for path in attachments:
                if path.suffix.casefold() in IMAGE_SUFFIXES and path.is_file():
                    items.append(image_input(str(path)))
        if len(items) == 1:
            return prompt
        return items
```

In `run_agent`, add `skills: list[dict[str, str]] | None = None` after `attachments` and pass it to the fake run and `_build_input`.

```python
        if os.environ.get("FLOWAI_FAKE_CODEX") == "1":
            return self._fake_run(
                prompt=prompt,
                model=model,
                reasoning_effort=reasoning_effort,
                attachments=attachments,
                resume_thread_id=resume_thread_id,
                on_activity=on_activity,
                skills=list(skills or []),
            )
```

```python
        run_input = self._build_input(prompt, attachments, list(skills or []))
```

Add `skills: list[dict[str, str]]` to `_fake_run` and include it in `call`.

```python
            "skills": [str(item.get("name", "")) for item in skills],
```

- [ ] **Step 5: Pass skills from the engine**

In `flowai/engine.py`, find the `codex.run_agent` call inside `_execute_agent` and add this after `attachments=attachments,`.

```python
            skills=[
                {"name": str(item.get("name", "")), "path": str(item.get("path", ""))}
                for item in node.config.get("skills", [])
                if isinstance(item, dict)
            ],
```

- [ ] **Step 6: Run the tests**

```bash
.venv/Scripts/python.exe -m pytest tests/test_core.py -v
```

All tests should pass, including the five new ones.

- [ ] **Step 7: Run the linter and commit**

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

```bash
git add flowai/models.py flowai/codex_adapter.py flowai/engine.py tests/test_core.py && git commit -m "feat(engine): pin skills to an agent node through SkillInput"
```

---

### Task 6: Edit skills in the Inspector

**Files:**
- Modify: `flowai/ui/inspector.py:43-76` (`AGENT_FIELDS`, `KIND_FIELDS`), `_build_node_page`, `_load_node`, `_save_node`
- Test: `tests/test_workspaces_ui.py`

**Interfaces:**
- Consumes: `flowai.skills.list_skills`
- Produces:
  - Define `class SkillPinWidget(QWidget)` in `flowai/ui/inspector.py` with signal `skills_changed = Signal()` and methods `set_skills(values: list[dict[str, str]]) -> None`, `skills() -> list[dict[str, str]]` and `add_skill(name: str, path: str) -> None`.
  - `Inspector.skill_pins: SkillPinWidget`
  - Include `"skills"` in `AGENT_FIELDS`.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_workspaces_ui.py`.

```python
def test_inspector_shows_pinned_skills_for_an_agent_node() -> None:
    window = MainWindow()
    node = FlowNode.create("executor")
    node.config["skills"] = [{"name": "birds-map", "path": "C:/s/birds-map"}]
    window.inspector.set_workflow(Workflow(nodes=[node]))
    window.inspector.set_object(node)
    assert window.inspector.skill_pins.skills() == [
        {"name": "birds-map", "path": "C:/s/birds-map"}
    ]
    window.close()


def test_inspector_saves_a_newly_pinned_skill() -> None:
    window = MainWindow()
    node = FlowNode.create("executor")
    window.inspector.set_workflow(Workflow(nodes=[node]))
    window.inspector.set_object(node)
    window.inspector.skill_pins.add_skill("image-cutout", "C:/s/image-cutout")
    assert node.config["skills"] == [
        {"name": "image-cutout", "path": "C:/s/image-cutout"}
    ]
    window.close()


def test_inspector_does_not_pin_the_same_skill_twice() -> None:
    window = MainWindow()
    node = FlowNode.create("executor")
    window.inspector.set_workflow(Workflow(nodes=[node]))
    window.inspector.set_object(node)
    window.inspector.skill_pins.add_skill("image-cutout", "C:/s/image-cutout")
    window.inspector.skill_pins.add_skill("image-cutout", "C:/s/image-cutout")
    assert len(node.config["skills"]) == 1
    window.close()


def test_result_node_has_no_skill_field() -> None:
    window = MainWindow()
    node = FlowNode.create("result")
    window.inspector.set_workflow(Workflow(nodes=[node]))
    window.inspector.set_object(node)
    assert window.inspector.skill_pins.isVisible() is False
    window.close()
```

- [ ] **Step 2: Run the tests and confirm they fail**

```bash
.venv/Scripts/python.exe -m pytest tests/test_workspaces_ui.py -k "skill" -v
```

Expected: `AttributeError: 'Inspector' object has no attribute 'skill_pins'`.

- [ ] **Step 3: Add the widget to `flowai/ui/inspector.py`**

Add `from ..skills import list_skills` and insert this class before `class Inspector`.

```python
class SkillPinWidget(QWidget):
    """Skills pinned to a node. Codex loads them before the first step."""

    skills_changed = Signal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._values: list[dict[str, str]] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.list = QListWidget()
        self.list.setMaximumHeight(96)
        layout.addWidget(self.list)
        buttons = QHBoxLayout()
        add = QPushButton("Pin skill")
        remove = QPushButton("Remove")
        add.clicked.connect(self._choose)
        remove.clicked.connect(self._remove)
        buttons.addWidget(add)
        buttons.addWidget(remove)
        layout.addLayout(buttons)

    def set_skills(self, values: list[dict[str, str]]) -> None:
        self._values = [
            {"name": str(item.get("name", "")), "path": str(item.get("path", ""))}
            for item in values
            if isinstance(item, dict) and str(item.get("name", ""))
        ]
        self._render()

    def skills(self) -> list[dict[str, str]]:
        return [dict(item) for item in self._values]

    def add_skill(self, name: str, path: str) -> None:
        """Pin a skill once. Ignore subsequent requests for the same name."""
        if not name or any(item["name"] == name for item in self._values):
            return
        self._values.append({"name": name, "path": path})
        self._render()
        self.skills_changed.emit()

    def _render(self) -> None:
        self.list.clear()
        for item in self._values:
            row = QListWidgetItem(item["name"])
            row.setToolTip(item["path"])
            self.list.addItem(row)

    def _choose(self) -> None:
        entries = [entry for entry in list_skills(None) if entry.enabled]
        if not entries:
            QMessageBox.information(
                self,
                "No skills found",
                "No skills were found in ~/.codex/skills.",
            )
            return
        names = [f"{entry.name} — {entry.description[:70]}" for entry in entries]
        choice, accepted = QInputDialog.getItem(
            self, "Pin skill", "Which skill should the agent load?", names, 0, False
        )
        if not accepted:
            return
        entry = entries[names.index(choice)]
        self.add_skill(entry.name, str(entry.path))

    def _remove(self) -> None:
        row = self.list.currentRow()
        if row < 0:
            return
        self._values.pop(row)
        self._render()
        self.skills_changed.emit()
```

Import `QInputDialog`, `QMessageBox` and `QHBoxLayout` from `PySide6.QtWidgets` if needed.

- [ ] **Step 4: Connect the widget to the form**

Add `"skills",` to `AGENT_FIELDS`.

In `_build_node_page`, insert the following after `self.attachments`.

```python
        self.skill_pins = SkillPinWidget()
        self.node_form.addRow("Skills", self.skill_pins)
```

Add `"skills": self.skill_pins,` to the `fields` dictionary that builds `self.node_rows`.

Add the following signal connection.

```python
        self.skill_pins.skills_changed.connect(self._save_node)
```

In `_load_node`, add this to the agent node branch.

```python
        self.skill_pins.set_skills(node.config.get("skills", []))
```

In `_save_node`, include this in the `node.config.update({...})` dictionary for agent nodes.

```python
                    "skills": self.skill_pins.skills(),
```

- [ ] **Step 5: Run the tests**

```bash
.venv/Scripts/python.exe -m pytest tests/test_workspaces_ui.py -v
```

All tests should pass, including the four new ones.

- [ ] **Step 6: Run the linter and commit**

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

```bash
git add flowai/ui/inspector.py tests/test_workspaces_ui.py && git commit -m "feat(ui): pin skills to a node from the Inspector"
```

---
## Phase 2 — Calibration node and engine

### Task 7: Model the calibration report

**Files:**
- Create: `flowai/calibration.py`
- Test: `tests/test_calibration.py`

**Interfaces:**
- No dependencies.
- Produces:
  - `CALIBRATION_FILE: str = "calibration.json"`
  - `CALIBRATION_SCHEMA: dict[str, Any]` defines the agent's response schema.
  - `EDIT_TARGETS: frozenset[str]` = `{"skill_file", "task_prompt", "node_prompt", "node_instructions"}`
  - `class RejectionImage` — `path: str`, `note: str`
  - `class RejectionPoint` — `title: str`, `detail: str`, `images: list[RejectionImage]`, `user_note: str = ""`
  - `class ProposedEdit` has fields `target: str`, `label: str`, `rationale: str`, `before: str`, `after: str`, `path: str = ""`, `node_id: str = ""`, `task_id: str = ""`, `skill: str = ""` and `accepted: bool = True` plus the `display_path -> str` property.
  - `class CalibrationReport` has the fields below and methods `to_dict()` and `from_dict()`.
  - `parse_report(payload: Any, *, node_id, node_title, task_id, task_title, workflow_name, attempt, threshold, reason, must_fix, skills_used) -> CalibrationReport`
  - `save_report(report: CalibrationReport, directory: Path) -> Path`
  - `load_report(directory: Path) -> CalibrationReport | None`

- [ ] **Step 1: Write a failing test**

Create `tests/test_calibration.py` with the following tests.

```python
from __future__ import annotations

import json
from pathlib import Path

from flowai.calibration import (
    CALIBRATION_FILE,
    CALIBRATION_SCHEMA,
    EDIT_TARGETS,
    CalibrationReport,
    ProposedEdit,
    RejectionPoint,
    load_report,
    parse_report,
    save_report,
)

CONTEXT = {
    "node_id": "n1",
    "node_title": "Calibration Stop",
    "task_id": "t1",
    "task_title": "Create a map",
    "workflow_name": "Maps",
    "attempt": 1,
    "threshold": 1,
    "reason": "Incorrect proportions",
    "must_fix": ["Align the grid"],
    "skills_used": ["birds-map"],
}


def test_schema_names_every_edit_target() -> None:
    assert EDIT_TARGETS == {
        "skill_file",
        "task_prompt",
        "node_prompt",
        "node_instructions",
    }
    assert "edits" in CALIBRATION_SCHEMA
    assert "points" in CALIBRATION_SCHEMA


def test_parse_report_reads_a_full_answer() -> None:
    payload = {
        "summary": "The skill does not describe scale",
        "root_cause": "SKILL.md has no grid rule",
        "skills_used": ["birds-map"],
        "skills_missing": ["image-cutout"],
        "points": [
            {
                "title": "The grid shifted",
                "detail": "Objects are off the grid points",
                "images": [{"path": "C:/out/map.png", "note": "Left side"}],
            }
        ],
        "edits": [
            {
                "target": "skill_file",
                "path": "C:/skills/birds-map/SKILL.md",
                "skill": "birds-map",
                "label": "Add a grid rule",
                "rationale": "Otherwise the agent places objects between grid points",
                "before": "## Composition\nArrange the objects nicely.",
                "after": "## Composition\nPlace objects exactly on grid points.",
            }
        ],
    }
    report = parse_report(payload, **CONTEXT)
    assert report.summary == "The skill does not describe scale"
    assert report.skills_missing == ["image-cutout"]
    assert report.points[0].title == "The grid shifted"
    assert report.points[0].images[0].note == "Left side"
    assert report.points[0].user_note == ""
    assert report.edits[0].target == "skill_file"
    assert report.edits[0].accepted is True
    assert report.edits[0].display_path == "birds-map / SKILL.md"


def test_parse_report_falls_back_to_must_fix_when_points_are_missing() -> None:
    report = parse_report({"summary": "Bad"}, **CONTEXT)
    assert [point.title for point in report.points] == ["Align the grid"]
    assert report.edits == []


def test_parse_report_drops_edits_with_an_unknown_target() -> None:
    payload = {
        "edits": [
            {"target": "scripts", "before": "a", "after": "b", "label": "no"},
            {
                "target": "task_prompt",
                "before": "a",
                "after": "b",
                "label": "yes",
                "task_id": "t1",
            },
        ]
    }
    report = parse_report(payload, **CONTEXT)
    assert [edit.label for edit in report.edits] == ["yes"]


def test_parse_report_drops_edits_that_change_nothing() -> None:
    payload = {
        "edits": [
            {
                "target": "task_prompt",
                "before": "same",
                "after": "same",
                "label": "empty edit",
                "task_id": "t1",
            }
        ]
    }
    assert parse_report(payload, **CONTEXT).edits == []


def test_parse_report_survives_a_non_dict_answer() -> None:
    report = parse_report("the agent replied with plain text", **CONTEXT)
    assert report.analysis_error
    assert [point.title for point in report.points] == ["Align the grid"]


def test_report_round_trips_through_disk(tmp_path: Path) -> None:
    report = parse_report(
        {
            "summary": "Brief",
            "points": [{"title": "Item", "detail": "Description", "images": []}],
            "edits": [
                {
                    "target": "node_instructions",
                    "node_id": "exec-1",
                    "label": "Add a requirement",
                    "before": "before",
                    "after": "after",
                }
            ],
        },
        **CONTEXT,
    )
    report.points[0].user_note = "My feedback"
    report.edits[0].accepted = False
    path = save_report(report, tmp_path)
    assert path.name == CALIBRATION_FILE
    restored = load_report(tmp_path)
    assert restored is not None
    assert restored.points[0].user_note == "My feedback"
    assert restored.edits[0].accepted is False
    assert restored.task_title == "Create a map"
    assert json.loads(path.read_text(encoding="utf-8"))["attempt"] == 1


def test_load_report_returns_none_when_nothing_is_saved(tmp_path: Path) -> None:
    assert load_report(tmp_path) is None


def test_load_report_returns_none_for_a_broken_file(tmp_path: Path) -> None:
    (tmp_path / CALIBRATION_FILE).write_text("not json", encoding="utf-8")
    assert load_report(tmp_path) is None


def test_user_notes_text_collects_only_filled_notes() -> None:
    report = CalibrationReport(
        node_id="n1",
        node_title="Stop",
        task_id="t1",
        task_title="Assignment",
        workflow_name="Flow",
        attempt=1,
        threshold=1,
        points=[
            RejectionPoint(title="One", detail="", user_note="Fix it this way"),
            RejectionPoint(title="Two", detail="", user_note="   "),
        ],
    )
    assert report.user_notes_text() == "- One: Fix it this way"


def test_accepted_edits_filters_by_flag() -> None:
    report = CalibrationReport(
        node_id="n1",
        node_title="Stop",
        task_id="t1",
        task_title="Assignment",
        workflow_name="Flow",
        attempt=1,
        threshold=1,
        edits=[
            ProposedEdit(
                target="task_prompt", label="yes", before="a", after="b"
            ),
            ProposedEdit(
                target="task_prompt",
                label="no",
                before="a",
                after="b",
                accepted=False,
            ),
        ],
    )
    assert [edit.label for edit in report.accepted_edits()] == ["yes"]
```

- [ ] **Step 2: Run the test and confirm it fails**

```bash
.venv/Scripts/python.exe -m pytest tests/test_calibration.py -v
```

Expected: `ModuleNotFoundError: No module named 'flowai.calibration'`.

- [ ] **Step 3: Implement `flowai/calibration.py`**

```python
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

CALIBRATION_FILE = "calibration.json"

EDIT_TARGETS = frozenset(
    {"skill_file", "task_prompt", "node_prompt", "node_instructions"}
)

CALIBRATION_SCHEMA: dict[str, Any] = {
    "summary": "string",
    "root_cause": "string",
    "skills_used": ["string"],
    "skills_missing": ["string"],
    "points": [
        {
            "title": "string",
            "detail": "string",
            "images": [{"path": "string", "note": "string"}],
        }
    ],
    "edits": [
        {
            "target": "skill_file | task_prompt | node_prompt | node_instructions",
            "path": "absolute path for skill_file",
            "skill": "skill name for skill_file",
            "node_id": "node ID for node_prompt and node_instructions",
            "task_id": "task ID for task_prompt",
            "label": "string",
            "rationale": "string",
            "before": "exact text currently in the file",
            "after": "replacement text",
        }
    ],
}


@dataclass(slots=True)
class RejectionImage:
    """Image the reviewer uses to illustrate an issue."""

    path: str
    note: str = ""

    def to_dict(self) -> dict[str, str]:
        return {"path": self.path, "note": self.note}


@dataclass(slots=True)
class RejectionPoint:
    """One reason for rejection, along with the user's perspective."""

    title: str
    detail: str = ""
    images: list[RejectionImage] = field(default_factory=list)
    user_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "detail": self.detail,
            "images": [image.to_dict() for image in self.images],
            "user_note": self.user_note,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> RejectionPoint:
        images = [
            RejectionImage(
                path=str(item.get("path", "")), note=str(item.get("note", ""))
            )
            for item in raw.get("images") or []
            if isinstance(item, dict) and str(item.get("path", "")).strip()
        ]
        return cls(
            title=str(raw.get("title", "")).strip() or "Untitled",
            detail=str(raw.get("detail", "")),
            images=images,
            user_note=str(raw.get("user_note", "")),
        )


@dataclass(slots=True)
class ProposedEdit:
    """An edit with the exact original text and its replacement."""

    target: str
    label: str = ""
    rationale: str = ""
    before: str = ""
    after: str = ""
    path: str = ""
    node_id: str = ""
    task_id: str = ""
    skill: str = ""
    accepted: bool = True

    @property
    def display_path(self) -> str:
        """Label for this edit in the file list."""
        if self.target == "skill_file":
            name = Path(self.path).name or self.path
            return f"{self.skill} / {name}" if self.skill else name
        if self.target == "task_prompt":
            return "Task prompt"
        if self.target == "node_prompt":
            return "Node prompt"
        return "Persistent node instructions"

    def to_dict(self) -> dict[str, Any]:
        return {
            "target": self.target,
            "label": self.label,
            "rationale": self.rationale,
            "before": self.before,
            "after": self.after,
            "path": self.path,
            "node_id": self.node_id,
            "task_id": self.task_id,
            "skill": self.skill,
            "accepted": self.accepted,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> ProposedEdit:
        return cls(
            target=str(raw.get("target", "")),
            label=str(raw.get("label", "")),
            rationale=str(raw.get("rationale", "")),
            before=str(raw.get("before", "")),
            after=str(raw.get("after", "")),
            path=str(raw.get("path", "")),
            node_id=str(raw.get("node_id", "")),
            task_id=str(raw.get("task_id", "")),
            skill=str(raw.get("skill", "")),
            accepted=bool(raw.get("accepted", True)),
        )


@dataclass
class CalibrationReport:
    """All the information shown in the calibration dialog."""

    node_id: str
    node_title: str
    task_id: str
    task_title: str
    workflow_name: str
    attempt: int
    threshold: int
    verdict_reason: str = ""
    must_fix: list[str] = field(default_factory=list)
    summary: str = ""
    root_cause: str = ""
    points: list[RejectionPoint] = field(default_factory=list)
    skills_used: list[str] = field(default_factory=list)
    skills_missing: list[str] = field(default_factory=list)
    edits: list[ProposedEdit] = field(default_factory=list)
    analysis_error: str = ""

    def accepted_edits(self) -> list[ProposedEdit]:
        return [edit for edit in self.edits if edit.accepted]

    def user_notes_text(self) -> str:
        """Combine the user's notes into a single block for GrillMe."""
        lines = [
            f"- {point.title}: {point.user_note.strip()}"
            for point in self.points
            if point.user_note.strip()
        ]
        return "\n".join(lines)

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "node_title": self.node_title,
            "task_id": self.task_id,
            "task_title": self.task_title,
            "workflow_name": self.workflow_name,
            "attempt": self.attempt,
            "threshold": self.threshold,
            "verdict_reason": self.verdict_reason,
            "must_fix": list(self.must_fix),
            "summary": self.summary,
            "root_cause": self.root_cause,
            "points": [point.to_dict() for point in self.points],
            "skills_used": list(self.skills_used),
            "skills_missing": list(self.skills_missing),
            "edits": [edit.to_dict() for edit in self.edits],
            "analysis_error": self.analysis_error,
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> CalibrationReport:
        return cls(
            node_id=str(raw.get("node_id", "")),
            node_title=str(raw.get("node_title", "")),
            task_id=str(raw.get("task_id", "")),
            task_title=str(raw.get("task_title", "")),
            workflow_name=str(raw.get("workflow_name", "")),
            attempt=int(raw.get("attempt", 1)),
            threshold=int(raw.get("threshold", 1)),
            verdict_reason=str(raw.get("verdict_reason", "")),
            must_fix=[str(item) for item in raw.get("must_fix", [])],
            summary=str(raw.get("summary", "")),
            root_cause=str(raw.get("root_cause", "")),
            points=[
                RejectionPoint.from_dict(item)
                for item in raw.get("points", [])
                if isinstance(item, dict)
            ],
            skills_used=[str(item) for item in raw.get("skills_used", [])],
            skills_missing=[str(item) for item in raw.get("skills_missing", [])],
            edits=[
                ProposedEdit.from_dict(item)
                for item in raw.get("edits", [])
                if isinstance(item, dict)
            ],
            analysis_error=str(raw.get("analysis_error", "")),
        )


def _edit_from_payload(raw: dict[str, Any]) -> ProposedEdit | None:
    """Keep an edit only if the target is known and the text changes."""
    target = str(raw.get("target", "")).strip()
    if target not in EDIT_TARGETS:
        return None
    before = str(raw.get("before", ""))
    after = str(raw.get("after", ""))
    if before == after:
        return None
    return ProposedEdit(
        target=target,
        label=str(raw.get("label", "")).strip() or "Edit",
        rationale=str(raw.get("rationale", "")),
        before=before,
        after=after,
        path=str(raw.get("path", "")),
        node_id=str(raw.get("node_id", "")),
        task_id=str(raw.get("task_id", "")),
        skill=str(raw.get("skill", "")),
    )


def parse_report(
    payload: Any,
    *,
    node_id: str,
    node_title: str,
    task_id: str,
    task_title: str,
    workflow_name: str,
    attempt: int,
    threshold: int,
    reason: str,
    must_fix: list[str],
    skills_used: list[str],
) -> CalibrationReport:
    """Parse the agent's response into a report without interrupting the Flow.

    If the agent's response violates the schema, still open the dialog
    with must_fix from Task Reviewer and an error indicator.
    """
    report = CalibrationReport(
        node_id=node_id,
        node_title=node_title,
        task_id=task_id,
        task_title=task_title,
        workflow_name=workflow_name,
        attempt=attempt,
        threshold=threshold,
        verdict_reason=reason,
        must_fix=list(must_fix),
        skills_used=list(skills_used),
    )
    if not isinstance(payload, dict):
        report.analysis_error = (
            "The agent response did not match the schema. Only the reviewer's verdict is shown."
        )
    else:
        report.summary = str(payload.get("summary", "")).strip()
        report.root_cause = str(payload.get("root_cause", "")).strip()
        detected = [
            str(item) for item in payload.get("skills_used", []) if str(item)
        ]
        for name in detected:
            if name not in report.skills_used:
                report.skills_used.append(name)
        report.skills_missing = [
            str(item) for item in payload.get("skills_missing", []) if str(item)
        ]
        report.points = [
            RejectionPoint.from_dict(item)
            for item in payload.get("points", [])
            if isinstance(item, dict)
        ]
        for item in payload.get("edits", []):
            if not isinstance(item, dict):
                continue
            edit = _edit_from_payload(item)
            if edit is not None:
                report.edits.append(edit)
    if not report.points:
        report.points = [
            RejectionPoint(title=str(item)) for item in must_fix if str(item)
        ]
    if not report.points and reason.strip():
        report.points = [RejectionPoint(title=reason.strip())]
    return report


def save_report(report: CalibrationReport, directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / CALIBRATION_FILE
    target.write_text(
        json.dumps(report.to_dict(), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return target


def load_report(directory: Path) -> CalibrationReport | None:
    try:
        payload = json.loads(
            (directory / CALIBRATION_FILE).read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    return CalibrationReport.from_dict(payload)
```

- [ ] **Step 4: Run the tests**

```bash
.venv/Scripts/python.exe -m pytest tests/test_calibration.py -v
```

Expected: 11 passed.

- [ ] **Step 5: Run the linter and commit**

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

```bash
git add flowai/calibration.py tests/test_calibration.py && git commit -m "feat(calibration): model the rejection report and proposed edits"
```

---

### Task 8: Add the `calibrator` node to the Flow model

**Files:**
- Modify: `flowai/models.py` (`NODE_LABELS`, `NODE_COLORS`, `AGENT_KINDS`, `_default_config`, `ports_of`, `validate`)
- Test: `tests/test_core.py`

**Interfaces:**
- Use `CALIBRATION_SCHEMA` from `flowai/calibration.py`.
- Produces:
  - `NODE_LABELS["calibrator"] = "Calibration Stop"`
  - `NODE_COLORS["calibrator"] = "#E11D48"`
  - Include `"calibrator"` in `AGENT_KINDS`.
  - `NEVER_SEEDED = frozenset({"calibrator"})`
  - Define `TERMINAL_KINDS = frozenset({"calibrator"})` so `ports_of` returns `()`.
  - Include all `_agent_defaults` fields plus `"false_threshold": 1`, `"thread_source": ""` and `"reviewer_node": ""` in the node configuration.
  - `Workflow.calibrator_for(result_node_id: str) -> FlowNode | None`

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_core.py`.

```python
from flowai.models import NODE_COLORS, NODE_LABELS


def test_calibrator_is_a_registered_node_kind() -> None:
    assert NODE_LABELS["calibrator"] == "Calibration Stop"
    assert NODE_COLORS["calibrator"] == "#E11D48"
    node = FlowNode.create("calibrator")
    assert node.config["false_threshold"] == 1
    assert node.config["sandbox"] == "read-only"
    assert node.config["output_format"] == "json"
    assert node.config["thread_source"] == ""
    assert node.is_agent is True


def test_calibrator_has_no_output_ports(tmp_path: Path) -> None:
    workflow = Workflow()
    node = FlowNode.create("calibrator")
    workflow.nodes.append(node)
    assert workflow.ports_of(node.id) == ()


def test_calibrator_must_hang_on_the_false_port(tmp_path: Path) -> None:
    pipeline = Pipeline(tmp_path)
    stop = FlowNode.create("calibrator")
    pipeline.workflow.nodes.append(stop)
    pipeline.workflow.edges.append(
        FlowEdge.create(pipeline.result.id, stop.id, "true")
    )
    errors = pipeline.workflow.validate()
    assert any("Calibration Stop" in error and "FALSE" in error for error in errors)


def test_calibrator_on_the_false_port_validates(tmp_path: Path) -> None:
    pipeline = Pipeline(tmp_path)
    stop = FlowNode.create("calibrator")
    pipeline.workflow.nodes.append(stop)
    pipeline.workflow.edges.append(
        FlowEdge.create(pipeline.result.id, stop.id, "false")
    )
    assert pipeline.workflow.validate() == []
    assert pipeline.workflow.calibrator_for(pipeline.result.id) is stop


def test_only_one_calibrator_per_result(tmp_path: Path) -> None:
    pipeline = Pipeline(tmp_path)
    for _ in range(2):
        stop = FlowNode.create("calibrator")
        pipeline.workflow.nodes.append(stop)
        pipeline.workflow.edges.append(
            FlowEdge.create(pipeline.result.id, stop.id, "false")
        )
    errors = pipeline.workflow.validate()
    assert any("only one" in error for error in errors)


def test_calibrator_cannot_be_a_source(tmp_path: Path) -> None:
    pipeline = Pipeline(tmp_path)
    stop = FlowNode.create("calibrator")
    pipeline.workflow.nodes.append(stop)
    pipeline.workflow.edges.append(
        FlowEdge.create(pipeline.result.id, stop.id, "false")
    )
    pipeline.workflow.edges.append(
        FlowEdge.create(stop.id, pipeline.executor.id, "out")
    )
    errors = pipeline.workflow.validate()
    assert any("has no output ports" in error for error in errors)
```

- [ ] **Step 2: Run the tests and confirm they fail**

```bash
.venv/Scripts/python.exe -m pytest tests/test_core.py -k "calibrator" -v
```

Expect `UnsupportedFlowFormat: Unknown node type: calibrator`.

- [ ] **Step 3: Register the node in `flowai/models.py`**

Add the following import at the top.

```python
from .calibration import CALIBRATION_SCHEMA
```

In `NODE_LABELS`, insert `"calibrator": "Calibration Stop",` after `"result"`.
In `NODE_COLORS`, insert `"calibrator": "#E11D48",` after `"result"`.

Replace `AGENT_KINDS` and add two sets.

```python
# Nodes that start their own Codex thread.
AGENT_KINDS = frozenset(
    {"prompt_reviewer", "executor", "task_reviewer", "work_reviewer", "calibrator"}
)

# Nodes without ports stay outside the route.
SIDECAR_KINDS = frozenset({"work_reviewer"})

# Nodes with inputs and no outputs end the route.
TERMINAL_KINDS = frozenset({"calibrator"})

# These nodes never start a Flow, even when Result is their only input.
NEVER_SEEDED = frozenset({"calibrator"})
```

In `_default_config`, insert the following after `"work_reviewer"` in `defaults`.

```python
        "calibrator": _agent_defaults(
            instructions=(
                "You just rejected the executor's work. Explain why it fell "
                "short of the expected quality and suggest specific edits. "
                "Distinguish the symptom from the cause. A rejection item describes "
                "a problem in the result. Use edits to change the underlying "
                "skill text or prompt. Put the EXACT current text in before "
                "or the edit cannot be applied. "
                "Leave each skill's scripts/ and assets/ directories unchanged."
            ),
            prompt=(
                "# Skills the agent actually opened\n{{skills_used}}\n\n"
                "# Available skills\n{{skills_catalogue}}\n\n"
                "# Prompt for the failed task\n{{task_prompt}}\n\n"
                "# Executor node's persistent instructions\n{{node_instructions}}\n\n"
                "# Executor node prompt\n{{node_prompt}}\n\n"
                "# Files created by the executor\n{{generated_files}}\n\n"
                "Return JSON using the response schema."
            ),
            sandbox="read-only",
            output_format="json",
            output_schema=dict(CALIBRATION_SCHEMA),
            memory="thread",
            false_threshold=1,
            thread_source="",
            reviewer_node="",
        ),
```

In `Workflow.ports_of`, add the following after checking `SIDECAR_KINDS`.

```python
        if node.kind in TERMINAL_KINDS:
            return ()
```

Add a method after `exhausted_target`.

```python
    def calibrator_for(self, node_id: str) -> FlowNode | None:
        """Calibration node attached to the specified Result's FALSE output."""
        for edge in self.outgoing(node_id, "false"):
            target = self.find(edge.target)
            if target is not None and target.kind == "calibrator":
                return target
        return None
```

In `Workflow.validate`, add the following after the `exhausted` port check.

```python
        for edge in self.edges:
            target = self.find(edge.target)
            if target is None or target.kind != "calibrator":
                continue
            source = self.find(edge.source)
            if (
                source is None
                or source.kind != "result"
                or edge.source_port != "false"
            ):
                errors.append(
                    f"Node “{target.title}” (Calibration Stop) can connect "
                    "only to the FALSE output of Result"
                )

        for node in self.nodes_of_kind("result"):
            attached = [
                edge.target
                for edge in self.outgoing(node.id, "false")
                if (found := self.find(edge.target)) is not None
                and found.kind == "calibrator"
            ]
            if len(attached) > 1:
                errors.append(
                    f"Node “{node.title}” can have "
                    "only one Calibration Stop"
                )
```

- [ ] **Step 4: Run the tests**

```bash
.venv/Scripts/python.exe -m pytest tests/test_core.py -v
```

All tests should pass, including the six new ones.

- [ ] **Step 5: Run the linter and commit**

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

```bash
git add flowai/models.py tests/test_core.py && git commit -m "feat(models): register the Calibration Stop node kind"
```

---

### Task 9: Run the calibration node in the engine

**Files:**
- Modify `flowai/engine.py` (`RunCheckpoint`, `run`, `_execute_node`, `_execute_agent` and the new `_execute_calibrator`).
- Test: `tests/test_calibration.py`

**Interfaces:**
- Use `parse_report`, `save_report` and `CalibrationReport` from task 7, `skills_used`, `catalogue_text` and `list_skills` from task 3 and the `calibrator` node from task 8.
- Produces:
  - `RunCheckpoint.calibration_attempts: dict[str, int]`
  - `WorkflowRunner._execute_calibrator(node, inputs, context, workspace, codex) -> NodeResult`
  - `WorkflowRunner._upstream_node_of_kind(node_id: str, kind: str) -> FlowNode | None`
  - An intervention request of type `"calibration"` includes `node_id`, `node_title`, `type`, `question`, `report` (the `CalibrationReport.to_dict()` dictionary) and `report_path`.
  - The user can respond with `{"action": "retry_task"}`, `{"action": "continue"}` or `{"action": "stop"}`.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_calibration.py`.

```python
import json as _json

import pytest

from flowai import codex_adapter
from flowai.engine import InterventionRequired, WorkflowRunner
from flowai.models import FlowEdge, FlowNode, Workflow


@pytest.fixture(autouse=True)
def _fake_codex(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLOWAI_FAKE_CODEX", "1")
    codex_adapter.FAKE_CALLS.clear()
    monkeypatch.setattr(codex_adapter, "FAKE_RESPONDER", None)


def build_flow(workspace: Path) -> tuple[Workflow, dict[str, FlowNode]]:
    workflow = Workflow(name="Calibration", workspace=str(workspace))
    manager = FlowNode.create("tasks_manager")
    manager.config["tasks"] = [
        {"id": "task-1", "prompt": "Create a map", "attachments": []}
    ]
    executor = FlowNode.create("executor")
    executor.config["model"] = "executor-model"
    reviewer = FlowNode.create("task_reviewer")
    reviewer.config["model"] = "reviewer-model"
    result = FlowNode.create("result")
    stop = FlowNode.create("calibrator")
    stop.config["model"] = "calibrator-model"
    workflow.nodes.extend([manager, executor, reviewer, result, stop])
    workflow.edges.extend(
        [
            FlowEdge.create(manager.id, executor.id, "next"),
            FlowEdge.create(executor.id, reviewer.id),
            FlowEdge.create(reviewer.id, result.id),
            FlowEdge.create(result.id, manager.id, "true"),
            FlowEdge.create(result.id, executor.id, "false"),
            FlowEdge.create(result.id, stop.id, "false"),
        ]
    )
    for edge in workflow.edges:
        if edge.source == reviewer.id:
            edge.source_path = "data"
            edge.target_variable = "review"
    return workflow, {
        "manager": manager,
        "executor": executor,
        "reviewer": reviewer,
        "result": result,
        "stop": stop,
    }


def rejecting_responder(payload: object) -> str:
    call = dict(payload)  # type: ignore[arg-type]
    model = call.get("model")
    if model == "reviewer-model":
        return _json.dumps(
            {
                "verdict": False,
                "score": 3,
                "reason": "Incorrect proportions",
                "must_fix": ["Align the grid"],
            },
            ensure_ascii=False,
        )
    if model == "calibrator-model":
        return _json.dumps(
            {
                "summary": "The skill does not describe the grid",
                "root_cause": "SKILL.md has no rule",
                "skills_missing": ["birds-map"],
                "points": [{"title": "The grid shifted", "detail": "", "images": []}],
                "edits": [
                    {
                        "target": "task_prompt",
                        "task_id": "task-1",
                        "label": "Clarify the grid",
                        "before": "Create a map",
                        "after": "Create a map with objects on grid points",
                    }
                ],
            },
            ensure_ascii=False,
        )
    return "done"


def test_calibrator_pauses_the_flow_on_the_first_rejection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(codex_adapter, "FAKE_RESPONDER", rejecting_responder)
    workflow, nodes = build_flow(tmp_path)
    events: list[dict] = []
    runner = WorkflowRunner(
        workflow, on_event=events.append, run_directory=tmp_path / "run"
    )
    runner.run()
    request = next(
        event["request"]
        for event in events
        if event["type"] == "intervention_required"
    )
    assert request["type"] == "calibration"
    assert request["node_id"] == nodes["stop"].id
    report = request["report"]
    assert report["task_id"] == "task-1"
    assert report["points"][0]["title"] == "The grid shifted"
    assert report["edits"][0]["target"] == "task_prompt"
    assert (tmp_path / "run" / "calibration.json").is_file()


def test_calibrator_resumes_the_reviewer_thread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(codex_adapter, "FAKE_RESPONDER", rejecting_responder)
    workflow, _nodes = build_flow(tmp_path)
    runner = WorkflowRunner(workflow, run_directory=tmp_path / "run")
    runner.run()
    reviewer_call = next(
        call
        for call in codex_adapter.FAKE_CALLS
        if call["model"] == "reviewer-model"
    )
    calibrator_call = next(
        call
        for call in codex_adapter.FAKE_CALLS
        if call["model"] == "calibrator-model"
    )
    assert calibrator_call["resumed"] is True
    assert calibrator_call["thread_id"] == reviewer_call["thread_id"]


def test_threshold_two_lets_the_flow_retry_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(codex_adapter, "FAKE_RESPONDER", rejecting_responder)
    workflow, nodes = build_flow(tmp_path)
    nodes["stop"].config["false_threshold"] = 2
    events: list[dict] = []
    runner = WorkflowRunner(
        workflow, on_event=events.append, run_directory=tmp_path / "run"
    )
    runner.run()
    executor_calls = [
        call
        for call in codex_adapter.FAKE_CALLS
        if call["model"] == "executor-model"
    ]
    assert len(executor_calls) == 2
    assert any(
        event["type"] == "intervention_required" for event in events
    )


def test_calibrator_is_not_seeded_into_the_initial_queue(tmp_path: Path) -> None:
    workflow, nodes = build_flow(tmp_path)
    runner = WorkflowRunner(workflow, run_directory=tmp_path / "run")
    queue = runner._initial_queue()
    assert nodes["manager"].id in queue
    assert nodes["stop"].id not in queue


def test_retry_task_response_resets_the_attempt_counter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(codex_adapter, "FAKE_RESPONDER", rejecting_responder)
    workflow, nodes = build_flow(tmp_path)
    runner = WorkflowRunner(workflow, run_directory=tmp_path / "run")
    runner.run()
    key = f"{nodes['stop'].id}:task-1"
    assert runner.checkpoint.calibration_attempts[key] == 1
    resumed = WorkflowRunner(
        workflow,
        checkpoint=runner.checkpoint,
        intervention_responses={nodes["stop"].id: {"action": "retry_task"}},
        run_directory=tmp_path / "run",
    )
    resumed.checkpoint.calibration_attempts[key] = 1
    node = workflow.node(nodes["stop"].id)
    result = resumed._execute_calibrator(node, {}, {}, tmp_path, None)
    assert result.data["action"] == "retry_task"
    assert resumed.checkpoint.calibration_attempts.get(key, 0) == 0


def test_broken_agent_answer_still_produces_a_report(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def responder(payload: object) -> str:
        call = dict(payload)  # type: ignore[arg-type]
        if call.get("model") == "reviewer-model":
            return _json.dumps(
                {
                    "verdict": False,
                    "score": 1,
                    "reason": "Bad",
                    "must_fix": ["Redo everything"],
                },
                ensure_ascii=False,
            )
        if call.get("model") == "calibrator-model":
            return "I thought it over and decided to reply with plain text"
        return "done"

    monkeypatch.setattr(codex_adapter, "FAKE_RESPONDER", responder)
    workflow, _nodes = build_flow(tmp_path)
    events: list[dict] = []
    runner = WorkflowRunner(
        workflow, on_event=events.append, run_directory=tmp_path / "run"
    )
    runner.run()
    request = next(
        event["request"]
        for event in events
        if event["type"] == "intervention_required"
    )
    assert request["report"]["analysis_error"]
    assert request["report"]["points"][0]["title"] == "Redo everything"
```

- [ ] **Step 2: Run the tests and confirm they fail**

```bash
.venv/Scripts/python.exe -m pytest tests/test_calibration.py -v
```

Expected: `AttributeError: 'WorkflowRunner' object has no attribute '_initial_queue'`.

- [ ] **Step 3: Add the counter and initial queue to `flowai/engine.py`**

In `RunCheckpoint`, add a field after `task_attempts`.

```python
    calibration_attempts: dict[str, int] = field(default_factory=dict)
```

In `to_dict` add `"calibration_attempts": dict(self.calibration_attempts),`.
In `from_dict` add `calibration_attempts=dict(raw.get("calibration_attempts") or {}),`.

Add these imports.

```python
from .calibration import CalibrationReport, parse_report, save_report
from .models import NEVER_SEEDED
from .skills import catalogue_text, list_skills, skills_used
```

Move initial queue construction into a method called from `run`.

```python
    def _initial_queue(self) -> list[str]:
        """Find the nodes that start the Flow.

        Ignore back edges from Result when determining dependencies so
        Tasks Manager can start. The calibration node also has only one input
        from Result. Exclude it explicitly to avoid starting calibration
        before the first verdict.
        """
        return [
            node.id
            for node in self.workflow.routed_nodes()
            if node.kind not in NEVER_SEEDED
            and not any(
                (source := self.workflow.find(edge.source)) is not None
                and source.kind != "result"
                for edge in self.workflow.incoming(node.id)
            )
        ]
```

In `run`, replace the `if not self.checkpoint.started:` block.

```python
        if not self.checkpoint.started:
            self.checkpoint.queue = self._initial_queue()
            self.checkpoint.started = True
```

- [ ] **Step 4: Allow `_execute_agent` to resume another node's thread**

In `_execute_agent`, revise how `resume_id` is calculated.

```python
        memory = str(node.config.get("memory", "thread"))
        # Resume the Task Reviewer thread for calibration. It already
        # contains the task, the output and the reviewer's verdict.
        thread_source = str(node.config.get("thread_source", "")) or node.id
        resume_id = (
            self.checkpoint.thread_ids.get(thread_source, "")
            if memory == "thread"
            else ""
        )
```

Update how the ID is stored.

```python
        if run.thread_id and memory == "thread" and thread_source == node.id:
            self.checkpoint.thread_ids[node.id] = run.thread_id
```

The `elif parsed is not None` branch already accepts JSON from calibration. No additional check is necessary.

- [ ] **Step 5: Implement `_execute_calibrator`**

In `WorkflowRunner`, add this method after `_execute_result`.

```python
    def _upstream_node_of_kind(self, node_id: str, kind: str) -> FlowNode | None:
        """Find the nearest upstream node of the given type."""
        seen: set[str] = set()
        stack = [edge.source for edge in self.workflow.incoming(node_id)]
        while stack:
            current = stack.pop(0)
            if current in seen:
                continue
            seen.add(current)
            node = self.workflow.find(current)
            if node is None:
                continue
            if node.kind == kind:
                return node
            stack.extend(
                edge.source for edge in self.workflow.incoming(current)
            )
        return None

    def _execute_calibrator(
        self,
        node: FlowNode,
        inputs: dict[str, Any],
        context: dict[str, Any],
        workspace: Path,
        codex: CodexAdapter | None,
    ) -> NodeResult:
        """Pause the Flow and collect recommendations after K failed reviews."""
        manager = next(iter(self.workflow.nodes_of_kind("tasks_manager")), None)
        task_id = ""
        task_title = ""
        if manager is not None:
            progress = self.checkpoint.task_progress.get(manager.id, {})
            task_id = str(progress.get("active_task_id", ""))
            tasks = normalize_managed_tasks(manager.config.get("tasks"))
            for index, task in enumerate(tasks):
                if str(task["id"]) == task_id:
                    task_title = managed_task_title(task, index)
                    break

        response = self.intervention_responses.pop(node.id, None)
        if isinstance(response, dict):
            action = str(response.get("action", "continue"))
            if action == "retry_task":
                self.checkpoint.calibration_attempts.pop(
                    f"{node.id}:{task_id}", None
                )
                result_node = self._upstream_node_of_kind(node.id, "result")
                if result_node is not None and task_id:
                    self.checkpoint.task_attempts.pop(
                        f"{result_node.id}:{task_id}", None
                    )
            return NodeResult(
                node.id,
                "success",
                text="Calibration complete",
                data={"action": action, "task_id": task_id},
            )

        key = f"{node.id}:{task_id}"
        attempt = self.checkpoint.calibration_attempts.get(key, 0) + 1
        self.checkpoint.calibration_attempts[key] = attempt
        with self._control_lock:
            threshold = max(1, int(node.config.get("false_threshold", 1)))
        if attempt < threshold:
            self._emit(
                "calibration_skipped",
                node=node,
                message=(
                    f"Rejection {attempt} of {threshold}. Allowing the Flow "
                    "to try again"
                ),
            )
            return NodeResult(
                node.id,
                "success",
                text=f"Rejection {attempt} of {threshold}",
                data={"action": "wait", "attempt": attempt},
            )

        review = self._review_payload_from(inputs)
        reason = self._reason_from(inputs)
        must_fix = review.get("must_fix")
        if not isinstance(must_fix, list):
            must_fix = []

        reviewer = self._upstream_node_of_kind(node.id, "task_reviewer")
        executor = self._upstream_node_of_kind(node.id, "executor")
        if reviewer is not None:
            node.config["thread_source"] = reviewer.id
            node.config["reviewer_node"] = reviewer.id

        used = skills_used(self.outputs_steps_for(executor))
        catalogue = catalogue_text(list_skills(codex))
        generated = []
        if executor is not None:
            previous = self.checkpoint.outputs.get(executor.id, {})
            data = previous.get("data")
            if isinstance(data, dict):
                generated = [
                    str(path) for path in data.get("_generated_files", [])
                ]

        task_prompt = ""
        if manager is not None and task_id:
            for task in normalize_managed_tasks(manager.config.get("tasks")):
                if str(task["id"]) == task_id:
                    task_prompt = str(task.get("prompt", ""))
                    break

        analysis_context = dict(context)
        analysis_context.update(
            {
                "skills_used": "\n".join(f"- {name}" for name in used)
                or "The agent did not open any skills",
                "skills_catalogue": catalogue or "Empty catalog",
                "task_prompt": task_prompt,
                "node_instructions": str(
                    executor.config.get("instructions", "") if executor else ""
                ),
                "node_prompt": str(
                    executor.config.get("prompt", "") if executor else ""
                ),
                "generated_files": "\n".join(f"- {path}" for path in generated)
                or "No files recorded",
            }
        )

        self._emit(
            "calibration_started",
            node=node,
            message="Analyzing skills and preparing recommendations",
        )
        payload: Any = None
        analysis_error = ""
        try:
            analysis = self._execute_agent(
                node, inputs, analysis_context, workspace, codex
            )
            payload = analysis.data
        except RunCancelled:
            raise
        except Exception as exc:  # noqa: BLE001 - Always open the dialog.
            LOGGER.exception("Calibration analysis failed")
            analysis_error = str(exc)

        report = parse_report(
            payload,
            node_id=node.id,
            node_title=node.title,
            task_id=task_id,
            task_title=task_title or "Active task",
            workflow_name=self.workflow.name,
            attempt=attempt,
            threshold=threshold,
            reason=reason,
            must_fix=[str(item) for item in must_fix],
            skills_used=used,
        )
        if analysis_error:
            report.analysis_error = analysis_error
        if executor is not None:
            for edit in report.edits:
                if edit.target in {"node_prompt", "node_instructions"}:
                    edit.node_id = edit.node_id or executor.id
                if edit.target == "task_prompt":
                    edit.task_id = edit.task_id or task_id

        report_path = save_report(report, self._protocol_directory())
        raise InterventionRequired(
            {
                "node_id": node.id,
                "node_title": node.title,
                "type": "calibration",
                "question": (
                    f"The reviewer rejected “{report.task_title}” — "
                    "review the recommendations"
                ),
                "report": report.to_dict(),
                "report_path": str(report_path),
            }
        )

    def outputs_steps_for(self, node: FlowNode | None) -> list[dict[str, Any]]:
        """Read the node's latest turn steps to identify which skills it opened."""
        if node is None:
            return []
        return list(self.checkpoint.protocol_steps.get(node.id, []))
```

Add a field to `RunCheckpoint` to keep steps across a pause.

```python
    protocol_steps: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
```

In `to_dict` add `"protocol_steps": self.protocol_steps,`.
In `from_dict` add `protocol_steps=dict(raw.get("protocol_steps") or {}),`.

In `_execute_agent`, insert the following immediately after `self._last_steps = run.items`.

```python
        self.checkpoint.protocol_steps[node.id] = list(run.items)
```

- [ ] **Step 6: Register calibration in the `_execute_node` dispatcher**

In `_execute_node`, add this branch before the general agent handler.

```python
        if node.kind == "calibrator":
            return self._execute_calibrator(node, inputs, context, workspace, codex)
```

- [ ] **Step 7: Run the tests**

```bash
.venv/Scripts/python.exe -m pytest tests/test_calibration.py -v
```

Expected: 17 passed.

- [ ] **Step 8: Run the full suite, lint and commit**

```bash
.venv/Scripts/python.exe -m pytest -q
```

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

```bash
git add flowai/engine.py tests/test_calibration.py && git commit -m "feat(engine): stop the flow and analyse skills when a task is rejected"
```

---

### Task 10: Preserve the checkpoint and report across restarts

**Files:**
- Modify: `flowai/run_history.py`
- Modify `flowai/ui/main_window.py` (`_handle_event`, `_run_thread_finished` and project loading).
- Test: `tests/test_calibration.py`

**Interfaces:**
- Use `RunCheckpoint` from `flowai/engine.py` and `load_report` from `flowai/calibration.py`.
- Produces:
  - `flowai.run_history.CHECKPOINT_FILE: str = "flowai-checkpoint.json"`
  - `save_checkpoint(directory: Path, checkpoint: RunCheckpoint, *, project_path: Path | None, request: dict[str, Any]) -> Path`
  - `load_checkpoint(directory: Path) -> tuple[RunCheckpoint, dict[str, Any]] | None`
  - `find_pending_run(project_path: Path) -> Path | None` returns the newest `runs/*` directory with a pending checkpoint.
  - `clear_checkpoint(directory: Path) -> None`

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_calibration.py`.

```python
from flowai.engine import RunCheckpoint
from flowai.run_history import (
    CHECKPOINT_FILE,
    clear_checkpoint,
    find_pending_run,
    load_checkpoint,
    save_checkpoint,
)


def test_checkpoint_round_trips(tmp_path: Path) -> None:
    checkpoint = RunCheckpoint(started=True, steps=4, queue=["a", "b"])
    checkpoint.calibration_attempts["node:task"] = 1
    request = {"type": "calibration", "node_id": "node"}
    path = save_checkpoint(
        tmp_path, checkpoint, project_path=tmp_path / "flow.flowai.json",
        request=request,
    )
    assert path.name == CHECKPOINT_FILE
    restored = load_checkpoint(tmp_path)
    assert restored is not None
    state, saved_request = restored
    assert state.steps == 4
    assert state.queue == ["a", "b"]
    assert state.calibration_attempts == {"node:task": 1}
    assert saved_request == request


def test_find_pending_run_picks_the_newest(tmp_path: Path) -> None:
    project = tmp_path / "flow.flowai.json"
    project.write_text("{}", encoding="utf-8")
    older = tmp_path / "runs" / "20260101-000000-000000"
    newer = tmp_path / "runs" / "20260201-000000-000000"
    for directory in (older, newer):
        directory.mkdir(parents=True)
        save_checkpoint(
            directory,
            RunCheckpoint(started=True),
            project_path=project,
            request={"type": "calibration"},
        )
    assert find_pending_run(project) == newer


def test_find_pending_run_ignores_cleared_checkpoints(tmp_path: Path) -> None:
    project = tmp_path / "flow.flowai.json"
    project.write_text("{}", encoding="utf-8")
    directory = tmp_path / "runs" / "20260101-000000-000000"
    directory.mkdir(parents=True)
    save_checkpoint(
        directory,
        RunCheckpoint(started=True),
        project_path=project,
        request={"type": "calibration"},
    )
    clear_checkpoint(directory)
    assert find_pending_run(project) is None


def test_find_pending_run_ignores_other_projects(tmp_path: Path) -> None:
    project = tmp_path / "flow.flowai.json"
    other = tmp_path / "other.flowai.json"
    project.write_text("{}", encoding="utf-8")
    directory = tmp_path / "runs" / "20260101-000000-000000"
    directory.mkdir(parents=True)
    save_checkpoint(
        directory,
        RunCheckpoint(started=True),
        project_path=other,
        request={"type": "calibration"},
    )
    assert find_pending_run(project) is None


def test_load_checkpoint_returns_none_for_a_broken_file(tmp_path: Path) -> None:
    (tmp_path / CHECKPOINT_FILE).write_text("not json", encoding="utf-8")
    assert load_checkpoint(tmp_path) is None
```

- [ ] **Step 2: Run the tests and confirm they fail**

```bash
.venv/Scripts/python.exe -m pytest tests/test_calibration.py -k checkpoint -v
```

Expected: `ImportError: cannot import name 'CHECKPOINT_FILE'`.

- [ ] **Step 3: Extend `flowai/run_history.py`**

```python
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # pragma: no cover - for type hints only
    from .engine import RunCheckpoint

LOGGER = logging.getLogger(__name__)
RUN_FILE = "flowai-run.json"
CHECKPOINT_FILE = "flowai-checkpoint.json"
MAX_RUNS = 50


def save_checkpoint(
    directory: Path,
    checkpoint: RunCheckpoint,
    *,
    project_path: Path | None,
    request: dict[str, Any],
) -> Path:
    """Save scheduler state so a Flow survives closing FlowAI.

    A user returning to a notification the next day needs a checkpoint
    to resume the run.
    """
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / CHECKPOINT_FILE
    target.write_text(
        json.dumps(
            {
                "project_path": str(project_path) if project_path else "",
                "request": request,
                "checkpoint": checkpoint.to_dict(),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return target


def load_checkpoint(
    directory: Path,
) -> tuple[RunCheckpoint, dict[str, Any]] | None:
    from .engine import RunCheckpoint

    try:
        payload = json.loads(
            (directory / CHECKPOINT_FILE).read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    state = payload.get("checkpoint")
    if not isinstance(state, dict):
        return None
    request = payload.get("request")
    return RunCheckpoint.from_dict(state), (
        request if isinstance(request, dict) else {}
    )


def clear_checkpoint(directory: Path) -> None:
    """Clear the checkpoint after completion or cancellation."""
    (directory / CHECKPOINT_FILE).unlink(missing_ok=True)


def find_pending_run(project_path: Path) -> Path | None:
    """Find the newest run of this project awaiting a user response."""
    runs = project_path.resolve().parent / "runs"
    if not runs.is_dir():
        return None
    wanted = str(project_path.resolve())
    for directory in sorted(runs.iterdir(), key=lambda item: item.name, reverse=True):
        if not directory.is_dir():
            continue
        try:
            payload = json.loads(
                (directory / CHECKPOINT_FILE).read_text(encoding="utf-8")
            )
        except (OSError, ValueError):
            continue
        if str(payload.get("project_path", "")) == wanted:
            return directory
    return None
```

Keep the `load_runs` function below unchanged.

- [ ] **Step 4: Save the checkpoint in `flowai/ui/main_window.py`**

Add this import.

```python
from ..run_history import clear_checkpoint, find_pending_run, load_checkpoint, save_checkpoint
```

In `_handle_event`, find the `elif event_type == "intervention_required":` branch and insert the following after `session.pending_intervention = request ...`.

```python
            directory = session.run_directory
            if directory is not None and session.checkpoint is not None:
                save_checkpoint(
                    directory,
                    session.checkpoint,
                    project_path=session.project_path,
                    request=session.pending_intervention or {},
                )
```

In `_run_finished` and `_run_failed`, insert this after `session.stop_requested = False`.

```python
        if session.run_directory is not None:
            clear_checkpoint(session.run_directory)
```

- [ ] **Step 5: Restore state when opening the project**

In `MainWindow`, add a method beside `_show_pending_intervention`.

```python
    def _restore_pending_run(self, session: WorkspaceSession) -> None:
        """Restore a paused run when FlowAI restarts.

        The checkpoint sits beside the log in `runs/<timestamp>/` and stores
        the scheduler state and the pending request for user input.
        """
        if session.project_path is None or session.checkpoint is not None:
            return
        directory = find_pending_run(session.project_path)
        if directory is None:
            return
        restored = load_checkpoint(directory)
        if restored is None:
            return
        checkpoint, request = restored
        session.checkpoint = checkpoint
        session.run_directory = directory
        session.pending_intervention = request or None
        session.run_state = "needs_attention"
        node_id = str(request.get("node_id") or "")
        if node_id and session.id == self.current_workspace_id:
            self.scene.set_attention(node_id, True)
        self._append_session_log(
            session, f"■ Restored paused run: {directory}"
        )
        self._refresh_workspace_sidebar()
```

Call it at the end of the method that loads a Flow into a session, where it sets `session.load_state = "loaded"`.

```python
        self._restore_pending_run(session)
```

- [ ] **Step 6: Run the tests**

```bash
.venv/Scripts/python.exe -m pytest tests/test_calibration.py -v
```

Expected: 22 passed.

- [ ] **Step 7: Run the linter and commit**

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

```bash
git add flowai/run_history.py flowai/ui/main_window.py tests/test_calibration.py && git commit -m "feat(runs): persist the run checkpoint so a paused flow survives a restart"
```

---

### Task 11: Draw the calibration node and add Inspector fields

**Files:**
- Modify `flowai/ui/canvas.py` to build ports for `NodeItem`.
- Modify: `flowai/ui/inspector.py` (`KIND_FIELDS`, `_build_node_page`, `_load_node`, `_save_node`)
- Test: `tests/test_workspaces_ui.py`

**Interfaces:**
- Use `TERMINAL_KINDS` from `flowai/models.py`.
- Produces:
  - A `NodeItem` for `calibrator` has one input port and no output ports.
  - `Inspector.false_threshold: NoWheelSpinBox`
  - `Inspector.threshold_hint: QLabel` warns when EXHAUSTED is unreachable.
  - `KIND_FIELDS["calibrator"] = AGENT_FIELDS | {"false_threshold", "threshold_hint"}`

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_workspaces_ui.py`.

```python
def test_calibrator_node_has_no_output_ports() -> None:
    window = MainWindow()
    workflow = Workflow()
    node = FlowNode.create("calibrator")
    workflow.nodes.append(node)
    window.scene.set_workflow(workflow)
    item = window.scene.node_items[node.id]
    assert item.output_ports == {}
    assert "in" in item.input_ports
    window.close()


def test_inspector_shows_the_calibration_threshold() -> None:
    window = MainWindow()
    node = FlowNode.create("calibrator")
    node.config["false_threshold"] = 3
    window.inspector.set_workflow(Workflow(nodes=[node]))
    window.inspector.set_object(node)
    assert window.inspector.false_threshold.value() == 3
    window.inspector.false_threshold.setValue(2)
    assert node.config["false_threshold"] == 2
    window.close()


def test_inspector_warns_when_exhausted_becomes_unreachable() -> None:
    window = MainWindow()
    workflow = Workflow()
    result = FlowNode.create("result")
    result.config["task_attempt_limit"] = 3
    stop = FlowNode.create("calibrator")
    stop.config["false_threshold"] = 1
    workflow.nodes.extend([result, stop])
    workflow.edges.append(FlowEdge.create(result.id, stop.id, "false"))
    window.inspector.set_workflow(workflow)
    window.inspector.set_object(stop)
    assert "EXHAUSTED" in window.inspector.threshold_hint.text()
    assert window.inspector.threshold_hint.isVisible() is True
    window.close()


def test_inspector_hides_the_warning_when_exhausted_can_fire() -> None:
    window = MainWindow()
    workflow = Workflow()
    result = FlowNode.create("result")
    result.config["task_attempt_limit"] = 2
    stop = FlowNode.create("calibrator")
    stop.config["false_threshold"] = 5
    workflow.nodes.extend([result, stop])
    workflow.edges.append(FlowEdge.create(result.id, stop.id, "false"))
    window.inspector.set_workflow(workflow)
    window.inspector.set_object(stop)
    assert window.inspector.threshold_hint.isVisible() is False
    window.close()
```

- [ ] **Step 2: Run the tests and confirm they fail**

```bash
.venv/Scripts/python.exe -m pytest tests/test_workspaces_ui.py -k "calibra" -v
```

Expect `AssertionError` on `item.output_ports` and `AttributeError: false_threshold`.

- [ ] **Step 3: Skip output ports in `flowai/ui/canvas.py`**

In the `NodeItem` port builder (near line 302, where `exhausted_port` is created), guard the output port creation block with the following condition.

```python
        from ..models import TERMINAL_KINDS

        if self.model.kind in TERMINAL_KINDS:
            # This route ends here. The Flow pauses to wait for the user's
            # decision, so the node needs no output ports.
            self.output_ports = {}
        elif self.model.kind == "result":
            ...
```

Keep the remaining branches and their bodies unchanged.

- [ ] **Step 4: Add fields to `flowai/ui/inspector.py`**

Add the following to `KIND_FIELDS`.

```python
    "calibrator": AGENT_FIELDS | {"false_threshold", "threshold_hint"},
```

In `_build_node_page`, add this after `self.task_attempt_limit`.

```python
        self.false_threshold = NoWheelSpinBox()
        self.false_threshold.setRange(1, 20)
        self.false_threshold.setValue(1)
        self.false_threshold.setToolTip(
            "The number of FALSE results that will pause the Flow and show "
            "recommendations"
        )
        self.node_form.addRow("Pause after FALSE №", self.false_threshold)

        self.threshold_hint = QLabel("")
        self.threshold_hint.setObjectName("mutedLabel")
        self.threshold_hint.setWordWrap(True)
        self.node_form.addRow("", self.threshold_hint)
```

Add both widgets to `fields`.

```python
            "false_threshold": self.false_threshold,
            "threshold_hint": self.threshold_hint,
```

Connect the signal.

```python
        self.false_threshold.valueChanged.connect(self._save_node)
```

At the end of `_load_node`, insert the following before `self._show_node_fields(node.kind)`.

```python
        self.false_threshold.setValue(
            max(1, int(node.config.get("false_threshold", 1)))
        )
        self._update_threshold_hint(node)
```

Add the following method.

```python
    def _update_threshold_hint(self, node: FlowNode) -> None:
        """Warn when this threshold prevents the yellow port from firing."""
        self.threshold_hint.clear()
        if node.kind != "calibrator" or self.workflow is None:
            self.threshold_hint.setVisible(False)
            return
        threshold = max(1, int(node.config.get("false_threshold", 1)))
        limits = [
            max(1, int(source.config.get("task_attempt_limit", 2)))
            for edge in self.workflow.incoming(node.id)
            if (source := self.workflow.find(edge.source)) is not None
            and source.kind == "result"
        ]
        if limits and threshold <= min(limits):
            self.threshold_hint.setText(
                f"Threshold {threshold} triggers before the attempt limit "
                f"of {min(limits)}. The EXHAUSTED output and red cross will "
                "remain inactive safeguards in this Flow."
            )
            self.threshold_hint.setVisible(True)
        else:
            self.threshold_hint.setVisible(False)
```

In `_save_node`, add the following after `node.config.update({...})` in the agent branch.

```python
            if node.kind == "calibrator":
                node.config["false_threshold"] = self.false_threshold.value()
                self._update_threshold_hint(node)
```

- [ ] **Step 5: Run the tests**

```bash
.venv/Scripts/python.exe -m pytest tests/test_workspaces_ui.py -v
```

All tests should pass, including the four new ones.

- [ ] **Step 6: Run the linter and commit**

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

```bash
git add flowai/ui/canvas.py flowai/ui/inspector.py tests/test_workspaces_ui.py && git commit -m "feat(ui): draw the Calibration Stop node and edit its threshold"
```

---
## Phase 3 — Calibration dialog

### Task 12: Split diff widget

**Files:**
- Create: `flowai/ui/diff_view.py`
- Test: `tests/test_calibration_ui.py`

**Interfaces:**
- Use `ProposedEdit` from `flowai/calibration.py` and `COLORS` from `flowai/ui/design.py`.
- Produces:
  - `class DiffRow` — `kind: str` (`"equal" | "insert" | "delete" | "replace"`), `left: str`, `right: str`, `left_number: int`, `right_number: int`
  - `build_rows(before: str, after: str) -> list[DiffRow]`
  - `class DiffView(QWidget)` has constructor `DiffView(edit: ProposedEdit, parent=None)`, signal `toggled = Signal(bool)`, property `accepted -> bool` and widgets `checkbox: QCheckBox` and `table: QTableWidget`.

- [ ] **Step 1: Write a failing test**

Create `tests/test_calibration_ui.py` with the following tests.

```python
from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from flowai.calibration import ProposedEdit
from flowai.ui.diff_view import DiffView, build_rows


@pytest.fixture(autouse=True)
def _application() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_build_rows_marks_an_unchanged_line() -> None:
    rows = build_rows("same", "same")
    assert [row.kind for row in rows] == ["equal"]
    assert rows[0].left == "same"
    assert rows[0].right == "same"


def test_build_rows_marks_a_replacement() -> None:
    rows = build_rows("original", "changed")
    assert [row.kind for row in rows] == ["replace"]
    assert rows[0].left == "original"
    assert rows[0].right == "changed"


def test_build_rows_marks_a_deletion() -> None:
    rows = build_rows("first\nsecond", "first")
    assert [row.kind for row in rows] == ["equal", "delete"]
    assert rows[1].right == ""
    assert rows[1].right_number == 0


def test_build_rows_marks_an_insertion() -> None:
    rows = build_rows("first", "first\nsecond")
    assert [row.kind for row in rows] == ["equal", "insert"]
    assert rows[1].left == ""
    assert rows[1].left_number == 0


def test_build_rows_numbers_both_sides() -> None:
    rows = build_rows("a\nb\nc", "a\nB\nc")
    assert [(row.left_number, row.right_number) for row in rows] == [
        (1, 1),
        (2, 2),
        (3, 3),
    ]


def test_diff_view_starts_accepted() -> None:
    edit = ProposedEdit(
        target="task_prompt", label="Clarify", before="old", after="new"
    )
    view = DiffView(edit)
    assert view.accepted is True
    assert view.checkbox.isChecked() is True


def test_unchecking_the_view_updates_the_edit() -> None:
    edit = ProposedEdit(
        target="task_prompt", label="Clarify", before="old", after="new"
    )
    view = DiffView(edit)
    view.checkbox.setChecked(False)
    assert view.accepted is False
    assert edit.accepted is False


def test_diff_view_fills_the_table_with_both_sides() -> None:
    edit = ProposedEdit(
        target="task_prompt",
        label="Clarify",
        before="first\nsecond",
        after="first\nthird",
    )
    view = DiffView(edit)
    assert view.table.rowCount() == 2
    assert view.table.item(0, 1).text() == "first"
    assert view.table.item(1, 1).text() == "second"
    assert view.table.item(1, 3).text() == "third"


def test_diff_view_shows_the_label_and_rationale() -> None:
    edit = ProposedEdit(
        target="skill_file",
        label="Add a grid rule",
        rationale="Otherwise the objects are placed between grid points",
        before="a",
        after="b",
        path="C:/skills/birds-map/SKILL.md",
        skill="birds-map",
    )
    view = DiffView(edit)
    assert "Add a grid rule" in view.checkbox.text()
    assert "birds-map / SKILL.md" in view.path_label.text()
    assert "between grid points" in view.rationale_label.text()
```

- [ ] **Step 2: Run the test and confirm it fails**

```bash
.venv/Scripts/python.exe -m pytest tests/test_calibration_ui.py -v
```

Expected: `ModuleNotFoundError: No module named 'flowai.ui.diff_view'`.

- [ ] **Step 3: Implement `flowai/ui/diff_view.py`**

```python
from __future__ import annotations

from dataclasses import dataclass
from difflib import SequenceMatcher

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QHeaderView,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..calibration import ProposedEdit
from .design import COLORS

# Muted diff row colors keep the text legible on a dark background.
ADDED_BACKGROUND = "#12341F"
REMOVED_BACKGROUND = "#3A1620"
ROW_HEIGHT = 20
MAX_VISIBLE_ROWS = 18


@dataclass(slots=True)
class DiffRow:
    """One split diff row with the original on the left and the revision on the right."""

    kind: str
    left: str = ""
    right: str = ""
    left_number: int = 0
    right_number: int = 0


def build_rows(before: str, after: str) -> list[DiffRow]:
    """Compare two texts line by line in the style of SVN or GitHub."""
    left_lines = before.splitlines() or [""]
    right_lines = after.splitlines() or [""]
    matcher = SequenceMatcher(None, left_lines, right_lines, autojunk=False)
    rows: list[DiffRow] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for offset in range(i2 - i1):
                rows.append(
                    DiffRow(
                        kind="equal",
                        left=left_lines[i1 + offset],
                        right=right_lines[j1 + offset],
                        left_number=i1 + offset + 1,
                        right_number=j1 + offset + 1,
                    )
                )
            continue
        removed = left_lines[i1:i2]
        added = right_lines[j1:j2]
        for offset in range(max(len(removed), len(added))):
            has_left = offset < len(removed)
            has_right = offset < len(added)
            if has_left and has_right:
                kind = "replace"
            elif has_left:
                kind = "delete"
            else:
                kind = "insert"
            rows.append(
                DiffRow(
                    kind=kind,
                    left=removed[offset] if has_left else "",
                    right=added[offset] if has_right else "",
                    left_number=i1 + offset + 1 if has_left else 0,
                    right_number=j1 + offset + 1 if has_right else 0,
                )
            )
    return rows


class DiffView(QWidget):
    """Show a single edit with original, replacement and an Apply checkbox."""

    toggled = Signal(bool)

    def __init__(self, edit: ProposedEdit, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.edit = edit

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 12)
        layout.setSpacing(4)

        self.checkbox = QCheckBox(edit.label or "Edit")
        self.checkbox.setChecked(edit.accepted)
        self.checkbox.toggled.connect(self._toggled)
        layout.addWidget(self.checkbox)

        self.path_label = QLabel(edit.display_path)
        self.path_label.setObjectName("mutedLabel")
        self.path_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        layout.addWidget(self.path_label)

        self.rationale_label = QLabel(edit.rationale)
        self.rationale_label.setObjectName("mutedLabel")
        self.rationale_label.setWordWrap(True)
        self.rationale_label.setVisible(bool(edit.rationale.strip()))
        layout.addWidget(self.rationale_label)

        self.rows = build_rows(edit.before, edit.after)
        self.table = QTableWidget(len(self.rows), 4)
        self.table.setObjectName("diffTable")
        self.table.setHorizontalHeaderLabels(["", "Before", "", "After"])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.table.setSelectionMode(
            QAbstractItemView.SelectionMode.NoSelection
        )
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self._fill_table()
        layout.addWidget(self.table)

    @property
    def accepted(self) -> bool:
        return self.checkbox.isChecked()

    def _toggled(self, checked: bool) -> None:
        self.edit.accepted = checked
        self.table.setEnabled(checked)
        self.toggled.emit(checked)

    def _fill_table(self) -> None:
        mono = QFont("Cascadia Mono", 9)
        for index, row in enumerate(self.rows):
            cells = [
                (0, str(row.left_number or ""), COLORS["text_dim"], ""),
                (
                    1,
                    row.left,
                    COLORS["text"],
                    REMOVED_BACKGROUND if row.kind in {"replace", "delete"} else "",
                ),
                (2, str(row.right_number or ""), COLORS["text_dim"], ""),
                (
                    3,
                    row.right,
                    COLORS["text"],
                    ADDED_BACKGROUND if row.kind in {"replace", "insert"} else "",
                ),
            ]
            for column, text, foreground, background in cells:
                item = QTableWidgetItem(text)
                item.setFont(mono)
                item.setForeground(QColor(foreground))
                if background:
                    item.setBackground(QColor(background))
                self.table.setItem(index, column, item)
            self.table.setRowHeight(index, ROW_HEIGHT)
        visible = min(len(self.rows), MAX_VISIBLE_ROWS)
        self.table.setMinimumHeight(ROW_HEIGHT * (visible + 1) + 8)
```

- [ ] **Step 4: Run the tests**

```bash
.venv/Scripts/python.exe -m pytest tests/test_calibration_ui.py -v
```

Expected: 9 passed.

- [ ] **Step 5: Run the linter and commit**

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

```bash
git add flowai/ui/diff_view.py tests/test_calibration_ui.py && git commit -m "feat(ui): render proposed edits as a side-by-side diff"
```

---

### Task 13: Two-tab calibration dialog

**Files:**
- Create: `flowai/ui/calibration_dialog.py`
- Test: `tests/test_calibration_ui.py`

**Interfaces:**
- Use `CalibrationReport` and `RejectionPoint` from `flowai/calibration.py`, `DiffView` from task 12, `AnimatedButton` from `flowai/ui/controls.py`, `AnimatedDialog` from `flowai/ui/motion.py` and `path_menu` and `open_file` from `flowai/ui/paths.py`.
- Produces:
  - `class RejectionPointCard(QFrame)` has constructor `(point: RejectionPoint, index: int, parent=None)` and widget `note: QPlainTextEdit`. Its `commit() -> None` method saves the text in `point.user_note`.
  - `class CalibrationDialog(AnimatedDialog)` has constructor `(report: CalibrationReport, parent=None, *, models: list[str], default_model: str, default_effort: str)`.
    - Expose `report`, `decision: str` (`"" | "apply" | "regenerate" | "retry" | "stop"`), `model: str`, `effort: str` and `pinned_skills: list[str]` as attributes.
    - Provide widgets `tabs: QTabWidget`, `points_layout: QVBoxLayout`, `edits_layout: QVBoxLayout`, `model_combo`, `effort_combo`, `apply_button`, `regenerate_button` and `retry_button`.
    - Implement `commit_notes() -> None`.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_calibration_ui.py`.

```python
from flowai.calibration import (
    CalibrationReport,
    RejectionImage,
    RejectionPoint,
)
from flowai.ui.calibration_dialog import CalibrationDialog, RejectionPointCard

MODELS = ["gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna"]


def make_report(**overrides: object) -> CalibrationReport:
    report = CalibrationReport(
        node_id="stop-1",
        node_title="Calibration Stop",
        task_id="task-1",
        task_title="Create a map",
        workflow_name="Maps",
        attempt=1,
        threshold=1,
        verdict_reason="Incorrect proportions",
        summary="The skill does not describe the grid",
        root_cause="SKILL.md has no rule",
        points=[
            RejectionPoint(
                title="The grid shifted",
                detail="Objects are off the grid points",
                images=[RejectionImage(path="C:/out/map.png", note="Left side")],
            ),
            RejectionPoint(title="Inconsistent shadows", detail=""),
        ],
        skills_used=["birds-map"],
        skills_missing=["image-cutout"],
        edits=[
            ProposedEdit(
                target="task_prompt",
                task_id="task-1",
                label="Clarify the grid",
                before="Create a map",
                after="Create a map with objects on vertices",
            )
        ],
    )
    for key, value in overrides.items():
        setattr(report, key, value)
    return report


def make_dialog(report: CalibrationReport) -> CalibrationDialog:
    return CalibrationDialog(
        report,
        models=MODELS,
        default_model="gpt-5.6-terra",
        default_effort="medium",
    )


def test_dialog_has_two_tabs_in_the_right_order() -> None:
    dialog = make_dialog(make_report())
    assert dialog.tabs.count() == 2
    assert dialog.tabs.tabText(0) == "Why it failed"
    assert dialog.tabs.tabText(1).startswith("Proposed edits")
    assert dialog.tabs.currentIndex() == 0


def test_edits_tab_shows_the_edit_count() -> None:
    dialog = make_dialog(make_report())
    assert "1" in dialog.tabs.tabText(1)


def test_every_point_gets_a_note_field() -> None:
    dialog = make_dialog(make_report())
    cards = dialog.point_cards
    assert len(cards) == 2
    assert isinstance(cards[0], RejectionPointCard)
    cards[0].note.setPlainText("Fix manually")
    dialog.commit_notes()
    assert dialog.report.points[0].user_note == "Fix manually"


def test_image_note_is_shown_next_to_the_path() -> None:
    dialog = make_dialog(make_report())
    card = dialog.point_cards[0]
    assert card.image_rows[0].text().find("Left side") >= 0
    assert card.image_rows[0].toolTip() == "C:/out/map.png"


def test_missing_skills_are_offered_for_pinning() -> None:
    dialog = make_dialog(make_report())
    assert [box.text() for box in dialog.skill_boxes] == ["image-cutout"]
    dialog.skill_boxes[0].setChecked(True)
    assert dialog.pinned_skills == ["image-cutout"]


def test_apply_records_the_decision() -> None:
    dialog = make_dialog(make_report())
    dialog.apply_button.click()
    assert dialog.decision == "apply"


def test_regenerate_records_model_and_effort() -> None:
    dialog = make_dialog(make_report())
    dialog.model_combo.setCurrentText("gpt-5.6-sol")
    dialog.effort_combo.setCurrentText("high")
    dialog.regenerate_button.click()
    assert dialog.decision == "regenerate"
    assert dialog.model == "gpt-5.6-sol"
    assert dialog.effort == "high"


def test_retry_records_the_decision() -> None:
    dialog = make_dialog(make_report())
    dialog.retry_button.click()
    assert dialog.decision == "retry"


def test_apply_is_disabled_without_edits() -> None:
    dialog = make_dialog(make_report(edits=[]))
    assert dialog.apply_button.isEnabled() is False


def test_analysis_error_is_shown_as_a_banner() -> None:
    dialog = make_dialog(make_report(analysis_error="Agent crashed"))
    assert dialog.error_banner.isVisible() is True
    assert "Agent crashed" in dialog.error_banner.text()


def test_no_banner_when_the_analysis_succeeded() -> None:
    dialog = make_dialog(make_report())
    assert dialog.error_banner.isVisible() is False
```

- [ ] **Step 2: Run the test and confirm it fails**

```bash
.venv/Scripts/python.exe -m pytest tests/test_calibration_ui.py -v
```

Expected: `ModuleNotFoundError: No module named 'flowai.ui.calibration_dialog'`.

- [ ] **Step 3: Implement `flowai/ui/calibration_dialog.py`**

```python
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QScrollArea,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..calibration import CalibrationReport, RejectionPoint
from .controls import AnimatedButton
from .design import COLORS, SPACE
from .diff_view import DiffView
from .motion import AnimatedDialog
from .paths import is_image, open_file, path_menu

THUMBNAIL_WIDTH = 320
EFFORTS = ["none", "low", "medium", "high", "xhigh", "max"]


class RejectionPointCard(QFrame):
    """A single reason for rejection and a field for the user's perspective."""

    def __init__(
        self, point: RejectionPoint, index: int, parent: QWidget | None = None
    ) -> None:
        super().__init__(parent)
        self.point = point
        self.image_rows: list[QLabel] = []
        self.setObjectName("rejectionCard")
        self.setFrameShape(QFrame.Shape.StyledPanel)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(SPACE["md"], SPACE["md"], SPACE["md"], SPACE["md"])
        layout.setSpacing(SPACE["xs"])

        title = QLabel(f"{index}. {point.title}")
        title.setObjectName("sectionTitle")
        title.setWordWrap(True)
        layout.addWidget(title)

        if point.detail.strip():
            detail = QLabel(point.detail)
            detail.setWordWrap(True)
            layout.addWidget(detail)

        for image in point.images:
            row = QLabel(f"{Path(image.path).name} — {image.note}")
            row.setObjectName("mutedLabel")
            row.setToolTip(image.path)
            row.setWordWrap(True)
            row.setCursor(Qt.CursorShape.PointingHandCursor)
            row.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            row.customContextMenuRequested.connect(
                lambda position, path=image.path, widget=row: path_menu(
                    path, widget
                ).exec(widget.mapToGlobal(position))
            )
            row.mouseDoubleClickEvent = (  # type: ignore[method-assign]
                lambda _event, path=image.path: open_file(path)
            )
            layout.addWidget(row)
            self.image_rows.append(row)
            if is_image(image.path) and Path(image.path).is_file():
                pixmap = QPixmap(image.path)
                if not pixmap.isNull():
                    preview = QLabel()
                    preview.setPixmap(
                        pixmap.scaledToWidth(
                            THUMBNAIL_WIDTH,
                            Qt.TransformationMode.SmoothTransformation,
                        )
                    )
                    layout.addWidget(preview)

        self.note = QPlainTextEdit(point.user_note)
        self.note.setPlaceholderText("How should this be fixed?")
        self.note.setMaximumHeight(80)
        layout.addWidget(self.note)

    def commit(self) -> None:
        self.point.user_note = self.note.toPlainText()


class CalibrationDialog(AnimatedDialog):
    """Show the reviewer's reasons for rejection, user notes and proposed changes."""

    def __init__(
        self,
        report: CalibrationReport,
        parent: QWidget | None = None,
        *,
        models: list[str],
        default_model: str,
        default_effort: str,
    ) -> None:
        super().__init__(parent)
        self.report = report
        self.decision = ""
        self.model = default_model
        self.effort = default_effort
        self.point_cards: list[RejectionPointCard] = []
        self.diff_views: list[DiffView] = []
        self.skill_boxes: list[QCheckBox] = []

        self.setWindowTitle(f"Rejected: {report.task_title}")
        self.setMinimumSize(1040, 720)

        root = QVBoxLayout(self)

        heading = QLabel(
            f"“{report.task_title}” — attempt {report.attempt} with a threshold of "
            f"{report.threshold}"
        )
        heading.setObjectName("sectionTitle")
        root.addWidget(heading)

        self.error_banner = QLabel("")
        self.error_banner.setWordWrap(True)
        self.error_banner.setStyleSheet(f"color: {COLORS['warning']};")
        self.error_banner.setVisible(bool(report.analysis_error))
        if report.analysis_error:
            self.error_banner.setText(
                f"Skill analysis did not finish: {report.analysis_error}"
            )
        root.addWidget(self.error_banner)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_points_tab(), "Why it failed")
        self.tabs.addTab(
            self._build_edits_tab(),
            f"Proposed edits ({len(report.edits)})",
        )
        self.tabs.setCurrentIndex(0)
        root.addWidget(self.tabs, 1)
        root.addLayout(self._build_buttons(models))

    # ------------------------------------------------------------------
    # Tabs
    # ------------------------------------------------------------------

    def _scrolled(self) -> tuple[QScrollArea, QVBoxLayout]:
        area = QScrollArea()
        area.setWidgetResizable(True)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setSpacing(SPACE["md"])
        area.setWidget(inner)
        return area, layout

    def _build_points_tab(self) -> QWidget:
        area, layout = self._scrolled()
        self.points_layout = layout
        if self.report.verdict_reason.strip():
            reason = QLabel(self.report.verdict_reason)
            reason.setWordWrap(True)
            reason.setObjectName("mutedLabel")
            layout.addWidget(reason)
        for index, point in enumerate(self.report.points, start=1):
            card = RejectionPointCard(point, index)
            self.point_cards.append(card)
            layout.addWidget(card)
        layout.addStretch()
        return area

    def _build_edits_tab(self) -> QWidget:
        area, layout = self._scrolled()
        self.edits_layout = layout
        if self.report.root_cause.strip():
            cause = QLabel(f"Cause: {self.report.root_cause}")
            cause.setWordWrap(True)
            layout.addWidget(cause)
        if self.report.skills_used:
            used = QLabel(
                "Skills used by the agent: "
                + ", ".join(self.report.skills_used)
            )
            used.setObjectName("mutedLabel")
            used.setWordWrap(True)
            layout.addWidget(used)
        if self.report.skills_missing:
            missing = QLabel("The reviewer recommends pinning these skills to the node:")
            layout.addWidget(missing)
            for name in self.report.skills_missing:
                box = QCheckBox(name)
                self.skill_boxes.append(box)
                layout.addWidget(box)
        if not self.report.edits:
            empty = QLabel("The reviewer did not propose any specific edits.")
            empty.setObjectName("mutedLabel")
            layout.addWidget(empty)
        for edit in self.report.edits:
            view = DiffView(edit)
            self.diff_views.append(view)
            layout.addWidget(view)
        layout.addStretch()
        return area

    def _build_buttons(self, models: list[str]) -> QHBoxLayout:
        row = QHBoxLayout()
        self.apply_button = AnimatedButton("Apply edits", "primary")
        self.apply_button.setEnabled(bool(self.report.edits))
        self.apply_button.clicked.connect(lambda: self._decide("apply"))
        row.addWidget(self.apply_button)

        self.retry_button = AnimatedButton("Retry without edits", "secondary")
        self.retry_button.clicked.connect(lambda: self._decide("retry"))
        row.addWidget(self.retry_button)

        row.addStretch()

        self.model_combo = QComboBox()
        self.model_combo.addItems(models)
        self.model_combo.setCurrentText(self.model)
        row.addWidget(QLabel("Model"))
        row.addWidget(self.model_combo)

        self.effort_combo = QComboBox()
        self.effort_combo.addItems(EFFORTS)
        self.effort_combo.setCurrentText(self.effort)
        row.addWidget(QLabel("Reasoning effort"))
        row.addWidget(self.effort_combo)

        self.regenerate_button = AnimatedButton("Regenerate Prompt", "primary")
        self.regenerate_button.clicked.connect(lambda: self._decide("regenerate"))
        row.addWidget(self.regenerate_button)

        stop = AnimatedButton("Stop Flow", "ghost")
        stop.clicked.connect(lambda: self._decide("stop"))
        row.addWidget(stop)
        return row

    # ------------------------------------------------------------------
    # Decisions
    # ------------------------------------------------------------------

    @property
    def pinned_skills(self) -> list[str]:
        return [box.text() for box in self.skill_boxes if box.isChecked()]

    def commit_notes(self) -> None:
        """Transfer user notes to the report before closing the dialog."""
        for card in self.point_cards:
            card.commit()

    def _decide(self, decision: str) -> None:
        self.commit_notes()
        self.decision = decision
        self.model = self.model_combo.currentText()
        self.effort = self.effort_combo.currentText()
        if decision == "stop":
            self.reject()
        else:
            self.accept()

    def reject(self) -> None:
        self.commit_notes()
        if not self.decision:
            self.decision = "stop"
        super().reject()
```

- [ ] **Step 4: Style the card and diff table in `flowai/ui/theme.py`**

Append the following to the style string in `build_style`.

```python
        f"""
        QFrame#rejectionCard {{
            background: {COLORS["surface_raised"]};
            border: 1px solid {COLORS["border"]};
            border-radius: {RADII["md"]}px;
        }}
        QTableWidget#diffTable {{
            background: {COLORS["surface_sunken"]};
            border: 1px solid {COLORS["border"]};
            border-radius: {RADII["sm"]}px;
        }}
        QTableWidget#diffTable QHeaderView::section {{
            background: {COLORS["surface"]};
            color: {COLORS["text_muted"]};
            border: 0;
            padding: 2px 6px;
        }}
        QTreeWidget#skillsTree {{
            background: {COLORS["surface_sunken"]};
            border: 1px solid {COLORS["border"]};
            border-radius: {RADII["sm"]}px;
        }}
        """
```

- [ ] **Step 5: Run the tests**

```bash
.venv/Scripts/python.exe -m pytest tests/test_calibration_ui.py -v
```

Expected: 20 passed.

- [ ] **Step 6: Run the linter and commit**

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

```bash
git add flowai/ui/calibration_dialog.py flowai/ui/theme.py tests/test_calibration_ui.py && git commit -m "feat(ui): show why a task was rejected and what to change"
```

---

### Task 14: Apply edits

**Files:**
- Create: `flowai/apply_edits.py`
- Test: `tests/test_calibration.py`

**Interfaces:**
- Use `ProposedEdit` and `CalibrationReport` from task 7, `SkillEntry`, `backup_skill` and `list_skills` from task 3 and `Workflow` from `flowai/models.py`.
- Produces:
  - `class AppliedEdit` — `edit: ProposedEdit`, `ok: bool`, `message: str`
  - `apply_edits(report: CalibrationReport, workflow: Workflow, *, skills_root: Path = SKILLS_ROOT, backups_root: Path = BACKUPS_DIR) -> list[AppliedEdit]`
  - `pin_skills(workflow: Workflow, node_id: str, names: list[str], *, skills_root: Path = SKILLS_ROOT) -> list[str]`

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_calibration.py`.

```python
from flowai.apply_edits import apply_edits, pin_skills
from flowai.calibration import ProposedEdit


def test_apply_rewrites_a_task_prompt(tmp_path: Path) -> None:
    workflow, nodes = build_flow(tmp_path)
    report = parse_report({}, **{**CONTEXT, "node_id": nodes["stop"].id})
    report.edits = [
        ProposedEdit(
            target="task_prompt",
            task_id="task-1",
            label="Clarify",
            before="Create a map",
            after="Create a map with a grid",
        )
    ]
    applied = apply_edits(report, workflow, skills_root=tmp_path / "skills")
    assert [item.ok for item in applied] == [True]
    tasks = nodes["manager"].config["tasks"]
    assert tasks[0]["prompt"] == "Create a map with a grid"


def test_apply_replaces_a_fragment_inside_node_instructions(tmp_path: Path) -> None:
    workflow, nodes = build_flow(tmp_path)
    nodes["executor"].config["instructions"] = "Do a good job.\nTake your time."
    report = parse_report({}, **{**CONTEXT, "node_id": nodes["stop"].id})
    report.edits = [
        ProposedEdit(
            target="node_instructions",
            node_id=nodes["executor"].id,
            label="Clarify",
            before="Do a good job.",
            after="Do a good job and check the grid.",
        )
    ]
    applied = apply_edits(report, workflow, skills_root=tmp_path / "skills")
    assert applied[0].ok is True
    assert nodes["executor"].config["instructions"] == (
        "Do a good job and check the grid.\nTake your time."
    )


def test_apply_rewrites_a_skill_file_and_backs_it_up(tmp_path: Path) -> None:
    skills_root = tmp_path / "skills"
    directory = skills_root / "birds-map"
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text(
        "---\nname: birds-map\ndescription: Map\n---\n\nArrange the objects nicely.\n",
        encoding="utf-8",
    )
    workflow, nodes = build_flow(tmp_path)
    report = parse_report({}, **{**CONTEXT, "node_id": nodes["stop"].id})
    report.edits = [
        ProposedEdit(
            target="skill_file",
            skill="birds-map",
            path=str(directory / "SKILL.md"),
            label="Grid rule",
            before="Arrange the objects nicely.",
            after="Place objects on grid points.",
        )
    ]
    applied = apply_edits(
        report,
        workflow,
        skills_root=skills_root,
        backups_root=tmp_path / "backups",
    )
    assert applied[0].ok is True
    assert "on grid points" in (directory / "SKILL.md").read_text(encoding="utf-8")
    backups = list((tmp_path / "backups" / "birds-map").iterdir())
    assert len(backups) == 1
    assert "nicely" in (backups[0] / "SKILL.md").read_text(encoding="utf-8")


def test_apply_reports_a_fragment_that_no_longer_matches(tmp_path: Path) -> None:
    skills_root = tmp_path / "skills"
    directory = skills_root / "birds-map"
    directory.mkdir(parents=True)
    (directory / "SKILL.md").write_text("completely different text", encoding="utf-8")
    workflow, nodes = build_flow(tmp_path)
    report = parse_report({}, **{**CONTEXT, "node_id": nodes["stop"].id})
    report.edits = [
        ProposedEdit(
            target="skill_file",
            skill="birds-map",
            path=str(directory / "SKILL.md"),
            label="Rule",
            before="this fragment is missing",
            after="new",
        )
    ]
    applied = apply_edits(
        report, workflow, skills_root=skills_root, backups_root=tmp_path / "b"
    )
    assert applied[0].ok is False
    assert "not found" in applied[0].message


def test_apply_refuses_a_path_outside_the_skills_root(tmp_path: Path) -> None:
    workflow, nodes = build_flow(tmp_path)
    outside = tmp_path / "secret.md"
    outside.write_text("secret", encoding="utf-8")
    report = parse_report({}, **{**CONTEXT, "node_id": nodes["stop"].id})
    report.edits = [
        ProposedEdit(
            target="skill_file",
            path=str(outside),
            label="Unsafe edit",
            before="secret",
            after="broken",
        )
    ]
    applied = apply_edits(
        report, workflow, skills_root=tmp_path / "skills", backups_root=tmp_path / "b"
    )
    assert applied[0].ok is False
    assert outside.read_text(encoding="utf-8") == "secret"


def test_apply_refuses_a_script_file(tmp_path: Path) -> None:
    skills_root = tmp_path / "skills"
    directory = skills_root / "birds-map" / "scripts"
    directory.mkdir(parents=True)
    script = directory / "run.py"
    script.write_text("print(1)", encoding="utf-8")
    workflow, nodes = build_flow(tmp_path)
    report = parse_report({}, **{**CONTEXT, "node_id": nodes["stop"].id})
    report.edits = [
        ProposedEdit(
            target="skill_file",
            path=str(script),
            label="Code edit",
            before="print(1)",
            after="print(2)",
        )
    ]
    applied = apply_edits(
        report, workflow, skills_root=skills_root, backups_root=tmp_path / "b"
    )
    assert applied[0].ok is False
    assert script.read_text(encoding="utf-8") == "print(1)"


def test_apply_skips_unchecked_edits(tmp_path: Path) -> None:
    workflow, nodes = build_flow(tmp_path)
    report = parse_report({}, **{**CONTEXT, "node_id": nodes["stop"].id})
    report.edits = [
        ProposedEdit(
            target="task_prompt",
            task_id="task-1",
            label="Do not apply",
            before="Create a map",
            after="Should not happen",
            accepted=False,
        )
    ]
    assert apply_edits(report, workflow, skills_root=tmp_path / "s") == []
    assert nodes["manager"].config["tasks"][0]["prompt"] == "Create a map"


def test_pin_skills_adds_them_to_the_executor(tmp_path: Path) -> None:
    skills_root = tmp_path / "skills"
    (skills_root / "image-cutout").mkdir(parents=True)
    (skills_root / "image-cutout" / "SKILL.md").write_text(
        "---\nname: image-cutout\ndescription: Background\n---\n", encoding="utf-8"
    )
    workflow, nodes = build_flow(tmp_path)
    pinned = pin_skills(
        workflow, nodes["executor"].id, ["image-cutout"], skills_root=skills_root
    )
    assert pinned == ["image-cutout"]
    assert nodes["executor"].config["skills"][0]["name"] == "image-cutout"


def test_pin_skills_ignores_unknown_names(tmp_path: Path) -> None:
    workflow, nodes = build_flow(tmp_path)
    assert (
        pin_skills(
            workflow,
            nodes["executor"].id,
            ["does-not-exist"],
            skills_root=tmp_path / "skills",
        )
        == []
    )
```

- [ ] **Step 2: Run the tests and confirm they fail**

```bash
.venv/Scripts/python.exe -m pytest tests/test_calibration.py -k apply -v
```

Expected: `ModuleNotFoundError: No module named 'flowai.apply_edits'`.

- [ ] **Step 3: Implement `flowai/apply_edits.py`**

```python
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from .calibration import CalibrationReport, ProposedEdit
from .models import Workflow, normalize_managed_tasks
from .skills import BACKUPS_DIR, SKILLS_ROOT, SkillEntry, backup_skill, scan_skills

LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class AppliedEdit:
    """Result of one attempt to apply an edit."""

    edit: ProposedEdit
    ok: bool
    message: str = ""


def _skill_for_path(path: Path, skills_root: Path) -> SkillEntry | None:
    for entry in scan_skills(skills_root):
        try:
            path.relative_to(entry.path)
        except ValueError:
            continue
        return entry
    return None


def _replace_once(text: str, before: str, after: str) -> tuple[str, str]:
    """Replace exactly one match and return the updated text and a message."""
    count = text.count(before)
    if count == 0:
        return text, "The original text was not found. The file changed after analysis."
    if count > 1:
        return text, f"The original text occurs {count} times. The match is ambiguous."
    return text.replace(before, after, 1), ""


def _apply_skill_edit(
    edit: ProposedEdit, skills_root: Path, backups_root: Path
) -> AppliedEdit:
    path = Path(edit.path)
    if not path.is_absolute() or not path.is_file():
        return AppliedEdit(edit, False, f"File not found: {edit.path}")
    if path.suffix.casefold() != ".md":
        return AppliedEdit(edit, False, "Only skill Markdown files can be edited")
    entry = _skill_for_path(path, skills_root)
    if entry is None:
        return AppliedEdit(
            edit, False, "The file is outside the skills directory. Edit rejected."
        )
    if not entry.editable:
        return AppliedEdit(
            edit, False, f"Codex manages the skill “{entry.name}”. Editing is disabled."
        )
    if "scripts" in path.parts or "assets" in path.parts:
        return AppliedEdit(edit, False, "Editing scripts/ and assets/ is prohibited")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except OSError as exc:
        return AppliedEdit(edit, False, str(exc))
    updated, message = _replace_once(text, edit.before, edit.after)
    if message:
        return AppliedEdit(edit, False, message)
    backup_skill(entry, root=backups_root)
    try:
        path.write_text(updated, encoding="utf-8")
    except OSError as exc:
        return AppliedEdit(edit, False, str(exc))
    return AppliedEdit(edit, True, f"Updated {path.name}")


def _apply_task_edit(edit: ProposedEdit, workflow: Workflow) -> AppliedEdit:
    for node in workflow.nodes_of_kind("tasks_manager"):
        tasks = normalize_managed_tasks(node.config.get("tasks"))
        for task in tasks:
            if str(task["id"]) != edit.task_id:
                continue
            updated, message = _replace_once(
                str(task.get("prompt", "")), edit.before, edit.after
            )
            if message:
                # Task prompts often need a complete rewrite.
                if str(task.get("prompt", "")).strip() == edit.before.strip():
                    updated = edit.after
                else:
                    return AppliedEdit(edit, False, message)
            task["prompt"] = updated
            node.config["tasks"] = tasks
            return AppliedEdit(edit, True, "Task prompt updated")
    return AppliedEdit(edit, False, f"Task {edit.task_id} not found")


def _apply_node_edit(edit: ProposedEdit, workflow: Workflow) -> AppliedEdit:
    node = workflow.find(edit.node_id)
    if node is None:
        return AppliedEdit(edit, False, f"Node {edit.node_id} not found")
    key = "prompt" if edit.target == "node_prompt" else "instructions"
    updated, message = _replace_once(
        str(node.config.get(key, "")), edit.before, edit.after
    )
    if message:
        if str(node.config.get(key, "")).strip() == edit.before.strip():
            updated = edit.after
        else:
            return AppliedEdit(edit, False, message)
    node.config[key] = updated
    return AppliedEdit(edit, True, f"Updated “{node.title}”")


def apply_edits(
    report: CalibrationReport,
    workflow: Workflow,
    *,
    skills_root: Path = SKILLS_ROOT,
    backups_root: Path = BACKUPS_DIR,
) -> list[AppliedEdit]:
    """Apply checked edits to skills first, then to prompts.

    Process each edit independently. If a file changed after analysis
    and the original snippet no longer matches, report the failure and
    continue with the remaining edits. Report every partial result.
    """
    applied: list[AppliedEdit] = []
    for edit in report.accepted_edits():
        if edit.target == "skill_file":
            applied.append(_apply_skill_edit(edit, skills_root, backups_root))
        elif edit.target == "task_prompt":
            applied.append(_apply_task_edit(edit, workflow))
        else:
            applied.append(_apply_node_edit(edit, workflow))
    return applied


def pin_skills(
    workflow: Workflow,
    node_id: str,
    names: list[str],
    *,
    skills_root: Path = SKILLS_ROOT,
) -> list[str]:
    """Pin the named skills to the node and ignore unknown names."""
    node = workflow.find(node_id)
    if node is None:
        return []
    known = {entry.name: entry for entry in scan_skills(skills_root)}
    current = [
        dict(item)
        for item in node.config.get("skills", [])
        if isinstance(item, dict)
    ]
    pinned: list[str] = []
    for name in names:
        entry = known.get(name)
        if entry is None or any(item.get("name") == name for item in current):
            continue
        current.append({"name": entry.name, "path": str(entry.path)})
        pinned.append(entry.name)
    node.config["skills"] = current
    return pinned
```

- [ ] **Step 4: Run the tests**

```bash
.venv/Scripts/python.exe -m pytest tests/test_calibration.py -v
```

Expected: 31 passed.

- [ ] **Step 5: Run the linter and commit**

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

```bash
git add flowai/apply_edits.py tests/test_calibration.py && git commit -m "feat(calibration): apply accepted edits to skills, tasks and node prompts"
```

---

### Task 15: Connect the dialog to the main window

**Files:**
- Modify `flowai/ui/main_window.py` (`_show_pending_intervention` and the new `_show_calibration`).
- Test: `tests/test_calibration_ui.py`

**Interfaces:**
- Use `CalibrationDialog` from task 13, `apply_edits` and `pin_skills` from task 14 and `load_report` and `save_report` from task 7.
- Produces:
  - `MainWindow._show_calibration(session: WorkspaceSession, request: dict[str, Any]) -> None`
  - `MainWindow.calibration_models: list[str]` = `["gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna"]`
  - Store `{"action": "retry_task"}` for Apply or Regenerate and `{"action": "continue"}` for “Let the agent retry” in `session.intervention_responses[node_id]`.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_calibration_ui.py`.

```python
from pathlib import Path

from flowai.calibration import save_report
from flowai.models import FlowEdge, FlowNode, Workflow
from flowai.ui.main_window import MainWindow


def build_session_workflow() -> tuple[Workflow, dict[str, FlowNode]]:
    workflow = Workflow(name="Maps")
    manager = FlowNode.create("tasks_manager")
    manager.config["tasks"] = [
        {"id": "task-1", "prompt": "Create a map", "attachments": []}
    ]
    executor = FlowNode.create("executor")
    reviewer = FlowNode.create("task_reviewer")
    result = FlowNode.create("result")
    stop = FlowNode.create("calibrator")
    workflow.nodes.extend([manager, executor, reviewer, result, stop])
    workflow.edges.extend(
        [
            FlowEdge.create(manager.id, executor.id, "next"),
            FlowEdge.create(executor.id, reviewer.id),
            FlowEdge.create(reviewer.id, result.id),
            FlowEdge.create(result.id, manager.id, "true"),
            FlowEdge.create(result.id, executor.id, "false"),
            FlowEdge.create(result.id, stop.id, "false"),
        ]
    )
    return workflow, {
        "manager": manager,
        "executor": executor,
        "stop": stop,
    }


def test_apply_writes_the_task_prompt_and_queues_a_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = MainWindow()
    workflow, nodes = build_session_workflow()
    session = window.current_workspace
    session.workflow = workflow
    session.run_directory = tmp_path
    window.scene.set_workflow(workflow)
    report = make_report()
    report.node_id = nodes["stop"].id
    report.edits[0].task_id = "task-1"
    save_report(report, tmp_path)
    request = {
        "type": "calibration",
        "node_id": nodes["stop"].id,
        "report": report.to_dict(),
        "report_path": str(tmp_path / "calibration.json"),
    }
    monkeypatch.setattr(
        CalibrationDialog, "exec", lambda self: self._decide("apply") or 1
    )
    monkeypatch.setattr(MainWindow, "run_workflow", lambda self, resume=False: None)
    window._show_calibration(session, request)
    assert nodes["manager"].config["tasks"][0]["prompt"] == (
        "Create a map with objects on vertices"
    )
    assert session.intervention_responses[nodes["stop"].id] == {
        "action": "retry_task"
    }
    window.close()


def test_retry_continues_without_touching_the_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = MainWindow()
    workflow, nodes = build_session_workflow()
    session = window.current_workspace
    session.workflow = workflow
    session.run_directory = tmp_path
    window.scene.set_workflow(workflow)
    report = make_report()
    report.node_id = nodes["stop"].id
    request = {
        "type": "calibration",
        "node_id": nodes["stop"].id,
        "report": report.to_dict(),
        "report_path": str(tmp_path / "calibration.json"),
    }
    monkeypatch.setattr(
        CalibrationDialog, "exec", lambda self: self._decide("retry") or 1
    )
    monkeypatch.setattr(MainWindow, "run_workflow", lambda self, resume=False: None)
    window._show_calibration(session, request)
    assert nodes["manager"].config["tasks"][0]["prompt"] == "Create a map"
    assert session.intervention_responses[nodes["stop"].id] == {
        "action": "continue"
    }
    window.close()


def test_user_notes_are_saved_back_to_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = MainWindow()
    workflow, nodes = build_session_workflow()
    session = window.current_workspace
    session.workflow = workflow
    session.run_directory = tmp_path
    window.scene.set_workflow(workflow)
    report = make_report()
    report.node_id = nodes["stop"].id
    request = {
        "type": "calibration",
        "node_id": nodes["stop"].id,
        "report": report.to_dict(),
        "report_path": str(tmp_path / "calibration.json"),
    }

    def choose(dialog: CalibrationDialog) -> int:
        dialog.point_cards[0].note.setPlainText("My feedback")
        dialog._decide("retry")
        return 1

    monkeypatch.setattr(CalibrationDialog, "exec", choose)
    monkeypatch.setattr(MainWindow, "run_workflow", lambda self, resume=False: None)
    window._show_calibration(session, request)
    saved = load_report(tmp_path)
    assert saved is not None
    assert saved.points[0].user_note == "My feedback"
    window.close()


def test_pinned_skill_lands_on_the_executor(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    skills_root = tmp_path / "skills"
    (skills_root / "image-cutout").mkdir(parents=True)
    (skills_root / "image-cutout" / "SKILL.md").write_text(
        "---\nname: image-cutout\ndescription: Background\n---\n", encoding="utf-8"
    )
    window = MainWindow()
    workflow, nodes = build_session_workflow()
    session = window.current_workspace
    session.workflow = workflow
    session.run_directory = tmp_path
    window.scene.set_workflow(workflow)
    report = make_report()
    report.node_id = nodes["stop"].id
    request = {
        "type": "calibration",
        "node_id": nodes["stop"].id,
        "report": report.to_dict(),
        "report_path": str(tmp_path / "calibration.json"),
    }

    def choose(dialog: CalibrationDialog) -> int:
        dialog.skill_boxes[0].setChecked(True)
        dialog._decide("apply")
        return 1

    monkeypatch.setattr(CalibrationDialog, "exec", choose)
    monkeypatch.setattr(MainWindow, "run_workflow", lambda self, resume=False: None)
    monkeypatch.setattr("flowai.ui.main_window.SKILLS_ROOT", skills_root)
    window._show_calibration(session, request)
    assert nodes["executor"].config["skills"][0]["name"] == "image-cutout"
    window.close()


def test_stop_cancels_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = MainWindow()
    workflow, nodes = build_session_workflow()
    session = window.current_workspace
    session.workflow = workflow
    session.run_directory = tmp_path
    window.scene.set_workflow(workflow)
    report = make_report()
    report.node_id = nodes["stop"].id
    request = {
        "type": "calibration",
        "node_id": nodes["stop"].id,
        "report": report.to_dict(),
        "report_path": str(tmp_path / "calibration.json"),
    }
    monkeypatch.setattr(CalibrationDialog, "exec", lambda self: 0)
    window._show_calibration(session, request)
    assert session.run_state == "cancelled"
    assert session.pending_intervention is None
    window.close()
```

- [ ] **Step 2: Run the tests and confirm they fail**

```bash
.venv/Scripts/python.exe -m pytest tests/test_calibration_ui.py -k "apply or retry or pinned or stop or notes" -v
```

Expected: `AttributeError: 'MainWindow' object has no attribute '_show_calibration'`.

- [ ] **Step 3: Add the handler in `flowai/ui/main_window.py`**

Add these imports.

```python
from ..apply_edits import apply_edits, pin_skills
from ..calibration import CalibrationReport, save_report
from ..skills import SKILLS_ROOT
from .calibration_dialog import CalibrationDialog
```

Add a field in `MainWindow.__init__`.

```python
        self.calibration_models = ["gpt-5.6-sol", "gpt-5.6-terra", "gpt-5.6-luna"]
```

Add a method alongside `_show_pending_intervention`.

```python
    def _show_calibration(
        self, session: WorkspaceSession, request: dict[str, Any]
    ) -> None:
        """Show why the reviewer rejected the work and how to address it."""
        workflow = session.workflow
        if workflow is None:
            return
        report = CalibrationReport.from_dict(request.get("report") or {})
        node_id = str(request.get("node_id") or "")
        executor = next(
            (node for node in workflow.nodes_of_kind("executor")), None
        )
        dialog = CalibrationDialog(
            report,
            self,
            models=self.calibration_models,
            default_model=str(
                executor.config.get("model", "gpt-5.6-terra")
                if executor
                else "gpt-5.6-terra"
            ),
            default_effort=str(
                executor.config.get("reasoning_effort", "medium")
                if executor
                else "medium"
            ),
        )
        self.intervention_dialog_open = True
        try:
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
        finally:
            self.intervention_dialog_open = False

        directory = session.run_directory
        if directory is not None:
            save_report(dialog.report, directory)

        if not accepted or dialog.decision == "stop":
            session.run_state = "cancelled"
            session.pending_intervention = None
            if node_id:
                self.scene.set_attention(node_id, False)
            self._append_session_log(session, "■ Flow stopped by the user")
            self._save_run_log_for_session(session, "cancelled")
            if directory is not None:
                clear_checkpoint(directory)
            self._refresh_workspace_sidebar()
            return

        if dialog.decision in {"apply", "regenerate"}:
            results = apply_edits(dialog.report, workflow)
            for item in results:
                marker = "✔" if item.ok else "✖"
                self._append_session_log(
                    session, f"{marker} {item.edit.label}: {item.message}"
                )
            if dialog.pinned_skills and executor is not None:
                pinned = pin_skills(
                    workflow,
                    executor.id,
                    dialog.pinned_skills,
                    skills_root=SKILLS_ROOT,
                )
                if pinned:
                    self._append_session_log(
                        session, "Pinned skills: " + ", ".join(pinned)
                    )
            session.dirty = True
            self._mark_dirty()

        if dialog.decision == "regenerate":
            self._start_regeneration(session, dialog)
            return

        action = "retry_task" if dialog.decision == "apply" else "continue"
        session.intervention_responses[node_id] = {"action": action}
        session.pending_intervention = None
        session.run_state = "idle"
        if node_id:
            self.scene.set_attention(node_id, False)
        self._refresh_workspace_sidebar()
        self.run_workflow(resume=True)
```

Use this placeholder for `_start_regeneration` until task 18.

```python
    def _start_regeneration(
        self, session: WorkspaceSession, dialog: CalibrationDialog
    ) -> None:
        """Start GrillMe from the calibration report."""
        session.intervention_responses[str(dialog.report.node_id)] = {
            "action": "retry_task"
        }
        session.pending_intervention = None
        session.run_state = "idle"
        self._refresh_workspace_sidebar()
        self.run_workflow(resume=True)
```

- [ ] **Step 4: Route `calibration` requests to the new handler**

In `_show_pending_intervention`, add the following immediately after `request = session.pending_intervention`.

```python
        if request.get("type") == "calibration":
            self.intervention_dialog_open = True
            try:
                self._show_calibration(session, request)
            finally:
                self.intervention_dialog_open = False
            return
```

Keep the existing check in the unknown request branch and handle `calibration` separately.

In `_run_thread_finished`, ensure the dialog can open for `calibration` requests when excluding `result_confirmation`.

```python
        if (
            session.id == self.current_workspace_id
            and session.run_state == "needs_attention"
            and session.pending_intervention is not None
            and session.pending_intervention.get("type") != "result_confirmation"
        ):
            QTimer.singleShot(0, self._show_pending_intervention)
```

The existing condition already works because `calibration` differs from `result_confirmation`.

- [ ] **Step 5: Run the tests**

```bash
.venv/Scripts/python.exe -m pytest tests/test_calibration_ui.py -v
```

Expected: 25 passed.

- [ ] **Step 6: Run the full suite, lint and commit**

```bash
.venv/Scripts/python.exe -m pytest -q
```

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

```bash
git add flowai/ui/main_window.py tests/test_calibration_ui.py && git commit -m "feat(ui): open the calibration window when the reviewer rejects a task"
```

---
## Phase 4 — Windows notifications

### Task 16: Toast buttons and a Start menu shortcut

**Files:**
- Create: `flowai/ui/toast.py`
- Modify: `install.ps1`
- Modify: `flowai/ui/branding.py`
- Test: `tests/test_toast.py`

**Interfaces:**
- Use `APP_USER_MODEL_ID` from `flowai/ui/branding.py`.
- Produces:
  - In `flowai/ui/branding.py`, `start_menu_shortcut() -> Path` returns `%APPDATA%/Microsoft/Windows/Start Menu/Programs/FlowAI.lnk`.
  - `flowai/ui/toast.py`:
    - `class ToastAction` — `id: str`, `label: str`
    - `build_toast_xml(title: str, body: str, actions: list[ToastAction], *, tag: str) -> str`
    - `class Toaster(QObject)` exposes signal `activated = Signal(str, str)` (`tag` and `action_id`) and methods `show(title, body, *, tag, actions) -> bool` and `available() -> bool`.
    - If WinRT is unavailable, `Toaster` returns `False` and the caller displays a tray balloon.

- [ ] **Step 1: Write a failing test**

Create `tests/test_toast.py` with the following tests.

```python
from __future__ import annotations

import os
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from flowai.ui.branding import APP_USER_MODEL_ID, start_menu_shortcut
from flowai.ui.toast import ToastAction, Toaster, build_toast_xml


@pytest.fixture(autouse=True)
def _application() -> QApplication:
    return QApplication.instance() or QApplication([])


def test_xml_carries_title_body_and_tag() -> None:
    xml = build_toast_xml(
        "FlowAI", "Task rejected", [], tag="session-1"
    )
    assert "<toast" in xml
    assert "FlowAI" in xml
    assert "Task rejected" in xml
    assert 'launch="session-1|open"' in xml


def test_xml_renders_every_action() -> None:
    xml = build_toast_xml(
        "FlowAI",
        "Task rejected",
        [ToastAction("edits", "Show revisions")],
        tag="session-1",
    )
    assert 'content="Show revisions"' in xml
    assert 'arguments="session-1|edits"' in xml


def test_xml_escapes_markup_in_the_body() -> None:
    xml = build_toast_xml("FlowAI", 'Item <b> and "quotes"', [], tag="s")
    assert "<b>" not in xml.split("<text>")[1]
    assert "&lt;b&gt;" in xml


def test_toaster_reports_availability_without_crashing() -> None:
    toaster = Toaster(APP_USER_MODEL_ID)
    assert isinstance(toaster.available(), bool)


def test_toaster_show_returns_false_when_winrt_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    toaster = Toaster(APP_USER_MODEL_ID)
    monkeypatch.setattr(toaster, "_notifier", None)
    monkeypatch.setattr(toaster, "_available", False)
    assert toaster.show("FlowAI", "test", tag="s", actions=[]) is False


def test_start_menu_shortcut_points_into_programs() -> None:
    target = start_menu_shortcut()
    assert target.name == "FlowAI.lnk"
    assert "Start Menu" in str(target) or "Menu" in str(target)


def test_activation_signal_parses_the_argument() -> None:
    toaster = Toaster(APP_USER_MODEL_ID)
    seen: list[tuple[str, str]] = []
    toaster.activated.connect(lambda tag, action: seen.append((tag, action)))
    toaster._handle_argument("session-7|edits")
    assert seen == [("session-7", "edits")]


def test_activation_without_an_action_defaults_to_open() -> None:
    toaster = Toaster(APP_USER_MODEL_ID)
    seen: list[tuple[str, str]] = []
    toaster.activated.connect(lambda tag, action: seen.append((tag, action)))
    toaster._handle_argument("session-7")
    assert seen == [("session-7", "open")]
```

- [ ] **Step 2: Run the test and confirm it fails**

```bash
.venv/Scripts/python.exe -m pytest tests/test_toast.py -v
```

Expected: `ModuleNotFoundError: No module named 'flowai.ui.toast'`.

- [ ] **Step 3: Add the shortcut path in `flowai/ui/branding.py`**

```python
def start_menu_shortcut() -> Path:
    """Return the Start menu shortcut required for native Windows toasts.

    The toast uses the AppUserModelID in the properties of the shortcut
    in Programs. If the shortcut is missing, Windows may silently drop
    the notification.
    """
    programs = (
        Path.home()
        / "AppData"
        / "Roaming"
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
    )
    return programs / "FlowAI.lnk"
```

- [ ] **Step 4: Implement `flowai/ui/toast.py`**

```python
from __future__ import annotations

import logging
from dataclasses import dataclass
from xml.sax.saxutils import escape, quoteattr

from PySide6.QtCore import QObject, Signal

LOGGER = logging.getLogger(__name__)


@dataclass(slots=True)
class ToastAction:
    """Represent a toast button. Clicking it emits the ID in a signal."""

    id: str
    label: str


def build_toast_xml(
    title: str, body: str, actions: list[ToastAction], *, tag: str
) -> str:
    """Build toast XML with a tag|action activation argument."""
    buttons = "".join(
        "<action activationType='foreground' "
        f"content={quoteattr(action.label)} "
        f"arguments={quoteattr(f'{tag}|{action.id}')} />"
        for action in actions
    )
    return (
        f"<toast launch={quoteattr(f'{tag}|open')} activationType='foreground'>"
        "<visual><binding template='ToastGeneric'>"
        f"<text>{escape(title)}</text>"
        f"<text>{escape(body)}</text>"
        "</binding></visual>"
        f"<actions>{buttons}</actions>"
        "</toast>"
    )


class Toaster(QObject):
    """Display native Windows toasts and return False if WinRT is unavailable."""

    activated = Signal(str, str)

    def __init__(self, app_id: str, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.app_id = app_id
        self._notifier: object | None = None
        self._available = False
        self._documents: object | None = None
        self._toast_type: object | None = None
        self._load()

    def _load(self) -> None:
        try:
            from winrt.windows.data.xml.dom import XmlDocument
            from winrt.windows.ui.notifications import (
                ToastNotification,
                ToastNotificationManager,
            )
        except (ImportError, OSError):
            LOGGER.info("WinRT unavailable. Using a tray notification.")
            return
        try:
            self._notifier = ToastNotificationManager.create_toast_notifier(
                self.app_id
            )
        except OSError:
            LOGGER.info("Could not create ToastNotifier for %s", self.app_id)
            return
        self._documents = XmlDocument
        self._toast_type = ToastNotification
        self._available = True

    def available(self) -> bool:
        return self._available

    def show(
        self,
        title: str,
        body: str,
        *,
        tag: str,
        actions: list[ToastAction],
    ) -> bool:
        """Show a toast. Return False to request a tray balloon instead."""
        if not self._available or self._notifier is None:
            return False
        xml = build_toast_xml(title, body, actions, tag=tag)
        try:
            document = self._documents()  # type: ignore[misc]
            document.load_xml(xml)
            toast = self._toast_type(document)  # type: ignore[misc]
            toast.add_activated(
                lambda _sender, args: self._handle_argument(
                    str(getattr(args, "arguments", "") or tag)
                )
            )
            self._notifier.show(toast)  # type: ignore[attr-defined]
        except OSError:
            LOGGER.exception("Could not display the toast")
            return False
        return True

    def _handle_argument(self, argument: str) -> None:
        tag, _separator, action = argument.partition("|")
        self.activated.emit(tag, action or "open")
```

- [ ] **Step 5: Add the `winrt` dependency**

In `pyproject.toml`, add this to `dependencies`.

```toml
    "winrt-Windows.UI.Notifications>=3.0; sys_platform == 'win32'",
    "winrt-Windows.Data.Xml.Dom>=3.0; sys_platform == 'win32'",
```

```bash
.venv/Scripts/python.exe -m pip install "winrt-Windows.UI.Notifications" "winrt-Windows.Data.Xml.Dom"
```

If installation fails, `Toaster.available()` returns `False` and FlowAI uses a tray balloon. Record the fallback in the run log and continue.

- [ ] **Step 6: Create a shortcut with an AUMID in `install.ps1`**

Replace the shortcut creation block.

```powershell
Write-Host "Creating the FlowAI shortcut..."
$pythonwPath = Join-Path $venvPath "Scripts\pythonw.exe"
$iconDirectory = Join-Path $env:LOCALAPPDATA "FlowAI\assets"
$iconPath = Join-Path $iconDirectory "FlowAI.ico"
New-Item -ItemType Directory -Force -Path $iconDirectory | Out-Null
& $pythonPath -m flowai.ui.branding $iconPath

$programs = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
New-Item -ItemType Directory -Force -Path $programs | Out-Null
$targets = @((Join-Path $flowaiRoot "FlowAI.lnk"), (Join-Path $programs "FlowAI.lnk"))
$shell = New-Object -ComObject WScript.Shell
foreach ($shortcutPath in $targets) {
    $shortcut = $shell.CreateShortcut($shortcutPath)
    $shortcut.TargetPath = $pythonwPath
    $shortcut.Arguments = "-m flowai"
    $shortcut.WorkingDirectory = $flowaiRoot
    $shortcut.WindowStyle = 7
    $shortcut.Description = "FlowAI"
    $shortcut.IconLocation = "$iconPath,0"
    $shortcut.Save()
}

# Set AppUserModelID on the Start menu shortcut so that Windows can
# associate toast notifications with the application.
$startMenuShortcut = Join-Path $programs "FlowAI.lnk"
& $pythonPath -m flowai.ui.branding --set-app-id $startMenuShortcut "FlowAI.Desktop"
```

- [ ] **Step 7: Write the AUMID in `flowai/ui/branding.py`**

Add a function and extend `_main`.

```python
def set_shortcut_app_id(shortcut: Path, app_id: str) -> bool:
    """Set the System.AppUserModel.ID property on the shortcut.

    Use the same ID as configure_windows_app_id so Windows can
    match the shortcut to the application and deliver toasts.
    """
    if sys.platform != "win32":
        return False
    script = (
        "$shell = New-Object -ComObject Shell.Application; "
        f"$folder = $shell.Namespace('{shortcut.parent}'); "
        f"$item = $folder.ParseName('{shortcut.name}'); "
        "$link = $item.GetLink; "
        f"$link.SetProperty('System.AppUserModel.ID', '{app_id}'); "
        "$link.Save()"
    )
    completed = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            script,
        ],
        check=False,
        capture_output=True,
        text=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return completed.returncode == 0


def _main(arguments: list[str]) -> int:
    if len(arguments) == 4 and arguments[1] == "--set-app-id":
        return 0 if set_shortcut_app_id(Path(arguments[2]), arguments[3]) else 1
    if len(arguments) != 2:
        print(
            "Usage: python -m flowai.ui.branding <target.ico>\n"
            "       python -m flowai.ui.branding --set-app-id <link> <id>",
            file=sys.stderr,
        )
        return 2
    export_windows_icon(Path(arguments[1]))
    return 0
```

Add `import subprocess` at the top of the file.

- [ ] **Step 8: Run the tests**

```bash
.venv/Scripts/python.exe -m pytest tests/test_toast.py -v
```

Expected: 8 passed.

- [ ] **Step 9: Run the linter and commit**

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

```bash
git add flowai/ui/toast.py flowai/ui/branding.py install.ps1 pyproject.toml tests/test_toast.py && git commit -m "feat(notify): send a real Windows toast with action buttons"
```

---

### Task 17: Notify users about rejections

**Files:**
- Modify: `flowai/ui/main_window.py` (`_build_notifications`, `_notify_user`, `_notification_clicked`, `_run_thread_finished`)
- Test: `tests/test_calibration_ui.py`

**Interfaces:**
- Use `Toaster` and `ToastAction` from task 16.
- Produces:
  - `MainWindow.toaster: Toaster`
  - `MainWindow._notify_user(..., actions: list[ToastAction] | None = None)` attempts a toast first and falls back to a tray balloon.
  - In `MainWindow._toast_activated(tag: str, action: str) -> None`, `open` opens the project and `edits` also selects the edits tab.
  - `MainWindow.calibration_open_tab: int` specifies the initial dialog tab.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_calibration_ui.py`.

```python
from flowai.ui.toast import ToastAction


def test_notification_prefers_the_toast(monkeypatch: pytest.MonkeyPatch) -> None:
    window = MainWindow()
    session = window.current_workspace
    sent: list[tuple[str, str, list[ToastAction]]] = []
    monkeypatch.setattr(
        window.toaster,
        "show",
        lambda title, body, *, tag, actions: sent.append((title, body, actions))
        or True,
    )
    monkeypatch.setattr(window, "isActiveWindow", lambda: False)
    window._notify_user(
        session,
        "FlowAI",
        "Task rejected",
        actions=[ToastAction("edits", "Show revisions")],
    )
    assert sent[0][0] == "FlowAI"
    assert sent[0][2][0].id == "edits"
    window.close()


def test_notification_falls_back_to_the_tray(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    window = MainWindow()
    session = window.current_workspace
    balloons: list[str] = []
    monkeypatch.setattr(
        window.toaster, "show", lambda *args, **kwargs: False
    )
    monkeypatch.setattr(
        window.tray_icon,
        "showMessage",
        lambda title, message, icon, timeout: balloons.append(message),
    )
    monkeypatch.setattr(window, "isActiveWindow", lambda: False)
    monkeypatch.setattr(
        "flowai.ui.main_window.QSystemTrayIcon.isSystemTrayAvailable",
        staticmethod(lambda: True),
    )
    window._notify_user(session, "FlowAI", "Task rejected")
    assert balloons == ["Task rejected"]
    window.close()


def test_toast_action_opens_the_edits_tab(monkeypatch: pytest.MonkeyPatch) -> None:
    window = MainWindow()
    session = window.current_workspace
    window._notification_target = (session.id, "node-1")
    monkeypatch.setattr(MainWindow, "select_workspace", lambda self, _id: None)
    window._toast_activated(session.id, "edits")
    assert window.calibration_open_tab == 1
    window._toast_activated(session.id, "open")
    assert window.calibration_open_tab == 0
    window.close()


def test_calibration_notification_names_the_task(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    window = MainWindow()
    workflow, nodes = build_session_workflow()
    session = window.current_workspace
    session.workflow = workflow
    session.run_directory = tmp_path
    report = make_report()
    report.node_id = nodes["stop"].id
    session.run_state = "needs_attention"
    session.pending_intervention = {
        "type": "calibration",
        "node_id": nodes["stop"].id,
        "report": report.to_dict(),
        "question": "The reviewer rejected “Create a map”",
    }
    sent: list[str] = []
    monkeypatch.setattr(
        window, "_notify_user", lambda *args, **kwargs: sent.append(args[2])
    )
    monkeypatch.setattr(window, "_update_workspace_actions", lambda: None)
    window._run_thread_finished(session.id)
    assert any("Create a map" in message for message in sent)
    window.close()
```

- [ ] **Step 2: Run the tests and confirm they fail**

```bash
.venv/Scripts/python.exe -m pytest tests/test_calibration_ui.py -k "notification or toast" -v
```

Expected: `AttributeError: 'MainWindow' object has no attribute 'toaster'`.

- [ ] **Step 3: Connect `Toaster` in `flowai/ui/main_window.py`**

Add these imports.

```python
from .toast import ToastAction, Toaster
from ..ui.branding import APP_USER_MODEL_ID
```

In `_build_notifications`, add the following after creating `self.tray_icon`.

```python
        self.toaster = Toaster(APP_USER_MODEL_ID, self)
        self.toaster.activated.connect(self._toast_activated)
        self.calibration_open_tab = 0
```

Replace `_notify_user` as follows.

```python
    def _notify_user(
        self,
        session: WorkspaceSession,
        title: str,
        message: str,
        *,
        node_id: str = "",
        warning: bool = False,
        actions: list[ToastAction] | None = None,
    ) -> None:
        """Notify when FlowAI lacks focus, using a toast with a tray fallback."""
        if self.isActiveWindow():
            return
        self._notification_target = (session.id, node_id)
        if self.toaster.show(
            title, message, tag=session.id, actions=list(actions or [])
        ):
            return
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        icon = (
            QSystemTrayIcon.MessageIcon.Warning
            if warning
            else QSystemTrayIcon.MessageIcon.Information
        )
        self.tray_icon.showMessage(title, message, icon, 12_000)
```

Add the following toast activation handler.

```python
    @Slot(str, str)
    def _toast_activated(self, tag: str, action: str) -> None:
        """Raise the window, open the project and show edits on a toast click."""
        self.calibration_open_tab = 1 if action == "edits" else 0
        self.showNormal()
        self.raise_()
        self.activateWindow()
        self.select_workspace(tag)
        QTimer.singleShot(0, lambda: self._show_pending_intervention(True))
```

- [ ] **Step 4: Send a rejection-specific notification**

In `_run_thread_finished`, replace the notification block.

```python
        if session.run_state == "needs_attention" and session.pending_intervention:
            request = session.pending_intervention
            if request.get("type") == "calibration":
                report = request.get("report") or {}
                task = str(report.get("task_title") or "task")
                self._notify_user(
                    session,
                    "FlowAI: reviewer rejected the work",
                    f"{session.display_name}: “{task}” returned for revision",
                    node_id=str(request.get("node_id") or ""),
                    warning=True,
                    actions=[ToastAction("edits", "Show revisions")],
                )
            else:
                self._notify_user(
                    session,
                    "FlowAI is waiting for confirmation",
                    f"{session.display_name}: "
                    f"{request.get('question', 'Reply required')}",
                    node_id=str(request.get("node_id") or ""),
                    warning=True,
                )
```

- [ ] **Step 5: Select the requested tab in the calibration dialog**

In `_show_calibration`, add the following immediately after creating `dialog`.

```python
        dialog.tabs.setCurrentIndex(self.calibration_open_tab)
        self.calibration_open_tab = 0
```

- [ ] **Step 6: Run the tests**

```bash
.venv/Scripts/python.exe -m pytest tests/test_calibration_ui.py -v
```

Expected: 29 passed.

- [ ] **Step 7: Run the linter and commit**

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

```bash
git add flowai/ui/main_window.py tests/test_calibration_ui.py && git commit -m "feat(notify): tell the user when the reviewer rejects a task"
```

---

## Phase 5 — Regenerate Prompt

### Task 18: Calibration context in GrillMe

**Files:**
- Modify: `flowai/grill.py`
- Test: `tests/test_grill.py`

**Interfaces:**
- Use `CalibrationReport` from task 7.
- Produces:
  - `flowai.grill.MATERIALS_QUESTION: str` asks “Reuse the generated materials or start from scratch?”
  - `flowai.grill.MATERIALS_OPTIONS: list[str]` offers two options followed by `OWN_ANSWER`.
  - `GrillSession(..., calibration: CalibrationReport | None = None, generated_files: list[str] | None = None)`
  - The first `GrillSession.next_question()` call returns `MATERIALS_QUESTION` when `calibration` is provided.
  - `GrillSession._calibration_text() -> str` formats a block with the rejection and user notes.
  - `GrillSession.finish()` includes an instruction to rewrite `calibration.task_id` in the prompt.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_grill.py`.

```python
from flowai.calibration import CalibrationReport, RejectionPoint
from flowai.grill import (
    MATERIALS_OPTIONS,
    MATERIALS_QUESTION,
    OWN_ANSWER,
    GrillSession,
)


def make_calibration() -> CalibrationReport:
    return CalibrationReport(
        node_id="stop-1",
        node_title="Calibration Stop",
        task_id="task-1",
        task_title="Create a map",
        workflow_name="Maps",
        attempt=1,
        threshold=1,
        verdict_reason="Incorrect proportions",
        root_cause="The skill has no grid rule",
        points=[
            RejectionPoint(
                title="The grid shifted",
                detail="Objects are off the grid points",
                user_note="I want 64 px grid spacing",
            )
        ],
        skills_used=["birds-map"],
        skills_missing=["image-cutout"],
    )


def test_materials_question_offers_a_free_answer_last() -> None:
    assert MATERIALS_OPTIONS[-1] == OWN_ANSWER
    assert len(MATERIALS_OPTIONS) == 3
    assert "from scratch" in MATERIALS_QUESTION


def test_first_question_is_always_about_materials(tmp_path: Path) -> None:
    session = GrillSession(
        make_workflow(),
        FakeCodex(['{"done": true}']),
        "gpt-5.6-terra",
        tmp_path,
        calibration=make_calibration(),
        generated_files=["C:/out/map.png"],
    )
    question = session.next_question()
    assert question is not None
    assert question.text == MATERIALS_QUESTION
    assert question.options == MATERIALS_OPTIONS


def test_materials_question_is_not_sent_to_the_agent(tmp_path: Path) -> None:
    codex = FakeCodex(['{"done": true}'])
    session = GrillSession(
        make_workflow(),
        codex,
        "gpt-5.6-terra",
        tmp_path,
        calibration=make_calibration(),
    )
    session.next_question()
    assert codex.calls == []


def test_second_question_reaches_the_agent_with_the_answer(tmp_path: Path) -> None:
    codex = FakeCodex(
        ['{"done": false, "question": "What grid spacing should we use?", "options": ["64"]}']
    )
    session = GrillSession(
        make_workflow(),
        codex,
        "gpt-5.6-terra",
        tmp_path,
        calibration=make_calibration(),
    )
    session.next_question()
    session.answer(MATERIALS_OPTIONS[0])
    question = session.next_question()
    assert question is not None
    assert question.text == "What grid spacing should we use?"
    assert MATERIALS_QUESTION in codex.calls[0]["prompt"]


def test_calibration_context_reaches_the_prompt(tmp_path: Path) -> None:
    codex = FakeCodex(['{"done": true}'])
    session = GrillSession(
        make_workflow(),
        codex,
        "gpt-5.6-terra",
        tmp_path,
        calibration=make_calibration(),
    )
    session.next_question()
    session.answer(MATERIALS_OPTIONS[1])
    session.next_question()
    prompt = codex.calls[0]["prompt"]
    assert "Incorrect proportions" in prompt
    assert "I want 64 px grid spacing" in prompt
    assert "birds-map" in prompt
    assert "image-cutout" in prompt


def test_generated_files_are_listed_for_a_fresh_start(tmp_path: Path) -> None:
    codex = FakeCodex(['{"done": true}'])
    session = GrillSession(
        make_workflow(),
        codex,
        "gpt-5.6-terra",
        tmp_path,
        calibration=make_calibration(),
        generated_files=["C:/out/map.png"],
    )
    session.next_question()
    session.answer(MATERIALS_OPTIONS[1])
    session.next_question()
    assert "C:/out/map.png" in codex.calls[0]["prompt"]


def test_finish_demands_the_failed_task_be_rewritten(tmp_path: Path) -> None:
    codex = FakeCodex(['{"summary": "done", "tasks": {}}'])
    session = GrillSession(
        make_workflow(),
        codex,
        "gpt-5.6-terra",
        tmp_path,
        calibration=make_calibration(),
    )
    session.finish()
    assert "task-1" in codex.calls[0]["prompt"]
    assert "must" in codex.calls[0]["prompt"]


def test_session_without_calibration_behaves_as_before(tmp_path: Path) -> None:
    codex = FakeCodex(
        ['{"done": false, "question": "First?", "options": ["yes"]}']
    )
    session = GrillSession(make_workflow(), codex, "gpt-5.6-terra", tmp_path)
    question = session.next_question()
    assert question is not None
    assert question.text == "First?"
```

If `tests/test_grill.py` lacks `FakeCodex` and `make_workflow`, add the following helpers at the top.

```python
class FakeCodex:
    """A minimal CodexAdapter test double for GrillSession."""

    def __init__(self, answers: list[str]) -> None:
        self.answers = list(answers)
        self.calls: list[dict[str, object]] = []

    def run_agent(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        from flowai.codex_adapter import AgentRun

        text = self.answers.pop(0) if self.answers else '{"done": true}'
        return AgentRun(text=text, thread_id="grill-thread")


def make_workflow() -> Workflow:
    workflow = Workflow(name="Maps")
    manager = FlowNode.create("tasks_manager")
    manager.config["tasks"] = [
        {"id": "task-1", "prompt": "Create a map", "attachments": []}
    ]
    workflow.nodes.append(manager)
    return workflow
```

- [ ] **Step 2: Run the tests and confirm they fail**

```bash
.venv/Scripts/python.exe -m pytest tests/test_grill.py -v
```

Expected: `ImportError: cannot import name 'MATERIALS_QUESTION'`.

- [ ] **Step 3: Extend `flowai/grill.py`**

Add constants after `OWN_ANSWER`.

```python
MATERIALS_QUESTION = (
    "Would you like to reuse the generated materials or start from scratch?"
)
MATERIALS_OPTIONS = [
    "Reuse and refine the generated materials",
    "Start from scratch without relying on those materials",
    OWN_ANSWER,
]
FRESH_START_MARKER = "Start from scratch"
```

Extend `GrillSession.__init__`.

```python
    def __init__(
        self,
        workflow: Workflow,
        codex: CodexAdapter,
        model: str,
        workspace: Path,
        reasoning_effort: str = "medium",
        calibration: Any | None = None,
        generated_files: list[str] | None = None,
    ) -> None:
        ...
        self.calibration = calibration
        self.generated_files = [str(path) for path in generated_files or []]
        self._asked_materials = False
```

Add a method to format the calibration block.

```python
    def _calibration_text(self) -> str:
        """Describe the reviewer's objections and the user's response."""
        report = self.calibration
        if report is None:
            return ""
        lines = [
            "# Why the previous attempt failed review",
            f"Task: {report.task_title} (ID {report.task_id})",
        ]
        if report.verdict_reason.strip():
            lines.append(f"Reviewer's verdict: {report.verdict_reason}")
        if report.root_cause.strip():
            lines.append(f"Reason: {report.root_cause}")
        for index, point in enumerate(report.points, start=1):
            lines.append(f"{index}. {point.title}")
            if point.detail.strip():
                lines.append(f"   {point.detail}")
            for image in point.images:
                lines.append(f"   Illustration: {image.path} — {image.note}")
        notes = report.user_notes_text()
        if notes:
            lines.extend(
                [
                    "",
                    "# The user's feedback is binding",
                    notes,
                ]
            )
        if report.skills_used:
            lines.append(
                "\nSkills used by the agent: " + ", ".join(report.skills_used)
            )
        if report.skills_missing:
            lines.append(
                "Skills the reviewer identified as missing: "
                + ", ".join(report.skills_missing)
            )
        if self.generated_files:
            lines.extend(
                [
                    "",
                    "# Files created on the previous attempt",
                    *(f"- {path}" for path in self.generated_files),
                ]
            )
        return "\n".join(lines)
```

Update `next_question` to handle the first question locally.

```python
    def next_question(self) -> GrillQuestion | None:
        if self._done:
            return None
        if self.calibration is not None and not self._asked_materials:
            # Only the user can decide whether to reuse the generated
            # materials. Ask them directly.
            self._asked_materials = True
            self._last_question = MATERIALS_QUESTION
            return GrillQuestion(
                text=MATERIALS_QUESTION,
                options=list(MATERIALS_OPTIONS),
                rationale=(
                    "This answer determines the entire next prompt"
                ),
            )
        prompt = (
            f"{self._flow_context()}\n\n"
            f"{self._calibration_text()}\n\n"
            f"# What we know so far\n{self._history_text()}\n\n"
            "Ask the next question or return done=true."
        )
        ...
```

Update `finish`.

```python
    def finish(self) -> GrillOutcome:
        demand = ""
        if self.calibration is not None:
            demand = (
                f"You must rewrite the prompt for task {self.calibration.task_id} "
                "because it failed review. Change other tasks "
                "only if the agreed decisions affect them.\n"
            )
            if any(
                FRESH_START_MARKER in answer for _question, answer in self.history
            ):
                demand += (
                    "The user chose to start over. The prompt must explicitly "
                    "instruct the agent to ignore previously created files "
                    "and list those files. Leave the files themselves unchanged.\n"
                )
        prompt = (
            f"{self._flow_context()}\n\n"
            f"{self._calibration_text()}\n\n"
            f"# Decisions agreed with the user\n{self._history_text()}\n\n"
            f"{demand}"
            "Rewrite the prompts of tasks affected by the agreed decisions. "
            "Omit unrelated tasks from tasks and leave them unchanged. "
            "Keep the original language and structure. Add specific details. "
            "Summarize the decisions briefly in summary."
        )
        ...
```

Add `from typing import Any` if needed.

- [ ] **Step 4: Run the tests**

```bash
.venv/Scripts/python.exe -m pytest tests/test_grill.py -v
```

All tests should pass, including the eight new ones.

- [ ] **Step 5: Run the linter and commit**

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

```bash
git add flowai/grill.py tests/test_grill.py && git commit -m "feat(grill): start the interview from the rejection report"
```

---

### Task 19: Open GrillMe from Regenerate Prompt

**Files:**
- Modify: `flowai/ui/grill_dialog.py`
- Modify: `flowai/ui/main_window.py` (`_start_regeneration`)
- Test: `tests/test_grill_ui.py`

**Interfaces:**
- Use `GrillDialog` and `GrillWorker` from `flowai/ui/grill_dialog.py` and the `CalibrationReport` model.
- Produces:
  - `GrillWorker(..., calibration: CalibrationReport | None = None, generated_files: list[str] | None = None)`
  - `GrillDialog(..., calibration: CalibrationReport | None = None, generated_files: list[str] | None = None)`
  - `MainWindow._start_regeneration(session, dialog)` opens `GrillDialog` with the model and effort selected in the calibration dialog, applies `GrillOutcome` to the tasks and resumes the Flow.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_grill_ui.py`.

```python
from flowai.calibration import CalibrationReport, RejectionPoint
from flowai.grill import MATERIALS_QUESTION
from flowai.ui.grill_dialog import GrillDialog


def make_calibration() -> CalibrationReport:
    return CalibrationReport(
        node_id="stop-1",
        node_title="Calibration Stop",
        task_id="task-1",
        task_title="Create a map",
        workflow_name="Maps",
        attempt=1,
        threshold=1,
        points=[RejectionPoint(title="The grid shifted")],
    )


def test_dialog_passes_calibration_to_the_worker(tmp_path: Path) -> None:
    workflow = make_workflow()
    dialog = GrillDialog(
        workflow,
        "gpt-5.6-terra",
        tmp_path,
        calibration=make_calibration(),
        generated_files=["C:/out/map.png"],
    )
    dialog._start_worker()
    assert dialog._worker is not None
    assert dialog._worker.calibration is not None
    assert dialog._worker.generated_files == ["C:/out/map.png"]
    dialog._stop_thread()
    dialog.close()


def test_dialog_titles_itself_as_a_regeneration(tmp_path: Path) -> None:
    dialog = GrillDialog(
        make_workflow(),
        "gpt-5.6-terra",
        tmp_path,
        calibration=make_calibration(),
    )
    assert "Regenerate" in dialog.windowTitle()
    dialog.close()


def test_dialog_keeps_the_plain_title_without_calibration(tmp_path: Path) -> None:
    dialog = GrillDialog(make_workflow(), "gpt-5.6-terra", tmp_path)
    assert dialog.windowTitle() == "GrillMe"
    dialog.close()


def test_materials_question_renders_three_buttons(tmp_path: Path) -> None:
    from flowai.grill import MATERIALS_OPTIONS, GrillQuestion

    dialog = GrillDialog(
        make_workflow(),
        "gpt-5.6-terra",
        tmp_path,
        calibration=make_calibration(),
    )
    dialog.show_question(
        GrillQuestion(text=MATERIALS_QUESTION, options=list(MATERIALS_OPTIONS))
    )
    assert len(dialog.option_buttons) == 3
    assert dialog.question_text.text() == MATERIALS_QUESTION
    dialog.close()
```

- [ ] **Step 2: Run the tests and confirm they fail**

```bash
.venv/Scripts/python.exe -m pytest tests/test_grill_ui.py -v
```

Expected: `TypeError: GrillDialog.__init__() got an unexpected keyword argument 'calibration'`.

- [ ] **Step 3: Pass context through `flowai/ui/grill_dialog.py`**

Add `calibration: Any | None = None` and `generated_files: list[str] | None = None` to `GrillWorker.__init__`, store them and pass them to `GrillSession` in `_ensure_session`.

```python
            self._session = GrillSession(
                self.workflow,
                self._codex,
                self.model,
                self.workspace,
                reasoning_effort=self.reasoning_effort,
                calibration=self.calibration,
                generated_files=self.generated_files,
            )
```

In `GrillDialog.__init__`, add the same parameters, store them and update the title.

```python
        self.setWindowTitle(
            "Regenerate Prompt — GrillMe" if calibration is not None else "GrillMe"
        )
```

In `_start_worker`, pass them to `GrillWorker`.

- [ ] **Step 4: Replace the `_start_regeneration` placeholder in `flowai/ui/main_window.py`**

```python
    def _start_regeneration(
        self, session: WorkspaceSession, dialog: CalibrationDialog
    ) -> None:
        """Use the calibration report and AI to regenerate the prompt."""
        workflow = session.workflow
        if workflow is None:
            return
        generated = [
            str(path)
            for group in session.generated_file_groups
            for path in list(group.get("intermediate", []))
            + list(group.get("result", []))
        ]
        grill = GrillDialog(
            workflow,
            dialog.model,
            workflow.resolved_workspace(session.project_path),
            self,
            reasoning_effort=dialog.effort,
            calibration=dialog.report,
            generated_files=list(dict.fromkeys(generated)),
        )
        accepted = grill.exec() == QDialog.DialogCode.Accepted
        if accepted and grill.outcome is not None:
            self._apply_grill_outcome(session, grill.outcome)
        node_id = str(dialog.report.node_id)
        session.intervention_responses[node_id] = {"action": "retry_task"}
        session.pending_intervention = None
        session.run_state = "idle"
        if node_id:
            self.scene.set_attention(node_id, False)
        self._refresh_workspace_sidebar()
        self.run_workflow(resume=True)
```

`_apply_grill_outcome` already exists in `flowai/ui/main_window.py:1491`. It was added
with the initial GrillMe button. Reuse it in `_start_regeneration`
without duplicating it. The imports for `GrillOutcome` (line 70), `normalize_managed_tasks`
(line 79) and `GrillDialog` (line 88) are already present.

- [ ] **Step 5: Run the tests**

```bash
.venv/Scripts/python.exe -m pytest tests/test_grill_ui.py tests/test_calibration_ui.py -v
```

All tests should pass.

- [ ] **Step 6: Run the full suite, lint and commit**

```bash
.venv/Scripts/python.exe -m pytest -q
```

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

```bash
git add flowai/ui/grill_dialog.py flowai/ui/main_window.py tests/test_grill_ui.py && git commit -m "feat(ui): rebuild the prompt with GrillMe from the rejection report"
```

---

### Task 20: Document the node and its MCP interface

**Files:**
- Modify: `FLOWAI_NODE_GUIDE.md`
- Modify: `flowai/mcp/schema.py`
- Create: `guides/calibration.md`
- Test: `tests/test_mcp.py`

**Interfaces:**
- Use `NODE_LABELS` and `NODE_COLORS` from `flowai/models.py` and `list_guides` from `flowai/mcp/guides.py`.
- Produces:
  - `describe_kind("calibrator")` returns the label, color, an empty port list and a configuration description.
  - Include `guides/calibration.md` in `list_guides()`.

- [ ] **Step 1: Write a failing test**

Add the following to `tests/test_mcp.py`.

```python
def test_schema_describes_the_calibration_node() -> None:
    from flowai.mcp.schema import describe_kind

    described = describe_kind("calibrator")
    assert described["label"] == "Calibration Stop"
    assert described["color"] == "#E11D48"
    assert described["ports"] == []
    assert "false_threshold" in described["config"]


def test_calibration_guide_is_listed() -> None:
    from flowai.mcp.guides import list_guides

    names = {entry["name"] for entry in list_guides()}
    assert "calibration" in names
```

- [ ] **Step 2: Run the tests and confirm they fail**

```bash
.venv/Scripts/python.exe -m pytest tests/test_mcp.py -v
```

Expect `KeyError: 'calibrator'` or an `AssertionError` when checking the list of guides.

- [ ] **Step 3: Update `flowai/mcp/schema.py`**

Ensure `describe_kind` gets ports by calling `Workflow.ports_of` on a temporary node. Add these field descriptions for the new type.

```python
CONFIG_HINTS: dict[str, dict[str, str]] = {
    "calibrator": {
        "false_threshold": (
            "Number of FALSE results before pausing the Flow to show "
            "recommendations. The default is 1."
        ),
        "skills": (
            "Skills pinned to the node, listed as {name, path}. Codex "
            "loads them before the agent's first step."
        ),
        "thread_source": (
            "ID of the Task Reviewer node whose Codex thread the analysis resumes. "
            "The engine fills this in automatically."
        ),
    }
}
```

Add `"config": CONFIG_HINTS.get(kind, {}),` to the dictionary returned by `describe_kind`.

- [ ] **Step 4: Write `guides/calibration.md`**

```markdown
# Calibration Flow

The **Calibration Stop** node turns repeated failed reviews into
a short conversation about what to fix.

## Setup

1. Add Calibration Stop to the canvas.
2. Connect it to the **FALSE** output of Result. This is its only valid
   input. The node has no output ports and ends the route.
3. Set the “Pause after FALSE #” threshold. With `1` the Flow pauses
   on the first rejection for immediate calibration.

Keep FALSE connected to the executor as well. The Flow retries
automatically until it reaches the threshold.

## What happens when the Flow pauses

1. The node starts a second turn in the Task Reviewer Codex thread,
   which already contains the task, the work and the verdict.
2. The engine adds a list of skills opened by the agent and a catalog
   of all available skills to the prompt.
3. The agent returns JSON with rejection points, images and captions,
   the cause and specific edits to `SKILL.md`, `references/*.md`, the task prompt,
   or the executor's `prompt` or `instructions` fields.
4. Save the report in `runs/<timestamp>/calibration.json` alongside the checkpoint.
5. FlowAI sends a Windows toast. Click it to open the project or select
   “Show changes” to open the second tab directly.

## Dialog

**Why rejected** shows each reason with a “Your proposed fix” field
below it. Regenerate Prompt treats what you write here as an agreed
decision.

**Proposed changes** lists files and shows the original on the left and
the change on the right. Select edits individually. Before writing a
skill, save a copy in `~/.codex/skills/.flowai/backups/<skill>/<timestamp>/`. Restore it in
Settings → Skills.

## Buttons

- **Apply changes** writes selected edits, resets the attempt counter
  and restarts only the affected task. Other tasks stay unchanged.
- **Let the agent retry** resumes work without applying edits.
- **Regenerate Prompt** has model and effort selectors. It closes the
  dialog and opens GrillMe with the Flow, rejection reasons and user
  notes. The first question always asks whether to reuse generated
  materials or start over. The last option accepts a custom answer.
- **Stop Flow** cancels the run and clears the checkpoint.

## Skills

`SkillInput` pins a skill to a node. The agent receives the skill immediately
and can skip searching for it and calling `Get-Content`. When the reviewer
identifies a missing skill, the changes tab offers a checkbox to pin it
directly to the executor.
```

- [ ] **Step 5: Add a section to `FLOWAI_NODE_GUIDE.md`**

Append the following.

```markdown
## Calibration Stop

**Color** `#E11D48`. **Input** Only the FALSE port of Result. **Outputs** None.

Pause the Flow on the Kth rejection and resume the Task Reviewer
Codex thread to collect recommendations. Use the following fields.

| Field | Purpose |
|---|---|
| `false_threshold` | Which FALSE result triggers a pause. Defaults to 1. |
| `skills` | Skills pinned to the node as `[{"name": ..., "path": ...}]`. |
| `thread_source` | The engine fills in the ID of the node whose thread it resumes. |

See `guides/calibration.md` for details.

## Skills field on agent blocks

Any agent block can have pinned skills. Codex receives them as
`SkillInput` and loads them before the agent's first step, saving time
and making behavior more reproducible.
```

- [ ] **Step 6: Run the tests**

```bash
.venv/Scripts/python.exe -m pytest tests/test_mcp.py -v
```

All tests should pass, including the two new ones.

- [ ] **Step 7: Run the full suite, lint and commit**

```bash
.venv/Scripts/python.exe -m pytest -q
```

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

```bash
git add FLOWAI_NODE_GUIDE.md guides/calibration.md flowai/mcp/schema.py tests/test_mcp.py && git commit -m "docs: describe the Calibration Stop node and pinned skills"
```

---

## Final verification

- [ ] **Run the full test suite**

```bash
.venv/Scripts/python.exe -m pytest -q
```

- [ ] **Run the linter**

```bash
.venv/Scripts/python.exe -m ruff check flowai tests
```

- [ ] **Check the complete scenario manually**

1. Open `!_projects/*.flowai.json` and check that existing Flows load without format errors.
2. Add Calibration Stop, connect it to FALSE, save and reopen. Check the node is present.
3. Run a Flow with a deliberately failing task. Minimize FlowAI.
4. Wait for the toast → click “Show changes” → verify that the second tab opens.
5. Add a note to the first point, deselect one edit and click “Apply changes.” Check the log and the task prompt.
6. Close FlowAI during a pause and reopen it. Check that the calibration dialog returns and the Flow can resume.
7. In Settings → Skills, open a skill, change its category and restore a backup.
