"""Regression tests for FlowAI motion, rendering, event delivery and preferences."""

from __future__ import annotations

import os
import time
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent, QPoint, QPointF, QSettings, Qt
from PySide6.QtGui import QEnterEvent, QImage, QPainter, QWheelEvent
from PySide6.QtTest import QSignalSpy, QTest
from PySide6.QtWidgets import QApplication, QGraphicsItem, QLabel, QVBoxLayout, QWidget

from flowai.models import FlowEdge, FlowNode, Workflow
from flowai.ui import canvas
from flowai.ui.canvas import FlowScene, FlowView, NodeItem, NodeShadow
from flowai.ui.controls import AnimatedButton
from flowai.ui.log_panel import LogPanel
from flowai.ui.main_window import GeneratedFilesDialog, MainWindow
from flowai.ui.motion import AnimatedDialog, draw_spinner, reduced_motion
from flowai.ui.workspace_sidebar import WorkspaceSidebar
from flowai.workspaces import WorkspaceSession


@pytest.fixture
def app():
    inst = QApplication.instance() or QApplication([])
    old = inst.quitOnLastWindowClosed()
    inst.setQuitOnLastWindowClosed(False)
    yield inst
    inst.processEvents()
    inst.setQuitOnLastWindowClosed(old)


def process():
    for _ in range(4):
        QApplication.processEvents()


def wait_for(predicate, timeout=1500):
    end = time.monotonic() + timeout / 1000
    while not predicate() and time.monotonic() < end:
        QTest.qWait(10)
    assert predicate()


def stopped(anim):
    return anim.state() == anim.State.Stopped


@pytest.fixture
def widgets(app):
    opened = []

    def add(widget, width=500, height=320, *, show=True):
        opened.append(widget)
        widget.resize(width, height)
        if show:
            widget.show()
            process()
        return widget

    yield add
    for widget in reversed(opened):
        widget.close()
        widget.deleteLater()
    process()


@pytest.fixture
def graph(widgets):
    a = FlowNode.create("entry", 0, 0)
    b = FlowNode.create("executor", 410, 80)
    edge = FlowEdge.create(a.id, b.id)
    scene = FlowScene()
    scene.set_workflow(Workflow(nodes=[a, b], edges=[edge]))
    view = widgets(FlowView(scene), 880, 436)
    view.centerOn(320, 105)
    process()
    yield scene, view, a, b, edge
    scene.stop_animations()
    scene.set_workflow(Workflow())
    view.close()
    view.setScene(None)
    scene.deleteLater()


def wheel(view, delta, *, xy=(256, 143), pixels=0, horizontal=0):
    point = QPoint(*xy)
    event = QWheelEvent(
        QPointF(point),
        QPointF(view.viewport().mapToGlobal(point)),
        QPoint(0, pixels),
        QPoint(horizontal, delta),
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
        Qt.ScrollPhase.NoScrollPhase,
        False,
    )
    view.wheelEvent(event)
    return event


def test_initially_hidden_view_suspends_until_show(widgets):
    scene = FlowScene()
    node = FlowNode.create("executor")
    scene.set_workflow(Workflow(nodes=[node]))
    view = widgets(FlowView(scene), show=False)
    scene.set_node_status(node.id, "running")
    wait_for(lambda: not scene._running_timer.isActive())
    view.show()
    view.centerOn(110, 65)
    process()
    assert scene._running_timer.isActive()
    scene.reset_statuses()
    view.close()
    view.setScene(None)


@pytest.mark.parametrize("mode", ["hide", "minimize", "outside"])
def test_visibility_stops_and_resumes_without_losing_runtime(graph, mode):
    scene, view, a, b, edge = graph
    scene.set_active_edge(edge.id)
    scene.set_node_status(b.id, "running")
    scene.set_node_runtime(b.id, 2, time.monotonic())
    timer = scene._running_timer
    assert timer.isActive()
    if mode == "hide":
        view.hide()
    elif mode == "minimize":
        view.showMinimized()
    else:
        view.centerOn(3000, 2500)
    process()
    assert not timer.isActive()
    count = QSignalSpy(timer.timeout)
    scene.set_node_stage(b.id, 3, 6, "Test")
    scene.set_attention(a.id, True)
    QTest.qWait(55)
    assert count.count() == 0
    view.showNormal()
    view.centerOn(310, 105)
    process()
    assert timer.isActive()
    wait_for(lambda: count.count() > 0)
    assert scene.node_items[b.id].elapsed_seconds() >= 2.05
    scene.reset_statuses()
    assert not timer.isActive()


def test_secondary_view_keeps_animation_alive(graph, widgets):
    scene, first, a, _, _ = graph
    second = widgets(FlowView(scene), 440, 240)
    second.centerOn(110, 65)
    scene.set_attention(a.id, True)
    first.hide()
    process()
    assert scene._running_timer.isActive()
    second.hide()
    process()
    assert not scene._running_timer.isActive()
    first.show()
    process()
    assert scene._running_timer.isActive()
    second.setScene(None)


def test_only_visible_active_layers_advance(graph, monkeypatch):
    scene, view, a, b, _ = graph
    scene.node_items[b.id].setPos(3400, 3400)
    scene.set_node_status(a.id, "running")
    scene.set_attention(b.id, True)
    calls = []
    for nid, item in scene.node_items.items():
        monkeypatch.setattr(item, "advance_frame", lambda id_=nid: calls.append(id_))
    scene._update_running_nodes()
    assert calls == [a.id]
    calls.clear()
    view.centerOn(3500, 3500)
    scene._update_running_nodes()
    assert calls == [b.id]


