from __future__ import annotations

from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QVBoxLayout,
    QWidget,
)

from ..codex_adapter import CodexAdapter
from ..codex_auth import available_models
from ..grill import GrillOutcome
from ..mcp.client_config import PROJECT_ROOT, flowai_server_config
from ..models import FlowNode, Workflow
from ..persistence import load_workflow
from ..project_layout import isolated_flow_path
from .attachments import AttachmentListWidget
from .controls import AnimatedButton
from .grill_dialog import GrillDialog
from .log_panel import LogPanel
from .motion import AnimatedDialog

COMPOSER_INSTRUCTIONS = (
    "Build a Flow for FlowAI using the MCP server “flowai”. "
    "Follow this sequence: "
    "1) Call list_guides and read all guides to understand how "
    "nodes work and which connections are valid. "
    "2) Call list_node_kinds for the exact configuration fields. "
    "3) Call list_flows on the specified folder of existing Flows. If available, "
    "read one or two examples to match the style of their instructions. "
    "4) Inspect the user's workspace so tasks refer to "
    "real paths and files. "
    "Treat the user's attachments as primary context. Inspect them "
    "and add absolute paths to the attachments of nodes or tasks "
    "that need those files during execution. "
    "5) Build the Flow with create_flow / add_node / set_node_config / "
    "set_tasks / connect_nodes. Call auto_layout, then validate_flow, and "
    "fix all errors. "
    "6) Only after successful validation, call save_flow with the exact requested path. "
    "Use detailed, specific tasks like those in the reference Flows. Explain what to do, "
    "which files to use and how to determine whether the result is acceptable."
)

EDITOR_INSTRUCTIONS = (
    "Edit the specific open Flow in FlowAI using the MCP server "
    "“flowai”. Follow this sequence: "
    "1) Call list_guides and read every guide in full. "
    "2) Call read_flow for the exact requested path to understand the existing "
    "graph. Call load_flow on that same path. Do not create a new Flow. "
    "3) Call list_node_kinds and describe_node_kind as needed. "
    "4) Change only what the user requests. Preserve IDs, configuration, "
    "coordinates and control_points for parts that do not need rebuilding. "
    "5) Use set_flow_config, set_node_title, set_node_position, "
    "set_node_config, set_tasks, add_node, remove_node, connect_nodes, "
    "remove_edge, set_edge_config and set_edge_control_points. Call auto_layout "
    "only if the topology changed or the user requested a new layout. "
    "6) Check the final draft with read_draft. Resolve line crossings "
    "as described in the guide, run validate_flow and fix every error. "
    "7) Only after successful validation, call save_flow with the exact same path. "
    "Do not edit JSON directly or save the result to a different file."
)

REASONING_EFFORTS = (
    ("No reasoning", "none"),
    ("Low", "low"),
    ("Medium", "medium"),
    ("High", "high"),
    ("Very high", "xhigh"),
    ("Maximum", "max"),
)


class ComposerWorker(QObject):
    activity = Signal(object)
    completed = Signal(str)
    failed = Signal(str)

    def __init__(
        self,
        prompt: str,
        model: str,
        workspace: Path,
        target: Path,
        reasoning_effort: str = "medium",
        attachments: list[Path] | None = None,
        edit_existing: bool = False,
    ) -> None:
        super().__init__()
        self.prompt = prompt
        self.model = model
        self.workspace = workspace
        self.target = target
        self.reasoning_effort = reasoning_effort
        self.attachments = list(attachments or [])
        self.edit_existing = edit_existing
        self._codex: CodexAdapter | None = None

    def cancel(self) -> None:
        if self._codex is not None:
            self._codex.cancel_active()

    @Slot()
    def run(self) -> None:
        try:
            original_contents = (
                self.target.read_bytes()
                if self.edit_existing and self.target.is_file()
                else None
            )
            attachment_list = (
                "\n".join(f"- {path}" for path in self.attachments)
                if self.attachments
                else "None"
            )
            with CodexAdapter() as codex:
                self._codex = codex
                codex.run_agent(
                    prompt=(
                        f"# User request\n{self.prompt}\n\n"
                        f"# Workspace\n{self.workspace}\n\n"
                        f"# Existing Flows folder\n{PROJECT_ROOT}\n\n"
                        f"# User attachments\n{attachment_list}\n\n"
                        f"# Required output path\n{self.target}\n\n"
                        + (
                            "Load, edit, validate and save this specific Flow "
                            "at the same path."
                            if self.edit_existing
                            else "Create, validate and save the Flow at this exact path."
                        )
                    ),
                    developer_instructions=(
                        EDITOR_INSTRUCTIONS
                        if self.edit_existing
                        else COMPOSER_INSTRUCTIONS
                    ),
                    model=self.model,
                    sandbox="read-only",
                    workspace=self.workspace,
                    reasoning_effort=self.reasoning_effort,
                    attachments=self.attachments,
                    on_activity=self.activity.emit,
                    mcp_servers=flowai_server_config(),
                )
            self._codex = None
            if not self.target.is_file():
                raise FileNotFoundError(
                    f"The agent did not save the Flow to the expected path: {self.target}"
                )
            if (
                original_contents is not None
                and self.target.read_bytes() == original_contents
            ):
                raise ValueError(
                    "The AI finished without changing the selected Flow. "
                    "Clarify your request and try again."
                )
            workflow = load_workflow(self.target)
            errors = workflow.validate()
            if errors:
                raise ValueError("The generated Flow is invalid:\n" + "\n".join(errors))
            self.completed.emit(str(self.target))
        except Exception as exc:  # noqa: BLE001 - worker/UI boundary
            self._codex = None
            self.failed.emit(str(exc))


