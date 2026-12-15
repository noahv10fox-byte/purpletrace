"""Command-line interface for PurpleTrace."""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from pathlib import Path

from .compare import compare_reports
from .engine import InputError, evaluate, load_events, load_json, validate_scenario
from .render import render_compare_markdown, render_html, render_json, render_markdown


def positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("must be a positive integer") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be a positive integer")
    return parsed


def safe_terminal(value: object) -> str:
    """Keep untrusted scenario values and parser errors from controlling the terminal."""
    text = " ".join(str(value).splitlines())
    return "".join(char for char in text if unicodedata.category(char) not in {"Cc", "Cf", "Cs"})


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="purpletrace",
        description="Measure detection coverage from authorized exercise telemetry. Offline; never executes tests.",
    )
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("validate", help="validate an exercise scenario file")
    check.add_argument("scenario", type=Path)
    run = commands.add_parser("evaluate", help="correlate scenario steps with JSONL telemetry")
    run.add_argument("--scenario", required=True, type=Path)
    run.add_argument(
        "--events",
        required=True,
        type=Path,
        nargs="+",
        help="one or more JSONL or JSONL.GZ telemetry files",
    )
    run.add_argument("--format", choices=("markdown", "json", "html"), default="markdown")
    run.add_argument("--output", type=Path, help="write report to this path (default: stdout)")
    run.add_argument(
        "--json-output", type=Path, help="also write a JSON report in the same evaluation"
    )
    run.add_argument(
        "--deduplicate",
        action="store_true",
        help="discard byte-equivalent event objects across inputs",
    )
    run.add_argument(
        "--max-events",
        type=positive_int,
        default=250_000,
        help="maximum non-comment event records to read (default: 250000)",
    )
    run.add_argument(
        "--max-input-bytes",
        type=positive_int,
        default=256 * 1024 * 1024,
        help="maximum total uncompressed input bytes (default: 268435456)",
    )
    run.add_argument(
        "--max-line-bytes",
        type=positive_int,
        default=1024 * 1024,
        help="maximum bytes per input line (default: 1048576)",
    )
    run.add_argument(
        "--max-matcher-evaluations",
        type=positive_int,
        default=25_000_000,
        help="upper bound on event-field comparisons (default: 25000000)",
    )
    run.add_argument(
        "--max-regex-evaluations",
        type=positive_int,
        default=25_000,
        help="upper bound on regex matches (default: 25000)",
    )
    run.add_argument(
        "--include-redacted-events",
        action="store_true",
        help="include event fields in JSON evidence after heuristic redaction",
    )
    run.add_argument(
        "--case-sensitive", action="store_true", help="make string comparisons case-sensitive"
    )
    run.add_argument(
        "--min-step-coverage",
        type=float,
        help="return exit code 1 when ordered step coverage is below this value (0..1)",
    )
    compare = commands.add_parser(
        "compare",
        help="compare two JSON reports and detect coverage regressions",
        epilog="Exit codes: 0 no regressions, 1 at least one regression, 2 invalid report.",
    )
    compare.add_argument("baseline", type=Path, help="earlier JSON report")
    compare.add_argument("current", type=Path, help="new JSON report to compare")
    output = compare.add_mutually_exclusive_group()
    output.add_argument("--json", action="store_true", help="machine-readable output")
    output.add_argument(
        "--markdown", action="store_true", help="Markdown summary for pull requests"
    )
    return parser


def _compare(args) -> int:
    baseline = load_json(args.baseline, max_bytes=8 * 1024 * 1024)
    current = load_json(args.current, max_bytes=8 * 1024 * 1024)
    result = compare_reports(baseline, current)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    elif args.markdown:
        sys.stdout.write(render_compare_markdown(result))
    else:
        base = result["baseline"]
        cur = result["current"]
        print("PurpleTrace compare")
        print(
            f"Baseline: {safe_terminal(base['exercise'])} "
            f"({base['chain_count']} chains, {base['ordered_step_coverage']:.1%} ordered coverage)"
        )
        print(
            f"Current:  {safe_terminal(cur['exercise'])} "
            f"({cur['chain_count']} chains, {cur['ordered_step_coverage']:.1%} ordered coverage)"
        )
        print(f"Coverage change: {result['coverage_delta']:+.1%}")
        print(f"Complete chains: {base['complete_chains']} -> {cur['complete_chains']}")
        for label, key in (
            ("Regressions", "regressions"),
            ("Improvements", "improvements"),
            ("Changed steps", "changed"),
        ):
            items = result[key]
            if not items:
                continue
            print(f"{label} ({len(items)}):")
            for item in items:
                line = (
                    f"  {safe_terminal(item['id'])}: {item['baseline_status']} -> "
                    f"{item['current_status']} ({item['baseline_detected_steps']} -> "
                    f"{item['current_detected_steps']} of {item['total_steps']} steps)"
                )
                if item["steps_lost"]:
                    line += f"; lost: {safe_terminal(', '.join(item['steps_lost']))}"
                if item["steps_gained"]:
                    line += f"; gained: {safe_terminal(', '.join(item['steps_gained']))}"
                print(line)
        if result["added"]:
            print("Added chains: " + safe_terminal(", ".join(result["added"])))
        if result["removed"]:
            print("Removed chains: " + safe_terminal(", ".join(result["removed"])))
        print(f"Unchanged chains: {result['unchanged']}")
        print(f"Regressed: {'yes' if result['regressed'] else 'no'}")
    return 1 if result["regressed"] else 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "compare":
            return _compare(args)
        scenario = load_json(args.scenario)
        validate_scenario(scenario)
        if args.command == "validate":
            print(
                f"Valid scenario: {safe_terminal(scenario.get('exercise', 'Unnamed exercise'))} "
                f"({len(scenario['chains'])} chains)"
            )
            return 0
        if args.include_redacted_events and args.format != "json" and not args.json_output:
            raise InputError("--include-redacted-events requires --format json or --json-output")
        if args.min_step_coverage is not None and not 0 <= args.min_step_coverage <= 1:
            raise InputError("--min-step-coverage must be between 0 and 1")
        events, ingest = load_events(
            args.events,
            args.deduplicate,
            args.max_events,
            args.max_input_bytes,
            args.max_line_bytes,
        )
        report = evaluate(
            scenario,
            events,
            args.case_sensitive,
            ingest,
            args.include_redacted_events,
            args.max_matcher_evaluations,
            args.max_regex_evaluations,
        )
        rendered = {"markdown": render_markdown, "json": render_json, "html": render_html}[
            args.format
        ](report)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(rendered, encoding="utf-8")
            print(f"Wrote {args.format} report to {safe_terminal(args.output)}")
        else:
            sys.stdout.write(rendered)
        if args.json_output:
            args.json_output.parent.mkdir(parents=True, exist_ok=True)
            args.json_output.write_text(render_json(report), encoding="utf-8")
        if args.min_step_coverage is not None and report["step_coverage"] < args.min_step_coverage:
            print(
                f"Coverage policy failed: {report['step_coverage']:.1%} is below "
                f"the required {args.min_step_coverage:.1%}.",
                file=sys.stderr,
            )
            return 1
        return 0
    except InputError as exc:
        print(f"purpletrace: {safe_terminal(exc)}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"purpletrace: cannot write output: {safe_terminal(exc)}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
