from __future__ import annotations

import math
import time
from functools import lru_cache
from typing import Any

from PySide6.QtCore import (
    QEasingCurve,
    QPoint,
    QPointF,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QColor,
    QHideEvent,
    QImage,
    QKeyEvent,
    QPainter,
    QPainterPath,
    QPainterPathStroker,
    QPaintEvent,
    QPen,
    QPolygonF,
    QResizeEvent,
    QShowEvent,
    QWheelEvent,
)
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsEffect,
    QGraphicsItem,
    QGraphicsObject,
    QGraphicsPathItem,
    QGraphicsScene,
    QGraphicsSceneMouseEvent,
    QGraphicsSimpleTextItem,
    QGraphicsView,
)

from ..models import (
    DEFAULT_NODE_HEIGHT,
    DEFAULT_NODE_WIDTH,
    DEFAULT_PORT,
    NODE_COLORS,
    SIDECAR_KINDS,
    TERMINAL_KINDS,
    FlowEdge,
    FlowNode,
    Workflow,
    managed_task_title,
    normalize_managed_tasks,
)
from .design import COLORS, DURATION, RADII, SHADOW_ALPHA, SHADOW_BLUR
from .motion import draw_spinner, pulse

NODE_WIDTH = DEFAULT_NODE_WIDTH
NODE_HEIGHT = DEFAULT_NODE_HEIGHT
MIN_NODE_WIDTH = 180.0
MIN_NODE_HEIGHT = 130.0
RESIZE_MARGIN = 9.0
DEFAULT_CANVAS = QRectF(-5000, -5000, 10000, 10000)

PORT_COLORS = {
    DEFAULT_PORT: "#A78BFA",
    "true": "#22C55E",
    "false": "#EF4444",
    "exhausted": "#EAB308",
    "next": "#3B82F6",
    "done": "#22C55E",
}


def _connection_path(
    start: QPointF, end: QPointF, control_points: list[QPointF] | None = None
) -> QPainterPath:
    if control_points:
        anchors = [start, *control_points, end]
        path = QPainterPath(start)
        for index in range(len(anchors) - 1):
            previous = anchors[index - 1] if index > 0 else anchors[index]
            current = anchors[index]
            following = anchors[index + 1]
            after = (
                anchors[index + 2] if index + 2 < len(anchors) else anchors[index + 1]
            )
            first_control = QPointF(
                current.x() + (following.x() - previous.x()) / 6.0,
                current.y() + (following.y() - previous.y()) / 6.0,
            )
            second_control = QPointF(
                following.x() - (after.x() - current.x()) / 6.0,
                following.y() - (after.y() - current.y()) / 6.0,
            )
            path.cubicTo(first_control, second_control, following)
        return path

    distance = max(70.0, abs(end.x() - start.x()) * 0.5)
    path = QPainterPath(start)
    path.cubicTo(
        QPointF(start.x() + distance, start.y()),
        QPointF(end.x() - distance, end.y()),
        end,
    )
    return path


def _nearest_path_percent(path: QPainterPath, position: QPointF) -> float:
    samples = max(80, min(400, round(path.length() / 5.0)))
    best_percent = 0.0
    best_distance = math.inf
    for index in range(samples + 1):
        percent = index / samples
        point = path.pointAtPercent(percent)
        distance = (point.x() - position.x()) ** 2 + (point.y() - position.y()) ** 2
        if distance < best_distance:
            best_distance = distance
            best_percent = percent
    step = 1.0 / samples
    for _ in range(4):
        candidates = (
            max(0.0, best_percent - step),
            best_percent,
            min(1.0, best_percent + step),
        )
        best_percent = min(
            candidates,
            key=lambda percent: (
                (path.pointAtPercent(percent).x() - position.x()) ** 2
                + (path.pointAtPercent(percent).y() - position.y()) ** 2
            ),
        )
        step /= 2.0
    return best_percent


