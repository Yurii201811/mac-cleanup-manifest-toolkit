# Workflow

This project is built around a simple rule: no meaningful file cleanup happens
without a manifest.

## 1. Inspect

Run `mac-cleanup inspect` against a narrow root. The command writes:

- `context_cards/`: one small JSON card per item.
- `manifest.tsv`: reviewable proposal rows.
- `manifest.json`: the same rows for tools.
- `README.md`: run counts and approval boundary.

Sensitive-looking paths are held without content preview.

## 2. Review

Open the manifest and change only rows you truly approve:

- Set `gate` to `approved`.
- Keep sensitive or ambiguous rows as `hold` or `review`.
- Keep system files and runtime dependencies as `no_apply`.

## 3. Validate

Run `mac-cleanup validate MANIFEST --root ROOT`. Validation checks required
columns, path containment, destination collisions, and gate/action combinations.

Review every reported row. For example, if two rows would create
`Filed/Report.txt` and `Filed/report.txt`, resolve the conflict before
continuing. The same check applies to composed and decomposed Unicode names.
Use the same `--allow-ready-to-apply` setting throughout validation and preview.
An empty preview (`[]`) means no rows were eligible.

If a folder move includes a held or unreviewed item, keep the folder in
place and select individual files. An approved folder alone moves all of
its contents, including anything omitted from the manifest.

## 4. Apply

Run `mac-cleanup apply MANIFEST --root ROOT` first. This is a dry-run.

Use `--execute` only after reviewing the dry-run output. The command writes an
undo TSV beside the manifest unless `--undo-out` is provided. If the default
`undo.tsv` already exists, keep it and choose a new file for this batch, such
as `--undo-out runs/second-batch.tsv`. Include the same option in the preview.

The optional `--log-out` writes a record even during a dry run. Choose a
different file for each invocation. Both output files need existing parent
directories and must stay separate from the files being moved.

### If apply stops partway through

On `main`, apply opens the requested outputs exclusively and flushes their
headers before creating destination directories or moving files. If opening a
file or writing a header fails, no files move. A header-only file may remain.
Use new output names for the next attempt.

When a later directory creation, rename or log write fails, apply stops. It
writes the completed moves to the undo TSV in reverse order, then reports
the error and the number of completed moves. It leaves the files where they
are so you can review the result.

1. Compare the undo rows with that count and the actual paths on disk. For
   example, if move three failed, expect two data rows for moves two and one.
2. Preview `mac-cleanup undo UNDO_TSV --root ROOT` using the same root. Check
   the original filenames, including any leading or trailing spaces.
3. If the preview matches, add `--execute` to restore those items. Empty
   destination directories may remain.

Keep a backup. The executor holds rollback rows in memory until the batch ends
or a handled error interrupts it. A crash, forced exit, full disk or failure
while writing the undo TSV can leave it incomplete. In that case, stop and
reconcile the original manifest, any available log and the actual files
before trying another operation.

## 5. Undo

Run `mac-cleanup undo UNDO_TSV --root ROOT` first for a dry-run, then add
`--execute` after review. Undo preflights every row before the first move and
fails closed on missing, duplicate, or overlapping rollback paths—including
case and Unicode aliases common on APFS—so an invalid later row cannot leave an
earlier row partially undone. Filesystem races or permission failures during
execution can still produce a partial undo; keep the undo TSV until the restored
paths have been checked.
