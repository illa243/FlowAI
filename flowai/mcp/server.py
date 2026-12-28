from __future__ import annotations

from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from ..persistence import load_workflow
from .drafts import DraftStore
from .guides import list_guides as available_guides
from .guides import read_guide as guide_text
from .schema import describe_kind, node_kinds


def build_server() -> FastMCP:
    server = FastMCP("flowai")
    store = DraftStore()

    @server.tool()
    def list_node_kinds() -> list[dict[str, Any]]:
        """List all FlowAI node types with their ports, configuration fields and purpose."""
        return node_kinds()

    @server.tool()
    def describe_node_kind(kind: str) -> dict[str, Any]:
        """Describe a single FlowAI node type in detail."""
        return describe_kind(kind)

    @server.tool()
    def create_flow(name: str, workspace: str = "") -> str:
        """Create an empty Flow draft and return its draft_id."""
        return store.create(name, workspace)

    @server.tool()
    def load_flow(path: str) -> str:
        """Load a specific existing Flow into a draft for editing."""
        return store.load(path)

    @server.tool()
    def read_draft(draft_id: str) -> dict[str, Any]:
        """Read the current draft, including IDs, coordinates and edges."""
        return store.snapshot(draft_id)

    @server.tool()
    def set_flow_config(draft_id: str, values: dict[str, Any]) -> dict[str, Any]:
        """Update the Flow name, workspace or other recognized properties."""
        store.set_flow_config(draft_id, values)
        workflow = store.get(draft_id)
        return {
            "name": workflow.name,
            "workspace": workflow.workspace,
            "additional_folders": workflow.additional_folders,
            "grill_summary": workflow.grill_summary,
        }

    @server.tool()
    def add_node(draft_id: str, kind: str, title: str = "") -> str:
        """Add a node to the draft and return its node_id."""
        return store.add_node(draft_id, kind, title)

    @server.tool()
    def set_node_config(
        draft_id: str, node_id: str, values: dict[str, Any]
    ) -> dict[str, Any]:
        """Update only recognized node configuration fields."""
        store.set_config(draft_id, node_id, values)
        return store.get(draft_id).node(node_id).config

    @server.tool()
    def set_node_title(draft_id: str, node_id: str, title: str) -> str:
        """Rename a node without changing its ID or configuration."""
        store.set_node_title(draft_id, node_id, title)
        return store.get(draft_id).node(node_id).title

    @server.tool()
    def set_node_position(
        draft_id: str, node_id: str, x: float, y: float
    ) -> dict[str, float]:
        """Move a node to keep the route readable and avoid crossing lines."""
        store.set_node_position(draft_id, node_id, x, y)
        node = store.get(draft_id).node(node_id)
        return {"x": node.x, "y": node.y}

    @server.tool()
    def set_tasks(draft_id: str, node_id: str, prompts: list[str]) -> list[str]:
        """Set sequential prompts for a Tasks Manager node."""
        store.set_tasks(draft_id, node_id, prompts)
        return [str(task) for task in prompts]

    @server.tool()
    def connect_nodes(
        draft_id: str,
        source: str,
        target: str,
        source_port: str = "out",
        target_variable: str = "input",
    ) -> str:
        """Connect a source output to a target input in the draft."""
        return store.connect(
            draft_id, source, target, source_port, target_variable
        )

    @server.tool()
    def remove_node(draft_id: str, node_id: str) -> None:
        """Delete a node and all its incoming and outgoing edges."""
        store.remove_node(draft_id, node_id)

    @server.tool()
    def remove_edge(draft_id: str, edge_id: str) -> None:
        """Delete an edge by ID."""
        store.remove_edge(draft_id, edge_id)

    @server.tool()
    def set_edge_config(
        draft_id: str, edge_id: str, values: dict[str, Any]
    ) -> dict[str, Any]:
        """Update an existing edge's mapping, condition, label or port."""
        store.set_edge_config(draft_id, edge_id, values)
        return next(
            edge
            for edge in store.snapshot(draft_id)["edges"]
            if edge["id"] == edge_id
        )

    @server.tool()
    def set_edge_control_points(
        draft_id: str, edge_id: str, points: list[dict[str, float]]
    ) -> list[dict[str, float]]:
        """Route an edge through control points to avoid crossings."""
        store.set_edge_control_points(draft_id, edge_id, points)
        return next(
            edge["control_points"]
            for edge in store.snapshot(draft_id)["edges"]
            if edge["id"] == edge_id
        )

    @server.tool()
    def auto_layout(draft_id: str) -> dict[str, dict[str, float]]:
        """Arrange draft nodes automatically in columns and rows."""
        store.auto_layout(draft_id)
        return {
            node.id: {"x": node.x, "y": node.y}
            for node in store.get(draft_id).nodes
        }

    @server.tool()
    def validate_flow(draft_id: str) -> list[str]:
        """Validate the draft using the same rules as FlowAI."""
        return store.validate(draft_id)

    @server.tool()
    def save_flow(draft_id: str, path: str) -> str:
        """Validate and save the draft as a .flowai.json file."""
        target = store.save(draft_id, path)
        store.drop(draft_id)
        return target

    @server.tool()
    def list_flows(directory: str) -> list[dict[str, str]]:
        """List saved Flows in a folder as examples of style and structure."""
        root = Path(directory).expanduser()
        found: list[dict[str, str]] = []
        for path in sorted(root.rglob("*.flowai.json")):
            if any(part in {".git", ".venv", "_archive"} for part in path.parts):
                continue
            try:
                workflow = load_workflow(path)
            except Exception:  # noqa: BLE001, S112 - skip malformed references
                continue
            found.append(
                {
                    "path": str(path),
                    "name": workflow.name,
                    "nodes": str(len(workflow.nodes)),
                }
            )
        return found

    @server.tool()
    def read_flow(path: str) -> dict[str, Any]:
        """Read a saved Flow as a structured dictionary."""
        return store.read(path)

    @server.tool()
    def list_guides() -> list[dict[str, str]]:
        """List Markdown guides available to the Flow authoring agent."""
        return available_guides()

    @server.tool()
    def read_guide(name: str, section: str = "") -> str:
        """Read a complete guide or a specific section."""
        return guide_text(name, section)

    return server
