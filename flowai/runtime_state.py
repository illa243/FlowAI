from __future__ import annotations

import json
import os
import stat
import struct
import threading
import time
from contextlib import suppress
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from pathlib import Path
from typing import Any
from uuid import uuid4

_ATOMIC_WRITE_LOCK = threading.RLock()

# Virtual environments, package caches and tool caches belong to the
# agent environment. Including them in the artifact set forced each read-only
# node to hash hundreds of megabytes of unrelated files. A routine `uv pip`
# operation could look like a sandbox violation and stop the Flow.
IGNORED_DIRECTORIES = frozenset(
    {
        ".git",
        ".venv",
        ".uv",
        ".uv-cache",
        ".ruff_cache",
        ".pytest_cache",
        ".mypy_cache",
        "__pycache__",
        "node_modules",
    }
)


def atomic_write_json(path: Path, value: Any, *, compact: bool = False) -> Path:
    parent = path.parent
    if not parent.is_dir():
        parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    if compact:
        payload = json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n"
    else:
        payload = json.dumps(value, ensure_ascii=False, indent=2) + "\n"
    with _ATOMIC_WRITE_LOCK:
        try:
            with temporary.open("w", encoding="utf-8", newline="\n") as stream:
                stream.write(payload)
                stream.flush()
            for attempt in range(6):
                try:
                    os.replace(temporary, path)
                    break
                except PermissionError:
                    if attempt >= 5:
                        raise
                    time.sleep(0.01 * (2**attempt))
        except BaseException:
            # A successful replace already consumed the temporary file.
            with suppress(OSError):
                temporary.unlink()
            raise
    return path


def file_sha256(path: Path) -> str:
    """Stream a local file with a bounded buffer, including large PSDs and PNGs."""
    digest = sha256()
    buffer = bytearray(128 * 1024)
    view = memoryview(buffer)
    with path.open("rb", buffering=0) as stream:
        while size := stream.readinto(buffer):
            digest.update(view[:size])
    return digest.hexdigest().upper()


@dataclass(frozen=True, slots=True)
class FileStamp:
    size: int
    mtime_ns: int
    sha256: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"size": self.size, "mtime_ns": self.mtime_ns, "sha256": self.sha256}


def snapshot_workspace(
    workspace: Path,
    *,
    hash_all: bool = False,
    ignore_runtime: bool = False,
) -> dict[str, FileStamp]:
    root = workspace.resolve()
    snapshot: dict[str, FileStamp] = {}
    runtime_dir = root / ".flowai" / "runtime" if ignore_runtime else None
    # Keep the relative prefix once per directory, not once per file.
    pending = [(root, "")]
    while pending:
        current, prefix = pending.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            if entry.name.casefold() in IGNORED_DIRECTORIES:
                                continue
                            path = Path(entry.path)
                            if path == runtime_dir:
                                continue
                            # A Windows junction is a directory even with follow_symlinks=False.
                            if os.name == "nt":
                                attributes = entry.stat(follow_symlinks=False).st_file_attributes
                                if attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                                    continue
                            pending.append((path, prefix + entry.name + "/"))
                            continue
                        if not entry.is_file(follow_symlinks=False):
                            continue
                        runtime_name = entry.name.casefold()
                        if ignore_runtime and (
                            runtime_name in {"flowai-checkpoint.json", "flowai-run.json"}
                            or (
                                runtime_name.startswith(
                                    (".flowai-checkpoint.json.", ".flowai-run.json.")
                                )
                                and runtime_name.endswith(".tmp")
                            )
                        ):
                            continue
                        info = entry.stat(follow_symlinks=False)
                        digest = file_sha256(Path(entry.path)) if hash_all else ""
                    except OSError:
                        continue
                    relative = prefix + entry.name
                    snapshot[relative] = FileStamp(info.st_size, info.st_mtime_ns, digest)
        except OSError:
            continue
    return snapshot


