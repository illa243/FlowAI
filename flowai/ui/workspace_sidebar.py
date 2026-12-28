from __future__ import annotations

from collections.abc import Iterable

from PySide6.QtCore import QSize, Qt, QTimer, Signal
from PySide6.QtGui import QHideEvent, QKeyEvent, QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..workspaces import WorkspaceSession
from .icons import icon as load_icon
from .motion import SPINNER_INTERVAL_MS, SpinnerIcon, reduced_motion


class ResponsiveListWidget(QListWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._horizontal: bool | None = None
        self.setWrapping(False)
        self.setMovement(QListWidget.Movement.Static)

    @property
    def horizontal_layout(self) -> bool:
        return bool(self._horizontal)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._update_orientation()

    def _update_orientation(self) -> None:
        horizontal = self.viewport().width() > self.viewport().height()
        if horizontal == self._horizontal:
            return
        self._horizontal = horizontal
        self.setFlow(
            QListWidget.Flow.LeftToRight if horizontal else QListWidget.Flow.TopToBottom
        )
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
            if horizontal
            else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
            if horizontal
            else Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )


class WorkspaceListWidget(ResponsiveListWidget):
    rename_requested = Signal(str)
    viewport_changed = Signal()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self.viewport_changed.emit()

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        super().scrollContentsBy(dx, dy)
        self.viewport_changed.emit()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_F2 and self.currentItem() is not None:
            session_id = str(self.currentItem().data(Qt.ItemDataRole.UserRole))
            self.rename_requested.emit(session_id)
            event.accept()
            return
        super().keyPressEvent(event)


class WorkspaceCard(QFrame):
    def __init__(self, session: WorkspaceSession, *, selected: bool) -> None:
        super().__init__()
        self.setObjectName("workspaceCard")
        self.session = session
        self.selected = selected

        self.rail = QFrame()
        self.rail.setFixedWidth(4)
        self.rail.setObjectName("workspaceRail")

        self.name_label = QLabel()
        self.name_label.setObjectName("workspaceName")
        self.name_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.NoTextInteraction
        )
        self.status_text = QLabel()
        self.status_text.setObjectName("workspaceStatusText")

        labels = QVBoxLayout()
        labels.setContentsMargins(0, 3, 0, 3)
        labels.setSpacing(1)
        labels.addWidget(self.name_label)
        labels.addWidget(self.status_text)

        self.status_icon = SpinnerIcon()
        self.status_icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_icon.setFixedWidth(24)
        self.status_icon.setObjectName("workspaceStatus")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 4, 8, 4)
        layout.setSpacing(9)
        layout.addWidget(self.rail)
        layout.addLayout(labels, 1)
        layout.addWidget(self.status_icon)

        self.refresh()

    def refresh(self) -> None:
        rail_state = (
            "selected"
            if self.selected
            else "loaded"
            if self.session.is_loaded
            else "idle"
        )
        if self.property("selected") != self.selected:
            self.setProperty("selected", self.selected)
            self.style().unpolish(self)
            self.style().polish(self)
        if self.rail.property("state") != rail_state:
            self.rail.setProperty("state", rail_state)
            self.rail.style().unpolish(self.rail)
            self.rail.style().polish(self.rail)
        dirty = " *" if self.session.dirty else ""
        self.name_label.setText(f"{self.session.display_name}{dirty}")
        self.name_label.setToolTip(self.session.display_name)
        self.status_text.setText(self.session.status_text)
        self.setToolTip(
            f"{self.session.display_name}\n{self.session.path_text}\n{self.session.status_text}"
        )
        self._update_status_icon()

    def _update_status_icon(self) -> None:
        state = self.session.run_state
        if self.session.pending_intervention is not None and state in {
            "paused",
            "needs_attention",
        }:
            icon, tooltip, visual_state = (
                "Ⅱ",
                "Paused — waiting for your reply",
                "attention",
            )
        elif state == "running":
            icon, tooltip, visual_state = "◐", "Running", "running"
        elif state == "failed":
            icon, tooltip, visual_state = "✕", "Run error", "failed"
        elif state == "paused":
            icon, tooltip, visual_state = "Ⅱ", "Paused", "attention"
        elif self.session.unread_result:
            icon, tooltip, visual_state = "●", "Completed — new result available", "unread"
        else:
            icon, tooltip, visual_state = "", self.session.status_text, "idle"
        self.status_icon.setText(icon)
        self.status_icon.setToolTip(tooltip)
        if self.status_icon.property("state") != visual_state:
            self.status_icon.setProperty("state", visual_state)
            self.status_icon.style().unpolish(self.status_icon)
            self.status_icon.style().polish(self.status_icon)


