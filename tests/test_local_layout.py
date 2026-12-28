"""FlowAI QMainWindow regressions. Run the tests under Qt offscreen."""
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings, Qt, qInstallMessageHandler
from PySide6.QtWidgets import QApplication, QToolBar

from flowai.ui.main_window import MainWindow


@pytest.mark.parametrize("legacy", [False, True], ids=["new", "previous"])
@pytest.mark.parametrize("hidden", [False, True], ids=["shown", "hidden"])
def test_toolbar_round_trip_and_migration(tmp_path: Path, hidden: bool, legacy: bool):
    app = QApplication.instance() or QApplication([])
    ini = tmp_path / "test-layout.ini"
    settings = QSettings(str(ini), QSettings.Format.IniFormat)
    area = Qt.DockWidgetArea.BottomDockWidgetArea

    def window(restore=True):
        win = MainWindow(
            check_account_on_start=False, restore_workspaces=False,
            restore_layout=restore, settings=settings,
        )
        win.show()
        app.processEvents()
        return win

    first = window(restore=False)
    first.addDockWidget(area, first.inspector_dock)
    first.main_toolbar.setVisible(not hidden)
    if legacy:
        first.main_toolbar.setObjectName("")
        settings.setValue("window_state", first.saveState())
        settings.setValue("window_geometry", first.saveGeometry())
        settings.sync()
        assert first.close()

    warnings = []
    old = qInstallMessageHandler(lambda _kind, _ctx, text: warnings.append(text))
    try:
        if not legacy:
            first.persist_layout = True
            first._persist_layout()
            assert first.close()
        for _ in range(2):
            restored = window()
            try:
                assert restored.main_toolbar.isHidden() == hidden
                assert restored.dockWidgetArea(restored.inspector_dock) == area
                bars = restored.findChildren(QToolBar)
                names = [bar.objectName() for bar in bars]
                assert all(names) and len(set(names)) == len(names)
                restored._persist_layout()
            finally:
                assert restored.close()
                app.processEvents()
    finally:
        qInstallMessageHandler(old)
    assert not [w for w in warnings if "saveState()" in w or "restoreState()" in w]