def test_layer_appears_only_on_a_frame_and_is_reused(graph):
    scene, _view, a, _, _ = graph
    item = scene.node_items[a.id]
    scene.set_node_status(a.id, "running")
    scene.set_node_status(a.id, "success")
    assert item._motion_layer is None
    for _ in range(25):
        scene.set_node_status(a.id, "running")
        scene._update_running_nodes()
        layer = item._motion_layer
        assert layer.isVisible()
        assert layer.acceptedMouseButtons() == Qt.MouseButton.NoButton
        assert item.cacheMode() == QGraphicsItem.CacheMode.DeviceCoordinateCache
        assert not item.graphicsEffect().isEnabled()
        scene.set_node_status(a.id, "success")
        assert not layer.isVisible()
        assert item.graphicsEffect().isEnabled()
    assert (
        len([i for i in item.childItems() if isinstance(i, canvas.NodeMotionLayer)])
        == 1
    )


def test_overlay_geometry_does_not_steal_editing_or_port_hits(graph):
    scene, view, a, _, edge = graph
    item = scene.node_items[a.id]
    scene.set_node_status(a.id, "running")
    scene._update_running_nodes()
    process()
    assert item.resize_to(290, 205)
    assert item._motion_layer.boundingRect() == item.boundingRect()
    point = view.mapFromScene(item.scenePos() + QPointF(60, 50))
    QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=point)
    assert item.isSelected()
    start = item.output_port_item(edge.source_port).scenePos()
    assert scene.edge_items[edge.id].path().pointAtPercent(0) == start
    assert scene._input_port_at(item.input_port.scenePos()) is item.input_port
    assert not item.graphicsEffect().isEnabled()
    scene.begin_node_interaction(item)
    scene.set_node_status(a.id, "success")
    assert not item.graphicsEffect().isEnabled()
    scene.end_node_interaction(item)
    assert item.graphicsEffect().isEnabled()


def test_frame_cache_skips_static_title_and_task_paint(graph, monkeypatch):
    scene, _view, *_ = graph
    task = FlowNode.create("tasks_manager", 0, 0)
    task.config["tasks"] = [{"id": str(i), "prompt": f"Row {i}"} for i in range(12)]
    scene.set_workflow(Workflow(nodes=[task]))
    scene.set_task_states(
        task.id,
        [
            {"id": str(i), "status": "running" if i == 4 else "pending"}
            for i in range(12)
        ],
    )
    item = scene.node_items[task.id]
    assert item._running_rows == [4]
    calls = []
    real = item._paint_tasks

    def record(p):
        calls.append(True)
        return real(p)

    monkeypatch.setattr(item, "_paint_tasks", record)
    scene._running_timer.stop()
    scene._update_running_nodes()
    process()
    assert calls
    calls.clear()
    for _ in range(12):
        scene._update_running_nodes()
        process()
    assert not calls
    scene.set_task_states(task.id, [{"id": "4", "status": "completed"}])
    process()
    assert calls and not item._running_rows
    assert item.graphicsEffect().isEnabled()
    assert not scene._running_timer.isActive()


def test_overlay_removal_and_workflow_replacement(graph):
    scene, _view, a, b, edge = graph
    scene.set_attention(b.id, True)
    scene.set_active_edge(edge.id)
    scene._update_running_nodes()
    process()
    scene._remove_node(b.id)
    scene._update_running_nodes()
    assert not scene._running_timer.isActive()
    assert scene._active_edge is None
    scene.set_node_status(a.id, "running")
    scene._update_running_nodes()
    scene.set_workflow(Workflow())
    process()
    assert not scene._animated_nodes and not scene._running_timer.isActive()


@pytest.mark.parametrize("ratio", [1.0, 1.5, 2.0])
def test_scaled_graph_render_resizes_real_qt_layer_and_shadow(graph, ratio):
    scene, _view, _a, b, edge = graph
    scene.set_node_status(b.id, "running")
    scene.set_node_stage(b.id, 1, 6, "Stage")
    scene.set_active_edge(edge.id)
    scene._update_running_nodes()
    image = QImage(
        int(800 * ratio), int(320 * ratio), QImage.Format.Format_ARGB32_Premultiplied
    )
    image.setDevicePixelRatio(ratio)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        scene.render(
            painter, canvas.QRectF(0, 0, 800, 320), canvas.QRectF(-40, -40, 800, 320)
        )
    finally:
        painter.end()
    assert image.pixelColor(round(130 * ratio), round(125 * ratio)).alpha() == 255
    assert image.pixelColor(round(510 * ratio), round(210 * ratio)).alpha() == 255
    assert image.pixelColor(round(110 * ratio), round(174 * ratio)).alpha() > 0


def test_shadow_cache_size_is_independent_of_node_area(app):
    assert NodeShadow._mask().size().width() <= 64
    for width in range(200, 320):
        slices = NodeShadow._slices(width, 10_000.0)
        assert len(slices) == 8 and all(
            src.isValid() and dst.isValid() for dst, src in slices
        )
    assert NodeShadow._slices.cache_info().currsize <= 64


def test_stage_progress_interruption_and_new_iteration(graph, monkeypatch):
    scene, _view, a, *_ = graph
    now = [100.0]
    monkeypatch.setattr(canvas, "time", SimpleNamespace(monotonic=lambda: now[0]))
    scene.set_node_status(a.id, "running")
    item = scene.node_items[a.id]
    item.set_stage(1, 6, "A")
    assert item._stage_fraction(100) == pytest.approx(0)
    now[0] = 100.05
    current = item._stage_fraction(now[0])
    assert 0 < current < 1 / 6
    item.set_stage(3, 6, "B")
    assert item._stage_fraction(now[0]) == pytest.approx(current)
    assert item._stage_fraction(now[0], True) == 0.5
    assert item._stage_fraction(100.4) == 0.5
    item.set_stage(1, 6, "C")
    assert item._stage_fraction(now[0]) == 1 / 6
    item.set_stage(12, 4, "D")
    assert item._stage_fraction(101) == 1
    item.set_stage(0, 0, "")
    assert item._stage_fraction(101) == 0


