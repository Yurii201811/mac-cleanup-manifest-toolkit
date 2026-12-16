from __future__ import annotations

import json
from pathlib import Path

import pytest

from mac_cleanup_manifest.cli import main
from mac_cleanup_manifest.executor import apply_manifest, check_outputs, undo_manifest
from mac_cleanup_manifest.manifest import PlannedMove, validate_manifest
from mac_cleanup_manifest.models import ProposalRow
from mac_cleanup_manifest.scanner import write_manifest


def move(source: str, name: str, folder: str = "Filed", gate: str = "approved") -> ProposalRow:
    return ProposalRow(source, "move", folder, name, gate, "high", "synthetic sample")


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize(
    ("first", "second", "problem"),
    [
        (move("one", "a"), move("one", "b"), "duplicate source"),
        (move("one", "Note"), move("two", "note"), "duplicate target"),
        (move("one", "Résumé"), move("two", "Re\u0301sume\u0301"), "duplicate target"),
        (move("Folder", "a"), move("Folder/child", "b"), "overlaps"),
        (move("one", "a"), move("two", "b", "Filed/a/sub"), "overlaps"),
        (move("Folder", "a"), move("two", "b", "FOLDER/sub"), "overlaps"),
        (move("one", "a"), move("two", "b", "one/sub"), "not a directory"),
    ],
)
def test_whole_plan_preflight(
    tmp_path: Path, first: ProposalRow, second: ProposalRow, problem: str, reverse: bool
) -> None:
    (tmp_path / "Folder").mkdir()
    for name in ("one", "two", "Folder/child"):
        (tmp_path / name).write_text(name, encoding="utf-8")
    manifest = tmp_path / "manifest.tsv"
    write_manifest(manifest, [second, first] if reverse else [first, second])

    errors, _ = validate_manifest(manifest, tmp_path)

    assert any(problem in error and "row " in error for error in errors)
    with pytest.raises(ValueError, match=problem):
        apply_manifest(manifest, tmp_path)
    assert not (tmp_path / "Filed").exists()


@pytest.mark.parametrize("gate", ["hold", "review", "no_apply", "ready_to_apply"])
def test_directory_cannot_carry_an_unapproved_row(tmp_path: Path, gate: str) -> None:
    (tmp_path / "Folder").mkdir()
    (tmp_path / "Folder/child").touch()
    manifest = tmp_path / "manifest.tsv"
    write_manifest(manifest, [move("Folder", "a"), move("Folder/child", "b", gate=gate)])

    with pytest.raises(ValueError, match="unapproved"):
        apply_manifest(manifest, tmp_path)


def test_ready_rows_require_opt_in_for_collision_checks(tmp_path: Path) -> None:
    (tmp_path / "one").touch()
    (tmp_path / "two").touch()
    manifest = tmp_path / "manifest.tsv"
    write_manifest(manifest, [move("one", "a"), move("two", "A", gate="ready_to_apply")])

    errors, warnings = validate_manifest(manifest, tmp_path)
    assert not errors and len(warnings) == 1
    assert len(apply_manifest(manifest, tmp_path)) == 1
    with pytest.raises(ValueError, match="duplicate target"):
        apply_manifest(manifest, tmp_path, allow_ready_to_apply=True)


def test_validate_and_apply_agree_on_spreadsheet_input(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "one").touch()
    manifest = tmp_path / "manifest.tsv"
    write_manifest(manifest, [move("one", "Review.txt")])
    manifest.write_bytes(b"\xef\xbb\xbf" + manifest.read_bytes())
    args = [str(manifest), "--root", str(tmp_path)]

    assert main(["validate", *args]) == 0
    assert json.loads(capsys.readouterr().out)["ok"]
    assert main(["apply", *args]) == 0
    preview = json.loads(capsys.readouterr().out)
    assert preview[0]["destination_path"] == "Filed/Review.txt"
    assert preview[0]["status"] == "would_apply"
    assert (tmp_path / "one").exists() and not (tmp_path / "Filed").exists()


@pytest.mark.parametrize(
    ("value", "replacement", "problem"),
    [
        ("gate", "gate\tgate", "duplicate column"),
        ("approved", "approved ", "unsupported gate"),
        ("move", " move", "unsupported action"),
        ("synthetic sample", "shifted\tcolumns", "expected 7"),
        ("high\tsynthetic sample", "high", "expected 7"),
        ("one\t", "\t", "source_path"),
    ],
)
def test_reject_ambiguous_import(
    tmp_path: Path, value: str, replacement: str, problem: str
) -> None:
    (tmp_path / "one").touch()
    manifest = tmp_path / "manifest.tsv"
    write_manifest(manifest, [move("one", "a")])
    text = manifest.read_text(encoding="utf-8").replace(value, replacement, 1)
    manifest.write_text(text, encoding="utf-8")

    errors, _ = validate_manifest(manifest, tmp_path)
    assert any(problem in error for error in errors)
    with pytest.raises(ValueError, match=problem):
        apply_manifest(manifest, tmp_path)


