"""Keep the published JSON Schema valid and aligned with shipped examples."""

from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]


def test_scenario_schema_is_valid_and_accepts_shipped_examples():
    schema = json.loads((ROOT / "schema/scenario.schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    validator = Draft202012Validator(schema)

    for filename in ("exercise.json", "privacy-scenario.json"):
        example = json.loads((ROOT / "examples" / filename).read_text(encoding="utf-8"))
        assert list(validator.iter_errors(example)) == []


def test_scenario_schema_rejects_missing_matcher_values_and_oversized_regex():
    schema = json.loads((ROOT / "schema/scenario.schema.json").read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    base = {"schema_version": 1, "chains": [{"id": "x", "steps": [{"where": {"field": None}}]}]}

    missing_value = json.loads(json.dumps(base))
    missing_value["chains"][0]["steps"][0]["where"]["field"] = {"op": "eq"}
    oversized_regex = json.loads(json.dumps(base))
    oversized_regex["chains"][0]["steps"][0]["where"]["field"] = {
        "op": "regex",
        "value": "a" * 129,
    }

    assert not validator.is_valid(missing_value)
    assert not validator.is_valid(oversized_regex)
