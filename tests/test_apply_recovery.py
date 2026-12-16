from __future__ import annotations

import csv
from pathlib import Path

import pytest

from mac_cleanup_manifest.cli import main
from mac_cleanup_manifest.executor import apply_manifest, undo_manifest
from mac_cleanup_manifest.manifest import read_tsv
from mac_cleanup_manifest.models import ProposalRow
from mac_cleanup_manifest.scanner import write_manifest

NAMES = (" workshop notes.txt ", "second.txt", "third.txt")


@pytest.fixture
def batch(tmp_path: Path) -> Path:
    manifest = tmp_path / "reviewed.tsv"
    rows = []
    for index, name in enumerate(NAMES, start=1):
        (tmp_path / name).write_text(name, encoding="utf-8")
        rows.append(
            ProposalRow(name, "move", str(index), "filed.txt", "approved", "high", "sample")
        )
    write_manifest(manifest, rows)
    return manifest


@pytest.mark.parametrize("failure", ["rename", "mkdir", "log"])
def test_interrupted_batch_only_undoes_completed_moves(
    batch: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], failure: str
) -> None:
    root = batch.parent
    undo, log = root / "recover.tsv", root / "applied.tsv"
    rename, mkdir, write_row = Path.rename, Path.mkdir, csv.DictWriter.writerow

    def fail_rename(path, target):
        if path.name == NAMES[2]:
            raise OSError("rename interrupted")
        return rename(path, target)

    def fail_mkdir(path, *args, **kwargs):
        if path == root / "3":
            raise OSError("mkdir interrupted")
        return mkdir(path, *args, **kwargs)

    def fail_log(writer, row):
        if row.get("source_path") == NAMES[1]:
            raise OSError("log interrupted")
        return write_row(writer, row)

    with monkeypatch.context() as patch:
        if failure == "rename":
            patch.setattr(Path, "rename", fail_rename)
        elif failure == "mkdir":
            patch.setattr(Path, "mkdir", fail_mkdir)
        else:
            patch.setattr(csv.DictWriter, "writerow", fail_log)
        status = main(
            [
                "apply", str(batch), "--root", str(root), "--execute",
                "--undo-out", str(undo), "--log-out", str(log),
            ]
        )
    result = capsys.readouterr()
    assert status == 1 and not result.out
    assert f"{failure} interrupted" in result.err
    assert "Completed moves: 2" in result.err and "recover.tsv" in result.err
    assert [row["original_path"] for row in read_tsv(undo)] == [NAMES[1], NAMES[0]]
    logged = NAMES[:1] if failure == "log" else NAMES[:2]
    assert [row["source_path"] for row in read_tsv(log)] == list(logged)
    assert (root / NAMES[2]).read_text(encoding="utf-8") == NAMES[2]

    preview = undo_manifest(undo, root)
    assert [record.destination_path for record in preview] == [NAMES[1], NAMES[0]]
    assert all(record.status == "would_undo" for record in preview)
    assert (root / "1/filed.txt").is_file()
    undo_manifest(undo, root, execute=True)
    for name in NAMES:
        assert (root / name).read_text(encoding="utf-8") == name


@pytest.mark.parametrize("blocked", ["undo.tsv", "log.tsv"])
def test_reserve_outputs_before_creating_destination_directories(
    batch: Path, blocked: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = batch.parent
    original = Path.open

    def fail_open(path, *args, **kwargs):
        if path.name == blocked:
            raise PermissionError("output unavailable")
        return original(path, *args, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "open", fail_open)
        with pytest.raises(PermissionError, match="output unavailable"):
            apply_manifest(batch, root, execute=True, log_out=root / "log.tsv")
    assert not (root / "1").exists()
    assert all((root / name).exists() for name in NAMES)
    if (root / "undo.tsv").exists():
        assert read_tsv(root / "undo.tsv") == []


def test_no_undo_rows_when_the_first_move_fails(
    batch: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_first(*args):
        raise OSError("move interrupted")

    monkeypatch.setattr(Path, "rename", fail_first)
    with pytest.raises(OSError, match="move interrupted") as error:
        apply_manifest(batch, batch.parent, execute=True)
    assert "Completed moves: 0" in error.value.__notes__[0]
    assert read_tsv(batch.parent / "undo.tsv") == []
    assert all((batch.parent / name).is_file() for name in NAMES)


def test_empty_and_preview_batches_leave_no_recovery_file(batch: Path) -> None:
    root = batch.parent
    assert len(apply_manifest(batch, root)) == len(NAMES)
    write_manifest(batch, [ProposalRow(NAMES[0], "move", "1", "a", "hold", "low", "sample")])
    assert apply_manifest(batch, root, execute=True) == []
    assert not (root / "undo.tsv").exists()
    assert not (root / "1").exists()


def test_first_header_failure_leaves_files_in_place(
    batch: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail_header(writer):
        raise OSError("output full")

    monkeypatch.setattr(csv.DictWriter, "writeheader", fail_header)
    with pytest.raises(OSError, match="output full"):
        apply_manifest(batch, batch.parent, execute=True)
    assert not (batch.parent / "1").exists()
    assert all((batch.parent / name).is_file() for name in NAMES)


def test_final_output_failure_reports_actual_count_and_keeps_independent_log(
    batch: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    root = batch.parent
    log = root / "applied.tsv"

    def fail_rows(writer, rows):
        raise OSError("recovery output full")

    monkeypatch.setattr(csv.DictWriter, "writerows", fail_rows)
    status = main(
        ["apply", str(batch), "--root", str(root), "--execute", "--log-out", str(log)]
    )
    assert status == 1
    error = capsys.readouterr().err
    assert "recovery output full" in error and "Completed moves: 3" in error
    assert "incomplete" in error
    assert read_tsv(root / "undo.tsv") == []
    assert [row["source_path"] for row in read_tsv(log)] == list(NAMES)
