"""Command line and report-rendering regression tests."""

from __future__ import annotations

import json

from purpletrace.cli import main
from purpletrace.render import render_html, render_markdown


def _inputs(tmp_path):
    scenario = tmp_path / "scenario.json"
    events = tmp_path / "events.jsonl"
    scenario.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "exercise": "demo",
                "chains": [{"id": "chain", "steps": [{"id": "one", "where": {"kind": "alert"}}]}],
            }
        ),
        encoding="utf-8",
    )
    events.write_text(
        json.dumps({"@timestamp": "2026-01-01T00:00:00Z", "kind": "alert"}) + "\n", encoding="utf-8"
    )
    return scenario, events


def test_cli_writes_markdown_and_json_outputs(tmp_path, capsys):
    scenario, events = _inputs(tmp_path)
    markdown = tmp_path / "report.md"
    json_report = tmp_path / "report.json"

    exit_code = main(
        [
            "evaluate",
            "--scenario",
            str(scenario),
            "--events",
            str(events),
            "--output",
            str(markdown),
            "--json-output",
            str(json_report),
        ]
    )

    assert exit_code == 0
    assert "Ordered step coverage: **100%**" in markdown.read_text(encoding="utf-8")
    assert json.loads(json_report.read_text(encoding="utf-8"))["complete_chains"] == 1
    assert "Wrote markdown report" in capsys.readouterr().out


def test_cli_enforces_minimum_coverage(tmp_path, capsys):
    scenario, events = _inputs(tmp_path)
    events.write_text("", encoding="utf-8")

    exit_code = main(
        [
            "evaluate",
            "--scenario",
            str(scenario),
            "--events",
            str(events),
            "--min-step-coverage",
            "0.5",
        ]
    )

    assert exit_code == 1
    assert "Coverage policy failed" in capsys.readouterr().err


def test_cli_requires_json_for_redacted_event_export(tmp_path, capsys):
    scenario, events = _inputs(tmp_path)

    exit_code = main(
        [
            "evaluate",
            "--scenario",
            str(scenario),
            "--events",
            str(events),
            "--include-redacted-events",
        ]
    )

    assert exit_code == 2
    assert "requires --format json or --json-output" in capsys.readouterr().err


def test_validate_command_strips_terminal_control_sequences(tmp_path, capsys):
    scenario = tmp_path / "scenario.json"
    scenario.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "exercise": "\u001b]0;owned\u0007 Demo\u202e",
                "chains": [{"id": "chain", "steps": [{"where": {"kind": "alert"}}]}],
            }
        ),
        encoding="utf-8",
    )

    assert main(["validate", str(scenario)]) == 0
    output = capsys.readouterr().out
    assert "\u001b" not in output and "\u0007" not in output and "\u202e" not in output


def test_markdown_and_html_escape_untrusted_report_values():
    report = {
        "exercise": "<script>alert(1)</script>",
        "complete_chains": 0,
        "chain_count": 1,
        "ordered_step_coverage": 0,
        "observed_step_coverage": 0,
        "event_count": 0,
        "raw_event_count": 0,
        "input_bytes": 0,
        "input_files": [],
        "duplicate_events_discarded": 0,
        "results": [
            {
                "name": "<img src=x>",
                "technique_id": None,
                "tactic": None,
                "status": "missing",
                "detected_steps": 0,
                "observed_steps": 0,
                "total_steps": 1,
                "recommendation": None,
                "steps": [
                    {
                        "name": "bad|step",
                        "status": "missing",
                        "evidence": None,
                        "candidate_evidence": {
                            "source": "bad|file.jsonl",
                            "line": 1,
                            "timestamp": "now",
                        },
                        "diagnosis": None,
                    }
                ],
            }
        ],
    }

    markdown = render_markdown(report)
    html = render_html(report)

    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html
    assert "bad&#124;file.jsonl" in markdown
    assert "bad|file.jsonl" not in markdown
