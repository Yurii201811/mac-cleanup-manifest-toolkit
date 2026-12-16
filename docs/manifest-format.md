# Manifest Format

Manifest files are tab-separated text files with this header:

```text
source_path	action	destination	proposed_name	gate	confidence	reason
```

Save as UTF-8 TSV. A UTF-8 byte order mark is accepted. Keep column names
unique and supply one cell per column, even for blank cells. Extra named
columns are ignored. Quote cells containing tabs or newlines. Actions and gates
must match the names below exactly, including the absence of surrounding spaces.

## Path Rules

- Prefer relative paths.
- Absolute paths are rejected by default.
- `..` path traversal is rejected.
- Destinations must stay under the root.
- A directory cannot be moved into one of its own descendants.
- Every approved source and target must be distinct, including case and
  Unicode normalization variants. Sibling files can share a destination
  directory.
- A source or target cannot contain another moving source or target. A folder
  move cannot include another listed source that lacks approval. For a held
  symbolic link this covers both the link and the location it points to.
- A file cannot serve as a destination directory.
- `proposed_name` must be a single filename or directory name, not a path.

## Actions

- `keep`: leave in place.
- `hold`: intentionally stop and preserve.
- `move`: move to a destination with the same name unless `proposed_name` is set.
- `rename`: keep the current directory and change the name.
- `move_rename`: move to a destination and change the name.

The toolkit does not implement delete actions.

## Gates

- `review`: proposed but not approved.
- `hold`: preserve for manual review.
- `no_apply`: never applied by this CLI.
- `approved`: eligible for apply.
- `ready_to_apply`: eligible only with `--allow-ready-to-apply`.
