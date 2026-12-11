"""Small deterministic mutation sweep for parser and matcher invariants."""

from __future__ import annotations

import json
import random
import string

import pytest

from purpletrace.engine import InputError, load_events


def test_random_jsonl_lines_fail_closed_with_controlled_input_errors(tmp_path):
    rng = random.Random(20261211)
    alphabet = string.ascii_letters + string.digits + "{}[],:\"\\\n"
    samples = [
        ''.join(rng.choice(alphabet) for _ in range(rng.randrange(1, 120)))
        for _ in range(250)
    ]
    for payload in samples:
        path = tmp_path / "mutated.jsonl"
        path.write_text(payload + "\n", encoding="utf-8")
        try:
            load_events(path)
        except InputError:
            pass
        except Exception as exc:  # noqa: BLE001 - unexpected parser exceptions are the regression.
            pytest.fail(f"uncontrolled parser error {type(exc).__name__}: {exc}")


def test_valid_synthetic_json_objects_parse_consistently(tmp_path):
    rng = random.Random(1729)
    path = tmp_path / "valid.jsonl"
    events = [
        {"@timestamp": f"2026-01-01T00:00:{second:02d}Z", "value": rng.randrange(1000)}
        for second in range(30)
    ]
    path.write_text(''.join(json.dumps(event) + "\n" for event in events), encoding="utf-8")

    parsed, _ = load_events(path)

    assert len(parsed) == len(events)
    assert [event["value"] for event in parsed] == [event["value"] for event in events]
