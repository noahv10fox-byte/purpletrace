# Changelog

## 0.6.0

- Add `purpletrace compare --markdown` for a Markdown summary of the comparison,
  suitable for pull request comments. It includes the summary, regressions,
  improvements, changed steps, added and removed chains. `--markdown` and
  `--json` are mutually exclusive; exit codes and JSON fields are unchanged.
- Escape Markdown syntax and strip control characters from compared exercise,
  chain and step values; step IDs are rendered as inline code.
- Add GitHub Actions release workflow for `v*` tags: checks the tag against
  `pyproject.toml`, builds the wheel and sdist, and uploads both to the release.
- Format the repository with `ruff format`, clearing old files that failed
  `ruff format --check .`.
- Keep `__version__` in sync with `pyproject.toml` (0.6.0).

## 0.5.0

- Add `purpletrace compare BASELINE CURRENT [--json]` to compare two JSON
  reports. It lists regressions, improvements, changed steps, added and removed
  chains, and the ordered step coverage delta. Exit 0 without regressions, 1
  with at least one regression, 2 for an invalid report.
- Keep `__version__` in sync with `pyproject.toml` (0.5.0).

## 0.4.0

- Add deterministic regression, security, CLI, renderer, and parser mutation tests with a Python-version CI matrix.
- Reject duplicate JSON keys, excessive nesting, non-finite numbers, invalid matcher shapes, and overflowing timestamps with controlled errors.
- Strip terminal control and bidirectional characters from CLI output; protect Markdown table structure and multiline GitHub Action outputs.
- Treat equal-time events from separate files as ambiguous when evaluating step order.
- Add an optional reproducible video-tour renderer and publishable demo artifact.

## 0.3.0

- Make reports private by default by storing event references instead of event bodies.
- Add opt-in redacted JSON evidence for local analysis.
- Bound scenario size, event count, decompressed input size, line size, matcher work, and regex work.
- Restrict regex syntax to a small, safer subset and mask external absolute paths in reports.
- Add a JSON Schema for exercise scenario authoring.

## 0.2.0

- Merge multiple JSONL and gzip-compressed JSONL sources chronologically, with opt-in exact-event deduplication.
- Separate raw signal coverage from valid ordered-chain coverage and show candidate evidence for uncorrelated stages.
- Cache parsed event timestamps, validate matcher fields and operators up front, and expose machine-readable metrics.
- Generate Markdown and JSON in one evaluation; extend the GitHub Action with multi-file inputs and coverage outputs.

## 0.1.0

- Add scenario validation and ordered, time-bounded event correlation.
- Add entity binding, evidence references, likely gap diagnoses, and credential-field redaction.
- Add Markdown, JSON, and HTML reports plus a minimum-coverage CLI gate.
- Add a composite GitHub Action and synthetic example workflow.