class PortItem(QGraphicsObject):
    def __init__(
        self,
        node_item: NodeItem,
        port_type: str,
        name: str = DEFAULT_PORT,
        label: str = "",
    ) -> None:
        super().__init__(node_item)
        self.port_type = port_type
        self.name = name
        self.label = label
        # Keep the circle and label stationary while the edge dashes move.
        self.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)
        self.setAcceptHoverEvents(True)
        self._hovered = False
        self._connection_target = False
        self._press_scene_pos: QPointF | None = None
        self._dragging_connection = False
        self.setCursor(Qt.CursorShape.CrossCursor)

    @property
    def node_item(self) -> NodeItem:
        return self.parentItem()

    def boundingRect(self) -> QRectF:
        if self.label:
            return QRectF(-8, -12, 74, 24)
        return QRectF(-11, -11, 22, 22)

    def paint(self, painter: QPainter, option: Any, widget: Any = None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.port_type == "output":
            color = QColor(PORT_COLORS.get(self.name, PORT_COLORS[DEFAULT_PORT]))
        else:
            color = QColor("#60A5FA")
        if self._connection_target:
            glow = QColor(color)
            glow.setAlpha(120)
            painter.setPen(QPen(glow, 5))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawEllipse(QRectF(-8, -8, 16, 16))
        painter.setPen(
            QPen(QColor("#FFFFFF"), 2.5)
            if self._connection_target
            else QPen(QColor("#E5E7EB"), 1.5)
        )
        painter.setBrush(
            color.lighter(175)
            if self._connection_target
            else color.lighter(130)
            if self._hovered
            else color
        )
        painter.drawEllipse(QRectF(-6, -6, 12, 12))
        if self.label:
            painter.setPen(color.lighter(115))
            font = painter.font()
            font.setPointSize(7)
            font.setBold(True)
            painter.setFont(font)
            painter.drawText(
                QRectF(10, -10, 62, 20),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                self.label,
            )

    def set_label(self, label: str) -> None:
        if label != self.label:
            self.prepareGeometryChange()
            self.label = label
            self.update()

    def set_connection_target(self, active: bool) -> None:
        if self._connection_target != active:
            self._connection_target = active
            self.update()

    def hoverEnterEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        self._hovered = True
        self.update()
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        self._hovered = False
        self.update()
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        scene = self.scene()
        if (
            isinstance(scene, FlowScene)
            and event.button() == Qt.MouseButton.LeftButton
            and self.port_type == "output"
        ):
            self._press_scene_pos = event.scenePos()
            self._dragging_connection = False
            scene.begin_connection_drag(self)
            event.accept()
            return
        if isinstance(scene, FlowScene) and event.button() == Qt.MouseButton.LeftButton:
            scene.port_clicked(self)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        scene = self.scene()
        if isinstance(scene, FlowScene) and self._press_scene_pos is not None:
            position = event.scenePos()
            delta = position - self._press_scene_pos
            if math.hypot(delta.x(), delta.y()) >= 4.0:
                self._dragging_connection = True
            scene.update_connection_drag(position)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        scene = self.scene()
        if (
            isinstance(scene, FlowScene)
            and event.button() == Qt.MouseButton.LeftButton
            and self._press_scene_pos is not None
        ):
            if self._dragging_connection:
                scene.finish_connection_drag(event.scenePos())
            else:
                scene.cancel_connection_preview()
                scene.port_clicked(self)
            self._press_scene_pos = None
            self._dragging_connection = False
            event.accept()
            return
        super().mouseReleaseEvent(event)


class NodeShadow(QGraphicsEffect):
    """Reuse one soft mask for all node sizes to keep text and ports sharp."""

    PAD = SHADOW_BLUR // 2
    CORNER = PAD + RADII["md"]

    @classmethod
    @lru_cache(maxsize=1)
    def _mask(cls) -> QImage:
        size = 2 * cls.CORNER + 1
        image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        for inset in range(cls.PAD):
            alpha = round(SHADOW_ALPHA * (inset + 1) / cls.PAD**2)
            painter.setBrush(QColor(0, 0, 0, alpha))
            radius = cls.CORNER - inset
            painter.drawRoundedRect(
                QRectF(inset, inset, size - 2 * inset, size - 2 * inset), radius, radius
            )
        painter.end()
        return image

    @classmethod
    @lru_cache(maxsize=64)
    def _slices(cls, width: float, height: float) -> list[tuple[QRectF, QRectF]]:
        # Stretch only straight sections. Skip the center behind the opaque node.
        c, p = cls.CORNER, cls.PAD
        src = ((0, c), (c, 1), (c + 1, c))

        def axis(span: float) -> tuple:
            return ((-p, c), (c - p, span + 2 * (p - c)), (span + p - c, c))

        return [
            (QRectF(x, y + 6, w, h), QRectF(src[i][0], src[j][0], src[i][1], src[j][1]))
            for i, (x, w) in enumerate(axis(width))
            for j, (y, h) in enumerate(axis(height))
            if i != 1 or j != 1
        ]

    def boundingRectFor(self, rect: QRectF) -> QRectF:
        return rect.adjusted(-self.PAD, -self.PAD, self.PAD, self.PAD + 6)

    def draw(self, painter: QPainter) -> None:
        rect = self.parent().boundingRect()
        mask = self._mask()
        for target, source in self._slices(rect.width(), rect.height()):
            painter.drawImage(target, mask, source)
        self.drawSource(painter)


class NodeMotionLayer(QGraphicsItem):
    """Uncached details above static node content and below the ports."""

    def __init__(self, node: NodeItem) -> None:
        super().__init__(node)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.setZValue(-0.5)

    def boundingRect(self) -> QRectF:
        return self.parentItem().boundingRect()

    def paint(self, painter: QPainter, option: Any, widget: Any = None) -> None:
        self.parentItem().paint_motion(painter)


class NodeItem(QGraphicsObject):
    def __init__(self, model: FlowNode) -> None:
        super().__init__()
        self.model = model
        self.edges: list[EdgeItem] = []
        self.status = "idle"
        self.duration_seconds = 0.0
        self.duration_history: list[float] = []
        self.running_started_at: float | None = None
        self.stage_current = 0
        self.stage_total = 0
        self.stage_name = ""
        self._stage_from = 0.0
        self._stage_changed_at = 0.0
        self._motion_layer: NodeMotionLayer | None = None
        self._layer_active = False
        self._running_rows: list[int] = []
        self.attention = False
        self.task_states = self._configured_task_states()
        self.port_counts: dict[str, int] = {}
        self.node_width = max(MIN_NODE_WIDTH, float(model.width))
        self.node_height = max(self._minimum_height(), float(model.height))
        self.model.width = round(self.node_width, 2)
        self.model.height = round(self.node_height, 2)
        self._resize_mode: str | None = None
        self._resize_start_scene_pos = QPointF()
        self._resize_start_size = QPointF()
        self._resize_changed = False
        self._move_changed = False
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
        )
        self.setAcceptHoverEvents(True)
        self.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)
        self.setPos(model.x, model.y)
        self._last_position = self.pos()
        self.xChanged.connect(self._position_changed)
        self.yChanged.connect(self._position_changed)
        self.setGraphicsEffect(NodeShadow(self))

        self.input_port: PortItem | None = None
        self.input_ports: dict[str, PortItem] = {}
        self.output_ports: dict[str, PortItem] = {}
        if model.kind in SIDECAR_KINDS:
            return

        self.input_port = PortItem(self, "input")
        self.input_ports = {"in": self.input_port}
        if model.kind in TERMINAL_KINDS:
            self.output_ports = {}
        elif model.kind == "result":
            true_port = PortItem(self, "output", "true", "TRUE 0/1")
            false_port = PortItem(self, "output", "false", "FALSE 0/3")
            exhausted_port = PortItem(self, "output", "exhausted", "EXHAUSTED 2")
            self.output_ports = {
                "true": true_port,
                "false": false_port,
                "exhausted": exhausted_port,
            }
            self.refresh_port_labels()
        elif model.kind == "tasks_manager":
            next_port = PortItem(self, "output", "next", "NEXT")
            done_port = PortItem(self, "output", "done", "DONE")
            self.output_ports = {"next": next_port, "done": done_port}
        else:
            port = PortItem(self, "output", DEFAULT_PORT)
            self.output_ports = {DEFAULT_PORT: port}
        self._layout_ports()

    def _configured_task_states(self) -> list[dict[str, Any]]:
        if self.model.kind != "tasks_manager":
            return []
        return [
            {
                "id": str(task["id"]),
                "title": managed_task_title(task, index),
                "status": "pending",
                "seconds": 0.0,
            }
            for index, task in enumerate(
                normalize_managed_tasks(self.model.config.get("tasks"))
            )
        ]

    def _minimum_height(self) -> float:
        if self.model.kind == "result":
            return 170.0
        if self.model.kind != "tasks_manager":
            return MIN_NODE_HEIGHT
        return max(150.0, 86.0 + len(self.task_states) * 22.0)

    def refresh_task_config(self) -> None:
        if self.model.kind != "tasks_manager":
            return
        states_by_id = {str(item.get("id")): item for item in self.task_states}
        configured = self._configured_task_states()
        for item in configured:
            previous = states_by_id.get(item["id"])
            if previous is not None:
                item["status"] = str(previous.get("status", "pending"))
                item["seconds"] = float(previous.get("seconds", 0.0) or 0.0)
        self.task_states = configured
        self._index_running_rows()
        self.resize_to(
            self.node_width,
            max(self.node_height, self._minimum_height()),
            notify=False,
        )
        self.update()

    def resize_to(self, width: float, height: float, *, notify: bool = True) -> bool:
        """Resize this node, persist the dimensions, and keep its edges attached."""
        new_width = max(MIN_NODE_WIDTH, float(width))
        new_height = max(self._minimum_height(), float(height))
        if math.isclose(new_width, self.node_width, abs_tol=0.01) and math.isclose(
            new_height, self.node_height, abs_tol=0.01
        ):
            return False
        if self._motion_layer is not None:
            self._motion_layer.prepareGeometryChange()
        self.prepareGeometryChange()
        self.node_width = new_width
        self.node_height = new_height
        self.model.width = round(new_width, 2)
        self.model.height = round(new_height, 2)
        self._layout_ports()
        for edge in self.edges:
            edge.update_path()
        self.update()
        scene = self.scene()
        if notify and isinstance(scene, FlowScene) and not scene.loading:
            scene.model_changed.emit()
        if isinstance(scene, FlowScene) and not scene.loading:
            scene.node_geometry_changed(self)
        return True

    def _layout_ports(self) -> None:
        if self.input_port is not None:
            self.input_port.setPos(0, self.node_height / 2)
        if self.model.kind == "tasks_manager":
            if next_port := self.output_ports.get("next"):
                next_port.setPos(self.node_width, self.node_height / 3)
            if done_port := self.output_ports.get("done"):
                done_port.setPos(self.node_width, self.node_height * 2 / 3)
        elif self.model.kind == "result":
            for index, name in enumerate(("true", "false", "exhausted"), start=1):
                port = self.output_ports.get(name)
                if port is not None:
                    port.setPos(self.node_width, self.node_height * index / 4)
        else:
            for port in self.output_ports.values():
                port.setPos(self.node_width, self.node_height / 2)

    def output_port_item(self, name: str) -> PortItem | None:
        if name in self.output_ports:
            return self.output_ports[name]
        return next(iter(self.output_ports.values()), None)

    def refresh_port_labels(self, counts: dict[str, int] | None = None) -> None:
        if self.model.kind != "result":
            return
        if counts is not None:
            self.port_counts = dict(counts)
        for name in ("true", "false"):
            port = self.output_ports.get(name)
            if port is None:
                continue
            limit = int(self.model.config.get(f"{name}_limit", 1))
            scene = self.scene()
            if isinstance(scene, FlowScene):
                limit = scene.workflow.result_port_limit(self.model, name)
            port.set_label(f"{name.upper()} {self.port_counts.get(name, 0)}/{limit}")
        exhausted = self.output_ports.get("exhausted")
        if exhausted is not None:
            limit = int(self.model.config.get("task_attempt_limit", 2))
            exhausted.set_label(f"EXHAUSTED {limit}")

    def boundingRect(self) -> QRectF:
        return QRectF(0, 0, self.node_width, self.node_height)

    def set_zoom_cache(self, scale: float | None) -> None:
        # During a gesture, Qt scales the static snapshot. Once the scale
        # settles, draw text and ports in physical screen pixels again.
        for part in (self, *self.input_ports.values(), *self.output_ports.values()):
            if scale is None:
                part.setCacheMode(QGraphicsItem.CacheMode.DeviceCoordinateCache)
                continue
            bounds = part.boundingRect()
            size = QSize(
                math.ceil(bounds.width() * scale), math.ceil(bounds.height() * scale)
            )
            part.setCacheMode(QGraphicsItem.CacheMode.ItemCoordinateCache, size)

    def advance_frame(self) -> None:
        # Skip transient states that disappear between frames to avoid allocations.
        layer = self._motion_layer
        if layer is None:
            self._motion_layer = NodeMotionLayer(self)
        elif self._layer_active:
            layer.update()
            return
        else:
            layer.show()
        self._layer_active = True
        self.set_shadow_enabled(False)
        self.update()

    def finish_motion(self) -> None:
        if self._layer_active and self._motion_layer is not None:
            self._layer_active = False
            self._motion_layer.hide()
            self.update()

    def paint(self, painter: QPainter, option: Any, widget: Any = None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        background = QColor(COLORS["surface_raised"])
        header_color = QColor(NODE_COLORS.get(self.model.kind, "#64748B"))
        active = self.attention or self.status == "running"
        if active:
            accent = QColor(COLORS["warning"]) if self.attention else header_color
            background = self._blend_color(background, accent, 0.08)
            painter.setPen(Qt.PenStyle.NoPen)
        elif self.isSelected():
            painter.setPen(QPen(QColor(COLORS["focus"]), 2))
        else:
            painter.setPen(QPen(QColor(COLORS["border"]), 1))
        painter.setBrush(background)
        painter.drawRoundedRect(self.boundingRect(), RADII["md"], RADII["md"])

        header = QRectF(0, 0, self.node_width, 36)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(header_color)
        painter.drawRoundedRect(header, RADII["md"], RADII["md"])
        painter.drawRect(QRectF(0, 26, self.node_width, 10))

        font = painter.font()
        font.setBold(False)
        font.setPointSize(7)
        painter.setFont(font)
        painter.setPen(QColor(255, 255, 255, 190))
        progress = ""
        if self.status in {"running", "waiting"} and self.stage_total:
            progress = f" · {self.stage_current}/{self.stage_total}"
        painter.drawText(
            QRectF(self.node_width - 104, 0, 92, 36),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            f"{self.model.short_id}{progress}",
        )

        painter.setPen(QColor("#FFFFFF"))
        font.setBold(True)
        font.setPointSize(10)
        painter.setFont(font)
        painter.drawText(
            QRectF(14, 0, self.node_width - 118, 36),
            Qt.AlignmentFlag.AlignVCenter,
            self.model.title,
        )

        if self.model.kind == "tasks_manager":
            self._paint_tasks(painter)
        else:
            self._paint_details(painter)
        if not self._layer_active:
            self.paint_motion(painter)
        self._paint_resize_handle(painter)

    def _paint_details(self, painter: QPainter) -> None:
        font = painter.font()
        painter.setPen(QColor("#94A3B8"))
        font.setBold(False)
        font.setPointSize(8)
        painter.setFont(font)
        painter.drawText(
            QRectF(14, 42, self.node_width - 28, 32),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
            self._subtitle(),
        )

        status_colors = {
            "idle": "#64748B",
            "running": "#22C55E",
            "success": "#22C55E",
            "failed": "#EF4444",
            "cancelled": "#EF4444",
            "skipped": "#94A3B8",
            "waiting": "#FBBF24",
        }
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(status_colors.get(self.status, "#64748B")))
        painter.drawEllipse(QRectF(14, 78, 8, 8))
        stage_active = self.status == "running" and bool(self.stage_name)
        stage_color = QColor("#86EFAC") if stage_active else QColor("#94A3B8")
        painter.setPen(stage_color)
        painter.drawText(
            QRectF(28, 70, self.node_width - 40, 24),
            Qt.AlignmentFlag.AlignVCenter,
            self.stage_name if stage_active else self.status,
        )
        if self.running_started_at is None:
            self._paint_clock(painter)

    def paint_motion(self, painter: QPainter) -> None:
        scene = self.scene()
        reduced = isinstance(scene, FlowScene) and scene.reduced_motion
        now = time.monotonic()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.stage_total and self.status in {"running", "waiting"}:
            header = QColor(NODE_COLORS.get(self.model.kind, "#64748B"))
            fraction = self._stage_fraction(now, reduced)
            painter.fillRect(
                QRectF(0, 36, self.node_width, 3), QColor(255, 255, 255, 22)
            )
            painter.fillRect(
                QRectF(0, 36, self.node_width * fraction, 3),
                self._blend_color(header, QColor("white"), 0.55),
            )
        if self.attention or self.status == "running":
            wave = 0.5 if reduced else self._running_pulse(now)
            color = (
                COLORS["warning"]
                if self.attention
                else NODE_COLORS.get(self.model.kind, COLORS["accent"])
            )
            border = self._blend_color(
                QColor(color), QColor("white"), 0.08 + wave * 0.27
            )
            width = 1.5 + 0.8 * wave
            painter.setBrush(Qt.BrushStyle.NoBrush)
            inset = width / 2
            painter.setPen(QPen(border, width))
            painter.drawRoundedRect(
                self.boundingRect().adjusted(inset, inset, -inset, -inset),
                RADII["md"] - inset,
                RADII["md"] - inset,
            )
            if self.status == "running" and self.model.kind != "tasks_manager":
                radius = 6 + 1.5 * wave
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(34, 197, 94, round(38 + 28 * wave)))
                painter.drawEllipse(QPointF(18, 82), radius, radius)
        for row in self._running_rows:
            if isinstance(scene, FlowScene) and scene.execution_paused:
                y = 47 + row * 22
                painter.fillRect(QRectF(15, y, 3, 11), QColor(COLORS["warning"]))
                painter.fillRect(QRectF(21, y, 3, 11), QColor(COLORS["warning"]))
                continue
            draw_spinner(
                painter,
                QRectF(13, 46 + row * 22, 13, 13),
                QColor("#60A5FA"),
                0.0 if reduced else now,
            )
        if self.running_started_at is not None and self.model.kind != "tasks_manager":
            font = painter.font()
            font.setBold(False)
            font.setPointSize(8)
            painter.setFont(font)
            self._paint_clock(painter, now)

    def _paint_clock(self, painter: QPainter, now: float | None = None) -> None:
        painter.setPen(QColor("#CBD5E1"))
        for index, line in enumerate(self._time_lines(now)):
            painter.drawText(
                QRectF(28, 92 + index * 15, self.node_width - 40, 15),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                line,
            )

    def _paint_tasks(self, painter: QPainter) -> None:
        font = painter.font()
        font.setBold(False)
        font.setPointSize(8)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        for index, task in enumerate(self.task_states):
            y = 44.0 + index * 22.0
            status = str(task.get("status", "pending"))
            if status == "completed":
                painter.setPen(QPen(QColor("#4ADE80"), 2.2))
                painter.drawLine(QPointF(14, y + 8), QPointF(18, y + 12))
                painter.drawLine(QPointF(18, y + 12), QPointF(25, y + 4))
            elif status == "failed":
                painter.setPen(QPen(QColor("#EF4444"), 2.4))
                painter.drawLine(QPointF(14, y + 4), QPointF(24, y + 13))
                painter.drawLine(QPointF(24, y + 4), QPointF(14, y + 13))
            elif status != "running":
                painter.setPen(QPen(QColor("#64748B"), 1.5))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(QRectF(16, y + 5, 7, 7))
            if status == "running":
                painter.setPen(QColor("#E5E7EB"))
            elif status == "failed":
                painter.setPen(QColor("#FCA5A5"))
            else:
                painter.setPen(QColor("#CBD5E1"))
            title = metrics.elidedText(
                str(task.get("title", f"Task {index + 1}")),
                Qt.TextElideMode.ElideRight,
                round(self.node_width - 116),
            )
            painter.drawText(
                QRectF(32, y, self.node_width - 44, 18),
                Qt.AlignmentFlag.AlignVCenter,
                title,
            )
            seconds = float(task.get("seconds", 0.0) or 0.0)
            if seconds > 0:
                painter.setPen(QColor("#94A3B8"))
                painter.drawText(
                    QRectF(self.node_width - 76, y, 62, 18),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                    self._format_seconds(seconds),
                )

        completed = sum(
            1 for task in self.task_states if task.get("status") == "completed"
        )
        failed = sum(1 for task in self.task_states if task.get("status") == "failed")
        summary = f"Completed {completed}/{len(self.task_states)}"
        if failed:
            summary += f" · failed {failed}"
        footer_y = self.node_height - 28
        painter.setPen(QColor("#94A3B8"))
        painter.drawText(
            QRectF(14, footer_y, self.node_width - 90, 18),
            Qt.AlignmentFlag.AlignVCenter,
            summary,
        )
        total = sum(float(task.get("seconds", 0.0) or 0.0) for task in self.task_states)
        painter.setPen(QColor("#CBD5E1"))
        painter.drawText(
            QRectF(self.node_width - 116, footer_y, 102, 18),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            f"Σ {self._format_seconds(total)}" if total > 0 else "Σ —",
        )

    def _paint_resize_handle(self, painter: QPainter) -> None:
        if not self.isSelected() and self._resize_mode is None:
            return
        painter.setPen(QPen(QColor("#CBD5E1"), 1.5))
        right = self.node_width - 5.0
        bottom = self.node_height - 5.0
        painter.drawLine(QPointF(right - 8, bottom), QPointF(right, bottom - 8))
        painter.drawLine(QPointF(right - 4, bottom), QPointF(right, bottom - 4))

    @staticmethod
    def _blend_color(start: QColor, end: QColor, amount: float) -> QColor:
        ratio = max(0.0, min(1.0, amount))
        return QColor(
            round(start.red() + (end.red() - start.red()) * ratio),
            round(start.green() + (end.green() - start.green()) * ratio),
            round(start.blue() + (end.blue() - start.blue()) * ratio),
        )

    @staticmethod
    def _running_pulse(now: float | None = None) -> float:
        return pulse(now)

    def elapsed_seconds(self, now: float | None = None) -> float:
        elapsed = self.duration_seconds
        if self.running_started_at is not None:
            moment = time.monotonic() if now is None else now
            elapsed += max(0.0, moment - self.running_started_at)
        return elapsed

    def formatted_duration(self, now: float | None = None) -> str:
        if self.duration_seconds <= 0 and self.running_started_at is None:
            return "—"
        seconds = self.elapsed_seconds(now)
        if seconds < 60:
            return f"{seconds:.1f} s"
        minutes, remainder = divmod(seconds, 60)
        if minutes < 60:
            return f"{int(minutes):02d}:{remainder:04.1f}"
        hours, minutes = divmod(int(minutes), 60)
        return f"{hours}:{minutes:02d}:{int(remainder):02d}"

    def _time_lines(self, now: float | None = None) -> list[str]:
        count = len(self.duration_history)
        values = self.duration_history[-2:]
        if self.running_started_at is not None:
            values.append(self.elapsed_seconds(now))
            count += 1
        elif not values and self.duration_seconds > 0:
            values.append(self.duration_seconds)
        if not values:
            return ["Time: —"]
        start = max(0, count - 2)
        lines = [
            f"Time {index + 1}: {self._format_seconds(value)}"
            for index, value in enumerate(values[-2:], start=start)
        ]
        if start:
            lines[0] = "…  " + lines[0]
        return lines

    @staticmethod
    def _format_seconds(seconds: float) -> str:
        if seconds < 60:
            return f"{seconds:.1f} s"
        minutes, remainder = divmod(seconds, 60)
        if minutes < 60:
            return f"{int(minutes):02d}:{remainder:04.1f}"
        hours, minutes = divmod(int(minutes), 60)
        return f"{hours}:{minutes:02d}:{int(remainder):02d}"

    def _subtitle(self) -> str:
        if self.model.is_agent:
            model = str(self.model.config.get("model", "Codex"))
            reasoning = str(self.model.config.get("reasoning_effort", "medium"))
            sandbox = str(self.model.config.get("sandbox", "read-only"))
            return f"{model} · Reasoning: {reasoning}\n{sandbox}"
        descriptions = {
            "entry": "Input prompt and attachments",
            "tasks_manager": "Sequential task queue",
            "result": "True/False branching",
        }
        return descriptions.get(self.model.kind, self.model.kind)

    @Slot()
    def _position_changed(self) -> None:
        # itemChange also fires during child destruction.
        # xChanged/yChanged see the complete new position. Emit once per setPos.
        position = self.pos()
        if position == self._last_position:
            return
        self._last_position = position
        self.model.x = round(position.x(), 2)
        self.model.y = round(position.y(), 2)
        for edge in self.edges:
            edge.update_path()
        scene = self.scene()
        if isinstance(scene, FlowScene) and not scene.loading:
            scene.node_geometry_changed(self)
            if scene.is_node_interaction_active():
                self._move_changed = True
            else:
                scene.model_changed.emit()

    def _resize_mode_at(self, position: QPointF) -> str | None:
        near_right = self.node_width - RESIZE_MARGIN <= position.x() <= self.node_width
        near_bottom = (
            self.node_height - RESIZE_MARGIN <= position.y() <= self.node_height
        )
        if near_right and near_bottom:
            return "both"
        if near_right:
            return "width"
        if near_bottom:
            return "height"
        return None

    def _show_resize_cursor(self, mode: str | None) -> None:
        cursors = {
            "both": Qt.CursorShape.SizeFDiagCursor,
            "width": Qt.CursorShape.SizeHorCursor,
            "height": Qt.CursorShape.SizeVerCursor,
        }
        cursor = cursors.get(mode)
        if cursor is None:
            self.unsetCursor()
        else:
            self.setCursor(cursor)

    def hoverMoveEvent(self, event: Any) -> None:
        if self._resize_mode is None:
            self._show_resize_cursor(self._resize_mode_at(event.pos()))
        super().hoverMoveEvent(event)

    def hoverLeaveEvent(self, event: Any) -> None:
        if self._resize_mode is None:
            self.unsetCursor()
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            scene = self.scene()
            if isinstance(scene, FlowScene):
                scene.begin_node_interaction(self)
            resize_mode = self._resize_mode_at(event.pos())
            if resize_mode is not None:
                self._resize_mode = resize_mode
                self._resize_start_scene_pos = event.scenePos()
                self._resize_start_size = QPointF(self.node_width, self.node_height)
                self._resize_changed = False
                self.setSelected(True)
                self._show_resize_cursor(resize_mode)
                event.accept()
                return
        if self.attention and event.button() == Qt.MouseButton.LeftButton:
            scene = self.scene()
            if isinstance(scene, FlowScene):
                scene.attention_clicked.emit(self.model.id)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if self._resize_mode is not None:
            delta = event.scenePos() - self._resize_start_scene_pos
            width = self._resize_start_size.x()
            height = self._resize_start_size.y()
            if self._resize_mode in {"width", "both"}:
                width += delta.x()
            if self._resize_mode in {"height", "both"}:
                height += delta.y()
            self._resize_changed = (
                self.resize_to(width, height, notify=False) or self._resize_changed
            )
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self._resize_mode is not None
        ):
            changed = self._resize_changed
            self._resize_mode = None
            self._resize_changed = False
            self._show_resize_cursor(self._resize_mode_at(event.pos()))
            if changed:
                scene = self.scene()
                if isinstance(scene, FlowScene) and not scene.loading:
                    scene.model_changed.emit()
            scene = self.scene()
            if isinstance(scene, FlowScene):
                scene.end_node_interaction(self)
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)
        if event.button() == Qt.MouseButton.LeftButton:
            scene = self.scene()
            if isinstance(scene, FlowScene):
                scene.end_node_interaction(self)

    def set_status(self, status: str) -> None:
        self.status = status
        self.update()

    def set_runtime(
        self,
        duration_seconds: float,
        running_started_at: float | None = None,
        history: list[float] | None = None,
    ) -> None:
        self.duration_seconds = max(0.0, float(duration_seconds))
        self.running_started_at = running_started_at
        if history is not None:
            self.duration_history = [max(0.0, float(item)) for item in history]
        self.update()

    def set_stage(self, current: int, total: int, name: str) -> None:
        current, total = max(0, int(current)), max(0, int(total))
        if (current, total) != (self.stage_current, self.stage_total):
            now = time.monotonic()
            # Skip reverse animation when starting a pass or restoring a snapshot.
            if current > self.stage_current and (
                total == self.stage_total or current == 1
            ):
                self._stage_from = self._stage_fraction(now)
            else:
                self._stage_from = min(1.0, current / total) if total else 0.0
            self._stage_changed_at = now
        self.stage_current = current
        self.stage_total = total
        self.stage_name = str(name)
        self.update()

    def _stage_fraction(self, now: float, reduced: bool = False) -> float:
        if not self.stage_total:
            return 0.0
        target = min(1.0, self.stage_current / self.stage_total)
        if reduced or self.status != "running":
            return target
        t = (now - self._stage_changed_at) * 1000 / DURATION["base"]
        if t >= 1:
            return target
        return target + (self._stage_from - target) * (1 - max(0.0, t)) ** 3

    def set_attention(self, attention: bool) -> None:
        self.attention = attention
        self.update()

    def set_shadow_enabled(self, enabled: bool) -> None:
        """Enable or disable the node shadow.

        During a drag or animation, limit the update region
        to the node's own bounds.
        """
        effect = self.graphicsEffect()
        if effect is not None and effect.isEnabled() != enabled:
            effect.setEnabled(enabled)

    def set_task_states(self, states: list[dict[str, Any]]) -> None:
        if self.model.kind != "tasks_manager":
            return
        known = {str(item.get("id")): item for item in self.task_states}
        merged: list[dict[str, Any]] = []
        for index, raw in enumerate(states):
            task_id = str(raw.get("id", ""))
            previous = known.get(task_id, {})
            merged.append(
                {
                    "id": task_id,
                    "title": str(
                        raw.get("title")
                        or previous.get("title")
                        or f"Task {index + 1}"
                    ),
                    "status": str(raw.get("status", "pending")),
                    "seconds": float(raw.get("seconds", 0.0) or 0.0),
                }
            )
        self.task_states = merged or self._configured_task_states()
        self._index_running_rows()
        self.update()

    def _index_running_rows(self) -> None:
        self._running_rows = [
            i
            for i, task in enumerate(self.task_states)
            if task.get("status") == "running"
        ]

    def has_active_task(self) -> bool:
        return bool(self._running_rows)


