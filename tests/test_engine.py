"""Engine regression tests for ordering, bounded ingestion, and evidence privacy."""

from __future__ import annotations

import gzip
import json

import pytest

from purpletrace.engine import (
    InputError,
    evaluate,
    event_matches,
    load_events,
    load_json,
    validate_scenario,
)


def _scenario(*steps: dict, **chain_options) -> dict:
    chain = {"id": "chain", "steps": list(steps), **chain_options}
    return {"schema_version": 1, "chains": [chain]}


def _step(field: str, expected: object, identifier: str) -> dict:
    return {"id": identifier, "where": {field: expected}}


def _write_events(path, *events: dict) -> None:
    path.write_text("".join(json.dumps(event) + "\n" for event in events), encoding="utf-8")


def test_jsonl_gzip_dedup_orders_events_and_reports_limits(tmp_path):
    first = {"@timestamp": "2026-01-01T00:00:02Z", "kind": "alert"}
    second = {"@timestamp": "2026-01-01T00:00:01Z", "kind": "process"}
    plain = tmp_path / "first.jsonl"
    packed = tmp_path / "second.jsonl.gz"
    _write_events(plain, first, second)
    with gzip.open(packed, "wt", encoding="utf-8") as stream:
        stream.write(json.dumps(first) + "\n")

    events, stats = load_events([plain, packed], deduplicate=True)

    assert [event["kind"] for event in events] == ["process", "alert"]
    assert stats["raw_events"] == 3
    assert stats["duplicate_events_discarded"] == 1
    assert stats["input_bytes"] > 0
    assert events[0]["_purpletrace"]["line"] == 2


