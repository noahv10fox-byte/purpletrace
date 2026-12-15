"""Deterministic event matching and ordered exercise correlation."""

from __future__ import annotations

import gzip
import hashlib
import json
import math
import re
from bisect import bisect_left
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class InputError(ValueError):
    """An input file is malformed or violates the PurpleTrace schema."""


def _reject_json_constant(token: str) -> None:
    raise ValueError(f"non-standard JSON constant {token}")


def _parse_finite_float(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        raise ValueError(f"non-finite JSON number {token}")
    return value


def _unique_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON object key {key!r}")
        result[key] = value
    return result


def _validate_json_depth(value: Any, source: str, max_depth: int = 64) -> None:
    pending = [(value, 0)]
    while pending:
        current, depth = pending.pop()
        if depth > max_depth:
            raise InputError(f"{source}: JSON nesting exceeds the {max_depth}-level limit")
        if isinstance(current, dict):
            pending.extend((child, depth + 1) for child in current.values())
        elif isinstance(current, list):
            pending.extend((child, depth + 1) for child in current)


def load_json(path: str | Path, max_bytes: int = 2 * 1024 * 1024) -> dict[str, Any]:
    source = Path(path)
    try:
        with source.open("rb") as stream:
            raw = stream.read(max_bytes + 1)
        text = raw.decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise InputError(f"cannot read JSON file {path}: {exc}") from exc
    if len(raw) > max_bytes:
        raise InputError(f"scenario file exceeds the {max_bytes}-byte limit")
    try:
        value = json.loads(
            text,
            parse_constant=_reject_json_constant,
            parse_float=_parse_finite_float,
            object_pairs_hook=_unique_json_object,
        )
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise InputError(f"cannot read JSON file {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise InputError(f"{path}: expected a JSON object")
    _validate_json_depth(value, str(path))
    return value


def load_events(
    paths: str | Path | Iterable[str | Path],
    deduplicate: bool = False,
    max_events: int = 250_000,
    max_input_bytes: int = 256 * 1024 * 1024,
    max_line_bytes: int = 1024 * 1024,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    for label, value in (
        ("max_events", max_events),
        ("max_input_bytes", max_input_bytes),
        ("max_line_bytes", max_line_bytes),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise InputError(f"{label} must be a positive integer")
    if isinstance(paths, (str, Path)):
        paths = [paths]
    events: list[dict[str, Any]] = []
    seen: set[str] = set()
    duplicates = 0
    parsed_events = 0
    input_bytes = 0
    source_paths: list[str] = []
    for source_number, path in enumerate(paths, 1):
        if source_number > 128:
            raise InputError("no more than 128 telemetry files may be analyzed in one run")
        label = _source_label(path, source_number)
        source_paths.append(label)
        try:
            opener = gzip.open if str(path).lower().endswith(".gz") else open
            with opener(path, "rb") as stream:
                line_number = 0
                while True:
                    raw_line = stream.readline(max_line_bytes + 1)
                    if not raw_line:
                        break
                    line_number += 1
                    input_bytes += len(raw_line)
                    if len(raw_line) > max_line_bytes:
                        raise InputError(
                            f"{label}:{line_number}: line exceeds the {max_line_bytes}-byte limit"
                        )
                    if input_bytes > max_input_bytes:
                        raise InputError(
                            f"input exceeds the {max_input_bytes}-byte uncompressed size limit"
                        )
                    try:
                        line = raw_line.decode("utf-8-sig" if line_number == 1 else "utf-8")
                    except UnicodeDecodeError as exc:
                        raise InputError(
                            f"{label}:{line_number}: input is not valid UTF-8"
                        ) from exc
                    if not line.strip() or line.lstrip().startswith("#"):
                        continue
                    parsed_events += 1
                    if parsed_events > max_events:
                        raise InputError(f"input exceeds the {max_events}-event limit")
                    try:
                        event = json.loads(
                            line,
                            parse_constant=_reject_json_constant,
                            parse_float=_parse_finite_float,
                            object_pairs_hook=_unique_json_object,
                        )
                        _validate_json_depth(event, f"{label}:{line_number}")
                    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
                        detail = getattr(exc, "msg", str(exc))
                        raise InputError(f"{label}:{line_number}: invalid JSON: {detail}") from exc
                    if not isinstance(event, dict):
                        raise InputError(f"{label}:{line_number}: each event must be a JSON object")
                    parsed_time = parse_time(
                        event.get("@timestamp", event.get("timestamp")), f"{label}:{line_number}"
                    )
                    if deduplicate:
                        fingerprint = json.dumps(
                            event, sort_keys=True, separators=(",", ":"), ensure_ascii=False
                        )
                        if fingerprint in seen:
                            duplicates += 1
                            continue
                        seen.add(fingerprint)
                    event = dict(event)
                    event["_purpletrace"] = {
                        "line": line_number,
                        "source": label,
                        "time": parsed_time.isoformat(),
                        "epoch": (
                            parsed_time - datetime(1970, 1, 1, tzinfo=timezone.utc)
                        ).total_seconds(),
                    }
                    events.append(event)
        except (OSError, UnicodeDecodeError, EOFError) as exc:
            raise InputError(f"cannot read event file {path}: {exc}") from exc
    events.sort(
        key=lambda item: (
            item["_purpletrace"]["epoch"],
            item["_purpletrace"]["source"],
            item["_purpletrace"]["line"],
        )
    )
    return events, {
        "input_files": source_paths,
        "duplicate_events_discarded": duplicates,
        "raw_events": parsed_events,
        "input_bytes": input_bytes,
        "max_events": max_events,
        "max_input_bytes": max_input_bytes,
        "max_line_bytes": max_line_bytes,
    }


def _source_label(path: str | Path, source_number: int) -> str:
    resolved = Path(path).expanduser().resolve()
    try:
        return resolved.relative_to(Path.cwd().resolve()).as_posix()
    except ValueError:
        # Absolute paths outside the workspace can contain usernames or project names.
        name = resolved.name or "events.jsonl"
        suffix = hashlib.sha256(str(resolved).casefold().encode("utf-8")).hexdigest()[:8]
        return f"external/{source_number}-{suffix}/{name}"


def parse_time(value: Any, source: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise InputError(f"{source}: event is missing a string timestamp or @timestamp")
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError) as exc:
        raise InputError(f"{source}: invalid ISO-8601 timestamp {value!r}") from exc


def get_path(value: Any, dotted_path: str) -> Any:
    current = value
    for part in dotted_path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return _MISSING
    return current


_MISSING = object()


def _equal(left: Any, right: Any, case_sensitive: bool) -> bool:
    if isinstance(left, str) and isinstance(right, str) and not case_sensitive:
        return left.casefold() == right.casefold()
    return left == right


def _condition(actual: Any, condition: Any, case_sensitive: bool) -> bool:
    if isinstance(condition, dict) and "op" in condition:
        op = condition["op"]
        expected = condition.get("value")
        if op == "exists":
            present = actual is not _MISSING and actual is not None
            if expected is True:
                return present
            if expected is False:
                return not present
            raise InputError("exists matcher value must be true or false")
        if actual is _MISSING:
            return False
        if op == "eq":
            return _equal(actual, expected, case_sensitive)
        if op == "in":
            return isinstance(expected, list) and any(
                _equal(actual, candidate, case_sensitive) for candidate in expected
            )
        if op == "contains":
            if isinstance(actual, str) and isinstance(expected, str):
                if not case_sensitive:
                    return expected.casefold() in actual.casefold()
                return expected in actual
            if isinstance(actual, list):
                if len(actual) > 128:
                    raise InputError("list matcher target exceeds 128 values")
                return any(_equal(item, expected, case_sensitive) for item in actual)
            return False
        if op == "regex":
            if not isinstance(actual, str) or not isinstance(expected, str):
                return False
            if len(actual) > 4096:
                raise InputError(
                    "regex target field exceeds 4096 characters; use a narrower field or 'contains'"
                )
            try:
                return (
                    re.search(expected, actual, 0 if case_sensitive else re.IGNORECASE) is not None
                )
            except re.error as exc:
                raise InputError(f"invalid regex {expected!r}: {exc}") from exc
        if op in {"gt", "gte", "lt", "lte"}:
            try:
                if op == "gt":
                    return actual > expected
                if op == "gte":
                    return actual >= expected
                if op == "lt":
                    return actual < expected
                return actual <= expected
            except TypeError:
                return False
        raise InputError(f"unsupported matcher operator {op!r}")
    if actual is _MISSING:
        return False
    if isinstance(condition, list):
        return any(_equal(actual, item, case_sensitive) for item in condition)
    return _equal(actual, condition, case_sensitive)


def event_matches(
    event: dict[str, Any], where: dict[str, Any], case_sensitive: bool = False
) -> bool:
    return all(
        _condition(get_path(event, key), value, case_sensitive) for key, value in where.items()
    )


def _validate_condition(condition: Any, source: str) -> None:
    if isinstance(condition, list):
        if len(condition) > 100:
            raise InputError(f"{source}: matcher arrays cannot exceed 100 values")
        return
    if not isinstance(condition, dict) or "op" not in condition:
        return
    op = condition["op"]
    if "value" not in condition:
        raise InputError(f"{source}: matcher operator {op!r} requires a value")
    expected = condition.get("value")
    if not isinstance(op, str) or op not in {
        "eq",
        "in",
        "contains",
        "regex",
        "exists",
        "gt",
        "gte",
        "lt",
        "lte",
    }:
        raise InputError(f"{source}: unsupported matcher operator {op!r}")
    if op == "in" and not isinstance(expected, list):
        raise InputError(f"{source}: 'in' matcher value must be an array")
    if op == "in" and len(expected) > 100:
        raise InputError(f"{source}: 'in' matcher arrays cannot exceed 100 values")
    if op in {"regex", "contains"} and not isinstance(expected, str):
        raise InputError(f"{source}: {op!r} matcher value must be a string")
    if op == "exists" and type(expected) is not bool:
        raise InputError(f"{source}: 'exists' matcher value must be true or false")
    if op in {"gt", "gte", "lt", "lte"} and (
        isinstance(expected, bool)
        or not isinstance(expected, (int, float))
        or (isinstance(expected, float) and not math.isfinite(expected))
    ):
        raise InputError(f"{source}: {op!r} matcher value must be numeric")
    if op == "regex":
        _validate_safe_regex(expected, source)


def _validate_safe_regex(pattern: str, source: str) -> None:
    """Allow a small regex subset to avoid backtracking-heavy expressions in CI."""
    if not pattern:
        raise InputError(f"{source}: regex cannot be empty")
    if len(pattern) > 128:
        raise InputError(f"{source}: regex matcher cannot exceed 128 characters")
    in_class = False
    variable_repeats = 0
    position = 0
    while position < len(pattern):
        char = pattern[position]
        if char == "\\":
            position += 2
            if position > len(pattern):
                raise InputError(f"{source}: regex ends with an incomplete escape")
            if position >= 1 and pattern[position - 1].isdigit():
                raise InputError(f"{source}: regex backreferences are not supported")
            continue
        if in_class:
            if char == "]":
                in_class = False
            position += 1
            continue
        if char == "[":
            in_class = True
            position += 1
            continue
        if char in "()|":
            raise InputError(
                f"{source}: regex groups and alternation are not supported; use 'in' or 'contains'"
            )
        if char in "*+?":
            variable_repeats += 1
            if variable_repeats > 1:
                raise InputError(f"{source}: regex may contain at most one variable repetition")
            position += 1
            continue
        if char == "{":
            match = re.match(r"\{(\d+)(?:,(\d*))?\}", pattern[position:])
            if not match:
                raise InputError(f"{source}: invalid or unsupported regex repetition")
            lower = int(match.group(1))
            upper_text = match.group(2)
            if lower > 256 or (upper_text and int(upper_text) > 256):
                raise InputError(f"{source}: bounded regex repetitions cannot exceed 256")
            if "," in match.group(0) and (upper_text == "" or int(upper_text) != lower):
                variable_repeats += 1
                if variable_repeats > 1:
                    raise InputError(f"{source}: regex may contain at most one variable repetition")
            position += len(match.group(0))
            continue
        position += 1
    if in_class:
        raise InputError(f"{source}: unterminated character class in regex")
    try:
        re.compile(pattern)
    except re.error as exc:
        raise InputError(f"{source}: invalid regex: {exc}") from exc


def validate_scenario(scenario: dict[str, Any]) -> None:
    if type(scenario.get("schema_version")) is not int or scenario["schema_version"] != 1:
        raise InputError("scenario schema_version must be 1")
    if not isinstance(scenario.get("exercise", "Unnamed exercise"), str):
        raise InputError("scenario 'exercise' must be a string")
    chains = scenario.get("chains")
    if not isinstance(chains, list) or not chains:
        raise InputError("scenario must contain a non-empty 'chains' array")
    if len(chains) > 250:
        raise InputError("scenario cannot contain more than 250 chains")
    seen: set[str] = set()
    total_steps = 0
    for chain in chains:
        if not isinstance(chain, dict) or not isinstance(chain.get("id"), str) or not chain["id"]:
            raise InputError("every chain must be an object with a non-empty string id")
        if chain["id"] in seen:
            raise InputError(f"duplicate chain id {chain['id']!r}")
        seen.add(chain["id"])
        for label in ("name", "technique_id", "tactic", "severity", "recommendation"):
            if label in chain and not isinstance(chain[label], str):
                raise InputError(f"chain {chain['id']!r}: {label} must be a string")
        severity = chain.get("severity", "medium")
        if not isinstance(severity, str) or severity not in {"low", "medium", "high", "critical"}:
            raise InputError(
                f"chain {chain['id']!r}: severity must be low, medium, high, or critical"
            )
        steps = chain.get("steps")
        if not isinstance(steps, list) or not steps:
            raise InputError(f"chain {chain['id']!r} must have at least one step")
        if len(steps) > 50:
            raise InputError(f"chain {chain['id']!r} cannot contain more than 50 steps")
        total_steps += len(steps)
        if total_steps > 1000:
            raise InputError("scenario cannot contain more than 1000 total steps")
        step_ids: set[str] = set()
        for step_number, step in enumerate(steps, 1):
            if (
                not isinstance(step, dict)
                or not isinstance(step.get("where"), dict)
                or not step["where"]
            ):
                raise InputError(
                    f"every step in chain {chain['id']!r} needs a non-empty where object"
                )
            if len(step["where"]) > 32:
                raise InputError(
                    f"chain {chain['id']!r}: a step cannot contain more than 32 match fields"
                )
            for field in step.get("where", {}):
                if not isinstance(field, str) or not field:
                    raise InputError("matcher field paths must be non-empty strings")
                if any(not part for part in field.split(".")):
                    raise InputError(f"chain {chain['id']!r}: invalid field path {field!r}")
                _validate_condition(step["where"][field], f"chain {chain['id']!r}, field {field!r}")
            step_id = step.get("id", f"step-{step_number}")
            if not isinstance(step_id, str) or not step_id:
                raise InputError(f"chain {chain['id']!r}: step ids must be non-empty strings")
            if step_id in step_ids:
                raise InputError(f"chain {chain['id']!r}: duplicate step id {step_id!r}")
            step_ids.add(step_id)
            if "name" in step and not isinstance(step["name"], str):
                raise InputError(f"chain {chain['id']!r}: step name must be a string")
        gap = chain.get("max_gap_seconds", 1800)
        try:
            finite_gap = math.isfinite(float(gap))
        except (OverflowError, TypeError, ValueError):
            finite_gap = False
        if isinstance(gap, bool) or not isinstance(gap, (int, float)) or not finite_gap or gap < 0:
            raise InputError(f"chain {chain['id']!r}: max_gap_seconds must be non-negative")
        correlate = chain.get("correlate_by", [])
        if not isinstance(correlate, list) or not all(isinstance(item, str) for item in correlate):
            raise InputError(f"chain {chain['id']!r}: correlate_by must be an array of field paths")
        if any(not field or any(not part for part in field.split(".")) for field in correlate):
            raise InputError(f"chain {chain['id']!r}: correlate_by contains an invalid field path")


def _correlation_key(event: dict[str, Any], fields: list[str]) -> tuple[Any, ...] | None:
    values = tuple(get_path(event, path) for path in fields)
    if any(value is _MISSING or value is None or value == "" for value in values):
        return None
    return tuple(
        json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        for value in values
    )


def _matcher_weight(matcher: Any) -> int:
    if isinstance(matcher, list):
        return max(1, len(matcher))
    if isinstance(matcher, dict):
        if matcher.get("op") == "in":
            return max(1, len(matcher.get("value", [])))
        if matcher.get("op") == "contains":
            return 128  # Maximum accepted list length for contains-on-array.
    return 1


_SENSITIVE = re.compile(
    r"password|passwd|secret|token|authorization|cookie|session[_-]?id|"
    r"private[_-]?key|access[_-]?key|api[_-]?key|credential",
    re.IGNORECASE,
)


def redact(value: Any, key: str = "") -> Any:
    """Remove likely credentials before evidence is embedded in an exported report."""
    if _SENSITIVE.search(key):
        return "[REDACTED]"
    if isinstance(value, dict):
        return {str(k): redact(v, str(k)) for k, v in value.items() if k != "_purpletrace"}
    if isinstance(value, list):
        return [redact(item) for item in value]
    return value


def _find_sequence(
    chain: dict[str, Any],
    events: list[dict[str, Any]],
    case_sensitive: bool,
    matching: list[list[int]] | None = None,
) -> list[int]:
    steps = chain["steps"]
    fields = chain.get("correlate_by", [])
    max_gap = float(chain.get("max_gap_seconds", 1800))
    matching = matching or [
        [i for i, event in enumerate(events) if event_matches(event, step["where"], case_sensitive)]
        for step in steps
    ]
    timestamps = [event["_purpletrace"]["epoch"] for event in events]
    # Each node retains one valid prefix ending at a matching event. This dynamic
    # program avoids combinatorial backtracking on noisy, high-volume telemetry.
    nodes: dict[int, list[int]] = {i: [i] for i in matching[0]}
    if fields:
        nodes = {i: [i] for i in matching[0] if _correlation_key(events[i], fields) is not None}
    if len(steps) == 1:
        return next(iter(nodes.values()), [])
    for depth in range(1, len(steps)):
        next_nodes: dict[int, list[int]] = {}
        grouped_previous: dict[
            tuple[Any, ...] | None,
            tuple[list[int], list[float], dict[tuple[float, str], list[int]]],
        ] = {}
        grouped_indices: dict[tuple[Any, ...] | None, list[int]] = {}
        for index in sorted(nodes):
            key = _correlation_key(events[index], fields) if fields else None
            grouped_indices.setdefault(key, []).append(index)
        for key, indices in grouped_indices.items():
            same_time_sources: dict[tuple[float, str], list[int]] = {}
            for index in indices:
                identity = (timestamps[index], events[index]["_purpletrace"]["source"])
                same_time_sources.setdefault(identity, []).append(index)
            grouped_previous[key] = (
                indices,
                [timestamps[index] for index in indices],
                same_time_sources,
            )
        for current in matching[depth]:
            current_key = _correlation_key(events[current], fields) if fields else None
            if fields and current_key is None:
                continue
            group = grouped_previous.get(current_key)
            if not group:
                continue
            previous_indices, previous_times, same_time_sources = group
            earliest = timestamps[current] - max_gap
            start = bisect_left(previous_times, earliest)
            current_time = timestamps[current]
            strictly_earlier_end = bisect_left(previous_times, current_time)
            end = bisect_left(previous_indices, current)
            strictly_earlier_end = min(strictly_earlier_end, end)
            previous = previous_indices[start] if start < strictly_earlier_end else None
            if previous is None:
                current_source = events[current]["_purpletrace"]["source"]
                same_source = same_time_sources.get((current_time, current_source), [])
                same_source_end = bisect_left(same_source, current)
                if same_source_end:
                    previous = same_source[same_source_end - 1]
            if previous is not None:
                next_nodes[current] = nodes[previous] + [current]
        if not next_nodes:
            return next(iter(nodes.values()), [])
        nodes = next_nodes
    return next(iter(nodes.values()), [])


def evaluate(
    scenario: dict[str, Any],
    events: list[dict[str, Any]],
    case_sensitive: bool = False,
    ingest: dict[str, Any] | None = None,
    include_redacted_events: bool = False,
    max_matcher_evaluations: int = 25_000_000,
    max_regex_evaluations: int = 250_000,
) -> dict[str, Any]:
    validate_scenario(scenario)
    for label, limit in (
        ("max_matcher_evaluations", max_matcher_evaluations),
        ("max_regex_evaluations", max_regex_evaluations),
    ):
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise InputError(f"{label} must be a positive integer")
    matcher_count = sum(
        sum(_matcher_weight(matcher) for matcher in step["where"].values())
        for chain in scenario["chains"]
        for step in chain["steps"]
    )
    regex_matcher_count = sum(
        sum(
            isinstance(matcher, dict) and matcher.get("op") == "regex"
            for matcher in step["where"].values()
        )
        for chain in scenario["chains"]
        for step in chain["steps"]
    )
    planned_match_evaluations = len(events) * matcher_count
    planned_regex_evaluations = len(events) * regex_matcher_count
    if planned_match_evaluations > max_matcher_evaluations:
        raise InputError(
            f"analysis requires up to {planned_match_evaluations} matcher evaluations; "
            f"limit is {max_matcher_evaluations}. Reduce inputs or adjust --max-matcher-evaluations."
        )
    if planned_regex_evaluations > max_regex_evaluations:
        raise InputError(
            f"analysis requires up to {planned_regex_evaluations} regex evaluations; "
            f"limit is {max_regex_evaluations}. Reduce inputs or adjust --max-regex-evaluations."
        )
    results = []
    for chain in scenario["chains"]:
        matching = [
            [
                i
                for i, event in enumerate(events)
                if event_matches(event, step["where"], case_sensitive)
            ]
            for step in chain["steps"]
        ]
        selected = _find_sequence(chain, events, case_sensitive, matching)
        step_results = []
        observed_count = 0
        for position, step in enumerate(chain["steps"]):
            event = events[selected[position]] if position < len(selected) else None
            candidates = [events[index] for index in matching[position]]
            if candidates:
                observed_count += 1
            diagnosis = None
            if event is None:
                if not candidates:
                    diagnosis = "no_matching_event"
                elif position == 0:
                    diagnosis = "no_valid_sequence"
                else:
                    previous = events[selected[position - 1]]
                    previous_time = previous["_purpletrace"]["epoch"]
                    gap = float(chain.get("max_gap_seconds", 1800))
                    previous_key = _correlation_key(previous, chain.get("correlate_by", []))
                    in_order = []
                    for candidate in candidates:
                        candidate_time = candidate["_purpletrace"]["epoch"]
                        delta = candidate_time - previous_time
                        if delta < 0:
                            continue
                        if delta <= gap:
                            key = _correlation_key(candidate, chain.get("correlate_by", []))
                            if not chain.get("correlate_by") or key == previous_key:
                                same_source = (
                                    candidate["_purpletrace"]["source"]
                                    == previous["_purpletrace"]["source"]
                                )
                                if delta > 0 or (
                                    same_source
                                    and candidate["_purpletrace"]["line"]
                                    > previous["_purpletrace"]["line"]
                                ):
                                    in_order.append(candidate)
                    ambiguous_tie = any(
                        candidate["_purpletrace"]["epoch"] == previous_time
                        and candidate["_purpletrace"]["source"]
                        != previous["_purpletrace"]["source"]
                        and (
                            not chain.get("correlate_by")
                            or _correlation_key(candidate, chain["correlate_by"]) == previous_key
                        )
                        for candidate in candidates
                    )
                    if in_order or ambiguous_tie:
                        diagnosis = "sequence_conflict"
                    elif chain.get("correlate_by") and any(
                        (candidate_time := candidate["_purpletrace"]["epoch"]) >= previous_time
                        and (candidate_time - previous_time) <= gap
                        for candidate in candidates
                    ):
                        diagnosis = "entity_mismatch"
                    elif any(
                        candidate["_purpletrace"]["epoch"] < previous_time
                        for candidate in candidates
                    ):
                        diagnosis = "event_before_previous_step"
                    else:
                        diagnosis = "outside_time_window"
            evidence = None
            if event:
                evidence = {
                    "source": event["_purpletrace"]["source"],
                    "line": event["_purpletrace"]["line"],
                    "timestamp": event["_purpletrace"]["time"],
                }
                if include_redacted_events:
                    evidence["event"] = redact(event)
            step_results.append(
                {
                    "id": step.get("id", f"step-{position + 1}"),
                    "name": step.get("name", step.get("id", f"Step {position + 1}")),
                    "status": "detected" if event else "observed" if candidates else "missing",
                    "diagnosis": diagnosis,
                    "evidence": evidence,
                    "candidate_evidence": (
                        {
                            "source": candidates[0]["_purpletrace"]["source"],
                            "line": candidates[0]["_purpletrace"]["line"],
                            "timestamp": candidates[0]["_purpletrace"]["time"],
                        }
                        if candidates and not event
                        else None
                    ),
                }
            )
        hit_count = len(selected)
        status = (
            "detected"
            if hit_count == len(chain["steps"])
            else "partial"
            if hit_count
            else "missing"
        )
        results.append(
            {
                "id": chain["id"],
                "name": chain.get("name", chain["id"]),
                "technique_id": chain.get("technique_id"),
                "tactic": chain.get("tactic"),
                "severity": chain.get("severity", "medium"),
                "status": status,
                "detected_steps": hit_count,
                "observed_steps": observed_count,
                "total_steps": len(chain["steps"]),
                "coverage": round(hit_count / len(chain["steps"]), 4),
                "observed_coverage": round(observed_count / len(chain["steps"]), 4),
                "steps": step_results,
                "recommendation": chain.get("recommendation"),
            }
        )
    total_steps = sum(result["total_steps"] for result in results)
    detected_steps = sum(result["detected_steps"] for result in results)
    complete_chains = sum(result["status"] == "detected" for result in results)
    return {
        "tool": "PurpleTrace",
        "schema_version": 1,
        "exercise": scenario.get("exercise", "Unnamed exercise"),
        "event_count": len(events),
        "input_files": (ingest or {}).get("input_files", []),
        "raw_event_count": (ingest or {}).get("raw_events", len(events)),
        "input_bytes": (ingest or {}).get("input_bytes"),
        "duplicate_events_discarded": (ingest or {}).get("duplicate_events_discarded", 0),
        "limits": {
            "max_events": (ingest or {}).get("max_events"),
            "max_input_bytes": (ingest or {}).get("max_input_bytes"),
            "max_line_bytes": (ingest or {}).get("max_line_bytes"),
            "max_matcher_evaluations": max_matcher_evaluations,
            "max_regex_evaluations": max_regex_evaluations,
        },
        "planned_match_evaluations": planned_match_evaluations,
        "planned_regex_evaluations": planned_regex_evaluations,
        "chain_count": len(results),
        "complete_chains": complete_chains,
        "step_coverage": round(detected_steps / total_steps, 4) if total_steps else 0,
        "ordered_step_coverage": round(detected_steps / total_steps, 4) if total_steps else 0,
        "observed_step_coverage": round(
            sum(result["observed_steps"] for result in results) / total_steps, 4
        )
        if total_steps
        else 0,
        "results": results,
    }