def test_long_timing_history_reads_only_last_two(app):
    item = NodeItem(FlowNode.create("entry"))

    class NoCopy(list):
        def __iter__(self):
            raise AssertionError("Copy of all iterations")

    item.duration_history = NoCopy([1.0] * 10000)
    item.running_started_at = 80
    assert item._time_lines(83.5) == ["…  Time 10000: 1.0 s", "Time 10001: 3.5 s"]


def test_active_link_direction_cached_arrow_and_control_point(graph):
    scene, _view, _a, b, edge = graph
    item = scene.edge_items[edge.id]
    arrow = item._arrow
    assert arrow.count() == 3
    assert arrow[0].x() > arrow[1].x() and arrow[0].x() > arrow[2].x()
    assert (
        scene.node_items[b.id].input_port.scenePos() - arrow[0]
    ).manhattanLength() >= 7
    scene.set_active_edge(edge.id)
    scene._update_running_nodes()
    process()
    assert item._arrow is arrow
    control = item.add_control_point(item.path().pointAtPercent(0.5))
    control.setPos(356, 202)
    assert item._arrow is not arrow
    scene.node_items[b.id].setPos(710, 86)
    assert item.path().currentPosition() == scene.node_items[b.id].input_port.scenePos()
    item.remove_control_point(control)
    assert item._arrow.count() == 3


@pytest.mark.parametrize("moment", [0.0, 1.15, 50_000_000.2, 10**11 + 0.123])
def test_spinner_accepts_long_uptime(app, moment):
    image = QImage(20, 20, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        draw_spinner(
            painter, canvas.QRectF(3, 3, 13, 13), canvas.QColor("#60A5FA"), moment
        )
    finally:
        painter.end()
    assert any(image.pixelColor(x, 9).alpha() > 0 for x in range(20))


def test_smooth_wheel_keeps_anchor_and_accumulates_steps(graph):
    _scene, view, *_ = graph
    anchor = QPoint(256, 143)
    before = view.mapToScene(anchor)
    for i in range(4):
        assert wheel(view, 120).isAccepted()
        assert not stopped(view._zoom)
        view._zoom.setCurrentTime(30)
        assert view.transform().m11() > 1
        assert (view.mapFromScene(before) - anchor).manhattanLength() <= 3
    wait_for(lambda: stopped(view._zoom))
    assert view.transform().m11() == pytest.approx(1.15**4)
    assert (view.mapFromScene(before) - anchor).manhattanLength() <= 4
    wheel(view, -120)
    wait_for(lambda: stopped(view._zoom))
    assert view.transform().m11() == pytest.approx(1.15**3)
    assert not view._cached_nodes


def test_touchpad_reuses_static_pixels_and_restores_native_text(graph, monkeypatch):
    scene, view, a, *_ = graph
    item = scene.node_items[a.id]
    frames = []
    original = NodeItem._paint_details

    def count(node, *args):
        frames.append(node.model.id)
        return original(node, *args)

    monkeypatch.setattr(NodeItem, "_paint_details", count)
    center = view.viewport().rect().center()
    where = (center.x(), center.y())
    wheel(view, 18, pixels=18, xy=where)
    process()
    assert item.cacheMode() == QGraphicsItem.CacheMode.ItemCoordinateCache
    assert item.input_port.cacheMode() == QGraphicsItem.CacheMode.ItemCoordinateCache
    assert a.id in frames
    frames.clear()
    for delta in (18, 18, -18, -18):
        wheel(view, delta, pixels=delta, xy=where)
        process()
    assert not frames
    assert view._zoom_settle.isActive()
    wait_for(lambda: not view._cached_nodes)
    process()
    assert a.id in frames
    assert item.cacheMode() == QGraphicsItem.CacheMode.DeviceCoordinateCache
    assert item.input_port.cacheMode() == QGraphicsItem.CacheMode.DeviceCoordinateCache
    first = view.viewport().grab().toImage()
    for node in scene.node_items.values():
        node.update()
    process()
    assert first == view.viewport().grab().toImage()


def test_zoom_cache_skips_shared_scene_and_giant_items(graph, widgets):
    scene, view, a, b, _ = graph
    peer = widgets(FlowView(scene))
    wheel(view, 10, pixels=10)
    assert not view._cached_nodes
    peer.close()
    peer.setScene(None)
    scene.node_items[b.id].resize_to(1800, 1500)
    wheel(view, 10, pixels=10)
    assert a.id in view._cached_nodes and b.id not in view._cached_nodes
    scene._remove_node(a.id)
    view.cancel_zoom()
    assert not view._cached_nodes and not view._zoom_settle.isActive()
    process()


def test_zoom_changes_long_gesture_resolution_and_survives_replacement(graph):
    scene, view, a, b, _ = graph
    wheel(view, 24, pixels=24)
    scale = view._cache_scale
    for _ in range(6):
        wheel(view, 120, pixels=120)
    assert view._cache_scale > scale
    scene.set_workflow(Workflow(nodes=[a, b]))
    assert not view._cached_nodes and not view._zoom_settle.isActive()
    assert (
        scene.node_items[a.id].cacheMode()
        == QGraphicsItem.CacheMode.DeviceCoordinateCache
    )
    process()


def test_touchpad_horizontal_noop_limits_and_fit_outside_range(graph):
    _scene, view, *_ = graph
    assert not wheel(view, 0, horizontal=120).isAccepted()
    assert view.transform().m11() == 1
    wheel(view, 0, pixels=30)
    assert stopped(view._zoom)
    assert view.transform().m11() == pytest.approx(1.15**0.25)
    for _ in range(14):
        wheel(view, 120, pixels=20)
    assert view.transform().m11() == pytest.approx(2.5)
    for _ in range(30):
        wheel(view, -120, pixels=-20)
    assert view.transform().m11() == pytest.approx(0.25)
    view.scale(0.4, 0.4)
    wheel(view, -120, pixels=-20)
    assert view.transform().m11() == pytest.approx(0.1)
    wheel(view, 120, pixels=20)
    assert view.transform().m11() == pytest.approx(0.115)
    assert not view._cached_nodes


@pytest.mark.parametrize("interrupt", ["workflow", "mouse", "hide"])
def test_wheel_cancels_on_change_of_context(graph, interrupt):
    scene, view, *_ = graph
    wheel(view, 120)
    view._zoom.setCurrentTime(35)
    current = view.transform().m11()
    if interrupt == "workflow":
        scene.set_workflow(Workflow())
    elif interrupt == "mouse":
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=QPoint(25, 25))
    else:
        view.hide()
    assert stopped(view._zoom)
    assert not view._cached_nodes
    QTest.qWait(145)
    assert view.transform().m11() == pytest.approx(current)


