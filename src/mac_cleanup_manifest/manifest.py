from __future__ import annotations

import csv
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from .paths import ensure_single_name, resolve_input_path


FIELDS = ["source_path", "action", "destination", "proposed_name", "gate", "confidence", "reason"]
APPLY_ACTIONS = {"move", "rename", "move_rename"}
ALL_ACTIONS = APPLY_ACTIONS | {"keep", "hold"}
ALL_GATES = {"review", "hold", "no_apply", "approved", "ready_to_apply"}


@dataclass(frozen=True)
class PlannedMove:
    row: int
    source: Path
    target: Path
    reason: str = ""


def read_tsv(path: Path) -> list[dict[str, str]]:
    """Read a reviewed spreadsheet without guessing which column a cell belongs to."""
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.reader(handle, delimiter="\t", strict=True)
            fields = next(reader, [])
            if len(fields) != len(set(fields)):
                raise ValueError("manifest has duplicate column names")
            rows = []
            for cells in reader:
                if not cells:
                    continue
                if len(cells) != len(fields):
                    raise ValueError(
                        f"line {reader.line_num}: expected {len(fields)} tab-separated cells, "
                        f"got {len(cells)}"
                    )
                rows.append(dict(zip(fields, cells, strict=True)))
            return rows
    except (OSError, UnicodeError, csv.Error) as exc:
        raise ValueError(f"Cannot read {path.name} as UTF-8 TSV: {exc}") from exc


def read_manifest(path: Path) -> list[dict[str, str]]:
    rows = read_tsv(path)
    if not rows:
        raise ValueError("manifest has no data rows")
    missing = [field for field in FIELDS if field not in rows[0]]
    if missing:
        raise ValueError(f"manifest is missing required columns: {', '.join(missing)}")
    return rows


def path_identity(path: Path) -> tuple[str, ...]:
    """Compare resolved paths conservatively across Mac case and Unicode variants."""
    return tuple(unicodedata.normalize("NFC", part).casefold() for part in path.parts)


def check_move_paths(moves: list[PlannedMove], *, undo: bool = False) -> list[str]:
    """Check the complete set in both directions, regardless of manifest order."""
    source, target = ("current path", "original path") if undo else ("source", "target")
    errors: list[str] = []
    paths: dict[tuple[str, ...], tuple[int, str]] = {}
    for move in moves:
        for parent in move.target.parents:
            if parent.exists():
                if not parent.is_dir():
                    errors.append(f"row {move.row}: {target} parent is not a directory: {parent.name}")
                break
        for label, path in ((source, move.source), (target, move.target)):
            key = path_identity(path)
            if key in paths:
                previous, other = paths[key]
                if move.row == previous:
                    errors.append(f"row {move.row}: {target} is the same as {source}")
                elif label == other:
                    errors.append(f"row {move.row}: duplicate {label} also used by row {previous}")
                else:
                    errors.append(f"row {move.row}: {label} overlaps {other} from row {previous}")
            else:
                paths[key] = move.row, label

    # Check prefixes once per path, without comparing every pair of rows.
    for key, (row, label) in paths.items():
        for size in range(len(key) - 1, 0, -1):
            ancestor = paths.get(key[:size])
            if ancestor:
                parent_row, parent_label = ancestor
                if row == parent_row:
                    errors.append(f"row {row}: {label} is inside {parent_label} directory")
                else:
                    errors.append(f"row {row}: {label} overlaps {parent_label} from row {parent_row}")
                break
    return errors


def validate_manifest(
    manifest_path: Path,
    root: Path,
    *,
    require_existing: bool = True,
    allow_absolute: bool = False,
    allow_ready_to_apply: bool = False,
) -> tuple[list[str], list[str]]:
    _, errors, warnings = plan_apply(
        manifest_path,
        root,
        require_existing=require_existing,
        allow_absolute=allow_absolute,
        allow_ready_to_apply=allow_ready_to_apply,
    )
    return errors, warnings


def plan_apply(
    manifest_path: Path,
    root: Path,
    *,
    require_existing: bool = True,
    allow_absolute: bool = False,
    allow_ready_to_apply: bool = False,
) -> tuple[list[PlannedMove], list[str], list[str]]:
    errors: list[str] = []
    warnings: list[str] = []
    try:
        rows = read_manifest(manifest_path)
    except ValueError as exc:
        return [], [str(exc)], []

    moves: list[PlannedMove] = []
    unapproved: list[tuple[int, Path, Path]] = []
    root = root.resolve()
    for index, row in enumerate(rows, start=2):
        action, gate = row["action"], row["gate"]
        if not row["source_path"].strip():
            errors.append(f"row {index}: missing source_path")
            continue
        if action not in ALL_ACTIONS:
            errors.append(f"row {index}: unsupported action: {action!r}")
        if gate not in ALL_GATES:
            errors.append(f"row {index}: unsupported gate: {gate!r}")
        try:
            source = resolve_input_path(root, row["source_path"], allow_absolute=allow_absolute)
        except ValueError as exc:
            errors.append(f"row {index}: {exc}")
            continue
        if require_existing and not source.exists():
            errors.append(f"row {index}: source does not exist: {row['source_path']}")
        is_executable = action in APPLY_ACTIONS and gate == "approved"
        if action in APPLY_ACTIONS and gate == "ready_to_apply":
            if allow_ready_to_apply:
                is_executable = True
            else:
                warnings.append(
                    f"row {index}: ready_to_apply row is not executable unless "
                    "--allow-ready-to-apply is set"
                )
        if gate == "approved" and action not in APPLY_ACTIONS:
            errors.append(f"row {index}: gate=approved is only valid for move, rename, or move_rename")
        if not is_executable:
            # A held symlink is part of its listed folder even when its target is elsewhere.
            unapproved.append((index, root / row["source_path"], source))
            continue
        try:
            target = target_for_row(root, row, source, allow_absolute=allow_absolute)
        except ValueError as exc:
            errors.append(f"row {index}: {exc}")
            continue
        if target.exists():
            errors.append(f"row {index}: target already exists: {target.relative_to(root).as_posix()}")
        moves.append(PlannedMove(index, source, target, row["reason"]))

    errors.extend(check_move_paths(moves))
    # An approved parent move would carry even a held child to a new location.
    moving = {path_identity(move.source): move.row for move in moves}
    for index, listed, resolved in unapproved:
        conflicts = set()
        for key in {path_identity(listed), path_identity(resolved)}:
            for size in range(len(key), 0, -1):
                parent_row = moving.get(key[:size])
                if parent_row is not None:
                    conflicts.add(parent_row)
                    break
        for parent_row in sorted(conflicts):
            errors.append(f"row {parent_row}: move would include unapproved row {index}")
    return ([] if errors else moves), errors, warnings


def target_for_row(root: Path, row: dict[str, str], source: Path, *, allow_absolute: bool = False) -> Path:
    action = row.get("action", "").strip()
    proposed_name = row.get("proposed_name", "").strip() or source.name
    name = ensure_single_name(proposed_name)
    if action == "rename":
        destination_dir = source.parent
    else:
        destination_value = row.get("destination", ".").strip() or "."
        destination_dir = resolve_input_path(root, destination_value, allow_absolute=allow_absolute)
    return (destination_dir / name).resolve()