class EdgeControlPointItem(QGraphicsObject):
    def __init__(self, edge: EdgeItem, index: int, position: QPointF) -> None:
        super().__init__(edge)
        self.index = index
        self._hovered = False
        self.setFlags(
            QGraphicsItem.GraphicsItemFlag.ItemIsMovable
            | QGraphicsItem.GraphicsItemFlag.ItemIsSelectable
        )
        self.setAcceptHoverEvents(True)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setZValue(2)
        self.setPos(position)
        self._last_position = self.pos()
        self.xChanged.connect(self._position_changed)
        self.yChanged.connect(self._position_changed)

    @property
    def edge(self) -> EdgeItem:
        return self.parentItem()

    def boundingRect(self) -> QRectF:
        return QRectF(-9, -9, 18, 18)

    def paint(self, painter: QPainter, option: Any, widget: Any = None) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = (
            QColor("#C4B5FD")
            if self._hovered or self.isSelected()
            else QColor("#8B5CF6")
        )
        painter.setPen(QPen(QColor("#FFFFFF"), 2))
        painter.setBrush(color)
        painter.drawEllipse(QRectF(-6, -6, 12, 12))

    def hoverEnterEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        self._hovered = True
        self.update()
        super().hoverEnterEvent(event)

    def hoverLeaveEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        self._hovered = False
        self.update()
        super().hoverLeaveEvent(event)

    def mousePressEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        event.accept()

    @Slot()
    def _position_changed(self) -> None:
        edge = self.edge
        position = self.pos()
        if (
            position != self._last_position
            and edge is not None
            and not edge._syncing_control_points
            and 0 <= self.index < len(edge.model.control_points)
        ):
            self._last_position = position
            edge.model.control_points[self.index] = {
                "x": round(position.x(), 2),
                "y": round(position.y(), 2),
            }
            edge.update_path()
            scene = self.scene()
            if isinstance(scene, FlowScene) and not scene.loading:
                scene.model_changed.emit()