def test_heavy_graph_and_minimal_mode_skip_extra_zoom_frames(graph):
    scene, view, a, b, edge = graph
    view._direct_zoom_until = time.monotonic() + 1
    wheel(view, 120)
    assert stopped(view._zoom)
    assert view.transform().m11() == pytest.approx(1.15)
    view._direct_zoom_until = 0
    scene.set_node_status(b.id, "running")
    scene.set_active_edge(edge.id)
    scene.set_attention(a.id, True)
    scene.set_reduced_motion(True)
    wheel(view, -120)
    assert stopped(view._zoom)
    assert view.transform().m11() == pytest.approx(1)
    assert scene.edge_items[edge.id].is_active
    assert not scene._running_timer.isActive()
    scene.set_node_runtime(b.id, 0, time.monotonic())
    assert scene._running_timer.isActive() and scene._running_timer.interval() == 100
    scene.set_node_runtime(b.id, 0.15)
    assert not scene._running_timer.isActive()
    scene.set_reduced_motion(False)
    assert scene._running_timer.isActive() and scene._running_timer.interval() <= 17


def test_hover_reverses_continuously_and_ignores_duplicate_enter(widgets):
    button = widgets(AnimatedButton("Run", color="#5D50F0"), 130, 38)
    button._reset_motion()
    evt = QEnterEvent(QPointF(2, 2), QPointF(2, 2), QPointF(2, 2))
    button.enterEvent(evt)
    button._hover_animation.setCurrentTime(31)
    level = button.hover_progress
    assert 0 < level < 1
    button.enterEvent(evt)
    assert button._hover_animation.currentTime() == 31
    button.leaveEvent(QEvent(QEvent.Type.Leave))
    assert button._hover_animation.startValue() == pytest.approx(level)
    assert button._hover_animation.duration() < 120
    wait_for(lambda: stopped(button._hover_animation))
    assert button.hover_progress == 0


def test_quick_click_and_keyboard_feedback_do_not_retrigger_action(widgets):
    button = widgets(AnimatedButton("Next", variant="primary"), 150, 40)
    clicks = QSignalSpy(button.clicked)
    size = button.size()
    QTest.mouseClick(button, Qt.MouseButton.RightButton)
    assert stopped(button._press_animation) and clicks.count() == 0
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    assert clicks.count() == 1
    assert not stopped(button._press_animation)
    wait_for(lambda: stopped(button._press_animation) and button.press_progress == 0)
    button.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyPress(button, Qt.Key.Key_Space)
    wait_for(lambda: button.press_progress == 1)
    QTest.keyRelease(button, Qt.Key.Key_Space)
    wait_for(lambda: button.press_progress == 0)
    assert clicks.count() == 2
    assert size == button.size()


@pytest.mark.parametrize("action", ["hide", "disable"])
def test_button_does_not_keep_pressed_state(widgets, action):
    button = widgets(AnimatedButton("Mode", variant="ghost"), 120, 40)
    QTest.mousePress(button, Qt.MouseButton.LeftButton)
    button._press_animation.setCurrentTime(30)
    assert button.press_progress > 0
    if action == "hide":
        button.hide()
    else:
        button.setEnabled(False)
    assert button.press_progress == button.hover_progress == 0
    assert stopped(button._press_animation) and stopped(button._hover_animation)
    button.setEnabled(True)
    button.show()
    QTest.mouseRelease(button, Qt.MouseButton.LeftButton)
    process()
    assert not button.isDown()


def test_minimal_mode_controls_have_direct_feedback_without_tweens(widgets):
    button = widgets(AnimatedButton("Start"), 125, 36)
    button._reset_motion()
    button.setProperty("reducedMotion", True)
    button.enterEvent(QEnterEvent(QPointF(), QPointF(), QPointF()))
    assert button.hover_progress == 1 and stopped(button._hover_animation)
    QTest.mousePress(button, Qt.MouseButton.LeftButton)
    assert button.press_progress == 1 and stopped(button._press_animation)
    QTest.mouseRelease(button, Qt.MouseButton.LeftButton)
    assert button.press_progress == 0 and stopped(button._press_animation)


