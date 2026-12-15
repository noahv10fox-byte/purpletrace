"""Tests for comparing two PurpleTrace JSON reports."""

from __future__ import annotations

import json

import pytest

from purpletrace.cli import main
from purpletrace.compare import compare_reports
from purpletrace.engine import InputError


def _chain(chain_id, status, detected, total, steps):
    return {
        "id": chain_id,
        "name": chain_id.title(),
        "status": status,
        "detected_steps": detected,
        "total_steps": total,
        "steps": [{"id": step_id, "status": step_status} for step_id, step_status in steps],
    }


def _report(chains, coverage):
    return {
        "tool": "PurpleTrace",
        "schema_version": 1,
        "exercise": "Demo",
        "chain_count": len(chains),
        "complete_chains": sum(1 for chain in chains if chain["status"] == "detected"),
        "ordered_step_coverage": coverage,
        "results": chains,
    }


def test_compare_unchanged_reports():
    report = _report(
        [_chain("alpha", "detected", 2, 2, [("one", "detected"), ("two", "detected")])],
        1.0,
    )
    result = compare_reports(report, report)
    assert result["schema_version"] == 1
    assert result["tool"] == "PurpleTrace"
    assert result["regressed"] is False
    assert result["regressions"] == []
    assert result["unchanged"] == 1
    assert result["coverage_delta"] == 0.0


def test_compare_detects_regression_and_lost_step():
    baseline = _report(
        [_chain("alpha", "detected", 2, 2, [("one", "detected"), ("two", "detected")])],
        1.0,
    )
    current = _report(
        [_chain("alpha", "partial", 1, 2, [("one", "detected"), ("two", "missing")])],
        0.5,
    )
    result = compare_reports(baseline, current)
    assert result["regressed"] is True
    assert result["coverage_delta"] == -0.5
    assert result["regressions"] == [
        {
            "id": "alpha",
            "name": "Alpha",
            "baseline_status": "detected",
            "current_status": "partial",
            "baseline_detected_steps": 2,
            "current_detected_steps": 1,
            "total_steps": 2,
            "steps_lost": ["two"],
            "steps_gained": [],
        }
    ]


def test_compare_detects_improvement():
    baseline = _report(
        [_chain("alpha", "missing", 0, 2, [("one", "missing"), ("two", "missing")])],
        0.0,
    )
    current = _report(
        [_chain("alpha", "detected", 2, 2, [("one", "detected"), ("two", "detected")])],
        1.0,
    )
    result = compare_reports(baseline, current)
    assert result["regressed"] is False
    assert result["improvements"][0]["steps_gained"] == ["one", "two"]
    assert result["coverage_delta"] == 1.0


def test_compare_status_regression_with_same_step_count():
    baseline = _report(
        [_chain("alpha", "partial", 1, 2, [("one", "detected"), ("two", "missing")])],
        0.5,
    )
    current = _report(
        [_chain("alpha", "missing", 1, 2, [("one", "observed"), ("two", "missing")])],
        0.5,
    )
    result = compare_reports(baseline, current)
    assert result["regressed"] is True
    assert result["regressions"][0]["baseline_status"] == "partial"
    assert result["regressions"][0]["current_status"] == "missing"


def test_compare_swapped_steps_is_changed_not_regressed():
    baseline = _report(
        [_chain("alpha", "partial", 1, 2, [("one", "detected"), ("two", "missing")])],
        0.5,
    )
    current = _report(
        [_chain("alpha", "partial", 1, 2, [("one", "missing"), ("two", "detected")])],
        0.5,
    )
    result = compare_reports(baseline, current)
    assert result["regressed"] is False
    assert result["unchanged"] == 0
    assert result["changed"] == [
        {
            "id": "alpha",
            "name": "Alpha",
            "baseline_status": "partial",
            "current_status": "partial",
            "baseline_detected_steps": 1,
            "current_detected_steps": 1,
            "total_steps": 2,
            "steps_lost": ["one"],
            "steps_gained": ["two"],
        }
    ]


def test_compare_added_and_removed_chains():
    baseline = _report([_chain("old", "detected", 1, 1, [("one", "detected")])], 1.0)
    current = _report([_chain("new", "detected", 1, 1, [("one", "detected")])], 1.0)
    result = compare_reports(baseline, current)
    assert result["added"] == ["new"]
    assert result["removed"] == ["old"]
    assert result["regressions"] == []
    assert result["regressed"] is False


