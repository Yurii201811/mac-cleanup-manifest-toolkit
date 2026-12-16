# Mac Cleanup Manifest Toolkit

[![CI](https://github.com/Yurii201811/mac-cleanup-manifest-toolkit/actions/workflows/ci.yml/badge.svg)](https://github.com/Yurii201811/mac-cleanup-manifest-toolkit/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Manifest-first file cleanup for cautious rename and move workflows.

This toolkit helps you inspect messy folders, generate reviewable TSV manifests,
validate proposed moves, apply only approved rows, and produce undo logs. It was
designed for personal Mac cleanup work where guesses are expensive and every
batch should be auditable before anything moves.

## What It Does

- Inspects files into small context cards without requiring cloud services.
- Generates proposal manifests with relative paths by default.
- Suggests safer filenames for opaque document names.
- Holds sensitive-looking paths instead of previewing their contents.
- Validates manifests before apply.
- Applies only approved move or rename rows.
- Writes undo manifests for rollback.
- Scans repositories or manifests for obvious secrets and private local paths.

## Project Signals

- Public-safe sample inbox with fake files and sensitive-filename examples.
- Dry-run-first CLI with explicit approval gates before moving files.
- Tests cover scanning, rename suggestions, manifest execution, and secret scans.
- CI checks Python 3.11 through 3.14.
- MIT licensed with privacy, architecture, workflow, and manifest-format docs.

## Install

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[test]'
```

## Quick Start

Try the [reviewed sample](sample_data/reviewed.tsv) against the fictional
inbox. These commands leave the inbox unchanged.

```bash
mac-cleanup validate sample_data/reviewed.tsv --root sample_data/inbox
mac-cleanup apply sample_data/reviewed.tsv --root sample_data/inbox
```

Expect `"ok": true` and **one** `would_apply` record for
`IMG_0001.txt` → `Filed/Workshop notes.txt`. The CSV stays under review and
the held item stays in place. Try changing the destination or approval in a
copy of the TSV to see how the preview changes.

Generate your own proposals from the same sample with these commands.

```bash
mac-cleanup inspect sample_data/inbox --out runs --max-depth 2
mac-cleanup suggest-renames sample_data/inbox --out runs
```

Each command prints a `run_dir`. Open `manifest.tsv` for inspection results or
`rename_manifest.tsv` for rename suggestions inside the corresponding directory.
Read the [workflow](docs/workflow.md) before using `--execute` or undoing a batch.

If an apply stops midway, [check the completed moves](docs/workflow.md#if-apply-stops-partway-through)
before retrying. On `main`, an ordinary move error leaves an undo TSV for the
completed moves when the output is writable. Keep a backup in case the process
or disk fails.

### Resolving a conflict

If two moves would create `Report.txt` and `report.txt` in the same folder,
validation names both rows. Choose distinct filenames or leave one move under
review. For a folder and a file inside it, review the **entire** folder first.
Move the whole folder as a single row or move individual files in a separate
batch. The toolkit rejects a folder move that would carry a listed, unapproved
child. It cannot infer the intended status of files omitted from the manifest.

## Manifest Contract

The core TSV columns are:

```text
source_path	action	destination	proposed_name	gate	confidence	reason
```

- `source_path`: relative path under the chosen root.
- `action`: `keep`, `hold`, `move`, `rename`, or `move_rename`.
- `destination`: relative destination directory under the chosen root.
- `proposed_name`: final file or directory name.
- `gate`: `review`, `hold`, `no_apply`, `approved`, or `ready_to_apply`.
- `confidence`: `low`, `medium`, or `high`.
- `reason`: human-readable evidence.

Only rows with `gate=approved` are executable by default. `ready_to_apply` rows
require `--allow-ready-to-apply`.

## Privacy Model

The repository includes only fake sample data. Generated manifests should use
relative paths and should be reviewed before sharing. Do not publish personal
cleanup logs, raw file previews, full local paths, tokens, private documents, or
undo scripts generated from your real machine.

## Documentation

- [Architecture](docs/architecture.md)
- [Workflow guide](docs/workflow.md)
- [Manifest format](docs/manifest-format.md)
- [Privacy and safety](docs/privacy.md)
- [Roadmap](docs/roadmap.md)
- [Changelog](CHANGELOG.md)

## Status

Useful as a conservative CLI toolkit. The current focus is local file cleanup,
not deletion, deduplication by deletion, or automatic cloud-drive mutation.