def test_log_burst_one_batch_and_no_idle_wakeups(widgets):
    panel = widgets(LogPanel())
    assert not panel._activity_timer.isActive()
    assert not panel._spinner_timer.isActive()
    flush = QSignalSpy(panel._activity_timer.timeout)
    for n in range(90):
        panel.append_entry({"text": f"Entry {n}"})
        panel.set_activity(f"Request {n}", "#F97316")
    wait_for(lambda: bool(flush.count()))
    assert flush.count() == 1
    lines = panel.view.toPlainText()
    assert "Entry 0" in lines and "Entry 89" in lines
    assert panel.activity_label.text() == "Request 89"
    assert panel.activity_label.graphicsEffect() is None
    assert not panel._activity_timer.isActive()
    assert panel._spinner_timer.isActive()
    panel.set_activity("", "")
    panel.flush_activity()
    assert panel.activity_label.isHidden()
    assert not panel._spinner_timer.isActive()
    QTest.qWait(135)
    assert flush.count() == 1


def test_switching_log_cancels_pending_old_activity(widgets):
    panel = widgets(LogPanel())
    panel.set_activity("Legacy", "#ABABAB")
    panel.flush_activity()
    panel.append_entry({"text": "A"})
    panel.set_activity("A", "")
    panel.render_entries([{"text": "New log"}])
    QTest.qWait(155)
    assert not panel._activity_timer.isActive()
    assert not panel._spinner_timer.isActive()
    assert panel.activity_label.isHidden()
    assert panel.view.toPlainText().endswith("New log")
    assert "A" not in panel.view.toPlainText()


def test_no_live_animation_for_hidden_minimized_or_reduced_log(widgets):
    panel = widgets(LogPanel())
    panel.set_activity("Done", "")
    panel.flush_activity()
    assert panel._spinner_timer.isActive()
    panel.hide()
    panel.append_entry({"text": "during execution"})
    wait_for(lambda: "during execution" in panel.view.toPlainText())
    assert not panel._spinner_timer.isActive()
    panel.show()
    process()
    assert panel._spinner_timer.isActive()
    panel.showMinimized()
    process()
    panel.set_activity("One more step", "")
    panel.flush_activity()
    assert not panel._spinner_timer.isActive()
    panel.showNormal()
    process()
    assert panel._spinner_timer.isActive()
    panel.setProperty("reducedMotion", True)
    panel.sync_motion()
    assert not panel._spinner_timer.isActive()
    assert not panel.activity_label.isHidden()
    panel.append_entry({"text": "1"})
    panel.flush_log()
    assert not panel._activity_timer.isActive()


@pytest.mark.parametrize("size", [(270, 570), (800, 180)])
def test_sidebar_filters_scroll_and_rebuild_without_changing_text(widgets, size):
    sidebar = widgets(WorkspaceSidebar(), *size)
    sessions = [WorkspaceSession(display_name=f"Flow {i}") for i in range(30)]
    sidebar.set_sessions(sessions, sessions[0].id)
    process()
    assert not sidebar.spinner_timer.isActive()
    sessions[0].run_state = "running"
    sidebar.set_sessions(sessions, sessions[0].id)
    process()
    icon = sidebar._cards[sessions[0].id].status_icon
    assert sidebar._visible_spinners == [icon]
    stable = icon.text(), icon.toolTip(), icon.sizeHint()
    assert sidebar.spinner_timer.isActive()
    QTest.qWait(90)
    assert stable == (icon.text(), icon.toolTip(), icon.sizeHint())
    assert sidebar.list_widget.horizontal_layout == (size[0] > size[1])
    first = sidebar.list_widget.item(0)
    sidebar.list_widget.scrollToItem(sidebar.list_widget.item(29))
    process()
    assert not sidebar.list_widget.visualItemRect(first).intersects(
        sidebar.list_widget.viewport().rect()
    )
    assert not sidebar.spinner_timer.isActive()
    sidebar.list_widget.scrollToItem(first)
    process()
    assert sidebar.spinner_timer.isActive()
    sidebar.search.setText("Flow 29")
    process()
    assert not sidebar.spinner_timer.isActive()
    sidebar.search.clear()
    sidebar.list_widget.scrollToItem(first)
    process()
    assert sidebar.spinner_timer.isActive()
    sidebar.hide()
    assert not sidebar.spinner_timer.isActive()
    sidebar.show()
    process()
    assert sidebar.spinner_timer.isActive()
    sidebar.set_sessions([], None)
    process()
    assert not sidebar._visible_spinners and not sidebar._running_items
    assert not sidebar.spinner_timer.isActive()


def test_sidebar_running_state_switch_and_horizontal_layout(widgets):
    sidebar = widgets(WorkspaceSidebar(), 800, 180)
    sessions = [
        WorkspaceSession(display_name=f"Project {i}", run_state="running")
        for i in range(20)
    ]
    sidebar.set_sessions(sessions, sessions[0].id)
    process()
    assert sidebar.list_widget.horizontal_layout
    assert 0 < len(sidebar._visible_spinners) < len(sessions)
    sidebar.showMinimized()
    process()
    assert not sidebar.spinner_timer.isActive()
    sidebar.showNormal()
    process()
    assert sidebar.spinner_timer.isActive()
    sidebar.setProperty("reducedMotion", True)
    sidebar.sync_motion()
    assert not sidebar.spinner_timer.isActive()
    assert sidebar._cards[sessions[0].id].status_icon.property("state") == "running"
    sidebar.setProperty("reducedMotion", False)
    for state, symbol in [("paused", "Ⅱ"), ("failed", "✕"), ("idle", "")]:
        for session in sessions:
            session.run_state = state
        sidebar.set_sessions(sessions, None)
        assert not sidebar.spinner_timer.isActive()
        assert sidebar._cards[sessions[0].id].status_icon.text() == symbol