class WorkspaceSidebar(QWidget):
    workspace_selected = Signal(str)
    add_requested = Signal()
    action_requested = Signal(str, str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._sessions: list[WorkspaceSession] = []
        self._selected_id: str | None = None
        self._cards: dict[str, WorkspaceCard] = {}
        self._rebuilding = False
        self._pending: tuple[list[WorkspaceSession], str | None] | None = None
        self._pending_refresh_scheduled = False
        self._running_items: list[tuple[QListWidgetItem, SpinnerIcon]] = []
        self._visible_spinners: list[SpinnerIcon] = []

        self.summary = QLabel("No active Flows")
        self.summary.setObjectName("mutedLabel")
        self.summary.hide()

        self.add_button = QPushButton(load_icon("plus"), "Add Flow")
        self.add_button.clicked.connect(self.add_requested)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search projects…")
        self.search.textChanged.connect(self._apply_filter)

        self.list_widget = WorkspaceListWidget()
        self.list_widget.setObjectName("workspaceList")
        self.list_widget.setSpacing(5)
        self.list_widget.setSelectionMode(QListWidget.SelectionMode.SingleSelection)
        self.list_widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list_widget.itemClicked.connect(self._item_clicked)
        self.list_widget.customContextMenuRequested.connect(self._open_context_menu)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(5)
        layout.addWidget(self.add_button)
        layout.addWidget(self.search)
        layout.addWidget(self.list_widget, 1)

        self.spinner_timer = QTimer(self)
        self.spinner_timer.setInterval(SPINNER_INTERVAL_MS)
        self.spinner_timer.timeout.connect(self._advance_spinner)
        self.list_widget.viewport_changed.connect(self.sync_motion)

    def set_sessions(
        self, sessions: Iterable[WorkspaceSession], selected_id: str | None
    ) -> None:
        """Sync the workspace list without recreating unchanged widgets.

        Rebuilding can dispatch pending events such as background run
        updates, which request another refresh. Remember only the latest
        state on reentry and handle it on the next event loop cycle.
        This keeps a synchronous refresh loop from blocking the UI.
        """
        self._pending = (list(sessions), selected_id)
        if self._rebuilding:
            return
        self._apply_pending_sessions()

    def _apply_pending_sessions(self) -> None:
        self._pending_refresh_scheduled = False
        if self._rebuilding or self._pending is None:
            return
        pending_sessions, pending_selected = self._pending
        self._pending = None
        self._rebuilding = True
        try:
            self._sync_sessions(pending_sessions, pending_selected)
        finally:
            self._rebuilding = False
        if self._pending is not None and not self._pending_refresh_scheduled:
            self._pending_refresh_scheduled = True
            QTimer.singleShot(0, self._apply_pending_sessions)

    def _sync_sessions(
        self, sessions: list[WorkspaceSession], selected_id: str | None
    ) -> None:
        current_ids = [
            str(self.list_widget.item(index).data(Qt.ItemDataRole.UserRole))
            for index in range(self.list_widget.count())
        ]
        new_ids = [session.id for session in sessions]
        if current_ids != new_ids or any(
            session_id not in self._cards for session_id in new_ids
        ):
            self._rebuild(sessions, selected_id)
            return

        self._sessions = sessions
        self._selected_id = selected_id
        blocked = self.list_widget.blockSignals(True)
        try:
            current: QListWidgetItem | None = None
            for index, session in enumerate(sessions):
                item = self.list_widget.item(index)
                card = self._cards[session.id]
                card.session = session
                card.selected = session.id == selected_id
                card.refresh()
                if card.selected:
                    current = item
            if current is not None:
                self.list_widget.setCurrentItem(current)
            else:
                self.list_widget.clearSelection()
        finally:
            self.list_widget.blockSignals(blocked)
        self._update_summary()
        self._apply_filter(self.search.text())

    def _rebuild(
        self, sessions: list[WorkspaceSession], selected_id: str | None
    ) -> None:
        self._sessions = sessions
        self._selected_id = selected_id
        self._cards.clear()
        self._running_items.clear()
        self._visible_spinners.clear()
        blocked = self.list_widget.blockSignals(True)
        try:
            self.list_widget.clear()
            current: QListWidgetItem | None = None
            for session in self._sessions:
                item = QListWidgetItem()
                item.setData(Qt.ItemDataRole.UserRole, session.id)
                item.setSizeHint(QSize(220, 62))
                card = WorkspaceCard(session, selected=session.id == selected_id)
                self.list_widget.addItem(item)
                self.list_widget.setItemWidget(item, card)
                self._cards[session.id] = card
                if session.id == selected_id:
                    current = item
            if current is not None:
                self.list_widget.setCurrentItem(current)
        finally:
            self.list_widget.blockSignals(blocked)
        self._update_summary()
        self._apply_filter(self.search.text())

    def _update_summary(self) -> None:
        running = sum(session.run_state == "running" for session in self._sessions)
        attention = sum(
            session.pending_intervention is not None
            and session.run_state in {"paused", "needs_attention"}
            for session in self._sessions
        )
        parts: list[str] = []
        if running:
            parts.append(f"Running: {running}")
        if attention:
            parts.append(f"Paused · Attention: {attention}")
        summary = " · ".join(parts) if parts else "No active Flows"
        self.summary.setText(summary)
        self.list_widget.setToolTip(summary)

    def _apply_filter(self, text: str) -> None:
        query = text.strip().casefold()
        self._running_items.clear()
        for index in range(self.list_widget.count()):
            item = self.list_widget.item(index)
            card = self._cards.get(str(item.data(Qt.ItemDataRole.UserRole)))
            visible = card is not None and (
                not query
                or query in card.session.display_name.casefold()
                or query in card.session.path_text.casefold()
            )
            if item.isHidden() == visible:
                item.setHidden(not visible)
            if visible and card.session.run_state == "running":
                self._running_items.append((item, card.status_icon))
        self.sync_motion()

    def _item_clicked(self, item: QListWidgetItem) -> None:
        self.workspace_selected.emit(str(item.data(Qt.ItemDataRole.UserRole)))

    def _open_context_menu(self, position: object) -> None:
        item = self.list_widget.itemAt(position)
        if item is None:
            return
        session_id = str(item.data(Qt.ItemDataRole.UserRole))
        menu = QMenu(self)
        actions = [
            ("Open", "open"),
            ("Rename", "rename"),
            ("Save", "save"),
            ("Save as…", "save_as"),
            ("Show in File Explorer", "reveal"),
            ("Unload from memory", "unload"),
            ("Remove from list", "remove"),
        ]
        for label, key in actions:
            action = menu.addAction(label)
            action.setData(key)
        chosen = menu.exec(self.list_widget.viewport().mapToGlobal(position))
        if chosen is not None:
            self.action_requested.emit(session_id, str(chosen.data()))

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.sync_motion()

    def hideEvent(self, event: QHideEvent) -> None:
        self.spinner_timer.stop()
        super().hideEvent(event)

    def sync_motion(self) -> None:
        # Recompute visibility when the user scrolls or the list changes.
        # A tick no longer scans every workspace or changes the text.
        self._visible_spinners.clear()
        if self._running_items and self.isVisible() and not self.window().isMinimized():
            viewport = self.list_widget.viewport().rect()
            animated = not reduced_motion(self)
            for item, icon in self._running_items:
                if icon.animated != animated:
                    icon.animated = animated
                    icon.update()
                if animated and self.list_widget.visualItemRect(item).intersects(
                    viewport
                ):
                    self._visible_spinners.append(icon)
        if self._visible_spinners:
            if not self.spinner_timer.isActive():
                self.spinner_timer.start()
        else:
            self.spinner_timer.stop()

    def _advance_spinner(self) -> None:
        for icon in self._visible_spinners:
            icon.update()
