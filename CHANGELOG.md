# Changelog

All notable changes to this project are documented here.

## Unreleased

- Include the fictional review and its three sample files in the source archive.
  CI runs the bundled tests after extraction, including the README preview.
- Open recovery and log outputs before moving files. On ordinary apply errors,
  report the completed count and write their undo rows in reverse order.
- Restore filenames with leading or trailing spaces exactly as recorded.
- Check all planned moves before apply. Reject duplicate and overlapping paths,
  Mac case and Unicode aliases, blocked destination directories and folder moves
  that include an unapproved manifest row.
- Share path checks between apply and undo. Use one reviewed TSV snapshot per
  invocation and report combined move and rename operations as `move_rename`.
- Accept UTF-8 spreadsheet exports with a byte order mark. Report ambiguous
  columns, shifted cells and invalid approval values before preview.
- Preserve existing undo and log files. Refuse output paths that conflict with
  planned moves or each other.
- Add a runnable, dry-run-only example using the fictional inbox.

## 0.2.0 - 2026-11-21

- Preflighted complete undo manifests before mutation, including APFS-equivalent
  and cross-set path collisions, so invalid rollback plans fail closed.
- Rejected directory moves into their own descendants before execution can
  create nested paths or mutate the source tree.
- Added public repository polish: README quality signals, documentation links,
  package project URLs, GitHub issue templates, and a pull request template.
- Fixed direct local test discovery by adding `src` to the pytest import path.

## 0.1.0 - 2026-05-31

- Initial public MVP for manifest-first local file cleanup, rename suggestions,
  approval-gated apply/undo workflows, and secret scanning.
- Added fake sample data, privacy documentation, manifest docs, security policy,
  and tests for the core CLI behavior.