def test_dialog_close_mid_animation_returns_to_position_and_cleans_up(widgets):
    dialog = widgets(AnimatedDialog(), 330, 240, show=False)
    label = QLabel("Test", dialog)
    QVBoxLayout(dialog).addWidget(label)
    dialog.move(118, 170)
    dialog.show()
    group = dialog._appear_animation
    assert group.animationCount() >= 1
    end = group.animationAt(group.animationCount() - 1).endValue()
    group.setCurrentTime(24)
    dialog.hide()
    assert stopped(group)
    assert dialog.pos() == end
    assert dialog.graphicsEffect() is None
    dialog.show()
    process()
    assert dialog._appear_animation is group
    assert dialog.pos() == end
    assert dialog.windowOpacity() == 1.0


def test_reduced_dialog_prefs_are_local_to_window_and_inherited(widgets):
    owner = widgets(QWidget())
    owner.setProperty("reducedMotion", True)
    child = widgets(AnimatedDialog(owner), 200, 100)
    assert reduced_motion(child)
    assert child._appear_animation.animationCount() == 0
    other = widgets(QWidget())
    assert not reduced_motion(other)


def test_files_timer_only_while_dialog_is_visible(widgets):
    session = WorkspaceSession(display_name="Only test")
    dialog = widgets(GeneratedFilesDialog(session), show=False)
    assert not dialog.refresh_timer.isActive()
    dialog.show()
    process()
    assert dialog.refresh_timer.isActive()
    dialog.reject()
    assert not dialog.refresh_timer.isActive()
    dialog.show()
    assert dialog.refresh_timer.isActive()


def test_menu_persists_motion_preference_and_updates_all_visible_areas(
    widgets, tmp_path, monkeypatch
):
    ini = QSettings(str(tmp_path / "prefs.ini"), QSettings.Format.IniFormat)

    def main():
        win = MainWindow(
            check_account_on_start=False, restore_workspaces=False, settings=ini
        )
        monkeypatch.setattr(win, "_notify_user", lambda *args: None)
        return widgets(win, 1300, 850)

    win = main()
    assert win.full_motion_action.isChecked()
    assert not win.reduced_motion_action.isChecked()
    assert not win.scene.reduced_motion
    win.log_dock.show()
    win.log_panel.set_activity("Loading", "")
    win.log_panel.flush_activity()
    win.workspace_dock.show()
    s = WorkspaceSession(display_name="Synthetic", run_state="running")
    win.workspace_sidebar.set_sessions([s], s.id)
    process()
    win.reduced_motion_action.trigger()
    process()
    assert (
        win.reduced_motion_action.isChecked() and not win.full_motion_action.isChecked()
    )
    assert win.scene.reduced_motion
    assert reduced_motion(win.log_panel)
    assert not win.log_panel._spinner_timer.isActive()
    assert not win.workspace_sidebar.spinner_timer.isActive()
    assert ini.value("view/reduced_motion", type=bool)
    win.close()
    reopened = main()
    assert reopened.scene.reduced_motion
    assert reopened.reduced_motion_action.isChecked()
    reopened.full_motion_action.trigger()
    assert not reopened.scene.reduced_motion
    assert not ini.value("view/reduced_motion", type=bool)


def test_extended_canvas_keeps_distant_nodes_accessible_after_zoom_and_resize(graph):
    scene, view, *_ = graph
    first = FlowNode.create("entry", -7030, -9010)
    last = FlowNode.create("executor", 2170, 5040)
    edge = FlowEdge.create(first.id, last.id)
    edge.control_points = [{"x": 8700.0, "y": 6200.0}]
    workflow = Workflow(nodes=[first, last], edges=[edge])
    original = workflow.to_dict()
    scene.set_workflow(workflow)
    assert scene.sceneRect().contains(scene.edge_items[edge.id].sceneBoundingRect())
    for node in [first, last]:
        item = scene.node_items[node.id]
        view.centerOn(item)
        process()
        viewport = view.mapToScene(view.viewport().rect()).boundingRect()
        assert viewport.contains(item.sceneBoundingRect())
        scene.set_node_status(node.id, "running")
        assert scene._running_timer.isActive()
        scene.set_node_status(node.id, "success")
    assert workflow.to_dict() == original
    item.setPos(12_000, 9300)
    item.resize_to(1550, 1850)
    assert scene.sceneRect().contains(item.sceneBoundingRect())
    extra = scene.add_node("executor", QPointF(-15_100, -800))
    assert scene.sceneRect().contains(scene.node_items[extra.id].sceneBoundingRect())
    control = scene.edge_items[edge.id].control_point_items[0]
    control.setPos(18_000, 6400)
    assert scene.sceneRect().contains(control.scenePos())
    scene.set_workflow(Workflow())
    assert scene.sceneRect() == canvas.DEFAULT_CANVAS


def test_visible_set_changes_only_on_geometry_changes(graph, monkeypatch):
    scene, view, _a, b, edge = graph
    scene.set_node_status(b.id, "running")
    scene.set_active_edge(edge.id)
    item = scene.node_items[b.id]
    assert scene._frame_nodes == {b.id: item}
    assert scene._frame_edge is scene.edge_items[edge.id]
    with monkeypatch.context() as patch:
        patch.setattr(
            scene, "_on_screen", lambda obj: pytest.fail("Repeated visibility scan")
        )
        for _ in range(60):
            scene._update_running_nodes()
    scene.set_active_edge("")
    item.setPos(2100, 80)
    assert not scene._frame_nodes and not scene._running_timer.isActive()
    item.setPos(410, 80)
    assert scene._running_timer.isActive()
    view.centerOn(1910, 100)
    assert not scene._running_timer.isActive()
    item.resize_to(1700, 170)
    assert scene._running_timer.isActive()
    scene.reset_statuses()
    assert not scene._frame_nodes and scene._frame_edge is None
    assert not scene._running_timer.isActive()