@pytest.mark.parametrize("document", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_scenario_rejects_non_finite_json_numbers(tmp_path, document):
    scenario = tmp_path / "scenario.json"
    scenario.write_text('{"schema_version":1,"chains":[],"bad":' + document + "}", encoding="utf-8")
    with pytest.raises(InputError, match="non-finite|non-standard"):
        load_json(scenario)


def test_scenario_rejects_duplicate_keys_and_excessive_nesting(tmp_path):
    scenario = tmp_path / "scenario.json"
    scenario.write_text('{"schema_version":1,"schema_version":1}', encoding="utf-8")
    with pytest.raises(InputError, match="duplicate JSON object key"):
        load_json(scenario)
    scenario.write_text('{"nested":' + "[" * 70 + "0" + "]" * 70 + "}", encoding="utf-8")
    with pytest.raises(InputError, match="nesting exceeds"):
        load_json(scenario)


@pytest.mark.parametrize(
    "payload,limit,message",
    [
        (b'{"@timestamp":"2026-01-01T00:00:00Z"}\n', {"max_line_bytes": 8}, "line exceeds"),
        (b'{"@timestamp":"2026-01-01T00:00:00Z"}\n', {"max_input_bytes": 8}, "uncompressed size"),
        (b'{"@timestamp":"2026-01-01T00:00:00Z"}\n' * 2, {"max_events": 1}, "event limit"),
    ],
)
def test_event_ingestion_enforces_resource_limits(tmp_path, payload, limit, message):
    path = tmp_path / "events.jsonl"
    path.write_bytes(payload)
    with pytest.raises(InputError, match=message):
        load_events(path, **limit)


def test_event_ingestion_rejects_duplicate_keys_and_extreme_timezone(tmp_path):
    path = tmp_path / "events.jsonl"
    path.write_text('{"@timestamp":"2026-01-01T00:00:00Z","x":1,"x":2}\n', encoding="utf-8")
    with pytest.raises(InputError, match="duplicate JSON object key"):
        load_events(path)
    path.write_text('{"@timestamp":"0001-01-01T00:00:00+23:59"}\n', encoding="utf-8")
    with pytest.raises(InputError, match="invalid ISO-8601 timestamp"):
        load_events(path)


def test_evaluate_requires_order_time_window_and_same_entity(tmp_path):
    events_path = tmp_path / "events.jsonl"
    _write_events(
        events_path,
        {"@timestamp": "2026-01-01T00:00:00Z", "host": "alpha", "kind": "start"},
        {"@timestamp": "2026-01-01T00:00:02Z", "host": "beta", "kind": "finish"},
        {"@timestamp": "2026-01-01T00:00:03Z", "host": "alpha", "kind": "finish"},
    )
    events, stats = load_events(events_path)
    scenario = _scenario(
        _step("kind", "start", "start"),
        _step("kind", "finish", "finish"),
        correlate_by=["host"],
        max_gap_seconds=5,
    )

    report = evaluate(scenario, events, ingest=stats)

    assert report["complete_chains"] == 1
    assert [step["evidence"]["line"] for step in report["results"][0]["steps"]] == [1, 3]
    assert report["results"][0]["steps"][1]["evidence"].get("event") is None


def test_evaluate_rejects_excessive_planned_work():
    events = [
        {
            "kind": "x",
            "_purpletrace": {"epoch": index, "source": "x", "line": index + 1, "time": "t"},
        }
        for index in range(2)
    ]
    scenario = _scenario(_step("kind", "x", "one"))
    with pytest.raises(InputError, match="matcher evaluations"):
        evaluate(scenario, events, max_matcher_evaluations=1)


def test_redacted_event_export_hides_secret_fields():
    event = {
        "password": "hidden",
        "apiKey": "hidden-too",
        "kind": "alert",
        "_purpletrace": {"source": "events.jsonl", "line": 1, "time": "t", "epoch": 0},
    }
    scenario = _scenario(_step("kind", "alert", "alert"))

    report = evaluate(scenario, [event], include_redacted_events=True)
    evidence = report["results"][0]["steps"][0]["evidence"]["event"]

    assert evidence["password"] == "[REDACTED]"
    assert evidence["apiKey"] == "[REDACTED]"
    assert "_purpletrace" not in evidence


@pytest.mark.parametrize(
    "actual,condition,expected",
    [
        ("Alert", {"op": "eq", "value": "alert"}, True),
        ("critical", {"op": "in", "value": ["low", "critical"]}, True),
        ("PowerShell launched", {"op": "contains", "value": "shell"}, True),
        (["process", "alert"], {"op": "contains", "value": "alert"}, True),
        ("powershell.exe", {"op": "regex", "value": r"^powershell\.exe$"}, True),
        (7, {"op": "gt", "value": 5}, True),
        (7, {"op": "gte", "value": 7}, True),
        (7, {"op": "lt", "value": 8}, True),
        (7, {"op": "lte", "value": 7}, True),
        (None, {"op": "exists", "value": False}, True),
        ("value", {"op": "exists", "value": True}, True),
    ],
)
def test_matcher_operator_semantics(actual, condition, expected):
    assert event_matches({"field": actual}, {"field": condition}) is expected


def test_matcher_can_be_case_sensitive():
    assert not event_matches({"field": "Alert"}, {"field": {"op": "eq", "value": "alert"}}, True)


def test_missing_fields_and_incompatible_numeric_values_do_not_match():
    assert not event_matches({}, {"field": "x"})
    assert not event_matches({"field": "x"}, {"field": {"op": "gt", "value": 1}})
    assert not event_matches({"field": None}, {"field": {"op": "exists", "value": True}})


@pytest.mark.parametrize("pattern", [r"\1", "\\", "[", "a{bogus}", "a*a+"])
def test_regex_guard_rejects_unsupported_or_malformed_patterns(pattern):
    invalid = _scenario(_step("command", {"op": "regex", "value": pattern}, "bad"))
    with pytest.raises(InputError):
        validate_scenario(invalid)


@pytest.mark.parametrize(
    "second_time,second_host,diagnosis",
    [
        ("2026-01-01T00:01:00Z", "alpha", "outside_time_window"),
        ("2025-12-31T23:59:59Z", "alpha", "event_before_previous_step"),
        ("2026-01-01T00:00:02Z", "beta", "entity_mismatch"),
    ],
)
def test_incomplete_sequence_explains_the_gap(tmp_path, second_time, second_host, diagnosis):
    path = tmp_path / "events.jsonl"
    _write_events(
        path,
        {"@timestamp": "2026-01-01T00:00:00Z", "host": "alpha", "kind": "start"},
        {"@timestamp": second_time, "host": second_host, "kind": "finish"},
    )
    events, stats = load_events(path)
    scenario = _scenario(
        _step("kind", "start", "start"),
        _step("kind", "finish", "finish"),
        correlate_by=["host"],
        max_gap_seconds=5,
    )

    report = evaluate(scenario, events, ingest=stats)

    assert report["results"][0]["steps"][1]["diagnosis"] == diagnosis


def test_equal_time_cross_file_events_are_not_mistaken_for_ordered_chain(tmp_path):
    start = tmp_path / "z-start.jsonl"
    finish = tmp_path / "a-finish.jsonl"
    _write_events(start, {"@timestamp": "2026-01-01T00:00:00Z", "host": "alpha", "kind": "start"})
    _write_events(finish, {"@timestamp": "2026-01-01T00:00:00Z", "host": "alpha", "kind": "finish"})
    events, stats = load_events([start, finish])
    scenario = _scenario(
        _step("kind", "start", "start"),
        _step("kind", "finish", "finish"),
        correlate_by=["host"],
        max_gap_seconds=5,
    )

    report = evaluate(scenario, events, ingest=stats)

    assert report["results"][0]["steps"][1]["diagnosis"] == "sequence_conflict"


def test_equal_time_events_for_different_entities_report_entity_mismatch(tmp_path):
    start = tmp_path / "start.jsonl"
    finish = tmp_path / "finish.jsonl"
    _write_events(start, {"@timestamp": "2026-01-01T00:00:00Z", "host": "alpha", "kind": "start"})
    _write_events(finish, {"@timestamp": "2026-01-01T00:00:00Z", "host": "beta", "kind": "finish"})
    events, stats = load_events([start, finish])
    scenario = _scenario(
        _step("kind", "start", "start"),
        _step("kind", "finish", "finish"),
        correlate_by=["host"],
        max_gap_seconds=5,
    )

    report = evaluate(scenario, events, ingest=stats)

    assert report["results"][0]["steps"][1]["diagnosis"] == "entity_mismatch"


def test_equal_time_events_in_same_file_follow_jsonl_line_order(tmp_path):
    path = tmp_path / "events.jsonl"
    _write_events(
        path,
        {"@timestamp": "2026-01-01T00:00:00Z", "kind": "start"},
        {"@timestamp": "2026-01-01T00:00:00Z", "kind": "finish"},
    )
    events, stats = load_events(path)
    scenario = _scenario(
        _step("kind", "start", "start"), _step("kind", "finish", "finish"), max_gap_seconds=0
    )

    report = evaluate(scenario, events, ingest=stats)

    assert report["results"][0]["status"] == "detected"


def test_scenario_rejects_nested_unbounded_or_unsafe_matchers():
    invalid = _scenario(_step("command", {"op": "regex", "value": "(a+)+$"}, "bad"))
    with pytest.raises(InputError, match="groups and alternation|variable repetition"):
        validate_scenario(invalid)


@pytest.mark.parametrize("matcher", [{"op": [], "value": "x"}, {"op": "eq"}])
def test_scenario_rejects_invalid_matcher_shape(matcher):
    invalid = _scenario(_step("kind", matcher, "bad"))
    with pytest.raises(InputError):
        validate_scenario(invalid)
