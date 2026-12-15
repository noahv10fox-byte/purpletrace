# PurpleTrace

**Turn authorized purple-team exercise telemetry into an evidence-backed detection coverage report.**

PurpleTrace takes a declared exercise scenario and normalized event records, then checks whether the expected signals appeared in the right order, within a time window, and on the same host or account. It points every matched step back to its source file and line. Missing stages stay visible, so a team can distinguish “the endpoint event exists” from “the whole detection and alert path worked.”

PurpleTrace is an offline analysis tool. It never launches attack simulations, connects to a SIEM, or changes a system. Use synthetic data or telemetry from exercises you are authorized to review.

_Version: 0.6.0_

## Why it is useful

- **Sequence-aware coverage:** evaluate multi-step chains rather than counting isolated event types.
- **Entity correlation:** bind stages to the same host, user, or other stable event field.
- **Time bounds:** require each step to follow the previous one within a per-chain window.
- **Evidence trail:** include event time, source file, and JSONL line for each match.
- **ATT&CK context:** attach technique and tactic labels to each chain and report coverage by technique.
- **Actionable gaps:** show which stage was absent and include a review recommendation from the scenario author.
- **Three report formats:** Markdown for pull requests, JSON for pipelines, and standalone HTML for review meetings.
- **Credential-aware reports:** raw event bodies stay out of reports unless explicitly requested; opt-in fields are heuristically redacted.
- **Bounded work:** configurable caps on event count, total decompressed bytes, line size, matcher comparisons, and regex operations protect CI runners from oversized exports and expensive scenarios.
- **Private by default:** reports contain evidence pointers, not raw event bodies; including redacted event fields requires an explicit CLI flag.
- **No runtime dependencies:** Python 3.10+ and the standard library only.

## Quick start

From this directory:

```console
python -m pip install -e .
purpletrace validate examples/exercise.json
purpletrace evaluate --scenario examples/exercise.json --events examples/events.jsonl
purpletrace evaluate --scenario examples/exercise.json --events examples/events.jsonl examples/alerts.jsonl --deduplicate
purpletrace evaluate --scenario examples/exercise.json --events examples/events.jsonl --format html --output report.html
purpletrace evaluate --scenario examples/privacy-scenario.json --events examples/privacy-events.jsonl --format json --include-redacted-events
```

If you prefer not to install the package, add `src` to Python's import path first.

```console
# Bash
PYTHONPATH=src python -m purpletrace validate examples/exercise.json

# PowerShell
$env:PYTHONPATH = "src"; python -m purpletrace validate examples/exercise.json
```

## Tests and demo

Run the same unit and regression suite used by GitHub Actions:

```console
python -m pip install -e ".[test,lint]"
python -m pytest --cov=purpletrace --cov-report=term-missing -q
python -m ruff check .
```

The recorded English CLI showcase is [PurpleTrace Live Showcase](media/purpletrace-tour.mp4), with the full commands in [the showcase transcript](docs/video-transcript.md). It runs the synthetic examples, creates Markdown/JSON/HTML reports, shows the coverage gate, and demonstrates redaction. Rebuild it with `python tools/render_demo.py` after installing the optional `demo` extra.

All example telemetry is fabricated. The main exercise demonstrates one fully observed chain and one partial chain; the privacy example uses a fake marker to show the opt-in redaction behavior.

## GitHub Action

PurpleTrace ships as a composite GitHub Action. It writes the report to the job summary, exposes coverage outputs, and can fail a workflow when a team-defined minimum is missed.

```yaml
permissions:
  contents: read

steps:
  - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
    with:
      persist-credentials: false
  - uses: OWNER/purpletrace@v0.6.0
    id: purpletrace
    with:
      scenario: security/exercise.json
      events: |
        artifacts/endpoint.jsonl.gz
        artifacts/siem-alerts.jsonl
      deduplicate: "true"
      min-step-coverage: "0.8"
      report-path: purpletrace-report.md

  - name: Show coverage
    run: echo "${{ steps.purpletrace.outputs.step-coverage }}"
```

Replace `OWNER/purpletrace@v0.6.0` with the published repository and release tag. The action reference at the repository root is also exercised by [the synthetic example workflow](.github/workflows/purpletrace.yml). Pin the PurpleTrace reference to a full commit SHA in production workflows too.

## Inputs

### Exercise scenario

Scenario files are JSON with `schema_version: 1`. A chain describes a defensive expectation; its `steps` are ordered predicates over normalized event fields.

The repository includes a JSON Schema for editor completion and external JSON Schema validators at [scenario.schema.json](schema/scenario.schema.json). The CLI also validates runtime limits and matcher safety rules.