def test_cached_ports_track_changes_and_accept_new_connection_target(graph):
    scene, view, _a, b, _edge = graph
    port = scene.node_items[b.id].input_port
    assert port.cacheMode() == QGraphicsItem.CacheMode.DeviceCoordinateCache
    before = view.viewport().grab().toImage()
    port.set_connection_target(True)
    process()
    during = view.viewport().grab().toImage()
    assert before != during
    port.set_connection_target(False)
    process()
    assert before == view.viewport().grab().toImage()


def test_toolbar_icons_and_stop_position_survive_run_pause_resume(widgets, tmp_path):
    win = MainWindow(
        check_account_on_start=False,
        restore_workspaces=False,
        settings=QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat),
    )
    win.new_workflow()
    widgets(win, 1400, 800)
    current = win.current_workspace
    win.dirty = current.dirty = False
    origin = win.stop_button.geometry()
    try:
        for state in ["running", "paused", "running", "completed"]:
            current.run_state = state
            current.run_worker = current.run_thread = (
                object() if state != "completed" else None
            )
            win._update_workspace_actions()
            process()
            assert win.stop_button.geometry() == origin
            for button in [
                win.run_button,
                win.stop_button,
                win.files_button,
                win.stats_button,
            ]:
                assert not button.icon().isNull()
            assert win.run_button.text() == "Run" and win.stop_button.text() == "Stop"
            assert win.run_action.text() == "▶ Run"
            assert win.pause_button.text() == (
                "▶ Resume" if state == "paused" else "Ⅱ Pause"
            )
    finally:
        current.run_worker = current.run_thread = None
        current.run_state = "idle"


def test_empty_task_update_resets_visible_rows_and_stops_animation(graph):
    scene, *_ = graph
    manager = FlowNode.create("tasks_manager", 200, 0)
    manager.config["tasks"] = [{"id": "step", "prompt": "Stage"}]
    scene.set_workflow(Workflow(nodes=[manager]))
    item = scene.node_items[manager.id]
    scene.set_task_states(manager.id, [{"id": "step", "status": "running"}])
    assert scene._running_timer.isActive()
    scene._update_running_nodes()
    scene.set_task_states(manager.id, [])
    assert not scene._running_timer.isActive()
    assert not item.has_active_task()
    assert item.task_states == item._configured_task_states()
    assert not item._motion_layer.isVisible()


def test_restored_task_waits_for_resume_and_freezes_again_on_pause(widgets, tmp_path):
    from flowai.engine import RunCheckpoint
    from flowai.persistence import save_workflow
    from flowai.run_history import save_checkpoint

    manager = FlowNode.create("tasks_manager", 0, 0)
    manager.config["tasks"] = [
        {"id": "first", "prompt": "Completed"},
        {"id": "next", "prompt": "Saved step"},
    ]
    executor = FlowNode.create("executor", 340, 0)
    edge = FlowEdge.create(manager.id, executor.id, "next")
    source = Workflow(nodes=[manager, executor], edges=[edge])
    project = save_workflow(source, tmp_path / "test.flowai.json")
    ck = RunCheckpoint()
    ck.started = True
    ck.active_node_id = executor.id
    ck.task_progress[manager.id] = {
        "active_task_id": "next",
        "completed_task_ids": ["first"],
    }
    save_checkpoint(
        tmp_path / "runs" / "20260823-120000-000000",
        ck,
        project_path=project,
        request={},
    )
    win = MainWindow(
        check_account_on_start=False,
        restore_workspaces=False,
        settings=QSettings(str(tmp_path / "ui.ini"), QSettings.Format.IniFormat),
    )
    session = WorkspaceSession(display_name="Test", project_path=project)
    win.workspace_sessions.append(session)
    widgets(win, 1400, 800)
    win.select_workspace(session.id)
    process()
    scene = win.scene
    assert session.run_state == "stopped"
    item = scene.node_items[manager.id]
    assert item.has_active_task()
    assert scene._on_screen(item)
    assert not scene._running_timer.isActive()
    win._handle_run_event(session.id, {"type": "run_resumed"})
    scene.set_active_edge(edge.id)
    scene._update_running_nodes()
    assert scene._running_timer.isActive()
    assert item._motion_layer.isVisible()
    win._handle_run_event(session.id, {"type": "run_paused"})
    assert not scene._running_timer.isActive()
    assert item.has_active_task() and not item._motion_layer.isVisible()
    scene.set_attention(executor.id, True)
    assert scene._running_timer.isActive()
    assert manager.id not in scene._frame_nodes
    scene.set_attention(executor.id, False)
    assert not scene._running_timer.isActive()
    win._handle_run_event(session.id, {"type": "run_resumed"})
    assert scene._running_timer.isActive()
    win._handle_run_event(session.id, {"type": "run_cancelled"})
    assert not scene._running_timer.isActive()
    assert session.checkpoint.task_progress[manager.id]["active_task_id"] == "next"
    win.dirty = session.dirty = False