class NewFlowChoiceDialog(AnimatedDialog):
    """Choose the source for a new Flow."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.choice = ""
        self.setWindowTitle("New Flow")
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        heading = QLabel("How would you like to start??")
        heading.setObjectName("sectionTitle")
        layout.addWidget(heading)
        options = (
            ("Blank", "blank", "plus", "secondary"),
            ("Starter Flow", "starter", "chart", "secondary"),
            ("Build with AI", "ai", "sparkles", "primary"),
        )
        for title, value, icon_name, variant in options:
            button = AnimatedButton(title, variant, icon_name)
            button.setMinimumHeight(50)
            button.clicked.connect(
                lambda _checked=False, selected=value: self._choose(selected)
            )
            layout.addWidget(button)
        cancel = AnimatedButton("Cancel", "ghost")
        cancel.clicked.connect(self.reject)
        layout.addWidget(cancel)

    def _choose(self, choice: str) -> None:
        self.choice = choice
        self.accept()


class FlowComposerDialog(AnimatedDialog):
    """Compose a validated Flow through the bundled MCP server."""

    def __init__(
        self,
        parent: QWidget | None = None,
        *,
        edit_path: Path | None = None,
        initial_workspace: Path | None = None,
    ) -> None:
        super().__init__(parent)
        self.edit_path = edit_path.resolve() if edit_path is not None else None
        self.edit_mode = self.edit_path is not None
        self.saved_path = ""
        self._thread: QThread | None = None
        self._worker: ComposerWorker | None = None
        self.setWindowTitle(
            "Edit Flow — AI" if self.edit_mode else "Build a Flow with AI"
        )
        self.setMinimumSize(860, 720)
        root = QVBoxLayout(self)

        form = QFormLayout()
        self.prompt = QPlainTextEdit()
        self.prompt.setPlaceholderText(
            "Describe the changes you want to make to the selected Flow"
            if self.edit_mode
            else "Describe the purpose of the Flow, which files it reads and what it creates"
        )
        self.prompt.setMinimumHeight(150)
        form.addRow("Request", self.prompt)

        self.attachments = AttachmentListWidget()
        self.attachments.setMaximumHeight(190)
        attachment_box = QWidget()
        attachment_layout = QVBoxLayout(attachment_box)
        attachment_layout.setContentsMargins(0, 0, 0, 0)
        attachment_buttons = QHBoxLayout()
        self.add_attachments_button = AnimatedButton(
            "Add files…", "secondary", "plus"
        )
        self.remove_attachments_button = AnimatedButton(
            "Remove", "ghost", "trash"
        )
        self.add_attachments_button.clicked.connect(self._choose_attachments)
        self.remove_attachments_button.clicked.connect(
            self.attachments.remove_selected_paths
        )
        attachment_buttons.addWidget(self.add_attachments_button)
        attachment_buttons.addWidget(self.remove_attachments_button)
        attachment_buttons.addStretch()
        attachment_layout.addWidget(self.attachments)
        attachment_layout.addLayout(attachment_buttons)
        form.addRow("Files and images", attachment_box)

        self.model = QComboBox()
        self.model.addItems(available_models())
        form.addRow("Model", self.model)
        self.reasoning = QComboBox()
        for label, value in REASONING_EFFORTS:
            self.reasoning.addItem(label, value)
        self.reasoning.setCurrentIndex(self.reasoning.findData("medium"))
        self.reasoning.setToolTip(
            "Higher effort gives the agent more time to reason and increases composition time"
        )
        form.addRow(
            "Reasoning effort",
            self.reasoning,
        )
        self.grill = QCheckBox("Clarify the request with GrillMe first")
        self.grill.setChecked(not self.edit_mode)
        form.addRow(self.grill)

        workspace_box = QWidget()
        workspace_layout = QHBoxLayout(workspace_box)
        workspace_layout.setContentsMargins(0, 0, 0, 0)
        self.workspace = QLineEdit(str(initial_workspace or Path.cwd()))
        browse = AnimatedButton("Browse…", "secondary", "folder")
        browse.clicked.connect(self._choose_workspace)
        workspace_layout.addWidget(self.workspace, 1)
        workspace_layout.addWidget(browse)
        form.addRow("Workspace", workspace_box)
        root.addLayout(form)

        self.log = LogPanel()
        root.addWidget(self.log, 1)
        controls = QHBoxLayout()
        self.compose_button = AnimatedButton(
            "Edit Flow" if self.edit_mode else "Build",
            "primary",
            "sparkles",
        )
        cancel = AnimatedButton("Cancel", "ghost")
        self.compose_button.clicked.connect(self._compose)
        cancel.clicked.connect(self.reject)
        controls.addWidget(self.compose_button)
        controls.addStretch()
        controls.addWidget(cancel)
        root.addLayout(controls)

    def _choose_workspace(self) -> None:
        selected = QFileDialog.getExistingDirectory(
            self, "Workspace", self.workspace.text() or str(Path.cwd())
        )
        if selected:
            self.workspace.setText(selected)

    def _choose_attachments(self) -> None:
        paths, _selected_filter = QFileDialog.getOpenFileNames(
            self,
            "Attach files and images",
            self.workspace.text() or str(Path.cwd()),
            "All files (*);;Images "
            "(*.png *.jpg *.jpeg *.webp *.gif *.bmp *.tif *.tiff)",
        )
        self.attachments.add_paths([str(Path(path).resolve()) for path in paths])

    def _clarified_prompt(self, prompt: str, workspace: Path) -> str | None:
        if not self.grill.isChecked():
            return prompt
        entry = FlowNode.create("entry")
        entry.config["text"] = prompt
        entry.config["attachments"] = self.attachments.paths()
        workflow = Workflow(
            name=(
                "Request to edit a Flow"
                if self.edit_mode
                else "Request for a new Flow"
            ),
            nodes=[entry],
        )
        dialog = GrillDialog(
            workflow,
            self.model.currentText(),
            workspace,
            self,
            reasoning_effort=str(self.reasoning.currentData() or "medium"),
        )
        dialog.exec()
        if dialog.decision not in {"run", "edit"} or dialog.outcome is None:
            return None
        outcome: GrillOutcome = dialog.outcome
        clarified = outcome.rewritten_entry or prompt
        if outcome.summary:
            clarified += f"\n\nGrillMe decisions:\n{outcome.summary}"
        if dialog.decision == "edit":
            self.prompt.setPlainText(clarified)
            self.prompt.setFocus()
            return None
        return clarified

    def _target_path(self, workspace: Path) -> Path:
        if self.edit_path is not None:
            return self.edit_path
        stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
        target = isolated_flow_path(
            workspace / f"ai-flow-{stamp}.flowai.json"
        )
        counter = 2
        while target.exists():
            target = isolated_flow_path(
                workspace / f"ai-flow-{stamp}-{counter}.flowai.json"
            )
            counter += 1
        return target

    def _compose(self) -> None:
        if self._thread is not None and self._thread.isRunning():
            return
        prompt = self.prompt.toPlainText().strip()
        if not prompt:
            QMessageBox.warning(self, "Missing request", "Describe the Flow you want.")
            return
        workspace = Path(self.workspace.text().strip() or Path.cwd()).expanduser()
        if not workspace.is_dir():
            QMessageBox.warning(
                self, "Folder not found", f"Workspace does not exist:\n{workspace}"
            )
            return
        attachments = [
            Path(path).expanduser().resolve() for path in self.attachments.paths()
        ]
        missing = [path for path in attachments if not path.is_file()]
        if missing:
            QMessageBox.warning(
                self,
                "Attachment not found",
                "These attachments no longer exist:\n"
                + "\n".join(str(path) for path in missing),
            )
            return
        clarified = self._clarified_prompt(prompt, workspace.resolve())
        if clarified is None:
            return

        self.compose_button.setEnabled(False)
        self.log.set_activity("Preparing the Flow authoring agent…", "")
        target = self._target_path(workspace.resolve())
        thread = QThread(self)
        worker = ComposerWorker(
            clarified,
            self.model.currentText(),
            workspace.resolve(),
            target,
            reasoning_effort=str(self.reasoning.currentData() or "medium"),
            attachments=attachments,
            edit_existing=self.edit_mode,
        )
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.activity.connect(self._activity)
        worker.completed.connect(self._completed)
        worker.failed.connect(self._failed)
        worker.completed.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(self._thread_finished)
        self._thread = thread
        self._worker = worker
        thread.start()

    @Slot(object)
    def _activity(self, activity: object) -> None:
        if not isinstance(activity, dict):
            return
        message = str(activity.get("summary", "")).strip()
        paths = [str(item) for item in activity.get("paths", []) if str(item)]
        self.log.set_activity(message, "")
        if activity.get("phase") == "completed" and message:
            self.log.append_entry(
                {
                    "timestamp": datetime.now().astimezone().strftime("%H:%M:%S"),
                    "text": message,
                    "color": "",
                    "file_paths": paths,
                }
            )

    @Slot(str)
    def _completed(self, path: str) -> None:
        self.saved_path = path
        self.log.set_activity("", "")
        self.accept()

    @Slot(str)
    def _failed(self, message: str) -> None:
        self.log.set_activity("", "")
        QMessageBox.critical(self, "Could not build the Flow", message)

    @Slot()
    def _thread_finished(self) -> None:
        self._thread = None
        self._worker = None
        self.compose_button.setEnabled(True)

    def reject(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
        super().reject()
