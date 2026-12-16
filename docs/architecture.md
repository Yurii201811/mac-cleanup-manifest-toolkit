# Architecture

The package is intentionally small and standard-library only.

- `scanner.py`: walks a root and creates context cards.
- `renamer.py`: suggests clearer document names using conservative heuristics.
- `manifest.py` reads TSV files, builds the approved move plan and checks path
  conflicts for both forward and undo plans.
- `executor.py` previews or executes the checked plan and writes rollback records.
- `secret_scan.py`: scans generated artifacts for obvious private data.
- `cli.py`: exposes the command-line interface.

Generated artifacts are designed for review. The CLI avoids hidden state and
does not need a daemon, database, cloud account, or file-provider integration.

Validation and apply use the same planner. Each invocation reads the TSV once.
The planner indexes paths by normalized components, then looks up each parent
prefix. This detects conflicts in either row order without comparing every
pair of paths. An invalid plan returns no executable moves.
