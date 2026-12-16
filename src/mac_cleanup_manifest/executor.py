from __future__ import annotations

import csv
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .manifest import PlannedMove, check_move_paths, path_identity, plan_apply, read_tsv
from .models import ApplyRecord
from .paths import resolve_input_path, safe_rel


def check_outputs(
    moves: list[PlannedMove], undo: Path, log: Path | None
) -> tuple[Path, Path | None]:
    """Prevent the run's records from replacing a prior batch or a moved file."""

    def checked_path(option: str, path: Path) -> Path:
        if path.exists() or path.is_symlink():
            raise ValueError(f"{path.name} already exists. Choose a new file with {option}.")
        if not path.parent.is_dir():
            raise ValueError(f"{option} requires an existing output directory.")
        # An alias or '..' in the input path may stop resolving once a folder moves.
        resolved = path.resolve()
        key = path_identity(resolved)
        for move in moves:
            for endpoint in (move.source, move.target):
                other = path_identity(endpoint)
                shared = min(len(key), len(other))
                if key[:shared] == other[:shared]:
                    raise ValueError(f"{option} overlaps row {move.row}. Choose a separate file.")
        return resolved

    if moves:
        undo = checked_path("--undo-out", undo)
    if log is not None:
        log = checked_path("--log-out", log)
        if moves and path_identity(undo) == path_identity(log):
            raise ValueError("--undo-out and --log-out must name different files.")
    return undo, log


def apply_manifest(
    manifest_path: Path,
    root: Path,
    *,
    execute: bool = False,
    undo_out: Path | None = None,
    log_out: Path | None = None,
    allow_ready_to_apply: bool = False,
    allow_absolute: bool = False,
) -> list[ApplyRecord]:
    moves, errors, _warnings = plan_apply(
        manifest_path,
        root,
        require_existing=True,
        allow_absolute=allow_absolute,
        allow_ready_to_apply=allow_ready_to_apply,
    )
    if errors:
        raise ValueError("\n".join(errors))
    undo_path = undo_out or (manifest_path.parent / "undo.tsv")
    undo_path, log_out = check_outputs(moves, undo_path, log_out)
    records: list[ApplyRecord] = []
    undo_rows: list[dict[str, str]] = []
    for move in moves:
        source, target = move.source, move.target
        if source.parent == target.parent:
            action = "rename"
        else:
            action = "move" if source.name == target.name else "move_rename"
        if execute:
            target.parent.mkdir(parents=True, exist_ok=True)
            source.rename(target)
            status = "applied"
            undo_rows.append(
                {
                    "current_path": safe_rel(target, root),
                    "original_path": safe_rel(source, root),
                    "action": action,
                    "timestamp": datetime.now().isoformat(timespec="seconds"),
                }
            )
        else:
            status = "would_apply"
        records.append(
            ApplyRecord(safe_rel(source, root), safe_rel(target, root), action, status, move.reason)
        )

    if execute and undo_rows:
        write_undo_manifest(undo_path, undo_rows)
    if log_out is not None:
        write_records(log_out, records)
    return records


def undo_manifest(
    undo_path: Path,
    root: Path,
    *,
    execute: bool = False,
    allow_absolute: bool = False,
) -> list[ApplyRecord]:
    rows = read_tsv(undo_path)
    plan = plan_undo(rows, root, allow_absolute=allow_absolute)
    records: list[ApplyRecord] = []
    for current, original in plan:
        if execute:
            original.parent.mkdir(parents=True, exist_ok=True)
            current.rename(original)
            status = "undone"
        else:
            status = "would_undo"
        records.append(ApplyRecord(safe_rel(current, root), safe_rel(original, root), "undo", status, "undo manifest row"))
    return records


def plan_undo(
    rows: list[dict[str, str]],
    root: Path,
    *,
    allow_absolute: bool = False,
) -> list[tuple[Path, Path]]:
    if not rows:
        raise ValueError("undo manifest has no data rows")

    errors: list[str] = []
    moves: list[PlannedMove] = []
    for index, row in enumerate(rows, start=2):
        current_value = (row.get("current_path") or "").strip()
        original_value = (row.get("original_path") or "").strip()
        if not current_value:
            errors.append(f"row {index}: missing undo column: current_path")
        if not original_value:
            errors.append(f"row {index}: missing undo column: original_path")
        if not current_value or not original_value:
            continue
        try:
            current = resolve_input_path(root, current_value, allow_absolute=allow_absolute)
            original = resolve_input_path(root, original_value, allow_absolute=allow_absolute)
        except ValueError as exc:
            errors.append(f"row {index}: {exc}")
            continue

        if not current.exists():
            errors.append(f"row {index}: current path does not exist: {current_value}")
        if original.exists():
            errors.append(f"row {index}: original path already exists: {original_value}")
        moves.append(PlannedMove(index, current, original))

    errors.extend(check_move_paths(moves, undo=True))
    if errors:
        raise ValueError("\n".join(errors))
    return [(move.source, move.target) for move in moves]


def write_undo_manifest(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("x", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["current_path", "original_path", "action", "timestamp"], delimiter="\t")
        writer.writeheader()
        for row in reversed(rows):
            writer.writerow(row)


def write_records(path: Path, records: list[ApplyRecord]) -> None:
    with path.open("x", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(ApplyRecord.__dataclass_fields__), delimiter="\t")
        writer.writeheader()
        for record in records:
            writer.writerow(asdict(record))
