from __future__ import annotations

from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_launcher_uses_pythonw() -> None:
    """The console version of python.exe keeps cmd open for the entire session."""
    text = (PROJECT_ROOT / "start-flowai.cmd").read_text(encoding="utf-8")
    assert "pythonw.exe" in text
    assert 'python.exe" -m flowai' not in text
    assert '%FLOWAI_PYTHON%" -m flowai' not in text


def test_entry_point_is_gui_script() -> None:
    text = (PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "[project.gui-scripts]" in text
    assert "[project.scripts]" not in text


def test_first_install_exits_only_on_failure() -> None:
    """The exit command must stay inside the installer error block in cmd.exe."""
    script = (PROJECT_ROOT / "start-flowai.cmd").read_text(encoding="utf-8")
    after_install = script.split('"%FLOWAI_ROOT%install.ps1"', 1)[1]
    before_start = after_install.split('start ""', 1)[0]
    lines = [line.strip().lower() for line in before_start.splitlines() if line.strip()]
    assert lines[:5] == ["if errorlevel 1 (", "pause", "exit /b 1", ")", ")"]


def test_installer_checks_environment_and_package_installation() -> None:
    script = (PROJECT_ROOT / "install.ps1").read_text(encoding="utf-8")
    for command in ("python -m venv $venvPath", "-m pip install -e $flowaiRoot"):
        guard = script.split(command, 1)[1].lstrip().splitlines()[0]
        assert guard.startswith("if ($LASTEXITCODE -ne 0) { throw")


def test_installed_shortcut_uses_flowai_icon() -> None:
    text = (PROJECT_ROOT / "install.ps1").read_text(encoding="utf-8")
    assert "flowai.ui.branding" in text
    assert "$shortcut.IconLocation" in text


def test_no_new_console_is_spawned() -> None:
    text = (PROJECT_ROOT / "flowai" / "codex_adapter.py").read_text(
        encoding="utf-8"
    )
    assert "CREATE_NEW_CONSOLE" not in text
    assert "cmd.exe" not in text