def test_undo_detects_a_blocked_destination_parent(tmp_path: Path) -> None:
    (tmp_path / "one").touch()
    (tmp_path / "two").touch()
    undo = tmp_path / "undo.tsv"
    undo.write_text("current_path\toriginal_path\none\ttwo/sub/old\n", encoding="utf-8-sig")

    with pytest.raises(ValueError, match="not a directory"):
        undo_manifest(undo, tmp_path)


def test_readme_preview() -> None:
    samples = Path(__file__).resolve().parents[1] / "sample_data"
    preview = apply_manifest(samples / "reviewed.tsv", samples / "inbox")

    assert len(preview) == 1
    assert preview[0].source_path == "IMG_0001.txt"
    assert preview[0].destination_path == "Filed/Workshop notes.txt"
    assert preview[0].action == "move_rename"
    assert preview[0].status == "would_apply"


def test_keep_quoted_text_and_ignore_unrelated_columns(tmp_path: Path) -> None:
    (tmp_path / "one").touch()
    manifest = tmp_path / "manifest.tsv"
    manifest.write_text(
        "source_path\taction\tdestination\tproposed_name\tgate\tconfidence\treason\textra\n"
        'one\tmove\tFiled\tone\tapproved\thigh\t"first\tline\nsecond"\tfixture\n',
        encoding="utf-8",
    )

    preview = apply_manifest(manifest, tmp_path)
    assert preview[0].action == "move"
    assert preview[0].reason == "first\tline\nsecond"


@pytest.mark.parametrize("content", [None, b"\xff\xfe", b'field\n"unclosed'])
def test_unreadable_manifests_return_cli_errors(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], content: bytes | None
) -> None:
    manifest = tmp_path / "manifest.tsv"
    if content is not None:
        manifest.write_bytes(content)
    args = [str(manifest), "--root", str(tmp_path)]
    assert main(["validate", *args]) == 1
    assert "Cannot read" in json.loads(capsys.readouterr().out)["errors"][0]
    assert main(["apply", *args]) == 1
    assert "Cannot read" in capsys.readouterr().err
    assert main(["undo", *args]) == 1
    assert "Cannot read" in capsys.readouterr().err


def test_next_batch_preserves_previous_undo_and_log_files(tmp_path: Path) -> None:
    (tmp_path / "one").touch()
    manifest = tmp_path / "manifest.tsv"
    write_manifest(manifest, [move("one", "a")])
    undo = tmp_path / "undo.tsv"
    undo.write_text("first batch", encoding="utf-8")

    with pytest.raises(ValueError, match="--undo-out"):
        apply_manifest(manifest, tmp_path)
    second = tmp_path / "second.tsv"
    log = tmp_path / "preview.tsv"
    preview = apply_manifest(manifest, tmp_path, undo_out=second, log_out=log)
    assert preview[0].status == "would_apply"
    assert not second.exists()
    assert "would_apply" in log.read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="--log-out"):
        apply_manifest(manifest, tmp_path, undo_out=second, log_out=log)
    assert undo.read_text(encoding="utf-8") == "first batch"


@pytest.mark.parametrize(
    ("undo", "log", "problem"),
    [
        ("new.tsv", "NEW.tsv", "different files"),
        ("new.tsv", "Filed/result.txt", "overlaps row"),
        ("Filed/RESULT.TXT", None, "overlaps row"),
        ("missing/undo.tsv", None, "existing output directory"),
        ("Folder/undo.tsv", None, "overlaps row"),
    ],
)
def test_output_conflicts(
    tmp_path: Path, undo: str, log: str | None, problem: str
) -> None:
    (tmp_path / "Folder").mkdir()
    (tmp_path / "Filed").mkdir()
    manifest = tmp_path / "manifest.tsv"
    write_manifest(manifest, [move("Folder", "result.txt")])

    with pytest.raises(ValueError, match=problem):
        apply_manifest(
            manifest, tmp_path, undo_out=tmp_path / undo,
            log_out=tmp_path / log if log else None,
        )
    assert (tmp_path / "Folder").is_dir()
    assert not list((tmp_path / "Filed").iterdir())


def test_checked_outputs_are_independent_of_a_moving_folder(tmp_path: Path) -> None:
    source, reports = tmp_path / "Folder", tmp_path / "Reports"
    source.mkdir()
    reports.mkdir()
    (source / "alias").symlink_to(reports, target_is_directory=True)
    moves = [PlannedMove(2, source, tmp_path / "Filed")]

    undo, log = check_outputs(
        moves, source / ".." / "undo.tsv", source / "alias" / "preview.tsv"
    )

    assert undo == tmp_path.resolve() / "undo.tsv"
    assert log == reports.resolve() / "preview.tsv"
    assert not undo.exists() and not log.exists()


@pytest.mark.parametrize("folder", ["Folder", "Other"])
def test_held_link_preserves_both_entry_and_target(tmp_path: Path, folder: str) -> None:
    (tmp_path / "Folder").mkdir()
    (tmp_path / "Other").mkdir()
    (tmp_path / "Folder/link").symlink_to("../Other", target_is_directory=True)
    manifest = tmp_path / "manifest.tsv"
    write_manifest(manifest, [move(folder, "a"), move("Folder/link", "b", gate="hold")])

    with pytest.raises(ValueError, match="unapproved row 3"):
        apply_manifest(manifest, tmp_path)