def diff_workspace(
    workspace: Path,
    before: dict[str, FileStamp],
    *,
    hash_changed: bool = True,
    ignore_runtime: bool = False,
) -> dict[str, list[dict[str, Any]]]:
    root = workspace.resolve()
    after = snapshot_workspace(root, hash_all=False, ignore_runtime=ignore_runtime)
    generated: list[dict[str, Any]] = []
    modified: list[dict[str, Any]] = []
    deleted: list[dict[str, Any]] = []
    for relative, stamp in after.items():
        prior = before.get(relative)
        changed_hash = ""
        if prior is None:
            kind = generated
        elif prior.size != stamp.size or prior.mtime_ns != stamp.mtime_ns:
            kind = modified
        elif prior.sha256:
            path = root / Path(relative)
            try:
                changed_hash = file_sha256(path)
            except OSError:
                continue
            if changed_hash != prior.sha256:
                kind = modified
            else:
                continue
        else:
            continue
        path = root / Path(relative)
        try:
            digest = (changed_hash or file_sha256(path)) if hash_changed else ""
        except OSError:
            # An atomic writer may have renamed its temporary file after the
            # snapshot. It is runtime noise, not a user artifact mutation.
            continue
        kind.append(
            {
                "path": str(path),
                "relative_path": relative,
                "size_bytes": stamp.size,
                "mtime_ns": stamp.mtime_ns,
                "sha256": digest,
            }
        )
    for relative, stamp in before.items():
        if relative not in after:
            deleted.append(
                {
                    "path": str(root / Path(relative)),
                    "relative_path": relative,
                    "size_bytes": stamp.size,
                    "mtime_ns": stamp.mtime_ns,
                    "sha256": stamp.sha256,
                }
            )
    return {"generated": generated, "modified": modified, "deleted": deleted}


def _png_dimensions(path: Path) -> tuple[int, int] | None:
    try:
        with path.open("rb") as stream:
            header = stream.read(24)
        if (
            len(header) == 24
            and header[:8] == b"\x89PNG\r\n\x1a\n"
            and header[12:16] == b"IHDR"
        ):
            return struct.unpack(">II", header[16:24])
    except OSError:
        return None
    return None


def file_evidence(path: Path) -> dict[str, Any]:
    stat = path.stat()
    evidence: dict[str, Any] = {
        "path": str(path),
        "size_bytes": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "sha256": file_sha256(path),
        "suffix": path.suffix.casefold(),
    }
    dimensions = _png_dimensions(path)
    if dimensions is not None:
        evidence["width"], evidence["height"] = dimensions
    return evidence


def qa_packet(
    workspace: Path,
    files: list[str],
    *,
    task_id: str = "",
    attempt_id: str = "",
    validator_version: str = "1",
) -> dict[str, Any]:
    root = workspace.resolve()
    evidence: list[dict[str, Any]] = []
    missing: list[str] = []
    seen: set[str] = set()
    for raw in files:
        path = Path(str(raw)).expanduser()
        if not path.is_absolute():
            path = root / path
        try:
            path = path.resolve()
            path.relative_to(root)
        except (OSError, RuntimeError, ValueError):
            continue
        key = str(path).casefold()
        if key in seen:
            continue
        seen.add(key)
        if path.is_file():
            evidence.append(file_evidence(path))
        else:
            missing.append(str(path))
    payload: dict[str, Any] = {
        "version": 1,
        "validator_version": validator_version,
        "task_id": task_id,
        "attempt_id": attempt_id,
        "files": evidence,
        "missing_files": missing,
    }
    payload["packet_hash"] = sha256(
        json.dumps(
            _packet_identity(payload), sort_keys=True, ensure_ascii=False
        ).encode("utf-8")
    ).hexdigest().upper()
    return payload


# Modification time is metadata. Including `mtime_ns` in the digest
# changed `packet_hash` even for identical bytes, preventing
# any deterministic QA cache hits.
_VOLATILE_EVIDENCE_FIELDS = frozenset({"mtime_ns"})


def _packet_identity(payload: dict[str, Any]) -> dict[str, Any]:
    """Hash only the information that describes the files being checked."""
    # The attempt number is also independent of file content. When the
    # Executor changes nothing, QA can reuse the previous assessment.
    identity = {
        key: value
        for key, value in payload.items()
        if key not in {"files", "attempt_id"}
    }
    identity["files"] = [
        {
            key: value
            for key, value in evidence.items()
            if key not in _VOLATILE_EVIDENCE_FIELDS
        }
        for evidence in payload["files"]
    ]
    return identity


