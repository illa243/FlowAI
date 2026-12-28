from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QEvent,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
)
from PySide6.QtGui import (
    QAction,
    QColor,
    QEnterEvent,
    QFont,
    QFontMetrics,
    QHideEvent,
    QPainter,
    QPaintEvent,
    QPen,
)
from PySide6.QtWidgets import QSizePolicy, QToolButton, QWidget

from .design import COLORS, CONTROL_HEIGHT, DURATION, RADII, SPACE
from .icons import icon as load_icon
from .motion import reduced_motion

VARIANTS: dict[str, dict[str, str]] = {
    "primary": {"bg": COLORS["accent"], "hover": COLORS["accent_hover"], "text": COLORS["accent_text"], "border": COLORS["accent_hover"]},
    "secondary": {"bg": COLORS["surface_raised"], "hover": COLORS["border_strong"], "text": COLORS["text"], "border": COLORS["border"]},
    "ghost": {"bg": "transparent", "hover": COLORS["surface_raised"], "text": COLORS["text_muted"], "border": "transparent"},
    "success": {"bg": COLORS["success"], "hover": "#16A34A", "text": "#04140A", "border": COLORS["success"]},
    "danger": {"bg": COLORS["danger"], "hover": "#DC2626", "text": "#FFFFFF", "border": COLORS["danger"]},
}


def _blend(start: str | QColor, end: str | QColor, amount: float) -> QColor:
    first = QColor(start)
    if amount >= 1 or not first.isValid():
        return QColor(end)
    if amount <= 0:
        return first
    second = QColor(end)
    ratio = amount
    return QColor(
        round(first.red() + (second.red() - first.red()) * ratio),
        round(first.green() + (second.green() - first.green()) * ratio),
        round(first.blue() + (second.blue() - first.blue()) * ratio),
        round(first.alpha() + (second.alpha() - first.alpha()) * ratio),
    )


@lru_cache(maxsize=64)
def _custom_palette(color: str) -> dict[str, str]:
    return {
        "bg": color,
        "hover": _blend(color, "#FFFFFF", 0.14).name(),
        "text": "#FFFFFF",
        "border": _blend(color, "#FFFFFF", 0.20).name(),
    }


