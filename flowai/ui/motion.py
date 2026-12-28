from __future__ import annotations

import math
import time

from PySide6.QtCore import (
    QEasingCurve,
    QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
    QRectF,
    Qt,
)
from PySide6.QtGui import QColor, QHideEvent, QPainter, QPaintEvent, QPen, QShowEvent
from PySide6.QtWidgets import QApplication, QDialog, QLabel, QWidget

from .design import DURATION
from .platform import apply_dark_titlebar

PULSE_PERIOD = 1.6
RISE_PIXELS = 6
SPINNER_INTERVAL_MS = 33


def reduced_motion(widget: QWidget) -> bool:
    """Dialogs and floating docks inherit the motion setting of their FlowAI window."""
    window = widget.window()
    while True:
        value = window.property("reducedMotion")
        parent = window.parentWidget()
        if value is not None or parent is None:
            return bool(value)
        window = parent.window()


def pulse(moment: float | None = None) -> float:
    """Smooth wave from 0 to 1 with a 1.6-second period."""
    value = time.monotonic() if moment is None else moment
    return (math.sin(value * math.tau / PULSE_PERIOD) + 1.0) / 2.0


def draw_spinner(painter: QPainter, rect: QRectF, color: QColor, moment: float) -> None:
    # Qt accepts angles as int32 in sixteenths of a degree. Wrap before
    # rounding, including on systems with many days of uptime.
    phase = (moment % 1.15) / 1.15
    angle = round((90 - phase * 360) * 16)
    track = QColor(color)
    track.setAlpha(50)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.setPen(QPen(track, 2))
    painter.drawEllipse(rect)
    pen = QPen(color, 2.1)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    painter.setPen(pen)
    painter.drawArc(rect, angle, 238 * 16)


class SpinnerIcon(QLabel):
    """Repaint only the icon. Keep the row text and dimensions stable."""

    animated = False

    def paintEvent(self, event: QPaintEvent) -> None:
        if self.property("state") != "running":
            super().paintEvent(event)
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF((self.width() - 13) / 2, (self.height() - 13) / 2, 13, 13)
        draw_spinner(
            painter, rect, QColor("#60A5FA"), time.monotonic() if self.animated else 0.0
        )
        painter.end()


def fade_in(widget: QWidget, duration: int | None = None) -> QParallelAnimationGroup:
    """Short entrance transition without rendering every child widget again."""
    span = DURATION["base"] if duration is None else duration
    group = QParallelAnimationGroup(widget)
    if span <= 0 or reduced_motion(widget):
        return group
    if widget.isWindow() and QApplication.platformName() in {"windows", "cocoa", "xcb"}:
        opacity = QPropertyAnimation(widget, b"windowOpacity")
        opacity.setDuration(min(span, DURATION["fast"]))
        opacity.setStartValue(widget.windowOpacity() * 0.78)
        opacity.setEndValue(widget.windowOpacity())
        opacity.setEasingCurve(QEasingCurve.Type.OutCubic)
        group.addAnimation(opacity)
    if not widget.isMaximized() and not widget.isFullScreen():
        end = widget.pos()
        start = QPoint(end.x(), end.y() + RISE_PIXELS)
        move = QPropertyAnimation(widget, b"pos")
        move.setDuration(span)
        move.setStartValue(start)
        move.setEndValue(end)
        move.setEasingCurve(QEasingCurve.Type.OutCubic)
        group.addAnimation(move)
    if group.animationCount():
        group.start()
    return group


class AnimatedDialog(QDialog):
    """Dialog with a dark native title bar and a smooth entrance."""

    def showEvent(self, event: QShowEvent) -> None:
        apply_dark_titlebar(self)
        super().showEvent(event)
        if not getattr(self, "_appeared", False):
            self._appeared = True
            self._appear_animation = fade_in(self)

    def hideEvent(self, event: QHideEvent) -> None:
        group = getattr(self, "_appear_animation", None)
        if group is not None and group.state() != group.State.Stopped:
            group.setCurrentTime(group.duration())
        super().hideEvent(event)
