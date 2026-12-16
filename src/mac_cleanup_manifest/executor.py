from __future__ import annotations

import csv
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from .manifest import PlannedMove, check_move_paths, path_identity, plan_apply, read_tsv
from .models import ApplyRecord
from .paths import resolve_input_path, safe_rel


UNDO_FIELDS = ["current_path", "original_path", "action", "timestamp"]
RECORD_FIELDS = list(ApplyRecord.__dataclass_fields__)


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
    try:
        with ExitStack() as outputs:
            undo = log = None
            if execute and moves:
                undo = outputs.enter_context(_new_tsv(undo_path, UNDO_FIELDS))
            if log_out is not None:
                log = outputs.enter_context(_new_tsv(log_out, RECORD_FIELDS))

            try:
                for move in moves:
                    record = _apply_move(move, root, execute, undo_rows)
                    records.append(record)
                    if log is not None:
                        log.writerow(asdict(record))
            finally:
                # Preserve rollback order even if a later mkdir, rename or log write failed.
                if undo is not None:
                    undo.writerows(reversed(undo_rows))
    except OSError as exc:
        if undo_rows:
            exc.add_note(
                f"Completed moves: {len(undo_rows)}. Check {undo_path.name} for exactly "
                f"{len(undo_rows)} data rows before previewing undo. If it is incomplete, "
                "compare the reviewed manifest with the files on disk."
            )
        elif execute and moves:
            exc.add_note("Completed moves: 0. Choose fresh names for any outputs already created.")
        raise
    return records


def _apply_move(
    move: PlannedMove, root: Path, execute: bool, undo_rows: list[dict[str, str]]
) -> ApplyRecord:
    source, target = move.source, move.target
    if source.parent == target.parent:
        action = "rename"
    else:
        action = "move" if source.name == target.name else "move_rename"
    # Resolve the paths before renaming so a later filesystem error cannot
    # prevent a successful rename from being added to the rollback list.
    original_path = safe_rel(source, root)
    current_path = safe_rel(target, root)
    if execute:
        target.parent.mkdir(parents=True, exist_ok=True)
        undo_row = {
            "current_path": current_path,
            "original_path": original_path,
            "action": action,
            "timestamp": datetime.now().isoformat(timespec="seconds"),
        }
        source.rename(target)
        undo_rows.append(undo_row)
    status = "applied" if execute else "would_apply"
    return ApplyRecord(original_path, current_path, action, status, move.reason)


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
        # Whitespace can be part of a real filename. Test for blank cells
        # without changing the path that was recorded by apply.
        current_value = row.get("current_path") or ""
        original_value = row.get("original_path") or ""
        if not current_value.strip():
            errors.append(f"row {index}: missing undo column: current_path")
        if not original_value.strip():
            errors.append(f"row {index}: missing undo column: original_path")
        if not current_value.strip() or not original_value.strip():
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


@contextmanager
def _new_tsv(path: Path, fields: list[str]) -> Iterator[csv.DictWriter]:
    """Exclusively reserve the output and check its first write before moving files."""
    with path.open("x", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, delimiter="\t")
        writer.writeheader()
        handle.flush()
        yield writer


def write_undo_manifest(path: Path, rows: list[dict[str, str]]) -> None:
    with _new_tsv(path, UNDO_FIELDS) as writer:
        writer.writerows(reversed(rows))


def write_records(path: Path, records: list[ApplyRecord]) -> None:
    with _new_tsv(path, RECORD_FIELDS) as writer:
        writer.writerows(asdict(record) for record in records)
