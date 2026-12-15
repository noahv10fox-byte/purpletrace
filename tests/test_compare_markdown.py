"""Tests for the compare --markdown output."""

from __future__ import annotations

import json

import pytest

from purpletrace.cli import main


def _chain(chain_id, status, detected, total, steps):
    return {
        "id": chain_id,
        "name": chain_id.title(),
        "status": status,
        "detected_steps": detected,
        "total_steps": total,
        "steps": [{"id": step_id, "status": step_status} for step_id, step_status in steps],
    }


def _report(chains, coverage, exercise="Demo"):
    return {
        "tool": "PurpleTrace",
        "schema_version": 1,
        "exercise": exercise,
        "chain_count": len(chains),
        "complete_chains": sum(1 for chain in chains if chain["status"] == "detected"),
        "ordered_step_coverage": coverage,
        "results": chains,
    }


def _write(tmp_path, name, report):
    path = tmp_path / name
    path.write_text(json.dumps(report), encoding="utf-8")
    return path


def test_compare_markdown_full_report(tmp_path, capsys):
    baseline = _report(
        [
            _chain("alpha", "detected", 2, 2, [("one", "detected"), ("two", "detected")]),
            _chain("swap", "partial", 1, 2, [("one", "detected"), ("two", "missing")]),
            _chain("old", "detected", 1, 1, [("one", "detected")]),
            _chain("same", "detected", 1, 1, [("one", "detected")]),
        ],
        0.8,
    )
    current = _report(
        [
            _chain("alpha", "partial", 1, 2, [("one", "detected"), ("two", "missing")]),
            _chain("swap", "partial", 1, 2, [("one", "missing"), ("two", "detected")]),
            _chain("new", "detected", 1, 1, [("one", "detected")]),
            _chain("same", "detected", 1, 1, [("one", "detected")]),
        ],
        0.6,
    )
    base_path = _write(tmp_path, "baseline.json", baseline)
    cur_path = _write(tmp_path, "current.json", current)

    assert main(["compare", str(base_path), str(cur_path), "--markdown"]) == 1
    assert capsys.readouterr().out == (
        "# PurpleTrace compare\n"
        "\n"
        "- **Baseline:** Demo (4 chains, 80.0% ordered coverage)\n"
        "- **Current:** Demo (4 chains, 60.0% ordered coverage)\n"
        "- **Coverage change:** -20.0%\n"
        "- **Complete chains:** 3 -> 2\n"
        "- **Regressed:** yes\n"
        "\n"
        "## Regressions (1)\n"
        "\n"
        "| Chain | Name | Status | Steps | Lost steps | Gained steps |\n"
        "| --- | --- | --- | --- | --- | --- |\n"
        "| `alpha` | Alpha | detected -> partial | 2 -> 1 of 2 | `two` | — |\n"
        "\n"
        "## Changed steps (1)\n"
        "\n"
        "| Chain | Name | Status | Steps | Lost steps | Gained steps |\n"
        "| --- | --- | --- | --- | --- | --- |\n"
        "| `swap` | Swap | partial -> partial | 1 -> 1 of 2 | `one` | `two` |\n"
        "\n"
        "## Added chains (1)\n"
        "\n"
        "- `new`\n"
        "\n"
        "## Removed chains (1)\n"
        "\n"
        "- `old`\n"
        "\n"
        "## Unchanged chains\n"
        "\n"
        "1\n"
    )


def test_compare_markdown_improvement_no_regression(tmp_path, capsys):
    baseline = _write(
        tmp_path,
        "baseline.json",
        _report(
            [_chain("alpha", "missing", 0, 1, [("one", "missing")])],
            0.0,
        ),
    )
    current = _write(
        tmp_path,
        "current.json",
        _report(
            [_chain("alpha", "detected", 1, 1, [("one", "detected")])],
            1.0,
        ),
    )
    assert main(["compare", str(baseline), str(current), "--markdown"]) == 0
    text = capsys.readouterr().out
    assert "- **Coverage change:** +100.0%" in text
    assert "- **Regressed:** no" in text
    assert "## Improvements (1)" in text
    assert "| `alpha` | Alpha | missing -> detected | 0 -> 1 of 1 | — | `one` |" in text
    assert "Regressions" not in text
    assert "Changed steps" not in text
    assert "Added chains" not in text
    assert "Removed chains" not in text
    assert text.endswith("## Unchanged chains\n\n0\n")


def test_compare_markdown_escapes_untrusted_values(tmp_path, capsys):
    baseline = _report(
        [
            _chain(
                "alpha|pipe`tick",
                "detected",
                1,
                1,
                [("one", "detected")],
            )
        ],
        1.0,
        exercise="Demo | <x>\n`evil` \x1b[31m\u202e",
    )
    baseline["results"][0]["name"] = "Name | <img> `code`\nnext\u202e"
    current = _report(
        [_chain("alpha|pipe`tick", "missing", 0, 1, [("one", "missing")])],
        0.0,
        exercise="Demo | <x>\n`evil` \x1b[31m\u202e",
    )
    current["results"][0]["name"] = "Name | <img> `code`\nnext\u202e"
    base_path = _write(tmp_path, "baseline.json", baseline)
    cur_path = _write(tmp_path, "current.json", current)

    assert main(["compare", str(base_path), str(cur_path), "--markdown"]) == 1
    text = capsys.readouterr().out
    assert "\x1b" not in text
    assert "\u202e" not in text
    assert "- **Baseline:** Demo \\| \\<x\\> \\`evil\\` " in text
    assert "| `alpha&#124;pipe'tick` | Name \\| \\<img\\> \\`code\\` next |" in text
    assert "Name | <img>" not in text
    assert "alpha|pipe" not in text


def test_compare_markdown_and_json_are_mutually_exclusive(tmp_path, capsys):
    report = _report(
        [_chain("alpha", "detected", 1, 1, [("one", "detected")])],
        1.0,
    )
    path = _write(tmp_path, "report.json", report)
    with pytest.raises(SystemExit) as excinfo:
        main(["compare", str(path), str(path), "--json", "--markdown"])
    captured = capsys.readouterr()
    assert excinfo.value.code == 2
    assert "not allowed with argument" in captured.err
    assert captured.out == ""


def test_compare_markdown_invalid_report_exits_2(tmp_path, capsys):
    bad = _write(tmp_path, "bad.json", {"tool": "PurpleTrace", "schema_version": 2})
    good = _write(
        tmp_path,
        "good.json",
        _report([_chain("alpha", "detected", 1, 1, [("one", "detected")])], 1.0),
    )
    assert main(["compare", str(bad), str(good), "--markdown"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "schema_version" in captured.err
    assert main(["compare", str(tmp_path / "missing.json"), str(good), "--markdown"]) == 2
    assert "cannot read JSON file" in capsys.readouterr().err


def test_compare_markdown_end_to_end_with_evaluate(tmp_path, capsys):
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
    assert main(["compare", str(baseline), str(current), "--markdown"]) == 1
    text = capsys.readouterr().out
    assert text.startswith("# PurpleTrace compare\n")
    assert "- **Coverage change:** -100.0%" in text
    assert "## Regressions (1)" in text
    assert "| `chain` | chain | detected -> missing | 1 -> 0 of 1 | `one` | — |" in text