def write_audit_report(
    workspace: Path,
    *,
    node_id: str,
    mutation: dict[str, Any],
) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    target = (
        workspace.resolve()
        / ".flowai"
        / "runtime"
        / "mutation-audits"
        / f"{stamp}-{node_id}.json"
    )
    return atomic_write_json(target, mutation)


class JsonArtifactCache:
    def __init__(self, workspace: Path, namespace: str) -> None:
        self.directory = (
            workspace.resolve() / ".flowai" / "runtime" / namespace
        )

    def path(self, key: str) -> Path:
        safe = "".join(character for character in key if character.isalnum() or character in "-_")
        return self.directory / f"{safe[:160]}.json"

    def load(self, key: str) -> dict[str, Any] | None:
        try:
            value = json.loads(self.path(key).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        return value if isinstance(value, dict) else None

    def save(self, key: str, value: dict[str, Any]) -> Path:
        path = self.path(key)
        try:
            current = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            current = None
        # Content-addressed packets must keep their mtime as well as their
        # content. Rewriting an identical packet would invalidate the caller's
        # attachment fingerprint and turn every QA cache lookup into a miss.
        if current == value:
            return path
        return atomic_write_json(path, value)


def write_versioned_attempt_manifest(
    workspace: Path,
    *,
    task_id: str,
    attempt_number: int,
    manifest: dict[str, Any],
) -> tuple[Path, Path]:
    root = workspace.resolve()
    task_slug = "".join(
        character if character.isalnum() or character in "-_" else "-"
        for character in str(task_id)
    ).strip("-") or "flow"
    attempt_id = f"attempt-{max(1, int(attempt_number)):03d}"
    directory = root / ".flowai" / "runtime" / "attempts" / task_slug / attempt_id
    enriched = dict(manifest)
    enriched.update(
        {
            "task_id": task_id,
            "attempt_id": attempt_id,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    manifest_path = atomic_write_json(directory / "manifest.json", enriched)
    current_path = atomic_write_json(
        directory.parent / "current.json",
        {
            "task_id": task_id,
            "attempt_id": attempt_id,
            "manifest_path": str(manifest_path),
            "manifest_sha256": file_sha256(manifest_path),
        },
    )
    return manifest_path, current_path


def index_legacy_attempt_files(
    workspace: Path,
    *,
    task_id: str,
    artifact_directory: Path,
    current_names: list[str] | None = None,
) -> tuple[Path, Path]:
    """Index legacy artifacts in place without moving, deleting or guessing age."""

    root = workspace.resolve()
    directory = artifact_directory.resolve()
    directory.relative_to(root)
    selected = {str(name).casefold() for name in current_names or []}
    records: list[dict[str, Any]] = []
    for path in sorted(directory.iterdir(), key=lambda item: item.name.casefold()):
        if not path.is_file():
            continue
        name_folded = path.name.casefold()
        if name_folded in selected:
            role = "current"
        elif "accepted" in name_folded or "snapshot" in name_folded:
            role = "protected_snapshot"
        elif "candidate" in name_folded or "retry" in name_folded:
            role = "legacy_candidate"
        else:
            role = "supporting"
        stat = path.stat()
        records.append(
            {
                "path": str(path),
                "name": path.name,
                "role": role,
                "size_bytes": stat.st_size,
                "mtime_ns": stat.st_mtime_ns,
                "sha256": file_sha256(path),
            }
        )
    payload = {
        "task_id": task_id,
        "indexed_at": datetime.now(timezone.utc).isoformat(),
        "artifact_directory": str(directory),
        "migration_policy": "indexed_in_place; no files moved or deleted",
        "files": records,
    }
    task_slug = "".join(
        character if character.isalnum() or character in "-_" else "-"
        for character in str(task_id)
    ).strip("-") or "flow"
    runtime_directory = root / ".flowai" / "runtime" / "attempts" / task_slug
    index_path = atomic_write_json(runtime_directory / "legacy-index.json", payload)
    local_index = atomic_write_json(
        directory / "attempts" / "legacy-index.json", payload
    )
    current = [record for record in records if record["role"] == "current"]
    current_path = atomic_write_json(
        runtime_directory / "current.json",
        {
            "task_id": task_id,
            "attempt_id": "legacy-indexed",
            "legacy_index_path": str(index_path),
            "artifact_index_path": str(local_index),
            "current_files": current,
        },
    )
    return index_path, current_path