class AnimatedButton(QToolButton):
    """Button with smooth hover and press transitions beyond Qt style sheet support."""

    def __init__(
        self,
        text: str = "",
        variant: str = "secondary",
        icon_name: str = "",
        color: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.variant = variant if variant in VARIANTS else "secondary"
        self.button_color = color if QColor(color).isValid() else ""
        self._hover = 0.0
        self._press = 0.0
        self._button_text = text
        self._icon_name = icon_name
        self.setText(text)
        self.setToolButtonStyle(
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon
            if text
            else Qt.ToolButtonStyle.ToolButtonIconOnly
        )
        self.setMinimumHeight(CONTROL_HEIGHT)
        self.setIconSize(QSize(16, 16))
        self.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAutoRaise(True)
        self._apply_icon()
        self.setMinimumWidth(self.minimumSizeHint().width())

        self._hover_animation = QPropertyAnimation(self, b"hover_progress", self)
        self._hover_animation.setDuration(DURATION["fast"])
        self._hover_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._press_animation = QPropertyAnimation(self, b"press_progress", self)
        self._press_animation.setDuration(DURATION["fast"])
        self._press_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.pressed.connect(self._press_started)
        self.released.connect(self._press_ended)
        self._press_animation.finished.connect(self._finish_click)

    def setDefaultAction(self, action: QAction) -> None:
        # Qt recopies the icon and text on every ActionChanged.
        # Keep the full menu caption and use a shorter toolbar label with an SVG.
        if self._icon_name and not self.icon().isNull():
            if action.icon().isNull():
                action.setIconVisibleInMenu(False)
            action.setIcon(self.icon())
            action.setIconText(self._button_text)
        super().setDefaultAction(action)
        self.setText(self._button_text)
        self._apply_icon()
        self.setMinimumWidth(self.minimumSizeHint().width())

    def _button_palette(self) -> dict[str, str]:
        if not self.button_color:
            return VARIANTS[self.variant]
        return _custom_palette(self.button_color)

    def _apply_icon(self) -> None:
        if self._icon_name:
            self.setIcon(load_icon(self._icon_name, self._button_palette()["text"]))

    def _content_font(self) -> QFont:
        font = QFont(self.font())
        font.setPixelSize(13)
        font.setWeight(QFont.Weight.DemiBold)
        return font

    def sizeHint(self) -> QSize:
        base = super().sizeHint()
        width = SPACE["md"] * 2
        if not self.icon().isNull():
            width += self.iconSize().width()
        if self._button_text:
            if not self.icon().isNull():
                width += SPACE["sm"]
            width += QFontMetrics(self._content_font()).horizontalAdvance(
                self._button_text
            )
        return QSize(max(base.width(), width), max(base.height(), CONTROL_HEIGHT))

    def minimumSizeHint(self) -> QSize:
        return self.sizeHint()

    def get_hover_progress(self) -> float:
        return self._hover

    def set_hover_progress(self, value: float) -> None:
        if self._hover == value:
            return
        self._hover = float(value)
        self.update()

    hover_progress = Property(float, get_hover_progress, set_hover_progress)

    def get_press_progress(self) -> float:
        return self._press

    def set_press_progress(self, value: float) -> None:
        if self._press == value:
            return
        self._press = float(value)
        self.update()

    press_progress = Property(float, get_press_progress, set_press_progress)

    def _animate(self, animation: QPropertyAnimation, target: float) -> None:
        if not self.isEnabled():
            return
        hover = animation is self._hover_animation
        current = self._hover if hover else self._press
        if (
            animation.state() == animation.State.Running
            and animation.endValue() == target
        ):
            return
        animation.stop()
        if reduced_motion(self):
            if hover:
                self.set_hover_progress(target)
            else:
                self.set_press_progress(target)
            return
        if current == target:
            return
        span = DURATION["fast"] if hover or not target else 72
        animation.setDuration(max(40, round(span * abs(target - current))))
        animation.setStartValue(current)
        animation.setEndValue(target)
        animation.start()

    def enterEvent(self, event: QEnterEvent) -> None:
        self._animate(self._hover_animation, 1.0)
        super().enterEvent(event)

    def leaveEvent(self, event: QEvent) -> None:
        self._animate(self._hover_animation, 0.0)
        super().leaveEvent(event)

    def _press_started(self) -> None:
        self._animate(self._press_animation, 1.0)

    def _press_ended(self) -> None:
        # Give feedback even for clicks that last less than one frame.
        if (
            self._press < 0.4
            and self._press_animation.state() == QPropertyAnimation.State.Running
        ):
            return
        self._animate(self._press_animation, 0.0)

    def _finish_click(self) -> None:
        if self._press and not self.isDown():
            self._animate(self._press_animation, 0.0)

    def _reset_motion(self) -> None:
        self._hover_animation.stop()
        self._press_animation.stop()
        self.set_hover_progress(0.0)
        self.set_press_progress(0.0)

    def hideEvent(self, event: QHideEvent) -> None:
        self._reset_motion()
        super().hideEvent(event)

    def changeEvent(self, event: QEvent) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.EnabledChange:
            if not self.isEnabled():
                self._reset_motion()
            elif self.underMouse():
                self._animate(self._hover_animation, 1.0)

    def paintEvent(self, event: QPaintEvent) -> None:
        palette = self._button_palette()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)

        if self.isEnabled():
            background = _blend(palette["bg"], palette["hover"], self._hover)
            if self._press:
                background = _blend(
                    background, COLORS["surface_sunken"], self._press * 0.32
                )
            text_color = QColor(palette["text"])
            border_color = _blend(
                palette["border"], COLORS["focus"], self._hover * 0.42
            )
        else:
            background = QColor(COLORS["surface"])
            text_color = QColor(COLORS["text_dim"])
            border_color = QColor(COLORS["border"])

        painter.setBrush(background)
        painter.setPen(border_color)
        painter.drawRoundedRect(rect, RADII["sm"], RADII["sm"])
        if self.hasFocus() and self.window().testAttribute(
            Qt.WidgetAttribute.WA_KeyboardFocusChange
        ):
            painter.setPen(QPen(QColor(COLORS["text"]), 1.5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(rect.adjusted(2, 2, -2, -2), 6, 6)
        if self._press:
            painter.translate(0, self._press)
        content = self.rect().adjusted(SPACE["md"], 0, -SPACE["md"], 0)
        if not self.icon().isNull():
            size = self.iconSize()
            icon_rect = QRect(0, 0, size.width(), size.height())
            icon_rect.moveLeft(content.left())
            icon_rect.moveTop(content.center().y() - size.height() // 2)
            icon = self.icon()
            if self._icon_name and not self.isEnabled():
                icon = load_icon(self._icon_name, COLORS["text_dim"])
            icon.paint(painter, icon_rect)
            content.setLeft(icon_rect.right() + SPACE["sm"])

        if self.text():
            painter.setFont(self._content_font())
            painter.setPen(text_color)
            alignment = Qt.AlignmentFlag.AlignCenter
            if not self.icon().isNull():
                alignment = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft
            painter.drawText(content, alignment, self.text())
        painter.end()
