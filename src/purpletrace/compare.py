"""Compare two PurpleTrace JSON reports to spot coverage regressions."""

from __future__ import annotations

import math
from typing import Any

from .engine import InputError

_STATUS_RANK = {"missing": 0, "partial": 1, "detected": 2}


def _validate_report(report: dict[str, Any], label: str) -> None:
    if not isinstance(report, dict):
        raise InputError(f"{label} is not a PurpleTrace JSON report")
    if report.get("tool") != "PurpleTrace":
        raise InputError(f"{label} is not a PurpleTrace report")
    if type(report.get("schema_version")) is not int or report["schema_version"] != 1:
        raise InputError(f"{label} has unsupported schema_version {report.get('schema_version')!r}")
    coverage = report.get("ordered_step_coverage")
    if (
        isinstance(coverage, bool)
        or not isinstance(coverage, (int, float))
        or not math.isfinite(float(coverage))
        or not 0 <= coverage <= 1
    ):
        raise InputError(f"{label} has an invalid ordered_step_coverage")
    chains = report.get("results")
    if not isinstance(chains, list):
        raise InputError(f"{label} is missing a results array")
    seen: set[str] = set()
    for chain in chains:
        if not isinstance(chain, dict):
            raise InputError(f"{label}: every chain result must be an object")
        chain_id = chain.get("id")
        if not isinstance(chain_id, str) or not chain_id:
            raise InputError(f"{label}: every chain result needs a non-empty string id")
        if chain_id in seen:
            raise InputError(f"{label}: duplicate chain id {chain_id!r}")
        seen.add(chain_id)
        if chain.get("status") not in _STATUS_RANK:
            raise InputError(f"{label}: chain {chain_id!r} has an invalid status")
        for field in ("detected_steps", "total_steps"):
            value = chain.get(field)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise InputError(f"{label}: chain {chain_id!r} has an invalid {field}")
        steps = chain.get("steps", [])
        if not isinstance(steps, list):
            raise InputError(f"{label}: chain {chain_id!r} has an invalid steps array")
        step_ids: set[str] = set()
        for step in steps:
            if not isinstance(step, dict):
                raise InputError(f"{label}: chain {chain_id!r} has a non-object step")
            step_id = step.get("id")
            if not isinstance(step_id, str) or not step_id:
                raise InputError(f"{label}: chain {chain_id!r} has a step without a string id")
            if step_id in step_ids:
                raise InputError(f"{label}: chain {chain_id!r} has duplicate step id {step_id!r}")
            step_ids.add(step_id)
            if not isinstance(step.get("status"), str):
                raise InputError(f"{label}: chain {chain_id!r} step {step_id!r} has no status")


def _summary(report: dict[str, Any]) -> dict[str, Any]:
    return {
        "exercise": report.get("exercise", "Unnamed exercise"),
        "chain_count": report.get("chain_count", len(report["results"])),
        "complete_chains": report.get("complete_chains", 0),
        "ordered_step_coverage": report["ordered_step_coverage"],
    }


def _detected_steps(chain: dict[str, Any]) -> set[str]:
    return {step["id"] for step in chain.get("steps", []) if step.get("status") == "detected"}


def compare_reports(baseline: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    """Compare two validated JSON reports and return a schema_version 1 summary."""
    _validate_report(baseline, "baseline")
    _validate_report(current, "current")
    base_map = {chain["id"]: chain for chain in baseline["results"]}
    cur_map = {chain["id"]: chain for chain in current["results"]}
    regressions: list[dict[str, Any]] = []
    improvements: list[dict[str, Any]] = []
    changed: list[dict[str, Any]] = []
    added: list[str] = []
    removed: list[str] = []
    unchanged = 0
    for chain_id in sorted(set(base_map) | set(cur_map)):
        if chain_id not in base_map:
            added.append(chain_id)
            continue
        if chain_id not in cur_map:
            removed.append(chain_id)
            continue
        base = base_map[chain_id]
        cur = cur_map[chain_id]
        base_rank = _STATUS_RANK[base["status"]]
        cur_rank = _STATUS_RANK[cur["status"]]
        lost = sorted(_detected_steps(base) - _detected_steps(cur))
        gained = sorted(_detected_steps(cur) - _detected_steps(base))
        entry = {
            "id": chain_id,
            "name": cur.get("name", chain_id),
            "baseline_status": base["status"],
            "current_status": cur["status"],
            "baseline_detected_steps": base["detected_steps"],
            "current_detected_steps": cur["detected_steps"],
            "total_steps": cur["total_steps"],
        }
        if cur_rank < base_rank or cur["detected_steps"] < base["detected_steps"]:
            entry["steps_lost"] = lost
            entry["steps_gained"] = gained
            regressions.append(entry)
        elif cur_rank > base_rank or cur["detected_steps"] > base["detected_steps"]:
            entry["steps_lost"] = lost
            entry["steps_gained"] = gained
            improvements.append(entry)
        elif lost or gained:
            entry["steps_lost"] = lost
            entry["steps_gained"] = gained
            changed.append(entry)
        else:
            unchanged += 1
    baseline_coverage = baseline["ordered_step_coverage"]
    current_coverage = current["ordered_step_coverage"]
    return {
        "tool": "PurpleTrace",
        "schema_version": 1,
        "baseline": _summary(baseline),
        "current": _summary(current),
        "coverage_delta": round(current_coverage - baseline_coverage, 4),
        "regressions": regressions,
        "improvements": improvements,
        "changed": changed,
        "added": added,
        "removed": removed,
        "unchanged": unchanged,
        "regressed": bool(regressions),
    }