```json
{
  "schema_version": 1,
  "exercise": "Quarterly endpoint detection validation",
  "chains": [
    {
      "id": "script-alert",
      "name": "Script execution reaches the alert queue",
      "technique_id": "T1059.001",
      "tactic": "execution",
      "severity": "medium",
      "correlate_by": ["host.name", "user.name"],
      "max_gap_seconds": 600,
      "recommendation": "Review script logging and the endpoint-to-SIEM forwarding path.",
      "steps": [
        {
          "id": "process",
          "name": "Interpreter process observed",
          "where": {"event.category": "process", "process.name": "powershell.exe"}
        },
        {
          "id": "alert",
          "name": "Alert emitted",
          "where": {"event.kind": "alert", "rule.tags": {"op": "contains", "value": "attack.t1059.001"}}
        }
      ]
    }
  ]
}
```

`correlate_by` prevents unrelated events on different entities from completing a chain. If omitted, the matcher still enforces chronological order and the time window but does not bind events to an entity. Prefer stable identifiers present in every relevant source. `max_gap_seconds` is the maximum time between consecutive steps. Equal timestamps establish order only when the events are in the same file and the later JSONL line follows the earlier one; timestamps tied across files are ambiguous and cannot complete an ordered chain.

Supported matcher values:

| Form | Meaning |
|---|---|
| `"field": "value"` | Exact match; strings compare case-insensitively by default |
| `"field": ["a", "b"]` | Match one of the listed values |
| `{"op":"eq","value":"x"}` | Exact equality |
| `{"op":"in","value":["x","y"]}` | Membership |
| `{"op":"contains","value":"x"}` | Substring or list item |
| `{"op":"regex","value":"^prefix"}` | Restricted regex (no groups, alternation, backreferences, or more than one variable repetition; matched fields are capped at 4096 characters) |
| `{"op":"exists","value":true}` | Field is present and non-null |
| `{"op":"gt/gte/lt/lte","value":5}` | Numeric or compatible ordered comparison |

Field paths use dot notation, such as `host.name` or `event.action`. Matchers within one step are combined with AND. Use `--case-sensitive` to change string comparison behavior.

### Event stream

Events are newline-delimited JSON, optionally gzip-compressed (`.jsonl.gz`). Each line must be an object with an ISO-8601 `@timestamp` or `timestamp`; timestamps without an offset are interpreted as UTC. Pass multiple files after `--events`, or list one path per line in the Action input. PurpleTrace merges the sources chronologically and retains the original source path and line. It does not require a specific vendor schema: normalize fields upstream, then reference them in `where` and `correlate_by`.

Example:

```json
{"@timestamp":"2026-01-15T10:00:00Z","event":{"category":"process","action":"start"},"host":{"name":"ws-042"},"user":{"name":"analyst"},"process":{"name":"powershell.exe"}}
```

Blank lines and lines beginning with `#` are ignored. Malformed JSON or timestamps produce a source-line error and stop the run; no partial report is emitted. Defaults cap scenarios at 2 MiB, 250 chains, 50 steps per chain, 1,000 total steps, and 32 matcher fields per step. Telemetry is capped at 250,000 records, 256 MiB decompressed, 1 MiB per line, and 128 files. A preflight work budget caps field comparisons at 25 million and regex operations at 25,000. Tune input limits with `--max-events`, `--max-input-bytes`, `--max-line-bytes` and work limits with `--max-matcher-evaluations`, `--max-regex-evaluations` when analyzing trusted larger exports.

`--deduplicate` drops events whose complete JSON objects are identical across the supplied files. It is off by default because identical-looking records can sometimes represent distinct events. Absolute input paths outside the working directory are shortened to opaque source labels in reports.

## Interpretation

- **Detected:** all declared steps matched in order, within the time window, and on the correlated entity.
- **Partial:** a valid prefix matched, but a later step did not.
- **Missing:** no ordered prefix matched. Individual later-stage signals can still be marked as observed.

Reports separate **ordered coverage** (steps that participate in a valid sequence) from **raw signal coverage** (steps with any matching event, even when out of order or on another entity). This exposes a useful distinction: telemetry may exist while the correlation or alert path still fails. For each unmatched step, PurpleTrace shows a likely reason and a sample source line when it found an uncorrelated candidate.

For absent stages, the report also labels likely evidence issues: no matching event, an event before its predecessor, an event outside the time window, an entity mismatch, or an ordering/reuse conflict.

Coverage is evidence of matching the declared predicates in the supplied export. It does not prove a control is effective across all systems or that a missing match is a detection failure: collection gaps, schema differences, dropped events, and clock skew can produce the same result. Review the referenced source events before making operational decisions.