def test_result_root_cache_expires_between_turns_and_does_not_cache_files(
    widgets, tmp_path, monkeypatch
):
    win = widgets(
        MainWindow(
            check_account_on_start=False,
            restore_workspaces=False,
            settings=QSettings(str(tmp_path / "roots.ini"), QSettings.Format.IniFormat),
        ),
        show=False,
    )
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    a = WorkspaceSession(
        display_name="A", project_path=first / "a.json", workflow=Workflow()
    )
    b = WorkspaceSession(
        display_name="B", project_path=second / "b.json", workflow=Workflow()
    )
    real = Workflow.resolved_workspace
    calls = []

    def record(self, path):
        calls.append(path)
        return real(self, path)

    monkeypatch.setattr(Workflow, "resolved_workspace", record)
    result = {"data": {"answer": ["ready.txt", "ready.txt", "nested/no-file"]}}
    assert win._existing_result_files(a, result) == []
    sample = first / "ready.txt"
    sample.write_text("example", encoding="utf8")
    assert win._existing_result_files(a, result) == [str(sample.resolve())]
    assert win._existing_result_files(b, result) == []
    assert len(calls) == 2
    sample.unlink()
    assert win._existing_result_files(a, result) == []
    process()
    assert not win._result_roots
    assert win._existing_result_files(a, result) == [] and len(calls) == 3
    a.project_path = second / "saved-as.json"
    assert win._existing_result_files(a, result) == [] and calls[-1] == a.project_path
    assert len(calls) == 4


def test_plain_checkpoint_preserves_log_and_extra_counts(widgets, tmp_path):
    win = widgets(
        MainWindow(
            check_account_on_start=False,
            restore_workspaces=False,
            settings=QSettings(
                str(tmp_path / "states.ini"), QSettings.Format.IniFormat
            ),
        ),
        show=False,
    )
    win.new_workflow()
    s = win.current_workspace
    win.dirty = s.dirty = False
    from flowai.engine import RunCheckpoint

    raw = RunCheckpoint().to_dict()
    event = {
        "type": "checkpoint_updated",
        "message": "State saved",
        "checkpoint": raw,
    }
    win._handle_run_event(s.id, event)
    assert s.checkpoint.to_dict() == raw
    assert s.run_events[-1] == {
        "type": "checkpoint_updated",
        "message": "State saved",
    }
    assert s.log_entries[-1]["text"] == "State saved"
    win._handle_run_event(s.id, {**event, "port_counts": {"branch:true": 3}})
    assert s.port_counts == {"branch:true": 3}
    assert [x["text"] for x in s.log_entries[-2:]] == ["State saved"] * 2
    win.log_panel.flush_log()
    assert win.log_panel.view.toPlainText().count("State saved") == 2


def test_dash_pixels_move_from_output_towards_input_and_freeze_on_request(
    graph, monkeypatch
):
    scene, _, _a, b, edge = graph
    scene.node_items[b.id].setPos(520, 0)
    link = scene.edge_items[edge.id]
    scene.set_active_edge(edge.id)

    def scan(moment):
        monkeypatch.setattr(canvas, "time", SimpleNamespace(monotonic=lambda: moment))
        image = QImage(550, 130, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        try:
            link.paint(painter, None)
        finally:
            painter.end()
        return [image.pixelColor(x, 65).alpha() for x in range(242, 465)]

    first = scan(100)
    later = scan(100.1)
    # 20 dash units/s * 2.6 px * .1s = 5.2 px forward.
    forward = sum(abs(first[i] - later[i + 5]) for i in range(10, 200))
    backward = sum(abs(first[i] - later[i - 5]) for i in range(10, 200))
    assert forward < backward / 3
    scene.set_reduced_motion(True)
    assert scan(10) == scan(10.3)


def test_hover_does_not_move_layout_or_repaint_for_identical_values(
    widgets, monkeypatch
):
    btn = widgets(AnimatedButton("Save", color="#2468AA"), 130, 42)
    btn._reset_motion()
    before = btn.geometry()
    calls = []
    monkeypatch.setattr(btn, "update", lambda: calls.append(1))
    btn.set_hover_progress(0.75)
    btn.set_hover_progress(0.75)
    btn.set_press_progress(1.0)
    btn.set_press_progress(1)
    assert calls == [1, 1] and btn.geometry() == before


def test_detached_nodes_and_port_wrappers_are_collectible(app):
    import gc
    import weakref

    refs = []

    def populate():
        for kind in ("result", "entry", "tasks_manager", "executor"):
            item = NodeItem(FlowNode.create(kind))
            item.set_status("running")
            item.advance_frame()
            assert item.input_port.node_item is item
            refs.extend(
                weakref.ref(obj) for obj in [item, item.input_port, item._motion_layer]
            )

    populate()
    process()
    gc.collect()
    assert not any(ref() is not None for ref in refs)


def test_xy_signals_update_paths_and_history_once_per_gesture(graph):
    scene, _, a, _, edge = graph
    item = scene.node_items[a.id]
    path = scene.edge_items[edge.id]
    spy = QSignalSpy(scene.model_changed)
    item.setPos(17.5, 53.125)
    assert spy.count() == 1
    assert a.x == 17.5 and a.y == round(53.125, 2)
    assert (
        path.path().pointAtPercent(0)
        == item.output_port_item(edge.source_port).scenePos()
    )
    item.setX(10)
    item.setY(11)
    assert spy.count() == 3
    scene.begin_node_interaction(item)
    for i in range(60):
        item.setPos(13 + i, 18 + i)
    assert spy.count() == 3
    scene.end_node_interaction(item)
    assert spy.count() == 4
    p = path.add_control_point(path.path().pointAtPercent(0.5))
    assert p.edge is path
    before = spy.count()
    p.setPos(327.5, 235.5)
    assert spy.count() == before + 1
    assert edge.control_points[0] == {"x": 327.5, "y": 235.5}
    path.remove_control_point(p)
    p.setPos(23, 28)
    assert edge.control_points == [] and spy.count() == before + 1
