from __future__ import annotations

import html
from collections import OrderedDict
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import (
    QColor,
    QHideEvent,
    QImage,
    QShowEvent,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
    QTextDocument,
)
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .design import COLORS, SPACE
from .motion import SPINNER_INTERVAL_MS, SpinnerIcon, reduced_motion
from .paths import IMAGE_SUFFIXES, open_file, path_menu

FILE_SCHEME = "flowai-file"
THUMBNAIL_HEIGHT = 120
ACTIVITY_INTERVAL_MS = 100
THUMBNAIL_CACHE_LIMIT = 64
# Distance from the end, in pixels, for the log to stay “pinned to the bottom”.
TAIL_SLACK_PX = 4


def _path_url(raw_path: str) -> QUrl:
    url = QUrl.fromLocalFile(str(Path(raw_path).resolve()))
    url.setScheme(FILE_SCHEME)
    return url


def load_thumbnail(path: Path) -> QImage | None:
    """Read and scale down a preview, the most expensive part of repainting."""
    image = QImage(str(path))
    if image.isNull():
        return None
    if image.height() > THUMBNAIL_HEIGHT:
        image = image.scaledToHeight(
            THUMBNAIL_HEIGHT, Qt.TransformationMode.SmoothTransformation
        )
    return image


class LogView(QTextBrowser):
    """Execution log where file paths are interactive links."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("logView")
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setReadOnly(True)
        self.document().setMaximumBlockCount(10_000)
        self.anchorClicked.connect(self._anchor_clicked)
        self._follow_tail = True
        self.verticalScrollBar().valueChanged.connect(self._scrolled)

    @staticmethod
    def _path_from(url: QUrl) -> str:
        if url.scheme() != FILE_SCHEME:
            return ""
        path = url.path()
        if len(path) >= 3 and path[0] == "/" and path[2] == ":":
            path = path[1:]
        return path

    def _anchor_clicked(self, url: QUrl) -> None:
        path = self._path_from(url)
        if path:
            open_file(path)

    def at_tail(self) -> bool:
        bar = self.verticalScrollBar()
        return bar.value() >= bar.maximum() - TAIL_SLACK_PX

    def scroll_to_tail(self) -> None:
        """Scroll to the very end of the document.

        ensureCursorVisible() stops once the cursor line fits inside the viewport.
        That leaves paragraph and document margins below it and used to
        clip the last preview at the bottom.
        """
        bar = self.verticalScrollBar()
        bar.setValue(bar.maximum())

    def _scrolled(self, _value: int) -> None:
        """Manual scrolling unpins the log. Scrolling to the bottom pins it again."""
        self._follow_tail = self.at_tail()

    def follow_tail(self) -> None:
        self._follow_tail = True
        self.scroll_to_tail()

    def append_html(self, markup: str) -> None:
        """Append a whole batch of markup in a single document edit."""
        # Check scroll position before inserting. Adding content moves the
        # scroll bar when maximumBlockCount trims the start of the log.
        following = self._follow_tail
        cursor = self.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if not self.document().isEmpty():
            # insertHtml merges the first block into the current line. Insert
            # a break so the batch does not run into the previous entry.
            cursor.insertBlock(QTextBlockFormat(), QTextCharFormat())
        cursor.insertHtml(markup)
        if following:
            self.scroll_to_tail()
        self._follow_tail = following

    def resizeEvent(self, event: Any) -> None:
        # Showing the activity row or resizing the dock reduces viewport height.
        # Keep the end of the log above the lower edge.
        super().resizeEvent(event)
        if self._follow_tail:
            self.scroll_to_tail()

    def contextMenuEvent(self, event: Any) -> None:
        anchor = self.anchorAt(event.pos())
        if anchor:
            path = self._path_from(QUrl(anchor))
            if path:
                path_menu(path, self).exec(event.globalPos())
                return
        super().contextMenuEvent(event)


class LogPanel(QWidget):
    """Execution history with a throttled live activity line."""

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

        self.activity_label.setIndent(22)
        self.activity_label.setMinimumHeight(18 + 2 * SPACE["sm"] + 2)
        self._activity_icon = SpinnerIcon(self.activity_label)
        self._activity_icon.setObjectName("activitySpinner")
        self._activity_icon.setFixedSize(18, 18)
        self._activity_icon.setProperty("state", "running")
        icon_layout = QHBoxLayout(self.activity_label)
        icon_layout.setContentsMargins(0, 0, 0, 0)
        icon_layout.addWidget(self._activity_icon, 0, Qt.AlignmentFlag.AlignLeft)
        self._spinner_timer = QTimer(self)
        self._spinner_timer.setInterval(SPINNER_INTERVAL_MS)
        self._spinner_timer.timeout.connect(self._activity_icon.update)

        self._pending_entries: list[dict[str, Any]] = []
        self._thumbnails: OrderedDict[tuple[str, int, int], QImage] = OrderedDict()
        self._pending_activity: tuple[str, str] | None = None
        self._activity_timer = QTimer(self)
        self._activity_timer.setSingleShot(True)
        self._activity_timer.setInterval(ACTIVITY_INTERVAL_MS)
        self._activity_timer.timeout.connect(self.flush_log)
        self._activity_timer.timeout.connect(self.flush_activity)

    def sync_motion(self) -> None:
        animate = (
            self.isVisible()
            and not self.activity_label.isHidden()
            and not self.window().isMinimized()
            and not reduced_motion(self)
        )
        if animate != self._activity_icon.animated:
            self._activity_icon.animated = animate
            self._activity_icon.update()
        if animate and not self._spinner_timer.isActive():
            self._spinner_timer.start()
        elif not animate:
            self._spinner_timer.stop()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self.sync_motion()

    def hideEvent(self, event: QHideEvent) -> None:
        self._spinner_timer.stop()
        super().hideEvent(event)

    def _schedule_flush(self) -> None:
        # Avoid restarting the timer for every event in a long stream.
        if not self._activity_timer.isActive():
            self._activity_timer.start()

    def set_activity(self, text: str, color: str) -> None:
        """Queue activity; UI updates are limited to ten per second."""
        if self._pending_activity is None:
            self._schedule_flush()
        self._pending_activity = (text, color)

    def flush_activity(self) -> None:
        if self._pending_activity is None:
            return
        text, color = self._pending_activity
        self._pending_activity = None
        if not self._pending_entries:
            self._activity_timer.stop()
        if not text:
            self.activity_label.hide()
            self.sync_motion()
            return
        self.activity_label.setText(text)
        tint = QColor(color or COLORS["text_muted"])
        if not tint.isValid():
            tint = QColor(COLORS["text_muted"])
        if tint.lightnessF() < 0.72:
            tint.setHslF(tint.hslHueF(), tint.hslSaturationF(), 0.72)
        style = f"color: {tint.name()};"
        if style != self.activity_label.styleSheet():
            self.activity_label.setStyleSheet(style)
        self.activity_label.show()
        self.sync_motion()

    def clear(self) -> None:
        self._pending_entries.clear()
        if self._pending_activity is None:
            self._activity_timer.stop()
        self.view.clear()
        self.view.follow_tail()

    def render_entries(self, entries: list[dict[str, Any]]) -> None:
        """Rebuild the log only when switching workspaces."""
        self._pending_activity = None
        self._activity_timer.stop()
        self.activity_label.hide()
        self.sync_motion()
        self._pending_entries = list(entries)
        self.view.clear()
        # Open the new workspace at its latest entry, even if the user
        # had scrolled up in the previous workspace.
        self.view.follow_tail()
        self.flush_log()

    def append_entry(self, entry: dict[str, Any]) -> None:
        """Queue an entry for the next flush_log."""
        self._pending_entries.append(entry)
        if len(self._pending_entries) == 1:
            self._schedule_flush()

    def flush_log(self) -> None:
        """Write the entire queue to the document in one operation."""
        if not self._pending_entries:
            return
        entries = self._pending_entries
        self._pending_entries = []
        if self._pending_activity is None:
            self._activity_timer.stop()
        chunks: list[str] = []
        for entry in entries:
            chunks.append(self._entry_html(entry))
            file_paths = [str(item) for item in entry.get("file_paths", []) if item]
            image_paths = [str(item) for item in entry.get("image_paths", []) if item]
            for raw_path in dict.fromkeys([*file_paths, *image_paths]):
                chunks.append(self._thumbnail_html(raw_path))
        self.view.append_html("".join(chunks))

    def _entry_html(self, entry: dict[str, Any]) -> str:
        color = str(entry.get("color") or COLORS["text_muted"])
        timestamp = html.escape(str(entry.get("timestamp", "")))
        text = str(entry.get("text", ""))
        file_paths = [str(item) for item in entry.get("file_paths", []) if item]
        body = self._linkify(html.escape(text), file_paths)
        return (
            f'<div style="color:{color}; margin:2px 0;">'
            f'<span style="color:{COLORS["text_dim"]};">[{timestamp}]</span> '
            f"{body}</div>"
        )

    @staticmethod
    def _linkify(escaped_text: str, file_paths: list[str]) -> str:
        for raw_path in sorted(file_paths, key=len, reverse=True):
            needle = html.escape(raw_path)
            if needle not in escaped_text:
                continue
            href = html.escape(_path_url(raw_path).toString(), quote=True)
            anchor = (
                f'<a href="{href}" '
                f'style="color:{COLORS["focus"]}; text-decoration:underline;">'
                f"{html.escape(Path(raw_path).name)}</a>"
            )
            escaped_text = escaped_text.replace(needle, anchor)
        return escaped_text.replace("\n", "<br/>")

    def _thumbnail_html(self, raw_path: str) -> str:
        image = self._thumbnail(raw_path)
        if image is None:
            return ""
        url = _path_url(raw_path)
        self.view.document().addResource(
            QTextDocument.ResourceType.ImageResource, url, image
        )
        href = html.escape(url.toString(), quote=True)
        return (
            f'<div style="margin:4px 0 8px 0;"><a href="{href}">'
            f'<img src="{href}"/></a></div>'
        )

    def _thumbnail(self, raw_path: str) -> QImage | None:
        """Cache the preview by path, modification time and size for a single disk read."""
        path = Path(raw_path)
        if path.suffix.casefold() not in IMAGE_SUFFIXES:
            return None
        try:
            stat = path.stat()
        except OSError:
            return None
        key = (str(path), stat.st_mtime_ns, stat.st_size)
        cached = self._thumbnails.get(key)
        if cached is not None:
            self._thumbnails.move_to_end(key)
            return cached
        image = load_thumbnail(path)
        if image is None:
            return None
        self._thumbnails[key] = image
        while len(self._thumbnails) > THUMBNAIL_CACHE_LIMIT:
            self._thumbnails.popitem(last=False)
        return image