## CI use

The JSON report has stable `schema_version`, ordered and raw coverage metrics, chain status, and evidence references. A pipeline can archive it as an artifact or apply its own policy threshold. PurpleTrace deliberately reports results without choosing a universal pass/fail threshold; exercise owners define what acceptable coverage means for their environment.

```console
purpletrace evaluate --scenario exercise.json --events replay.jsonl --format markdown --output artifacts/purpletrace.md --json-output artifacts/purpletrace.json --min-step-coverage 0.8
```

## Comparing reports

`purpletrace compare BASELINE CURRENT` compares two JSON reports from earlier
runs. It lists regressions, improvements, changed steps, added and removed
chains, and the ordered step coverage delta. Exit codes: `0` no regression,
`1` at least one regression, `2` an invalid report.

```console
$ purpletrace evaluate --scenario examples/exercise.json --events examples/events.jsonl examples/alerts.jsonl --format json --output baseline.json
$ purpletrace evaluate --scenario examples/exercise.json --events empty.jsonl --format json --output current.json
$ purpletrace compare baseline.json current.json
PurpleTrace compare
Baseline: Windows credential access and persistence tabletop (synthetic data) (2 chains, 80.0% ordered coverage)
Current:  Windows credential access and persistence tabletop (synthetic data) (2 chains, 0.0% ordered coverage)
Coverage change: -80.0%
Complete chains: 1 -> 0
Regressions (2):
  credential-to-persistence: detected -> missing (3 -> 0 of 3 steps); lost: alert, credential-access, persistence
  suspicious-script: partial -> missing (1 -> 0 of 2 steps); lost: script-event
Unchanged chains: 0
Regressed: yes
```

`--json` prints the same data with `tool`, `schema_version: 1`, `baseline`,
`current`, `coverage_delta`, `regressions`, `improvements`, `changed`, `added`,
`removed`, `unchanged` and `regressed`.

`--markdown` prints a Markdown summary for pull request comments, with the same
exit codes. It is mutually exclusive with `--json`; combining both exits 2.

```console
$ purpletrace compare baseline.json current.json --markdown
# PurpleTrace compare

- **Baseline:** Windows credential access and persistence tabletop (synthetic data) (2 chains, 80.0% ordered coverage)
- **Current:** Windows credential access and persistence tabletop (synthetic data) (2 chains, 0.0% ordered coverage)
- **Coverage change:** -80.0%
- **Complete chains:** 1 -> 0
- **Regressed:** yes

## Regressions (2)

| Chain | Name | Status | Steps | Lost steps | Gained steps |
| --- | --- | --- | --- | --- | --- |
| `credential-to-persistence` | Credential access followed by persistence | detected -> missing | 3 -> 0 of 3 | `alert`, `credential-access`, `persistence` | — |
| `suspicious-script` | Suspicious script execution alert | partial -> missing | 1 -> 0 of 2 | `script-event` | — |

## Unchanged chains

0
```

The Markdown output shows Regressions, Improvements, Changed steps, Added
chains and Removed chains only when those lists are non-empty, and always ends
with Unchanged chains. Tabular sections use columns `Chain`, `Name`, `Status`,
`Steps`, `Lost steps` and `Gained steps`; an empty lost/gained list is `—`.

Limits: chains are matched by `id`. A regression is a lower chain status
(`missing` < `partial` < `detected`) or fewer detected steps. A chain whose
detected steps changed without a count or status change is listed under
`changed` and does not fail the command. Reports must be PurpleTrace JSON with
`schema_version: 1` and at most 8 MiB each. The Markdown renderer is a display
format only: it strips control and bidirectional characters, escapes
Markdown syntax in exercise and chain names, and wraps chain and step IDs in
inline code so values such as `|` or backticks cannot break tables. JSON fields
and `schema_version` are unchanged.

## Project layout

```text
src/purpletrace/  matcher, CLI, report renderers
examples/         synthetic exercise and event stream
```

## Safety and privacy

- Only analyze telemetry you are authorized to access.
- Do not commit raw production logs. They may include personal data or secrets.
- Reports include source references and timestamps by default, not raw event bodies. `--include-redacted-events` opts JSON output into event fields after heuristic redaction; that redaction is a safeguard, not a guarantee. Review exported artifacts before sharing them. GitHub Action reports never include raw event bodies.
- Regex matchers use a restricted syntax and only inspect values up to 4,096 characters; `contains` is better for large text fields.
- PurpleTrace is read-only and offline: it does not execute payloads, query infrastructure, or send network traffic.

## License

MIT. See [LICENSE](LICENSE).