def test_compare_rejects_bad_reports():
    good = _report([_chain("alpha", "detected", 1, 1, [("one", "detected")])], 1.0)
    with pytest.raises(InputError, match="not a PurpleTrace report"):
        compare_reports({**good, "tool": "Other"}, good)
    with pytest.raises(InputError, match="schema_version"):
        compare_reports({**good, "schema_version": 2}, good)
    with pytest.raises(InputError, match="invalid ordered_step_coverage"):
        compare_reports({**good, "ordered_step_coverage": 2.0}, good)
    with pytest.raises(InputError, match="missing a results array"):
        compare_reports({**good, "results": {}}, good)
    with pytest.raises(InputError, match="invalid status"):
        compare_reports(_report([_chain("alpha", "weird", 0, 1, [("one", "missing")])], 0.0), good)
    with pytest.raises(InputError, match="duplicate chain id"):
        compare_reports(
            _report(
                [
                    _chain("alpha", "detected", 1, 1, [("one", "detected")]),
                    _chain("alpha", "detected", 1, 1, [("one", "detected")]),
                ],
                1.0,
            ),
            good,
        )


def test_cli_compare_json_and_exit_codes(tmp_path, capsys):
    baseline = tmp_path / "baseline.json"
    current = tmp_path / "current.json"
    baseline.write_text(
        json.dumps(_report([_chain("alpha", "detected", 1, 1, [("one", "detected")])], 1.0)),
        encoding="utf-8",
    )
    current.write_text(
        json.dumps(_report([_chain("alpha", "missing", 0, 1, [("one", "missing")])], 0.0)),
        encoding="utf-8",
    )
    assert main(["compare", str(baseline), str(current), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["regressed"] is True
    assert payload["coverage_delta"] == -1.0
    assert main(["compare", str(current), str(current)]) == 0
    text = capsys.readouterr().out
    assert "Regressed: no" in text
    assert "Unchanged chains: 1" in text


def test_cli_compare_text_lists_regression(tmp_path, capsys):
    baseline = tmp_path / "baseline.json"
    current = tmp_path / "current.json"
    baseline.write_text(
        json.dumps(
            _report(
                [
                    _chain(
                        "alpha",
                        "detected",
                        1,
                        1,
                        [("one", "detected")],
                    )
                ],
                1.0,
            )
        ),
        encoding="utf-8",
    )
    current.write_text(
        json.dumps(_report([_chain("alpha", "missing", 0, 1, [("one", "missing")])], 0.0)),
        encoding="utf-8",
    )
    assert main(["compare", str(baseline), str(current)]) == 1
    text = capsys.readouterr().out
    assert "Coverage change: -100.0%" in text
    assert "Regressions (1):" in text
    assert "alpha: detected -> missing (1 -> 0 of 1 steps); lost: one" in text
    assert "Regressed: yes" in text


def test_cli_compare_bad_file_exits_2(tmp_path, capsys):
    bad = tmp_path / "bad.json"
    bad.write_text("{}", encoding="utf-8")
    assert main(["compare", str(bad), str(bad)]) == 2
    assert "not a PurpleTrace report" in capsys.readouterr().err
    assert main(["compare", str(tmp_path / "missing.json"), str(bad)]) == 2
    assert "cannot read JSON file" in capsys.readouterr().err


def test_cli_compare_end_to_end_with_evaluate(tmp_path, capsys):
    scenario = tmp_path / "scenario.json"
    events = tmp_path / "events.jsonl"
    baseline = tmp_path / "baseline.json"
    current = tmp_path / "current.json"
    scenario.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "exercise": "demo",
                "chains": [
                    {
                        "id": "chain",
                        "steps": [{"id": "one", "where": {"kind": "alert"}}],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    events.write_text(
        json.dumps({"@timestamp": "2026-01-01T00:00:00Z", "kind": "alert"}) + "\n",
        encoding="utf-8",
    )
    assert (
        main(
            [
                "evaluate",
                "--scenario",
                str(scenario),
                "--events",
                str(events),
                "--format",
                "json",
                "--output",
                str(baseline),
            ]
        )
        == 0
    )
    capsys.readouterr()
    events.write_text("", encoding="utf-8")
    assert (
        main(
            [
                "evaluate",
                "--scenario",
                str(scenario),
                "--events",
                str(events),
                "--format",
                "json",
                "--output",
                str(current),
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert main(["compare", str(baseline), str(current), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["baseline"]["ordered_step_coverage"] == 1.0
    assert payload["current"]["ordered_step_coverage"] == 0.0
    assert payload["regressions"][0]["steps_lost"] == ["one"]