class EdgeLabel(QGraphicsSimpleTextItem):
    def paint(self, painter: QPainter, option: Any, widget: Any = None) -> None:
        # A vertical bend can run directly under the label.
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor("#0B1220"))
        painter.drawRoundedRect(self.boundingRect(), 4, 4)
        super().paint(painter, option, widget)


class EdgeItem(QGraphicsPathItem):
    def __init__(self, model: FlowEdge, source: NodeItem, target: NodeItem) -> None:
        super().__init__()
        self.model = model
        self.source = source
        self.target = target
        self.is_active = False
        self.setFlags(QGraphicsItem.GraphicsItemFlag.ItemIsSelectable)
        self.setZValue(-1)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.label_item = EdgeLabel(self)
        self.label_item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.label_item.setBrush(QColor("#CBD5E1"))
        self._syncing_control_points = True
        self.control_point_items: list[EdgeControlPointItem] = []
        for index, point in enumerate(self.model.control_points):
            position = QPointF(float(point["x"]), float(point["y"]))
            self.control_point_items.append(EdgeControlPointItem(self, index, position))
        self._syncing_control_points = False
        self.source.edges.append(self)
        self.target.edges.append(self)
        self.update_path()

    def _color(self) -> QColor:
        if self.isSelected():
            return QColor("#A78BFA")
        if self.model.source_port in PORT_COLORS:
            return QColor(PORT_COLORS[self.model.source_port]).darker(115)
        return QColor("#64748B")

    def update_path(self) -> None:
        port = self.source.output_port_item(self.model.source_port)
        start = port.scenePos() if port else self.source.scenePos()
        end = (
            self.target.input_port.scenePos()
            if self.target.input_port
            else self.target.scenePos()
        )
        control_points = [
            QPointF(float(point["x"]), float(point["y"]))
            for point in self.model.control_points
        ]
        path = _connection_path(start, end, control_points)
        self.setPath(path)
        self._arrow = self._arrow_at_end(path)
        label = (
            self.model.label
            or f"{self.model.source_path} → {self.model.target_variable}"
        )
        self.label_item.setText(label)
        middle = path.pointAtPercent(0.5)
        bounds = self.label_item.boundingRect()
        self.label_item.setPos(
            middle.x() - bounds.width() / 2, middle.y() - bounds.height() - 6
        )
        scene = self.scene()
        if isinstance(scene, FlowScene):
            if control_points:
                scene.expand_canvas(self.sceneBoundingRect())
            if self.is_active:
                scene._sync_running_timer()

    @staticmethod
    def _arrow_at_end(path: QPainterPath) -> QPolygonF:
        end = path.currentPosition()
        delta = end - path.pointAtPercent(0.97)
        length = math.hypot(delta.x(), delta.y())
        if length < 0.001:
            return QPolygonF()
        direction = delta / length
        # End the arrow before the port so the input circle cannot cover its tip.
        tip = end - direction * 8
        base = tip - direction * 9
        normal = QPointF(-direction.y(), direction.x()) * 4.5
        return QPolygonF([tip, base + normal, base - normal])

    def paint(self, painter: QPainter, option: Any, widget: Any = None) -> None:
        color = self._color()
        path = self.path()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        if self.is_active:
            track = QColor(color)
            track.setAlpha(115)
            painter.setPen(QPen(track, 3))
            painter.drawPath(path)
            color = color.lighter(132)
            pen = QPen(color, 2.6)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setDashPattern([5.0, 5.0])
            scene = self.scene()
            if not isinstance(scene, FlowScene) or not (
                scene.reduced_motion or scene.execution_paused
            ):
                # A negative offset moves dashes from output to input, even on loops.
                pen.setDashOffset(-((time.monotonic() * 20.0) % 10.0))
            painter.setPen(pen)
        else:
            painter.setPen(QPen(color, 3 if self.isSelected() else 2))
        painter.drawPath(path)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawPolygon(self._arrow)

    def set_active(self, active: bool) -> None:
        if self.is_active != active:
            self.is_active = active
            self.update()

    def shape(self) -> QPainterPath:
        stroker = QPainterPathStroker()
        stroker.setWidth(16.0)
        return stroker.createStroke(self.path())

    def boundingRect(self) -> QRectF:
        return self.path().boundingRect().adjusted(-8.0, -8.0, 8.0, 8.0)

    def mouseDoubleClickEvent(self, event: QGraphicsSceneMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.add_control_point(event.scenePos())
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def add_control_point(self, position: QPointF) -> EdgeControlPointItem:
        percent = _nearest_path_percent(self.path(), position)
        point_position = self.path().pointAtPercent(percent)
        existing = [
            _nearest_path_percent(
                self.path(), QPointF(float(point["x"]), float(point["y"]))
            )
            for point in self.model.control_points
        ]
        index = next(
            (
                current_index
                for current_index, current_percent in enumerate(existing)
                if current_percent > percent
            ),
            len(existing),
        )
        self.model.control_points.insert(
            index,
            {"x": round(point_position.x(), 2), "y": round(point_position.y(), 2)},
        )
        self._syncing_control_points = True
        item = EdgeControlPointItem(self, index, point_position)
        self.control_point_items.insert(index, item)
        self._reindex_control_points()
        self._syncing_control_points = False
        self.update_path()
        scene = self.scene()
        if isinstance(scene, FlowScene):
            scene.model_changed.emit()
            scene.message.emit("Control point added. Drag it to bend the edge.")
        return item

    def remove_control_point(self, item: EdgeControlPointItem) -> None:
        if item not in self.control_point_items:
            return
        index = self.control_point_items.index(item)
        self.control_point_items.pop(index)
        self.model.control_points.pop(index)
        item.setParentItem(None)
        scene = item.scene()
        if scene is not None:
            scene.removeItem(item)
        self._reindex_control_points()
        self.update_path()

    def _reindex_control_points(self) -> None:
        for index, point in enumerate(self.control_point_items):
            point.index = index

    def detach(self) -> None:
        if self in self.source.edges:
            self.source.edges.remove(self)
        if self in self.target.edges:
            self.target.edges.remove(self)


class ConnectionPreviewItem(QGraphicsPathItem):
    """Temporary curve that follows the cursor while connecting nodes."""

    def __init__(self, start: QPointF, port_name: str) -> None:
        super().__init__()
        self.start = start
        color = QColor(PORT_COLORS.get(port_name, PORT_COLORS[DEFAULT_PORT]))
        color.setAlpha(220)
        pen = QPen(color, 2.5)
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        self.setPen(pen)
        self.setBrush(Qt.BrushStyle.NoBrush)
        self.setZValue(-0.5)
        self.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.update_end(start)

    def update_end(self, end: QPointF) -> None:
        self.setPath(_connection_path(self.start, end))


class FlowScene(QGraphicsScene):
    selection_object_changed = Signal(object)
    model_changed = Signal()
    message = Signal(str)
    attention_clicked = Signal(str)
    workflow_replacing = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.workflow = Workflow()
        self.node_items: dict[str, NodeItem] = {}
        self.edge_items: dict[str, EdgeItem] = {}
        self._animated_nodes: dict[str, NodeItem] = {}
        self._active_edge: EdgeItem | None = None
        self._frame_nodes: dict[str, NodeItem] = {}
        self._frame_edge: EdgeItem | None = None
        self._view_rects: tuple[QRectF, ...] | None = None
        self.reduced_motion = False
        self.execution_paused = False
        self.pending_source: tuple[NodeItem, str] | None = None
        self.connection_preview: ConnectionPreviewItem | None = None
        self._preview_source: tuple[NodeItem, str] | None = None
        self._highlighted_input: PortItem | None = None
        self._interacting_node: NodeItem | None = None
        self._shadowed_items: list[NodeItem] = []
        self._pending_selection: FlowNode | FlowEdge | None = None
        self._selection_pending = False
        self.loading = False
        self.setSceneRect(DEFAULT_CANVAS)
        self.selectionChanged.connect(self._selection_changed)
        self._running_timer = QTimer(self)
        self._running_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._running_timer.setInterval(16)
        self._running_timer.timeout.connect(self._on_frame_timeout)

    def set_workflow(self, workflow: Workflow) -> None:
        self.workflow_replacing.emit()
        self.loading = True
        self._interacting_node = None
        self._shadowed_items = []
        self._selection_pending = False
        self.cancel_connection_preview()
        self._running_timer.stop()
        self._animated_nodes.clear()
        self._active_edge = None
        self._frame_nodes.clear()
        self._frame_edge = None
        self.clear()
        self.workflow = workflow
        self.node_items.clear()
        self.edge_items.clear()
        self.pending_source = None
        bounds = QRectF()
        for node in workflow.nodes:
            item = NodeItem(node)
            self.node_items[node.id] = item
            self.addItem(item)
            bounds = bounds.united(
                QRectF(node.x, node.y, item.node_width, item.node_height)
            )
        for edge in workflow.edges:
            if edge.source in self.node_items and edge.target in self.node_items:
                item = EdgeItem(
                    edge, self.node_items[edge.source], self.node_items[edge.target]
                )
                self.edge_items[edge.id] = item
                self.addItem(item)
                if edge.control_points:
                    bounds = bounds.united(item.sceneBoundingRect())
        self.setSceneRect(DEFAULT_CANVAS.united(bounds.adjusted(-600, -600, 600, 600)))
        for result in workflow.nodes_of_kind("result"):
            result_item = self.node_items.get(result.id)
            if result_item is not None:
                result_item.refresh_port_labels()
        self.loading = False
        self.selection_object_changed.emit(None)

    def expand_canvas(self, bounds: QRectF) -> None:
        # Leave room for ports and centering. Expand in large increments
        # so Qt does not update scroll bars for every pixel of a drag.
        current = self.sceneRect()
        if not current.contains(bounds.adjusted(-96, -96, 96, 96)):
            self.setSceneRect(current.united(bounds.adjusted(-600, -600, 600, 600)))

    def node_geometry_changed(self, item: NodeItem) -> None:
        self.expand_canvas(item.sceneBoundingRect())
        if item.model.id in self._animated_nodes:
            self._sync_running_timer(item)

    def add_node(self, kind: str, position: QPointF) -> FlowNode:
        node = FlowNode.create(kind, position.x(), position.y())
        self.workflow.nodes.append(node)
        item = NodeItem(node)
        self.node_items[node.id] = item
        self.addItem(item)
        self.expand_canvas(item.sceneBoundingRect())
        self.clearSelection()
        item.setSelected(True)
        self.model_changed.emit()
        return node

    def port_clicked(self, port: PortItem) -> None:
        if port.port_type == "output":
            self.cancel_connection_preview()
            self.pending_source = (port.node_item, port.name)
            suffix = f" ({port.name.upper()})" if port.name != DEFAULT_PORT else ""
            self.message.emit(
                f"Output selected “{port.node_item.model.title}”{suffix}. "
                "Click an input on another node."
            )
            return
        if self.pending_source is None:
            self.message.emit("Click a node's output port first")
            return
        source, port_name = self.pending_source
        target = port.node_item
        self.pending_source = None
        self._create_connection(source, port_name, target)

    def begin_connection_drag(self, port: PortItem) -> None:
        if port.port_type != "output":
            return
        self.cancel_connection_preview()
        self.pending_source = None
        self._preview_source = (port.node_item, port.name)
        self.connection_preview = ConnectionPreviewItem(port.scenePos(), port.name)
        self.addItem(self.connection_preview)

    def update_connection_drag(self, position: QPointF) -> None:
        if self.connection_preview is not None:
            self.connection_preview.update_end(position)
            self._set_highlighted_input(self._valid_input_port_at(position))

    def finish_connection_drag(self, position: QPointF) -> None:
        source_info = self._preview_source
        target_port = self._input_port_at(position)
        self.cancel_connection_preview()
        if source_info is None:
            return
        if target_port is None:
            self.message.emit("Connection canceled. Release the line over an input port.")
            return
        source, port_name = source_info
        self._create_connection(source, port_name, target_port.node_item)

    def cancel_connection_preview(self) -> None:
        self._set_highlighted_input(None)
        preview = self.connection_preview
        self.connection_preview = None
        self._preview_source = None
        if preview is not None and preview.scene() is self:
            self.removeItem(preview)

    def cancel_connection(self) -> None:
        self.pending_source = None
        self.cancel_connection_preview()

    def _input_port_at(self, position: QPointF) -> PortItem | None:
        for item in self.items(position):
            if isinstance(item, PortItem) and item.port_type == "input":
                return item
        return None

    def _valid_input_port_at(self, position: QPointF) -> PortItem | None:
        target_port = self._input_port_at(position)
        if target_port is None or self._preview_source is None:
            return None
        source, port_name = self._preview_source
        target = target_port.node_item
        if source is target:
            return None
        if any(
            edge.source == source.model.id
            and edge.target == target.model.id
            and edge.source_port == port_name
            for edge in self.workflow.edges
        ):
            return None
        return target_port

    def _set_highlighted_input(self, port: PortItem | None) -> None:
        if self._highlighted_input is port:
            return
        if self._highlighted_input is not None:
            self._highlighted_input.set_connection_target(False)
        self._highlighted_input = port
        if port is not None:
            port.set_connection_target(True)

    def _create_connection(
        self, source: NodeItem, port_name: str, target: NodeItem
    ) -> bool:
        if source is target:
            self.message.emit("A node cannot connect to itself")
            return False
        if any(
            edge.source == source.model.id
            and edge.target == target.model.id
            and edge.source_port == port_name
            for edge in self.workflow.edges
        ):
            self.message.emit("This connection already exists")
            return False
        edge = FlowEdge.create(source.model.id, target.model.id, port_name)
        if source.model.kind == "calibrator" and target.model.kind == "executor":
            edge.source_path = "data.retry_context"
            edge.target_variable = "prompt"
        self.workflow.edges.append(edge)
        item = EdgeItem(edge, source, target)
        self.edge_items[edge.id] = item
        self.addItem(item)
        if source.model.kind == "result":
            source.refresh_port_labels()
        self.clearSelection()
        item.setSelected(True)
        self.model_changed.emit()
        self.message.emit("Connection created")
        return True

    def delete_selection(self) -> None:
        selected = list(self.selectedItems())
        if not selected:
            return
        for item in selected:
            if isinstance(item, EdgeControlPointItem):
                item.edge.remove_control_point(item)
        for item in selected:
            if isinstance(item, EdgeItem):
                self._remove_edge(item.model.id)
        for item in selected:
            if isinstance(item, NodeItem):
                self._remove_node(item.model.id)
        self.model_changed.emit()
        self.selection_object_changed.emit(None)

    def _remove_edge(self, edge_id: str) -> None:
        item = self.edge_items.pop(edge_id, None)
        source = item.source if item is not None else None
        if item:
            if item is self._active_edge:
                self.set_active_edge("")
            item.detach()
            self.removeItem(item)
        self.workflow.edges = [
            edge for edge in self.workflow.edges if edge.id != edge_id
        ]
        if source is not None and source.model.kind == "result":
            source.refresh_port_labels()

    def _remove_node(self, node_id: str) -> None:
        for edge in list(self.workflow.edges):
            if edge.source == node_id or edge.target == node_id:
                self._remove_edge(edge.id)
        item = self.node_items.pop(node_id, None)
        if item:
            if self._animated_nodes.pop(node_id, None) is not None:
                self._frame_nodes.pop(node_id, None)
                self._sync_running_timer()
            self.removeItem(item)
        self.workflow.remove_node(node_id)

    def _selection_changed(self) -> None:
        selected_object: FlowNode | FlowEdge | None = None
        selected = self.selectedItems()
        if len(selected) == 1:
            item = selected[0]
            if isinstance(item, NodeItem):
                if item.attention:
                    self.attention_clicked.emit(item.model.id)
                selected_object = item.model
            elif isinstance(item, EdgeItem):
                selected_object = item.model
            elif isinstance(item, EdgeControlPointItem):
                selected_object = item.edge.model
        if self._interacting_node is not None:
            self._pending_selection = selected_object
            self._selection_pending = True
            return
        self.selection_object_changed.emit(selected_object)

    def begin_node_interaction(self, item: NodeItem) -> None:
        """Defer expensive selection consumers while a node may start moving.

        Disable shadows for the entire selection during the gesture.
        """
        self._interacting_node = item
        self._shadowed_items = [
            node
            for node in self.node_items.values()
            if node is item or node.isSelected()
        ]
        for node in self._shadowed_items:
            node.set_shadow_enabled(False)

    def is_node_interaction_active(self) -> bool:
        """Tell whether a drag is active, regardless of which node was grabbed.

        Qt moves all selected nodes, so defer changes from every
        node. Checking only the node under the cursor would make the other
        selected nodes emit model_changed on every mouse move.
        """
        return self._interacting_node is not None

    def end_node_interaction(self, item: NodeItem) -> None:
        """Flush one model update and the pending Inspector selection."""
        if self._interacting_node is not item:
            return
        self._interacting_node = None
        for node in self._shadowed_items:
            node.set_shadow_enabled(node.model.id not in self._animated_nodes)
        self._shadowed_items = []
        moved = [node for node in self.node_items.values() if node._move_changed]
        for node in moved:
            node._move_changed = False
        if moved and not self.loading:
            self.model_changed.emit()
        if self._selection_pending:
            selected = self._pending_selection
            self._pending_selection = None
            self._selection_pending = False
            self.selection_object_changed.emit(selected)

    def refresh_item(self, model: FlowNode | FlowEdge) -> None:
        if isinstance(model, FlowNode):
            item = self.node_items.get(model.id)
            if item:
                item.refresh_task_config()
                item.refresh_port_labels()
                item.update()
                if model.kind == "tasks_manager":
                    self._sync_running_timer(item)
            if model.kind == "tasks_manager":
                for result in self.workflow.nodes_of_kind("result"):
                    result_item = self.node_items.get(result.id)
                    if result_item is not None:
                        result_item.refresh_port_labels()
        else:
            item = self.edge_items.get(model.id)
            if item:
                item.update_path()
                item.update()

    def reset_statuses(self) -> None:
        for item in self.node_items.values():
            item.set_status("idle")
            item.set_runtime(0.0, history=[])
            item.set_stage(0, 0, "")
            item.set_attention(False)
            item.refresh_task_config()
            if item.model.kind == "tasks_manager":
                item.set_task_states(item._configured_task_states())
            item.refresh_port_labels({})
        for item in self._animated_nodes.values():
            item.finish_motion()
            item.set_shadow_enabled(item not in self._shadowed_items)
        self._animated_nodes.clear()
        self._frame_nodes.clear()
        self.set_active_edge("")

    def stop_animations(self) -> None:
        """Stop the 60 Hz repaint loop once the canvas has no viewers."""
        self._running_timer.stop()

    def set_node_status(self, node_id: str, status: str) -> None:
        item = self.node_items.get(node_id)
        if item:
            item.set_status(status)
            self._sync_running_timer(item)

    def node_statuses(self) -> dict[str, str]:
        return {node_id: item.status for node_id, item in self.node_items.items()}

    def apply_node_statuses(self, statuses: dict[str, str]) -> None:
        for node_id, status in statuses.items():
            self.set_node_status(node_id, status)

    def set_node_runtime(
        self,
        node_id: str,
        duration_seconds: float,
        running_started_at: float | None = None,
        history: list[float] | None = None,
    ) -> None:
        item = self.node_items.get(node_id)
        if item:
            item.set_runtime(duration_seconds, running_started_at, history)
            if self.reduced_motion:
                self._sync_running_timer(item)

    def apply_node_runtimes(
        self,
        durations: dict[str, float],
        running_started_at: dict[str, float] | None = None,
        histories: dict[str, list[float]] | None = None,
    ) -> None:
        starts = running_started_at or {}
        all_histories = histories or {}
        for node_id, item in self.node_items.items():
            item.set_runtime(
                float(durations.get(node_id, 0.0)),
                starts.get(node_id),
                all_histories.get(node_id, []),
            )
        self._refresh_frame_items()

    def set_node_stage(self, node_id: str, current: int, total: int, name: str) -> None:
        item = self.node_items.get(node_id)
        if item:
            item.set_stage(current, total, name)

    def apply_node_stages(self, stages: dict[str, tuple[int, int, str]]) -> None:
        for node_id, stage in stages.items():
            if len(stage) == 3:
                self.set_node_stage(node_id, stage[0], stage[1], stage[2])

    def set_attention(self, node_id: str, attention: bool) -> None:
        item = self.node_items.get(node_id)
        if item is None:
            return
        item.set_attention(attention)
        self._sync_running_timer(item)

    def apply_port_counts(self, counts: dict[str, int]) -> None:
        """counts: keys of the form "<node_id>:<port>" from the run checkpoint."""
        grouped: dict[str, dict[str, int]] = {}
        for key, value in counts.items():
            node_id, _, port = key.rpartition(":")
            grouped.setdefault(node_id, {})[port] = int(value)
        for node_id, item in self.node_items.items():
            item.refresh_port_labels(grouped.get(node_id, {}))

    def set_task_states(self, node_id: str, states: list[dict[str, Any]]) -> None:
        item = self.node_items.get(node_id)
        if item is not None:
            item.set_task_states(states)
            self._sync_running_timer(item)

    def apply_task_states(self, task_states: dict[str, list[dict[str, Any]]]) -> None:
        for node_id, states in task_states.items():
            self.set_task_states(node_id, states)

    def set_active_edge(self, edge_id: str) -> None:
        edge = self.edge_items.get(edge_id) if edge_id else None
        if edge is not self._active_edge:
            if self._active_edge is not None:
                self._active_edge.set_active(False)
            self._active_edge = edge
            if edge is not None:
                edge.set_active(True)
        self._sync_running_timer()

    def set_reduced_motion(self, enabled: bool) -> None:
        if self.reduced_motion == enabled:
            return
        self.reduced_motion = enabled
        # In minimal mode, keep only the elapsed time display.
        self._running_timer.setInterval(100 if enabled else 16)
        self._refresh_motion_style()

    def set_execution_paused(self, paused: bool) -> None:
        # The checkpoint keeps the active task even after the engine stops.
        if self.execution_paused != paused:
            self.execution_paused = paused
            self._refresh_motion_style()

    def _refresh_motion_style(self) -> None:
        for item in self._animated_nodes.values():
            item.finish_motion()
            item.set_shadow_enabled(item not in self._shadowed_items)
            item.update()
        if self._active_edge is not None:
            self._active_edge.update()
        self._refresh_frame_items()

    def sync_view_motion(self) -> None:
        visible = tuple(
            view.mapToScene(view.viewport().rect()).boundingRect()
            for view in self.views()
            if view.isVisible() and not view.window().isMinimized()
        )
        # QStackedWidget sends Hide before the first Show. Until a viewport
        # is known, allow the scene to render independently.
        if (not visible and self._view_rects is None) or visible == self._view_rects:
            return
        self._view_rects = visible
        self._refresh_frame_items()

    def _refresh_frame_items(self) -> None:
        self._frame_nodes = {
            key: node
            for key, node in self._animated_nodes.items()
            if self._needs_frame(node)
        }
        self._sync_running_timer()

    def _on_screen(self, item: QGraphicsItem) -> bool:
        if self._view_rects is None:
            return True
        if not self._view_rects:
            return False
        bounds = item.sceneBoundingRect()
        if len(self._view_rects) == 1:
            return self._view_rects[0].intersects(bounds)
        return any(rect.intersects(bounds) for rect in self._view_rects)

    def _needs_frame(self, item: NodeItem) -> bool:
        # An active node may still be finishing its turn. Attention needs a highlight.
        if self.execution_paused and not item.attention and item.status != "running":
            return False
        if self.reduced_motion and (
            item.running_started_at is None or item.model.kind == "tasks_manager"
        ):
            return False
        return self._on_screen(item)

    def _sync_running_timer(self, item: NodeItem | None = None) -> None:
        # Check geometry when the state or viewport changes.
        # Visit only visible animated nodes during a frame.
        if item is not None:
            key = item.model.id
            if item.status == "running" or item.attention or item.has_active_task():
                self._animated_nodes[key] = item
                if self._needs_frame(item):
                    self._frame_nodes[key] = item
                else:
                    self._frame_nodes.pop(key, None)
            elif self._animated_nodes.pop(key, None) is not None:
                self._frame_nodes.pop(key, None)
                item.finish_motion()
                item.set_shadow_enabled(item not in self._shadowed_items)
        else:
            edge = self._active_edge
            self._frame_edge = (
                edge
                if edge is not None
                and not self.reduced_motion
                and not self.execution_paused
                and self._on_screen(edge)
                else None
            )
        running = self._frame_edge is not None or bool(self._frame_nodes)
        if running and not self._running_timer.isActive():
            self._running_timer.start()
        elif not running:
            self._running_timer.stop()

    def _on_frame_timeout(self) -> None:
        if self._view_rects is None and self.views():
            self._running_timer.stop()
            return
        self._update_running_nodes()

    def _update_running_nodes(self) -> None:
        for item in self._frame_nodes.values():
            item.advance_frame()
        if self._frame_edge is not None:
            self._frame_edge.update()


class FlowView(QGraphicsView):
    rename_requested = Signal(object)

    def __init__(self, scene: FlowScene) -> None:
        super().__init__(scene)
        self._panning = False
        self._pan_start = QPoint()
        self._scaling = False
        self._direct_zoom_until = 0.0
        self._zoom = QVariantAnimation(self)
        self._zoom.setDuration(DURATION["fast"])
        self._zoom.setStartValue(0.0)
        self._zoom.setEndValue(1.0)
        self._zoom.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._zoom.valueChanged.connect(self._zoom_frame)
        self._zoom.finished.connect(self._end_zoom_cache)
        self._cached_nodes: list[str] = []
        self._cache_scale = 1.0
        self._warming_cache = False
        self._zoom_settle = QTimer(self)
        self._zoom_settle.setSingleShot(True)
        self._zoom_settle.setInterval(100)
        self._zoom_settle.timeout.connect(self._end_zoom_cache)
        scene.workflow_replacing.connect(self.cancel_zoom)
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.TextAntialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
        )
        self.setViewportUpdateMode(
            QGraphicsView.ViewportUpdateMode.MinimalViewportUpdate
        )
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setBackgroundBrush(QColor("#0B1220"))
        self.setFrameShape(QFrame.Shape.NoFrame)

    def _sync_view_motion(self) -> None:
        scene = self.scene()
        if isinstance(scene, FlowScene):
            scene.sync_view_motion()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._sync_view_motion()

    def hideEvent(self, event: QHideEvent) -> None:
        self.cancel_zoom()
        super().hideEvent(event)
        self._sync_view_motion()

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        if self.isVisible():
            self._sync_view_motion()

    def scrollContentsBy(self, dx: int, dy: int) -> None:
        super().scrollContentsBy(dx, dy)
        if self.isVisible() and not self._scaling:
            self._sync_view_motion()

    def cancel_zoom(self) -> None:
        self._zoom.stop()
        self._end_zoom_cache()

    def _begin_zoom_cache(self, scale: float) -> None:
        # fitInView can show huge graphs at scales far outside the wheel
        # zoom range. Avoid creating thousands of temporary caches for them.
        if not 0.12 <= scale <= 2.8:
            if self._cached_nodes:
                self._end_zoom_cache()
            return
        if self._cached_nodes:
            if 0.55 <= scale / self._cache_scale <= 1.4:
                return
            self._end_zoom_cache()
        scene = self.scene()
        if not isinstance(scene, FlowScene) or len(scene.views()) != 1:
            return
        self._cache_scale = min(2.0, max(0.15, scale * 1.15))
        area = self.mapToScene(self.viewport().rect()).boundingRect()
        dx, dy = area.width() * 0.25, area.height() * 0.25
        for item in scene.items(
            area.adjusted(-dx, -dy, dx, dy),
            Qt.ItemSelectionMode.IntersectsItemBoundingRect,
        ):
            if not isinstance(item, NodeItem):
                continue
            # Qt caps the total cache. Skip unusually large cards individually.
            if item.node_width * item.node_height * self._cache_scale**2 > 1_000_000:
                continue
            item.set_zoom_cache(self._cache_scale)
            self._cached_nodes.append(item.model.id)
        self._warming_cache = bool(self._cached_nodes)

    def _end_zoom_cache(self) -> None:
        self._zoom_settle.stop()
        self._warming_cache = False
        scene = self.scene()
        if isinstance(scene, FlowScene):
            for key in self._cached_nodes:
                item = scene.node_items.get(key)
                if item is not None:
                    item.set_zoom_cache(None)
        self._cached_nodes.clear()

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y() or event.pixelDelta().y()
        if not delta:
            event.ignore()
            return
        event.accept()
        current = self.transform().m11()
        base = (
            self._zoom_target
            if self._zoom.state() == self._zoom.State.Running
            else current
        )
        factor = 1.15 ** max(-8.0, min(8.0, delta / 120))
        # Ease back into manual zoom limits if fitInView went beyond them.
        target = (
            max(base, min(2.5, base * factor))
            if delta > 0
            else min(base, max(0.25, base * factor))
        )
        if math.isclose(base, target):
            return
        self._zoom.stop()
        self._zoom_settle.stop()
        self._zoom_start = current
        self._zoom_target = target
        self._zoom_cursor = event.position().toPoint()
        self._zoom_origin = self.mapToScene(self._zoom_cursor)
        scene = self.scene()
        precise = not event.pixelDelta().isNull() or abs(delta) < 120
        immediate = (
            not self.isVisible()
            or (isinstance(scene, FlowScene) and scene.reduced_motion)
            or time.monotonic() < self._direct_zoom_until
        )
        if precise or immediate:
            if precise and self.isVisible():
                self._begin_zoom_cache(target)
            if self._cached_nodes:
                self._zoom_settle.start()
            self._zoom_frame(1.0)
        else:
            self._zoom.start()

    def _zoom_frame(self, progress: float) -> None:
        if (
            self._zoom.state() == self._zoom.State.Running
            and time.monotonic() < self._direct_zoom_until
        ):
            self.cancel_zoom()
            progress = 1.0
        scale = self._zoom_start + (self._zoom_target - self._zoom_start) * progress
        factor = scale / self.transform().m11()
        if math.isclose(factor, 1.0):
            return
        if progress < 1.0:
            self._begin_zoom_cache(scale)
        # Anchor zoom at the wheel event position even if the pointer later moves.
        anchor = self.transformationAnchor()
        self._scaling = True
        try:
            self.setTransformationAnchor(QGraphicsView.ViewportAnchor.NoAnchor)
            self.scale(factor, factor)
            delta = self.mapFromScene(self._zoom_origin) - self._zoom_cursor
            x, y = self.horizontalScrollBar(), self.verticalScrollBar()
            x.setValue(x.value() + delta.x())
            y.setValue(y.value() + delta.y())
        finally:
            self.setTransformationAnchor(anchor)
            self._scaling = False
        self._sync_view_motion()

    def paintEvent(self, event: QPaintEvent) -> None:
        # The first frame prepares the cache. Measure subsequent frames separately.
        if self._warming_cache or self._zoom.state() != self._zoom.State.Running:
            self._warming_cache = False
            super().paintEvent(event)
            return
        start = time.perf_counter()
        super().paintEvent(event)
        # Skip intermediate frames of the current gesture for expensive graphs.
        if time.perf_counter() - start > 0.016:
            self._direct_zoom_until = time.monotonic() + 0.4

    def mousePressEvent(self, event: Any) -> None:
        self.cancel_zoom()
        if event.button() == Qt.MouseButton.RightButton:
            self._panning = True
            self._pan_start = event.position().toPoint()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: Any) -> None:
        if self._panning:
            position = event.position().toPoint()
            delta = position - self._pan_start
            self._pan_start = position
            self.horizontalScrollBar().setValue(
                self.horizontalScrollBar().value() - delta.x()
            )
            self.verticalScrollBar().setValue(
                self.verticalScrollBar().value() - delta.y()
            )
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: Any) -> None:
        if event.button() == Qt.MouseButton.RightButton and self._panning:
            self._panning = False
            self.unsetCursor()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        scene = self.scene()
        if event.key() == Qt.Key.Key_F2 and isinstance(scene, FlowScene):
            selected_nodes = [
                item for item in scene.selectedItems() if isinstance(item, NodeItem)
            ]
            if len(selected_nodes) == 1:
                self.rename_requested.emit(selected_nodes[0].model)
                event.accept()
                return
        if event.key() in {Qt.Key.Key_Delete, Qt.Key.Key_Backspace} and isinstance(
            scene, FlowScene
        ):
            scene.delete_selection()
            event.accept()
            return
        if event.key() == Qt.Key.Key_Escape and isinstance(scene, FlowScene):
            scene.cancel_connection()
            scene.clearSelection()
            event.accept()
            return
        super().keyPressEvent(event)

    def center_position(self) -> QPointF:
        return self.mapToScene(self.viewport().rect().center()) - QPointF(
            NODE_WIDTH / 2, NODE_HEIGHT / 2
        )
