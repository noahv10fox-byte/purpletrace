"""Human-readable output renderers for PurpleTrace reports."""

from __future__ import annotations

import json
from html import escape
from typing import Any


def _md(value: Any) -> str:
    text = " ".join(str(value).splitlines())
    for char in "\\`*_{}[]<>|":
        text = text.replace(char, "\\" + char)
    return text


def _md_code(value: Any) -> str:
    return (str(value).replace("`", "'").replace("|", "&#124;")
            .replace("\r", " ").replace("\n", " "))


def render_json(report: dict[str, Any]) -> str:
    return json.dumps(report, indent=2, ensure_ascii=False) + "\n"


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"# PurpleTrace report: {_md(report['exercise'])}",
        "",
        f"- Chains fully detected: **{report['complete_chains']} / {report['chain_count']}**",
        f"- Ordered step coverage: **{report['ordered_step_coverage']:.0%}**",
        f"- Raw signal coverage: **{report['observed_step_coverage']:.0%}**",
        f"- Events analyzed: **{report['event_count']} / {report['raw_event_count']} records read**",
        f"- Input size: **{report['input_bytes'] / (1024 * 1024):.2f} MiB across {len(report['input_files'])} file(s)**" if report.get("input_bytes") is not None else "",
        f"- Duplicate events discarded: **{report['duplicate_events_discarded']}**",
        "",
        "## Exercise coverage",
        "",
        "| Chain | ATT&CK | Tactic | Result | Ordered / observed / total |",
        "|---|---|---|---|---:|",
    ]
    for chain in report["results"]:
        technique = chain.get("technique_id") or "—"
        tactic = chain.get("tactic") or "—"
        lines.append(
            f"| {_md(chain['name'])} | {_md(technique)} | {_md(tactic)} | {chain['status'].upper()} "
            f"| {chain['detected_steps']} / {chain['observed_steps']} / {chain['total_steps']} |"
        )
    for chain in report["results"]:
        lines.extend(["", f"## {_md(chain['name'])}", "", f"**Result:** {chain['status']}  "])
        if chain.get("recommendation"):
            lines.extend(["", f"**Suggested follow-up:** {_md(chain['recommendation'])}"])
        lines.extend(["", "| Step | Result | Evidence |", "|---|---|---|"])
        for step in chain["steps"]:
            evidence = step.get("evidence")
            candidate = step.get("candidate_evidence")
            if evidence:
                ref = f"{evidence['source']}:{evidence['line']} ({evidence['timestamp']})"
            elif candidate:
                ref = f"observed {candidate['source']}:{candidate['line']} ({candidate['timestamp']})"
            else:
                ref = "No matching event"
            if step.get("diagnosis"):
                ref += f" — {step['diagnosis']}"
            lines.append(f"| {_md(step['name'])} | {step['status']} | `{_md_code(ref)}` |")
    lines.extend([
        "",
        "---",
        ("PurpleTrace reports evidence found in supplied telemetry. Missing matches can reflect "
         "collection, normalization, timing, or detection gaps; review the source events before "
         "treating a result as a confirmed control failure."),
        "",
    ])
    return "\n".join(lines)


def render_html(report: dict[str, Any]) -> str:
    rows = []
    details = []
    for chain in report["results"]:
        status = escape(chain["status"])
        rows.append(
            f"<tr><td>{escape(chain['name'])}</td><td>{escape(chain.get('technique_id') or '—')}</td>"
            f"<td>{escape(chain.get('tactic') or '—')}</td><td><span class='badge {status}'>"
            f"{status}</span></td><td>{chain['detected_steps']} ordered / {chain['observed_steps']} observed "
            f"/ {chain['total_steps']} total</td></tr>"
        )
        steps = []
        for step in chain["steps"]:
            evidence = step.get("evidence")
            candidate = step.get("candidate_evidence")
            reference = (f"{evidence['source']}:{evidence['line']} · {evidence['timestamp']}"
                         if evidence else f"Observed at {candidate['source']}:{candidate['line']} · {candidate['timestamp']}"
                         if candidate else "No matching event")
            if step.get("diagnosis"):
                reference += f" · {step['diagnosis']}"
            steps.append(
                f"<tr><td>{escape(step['name'])}</td><td>{escape(step['status'])}</td>"
                f"<td><code>{escape(reference)}</code></td></tr>"
            )
        recommendation = (f"<p><b>Suggested follow-up:</b> {escape(chain['recommendation'])}</p>"
                          if chain.get("recommendation") else "")
        details.append(
            f"<section><h2>{escape(chain['name'])}</h2><p>Result: <b>{status}</b></p>"
            f"{recommendation}<table><thead><tr><th>Step</th><th>Result</th><th>Evidence</th></tr>"
            f"</thead><tbody>{''.join(steps)}</tbody></table></section>"
        )
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>PurpleTrace · {escape(report['exercise'])}</title>
<style>
body{{font:16px/1.5 system-ui,sans-serif;max-width:1100px;margin:40px auto;padding:0 20px;color:#e5e7eb;background:#111827}}
h1,h2{{color:#f9fafb}}table{{border-collapse:collapse;width:100%;margin:16px 0 30px}}th,td{{text-align:left;padding:10px;border-bottom:1px solid #374151}}
.stats{{display:flex;gap:24px;flex-wrap:wrap}}.stats div,section{{background:#1f2937;padding:18px;border-radius:10px;margin:14px 0}}
.badge{{padding:3px 8px;border-radius:99px;background:#374151}}.detected{{color:#86efac}}.observed{{color:#93c5fd}}.partial{{color:#fcd34d}}.missing{{color:#fca5a5}}
code{{overflow-wrap:anywhere}}footer{{color:#9ca3af;margin-top:36px}}
</style><body><h1>PurpleTrace report: {escape(report['exercise'])}</h1>
<div class="stats"><div>Fully detected: <b>{report['complete_chains']} / {report['chain_count']}</b></div>
<div>Ordered coverage: <b>{report['ordered_step_coverage']:.0%}</b></div>
<div>Raw signal coverage: <b>{report['observed_step_coverage']:.0%}</b></div>
<div>Events: <b>{report['event_count']} / {report['raw_event_count']} read</b></div>
<div>Input: <b>{report['input_bytes'] / (1024 * 1024):.2f} MiB</b></div>
<div>Duplicates discarded: <b>{report['duplicate_events_discarded']}</b></div></div>
<h2>Exercise coverage</h2><table><thead><tr><th>Chain</th><th>ATT&amp;CK</th><th>Tactic</th><th>Result</th><th>Steps</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>{''.join(details)}
<footer>Results describe matches in supplied telemetry. Review source data before treating a missing match as a confirmed control failure.</footer>
</body></html>"""
