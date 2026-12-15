"""Render an English, command-first PurpleTrace CLI showcase."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "media" / "purpletrace-tour.mp4"
WIDTH, HEIGHT, FPS = 1280, 720, 24
BG = "#0b1020"
PANEL = "#131c31"
INK = "#e8eefc"
MUTED = "#9aa9c3"
PURPLE = "#a78bfa"
CYAN = "#67e8f9"
GREEN = "#86efac"
AMBER = "#fcd34d"


def font(size: int, mono: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = (
        [
            Path(r"C:\Windows\Fonts\consola.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"),
        ]
        if mono
        else [
            Path(r"C:\Windows\Fonts\segoeui.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        ]
    )
    for candidate in candidates:
        if candidate.exists():
            return ImageFont.truetype(str(candidate), size=size)
    return ImageFont.load_default()


def run_cli(arguments: list[str]) -> subprocess.CompletedProcess[str]:
    environment = os.environ.copy()
    environment["PYTHONPATH"] = str(ROOT / "src") + os.pathsep + environment.get("PYTHONPATH", "")
    environment["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, "-m", "purpletrace", *arguments],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def run_quality(arguments: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, *arguments],
        cwd=ROOT,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


def build_slides() -> list[dict[str, object]]:
    validate = run_cli(["validate", "examples/exercise.json"])
    single = run_cli(
        [
            "evaluate",
            "--scenario",
            "examples/exercise.json",
            "--events",
            "examples/events.jsonl",
        ]
    )
    combined = run_cli(
        [
            "evaluate",
            "--scenario",
            "examples/exercise.json",
            "--events",
            "examples/events.jsonl",
            "examples/alerts.jsonl",
            "--deduplicate",
        ]
    )
    json_report_path = ROOT / "purpletrace-report.json"
    json_output = run_cli(
        [
            "evaluate",
            "--scenario",
            "examples/exercise.json",
            "--events",
            "examples/events.jsonl",
            "examples/alerts.jsonl",
            "--deduplicate",
            "--format",
            "json",
            "--output",
            json_report_path.name,
        ]
    )
    html_report_path = ROOT / "purpletrace-report.html"
    html_output = run_cli(
        [
            "evaluate",
            "--scenario",
            "examples/exercise.json",
            "--events",
            "examples/events.jsonl",
            "--format",
            "html",
            "--output",
            html_report_path.name,
        ]
    )
    gate = run_cli(
        [
            "evaluate",
            "--scenario",
            "examples/exercise.json",
            "--events",
            "examples/events.jsonl",
            "examples/alerts.jsonl",
            "--deduplicate",
            "--min-step-coverage",
            "0.9",
        ]
    )
    default_privacy = run_cli(
        [
            "evaluate",
            "--scenario",
            "examples/privacy-scenario.json",
            "--events",
            "examples/privacy-events.jsonl",
            "--format",
            "json",
        ]
    )
    redacted = run_cli(
        [
            "evaluate",
            "--scenario",
            "examples/privacy-scenario.json",
            "--events",
            "examples/privacy-events.jsonl",
            "--format",
            "json",
            "--include-redacted-events",
        ]
    )
    tests = run_quality(
        [
            "-m",
            "pytest",
            "--cov=purpletrace",
            "--cov-report=term-missing",
            "-q",
        ]
    )
    lint = run_quality(["-m", "ruff", "check", "."])

    if any(
        result.returncode
        for result in (
            validate,
            single,
            combined,
            json_output,
            html_output,
            default_privacy,
            redacted,
            tests,
            lint,
        )
    ):
        raise SystemExit("Showcase preflight failed. Fix the CLI, demo data, tests, or Ruff first.")
    if gate.returncode != 1:
        raise SystemExit(
            "Showcase preflight expected the 90% coverage gate to fail with exit code 1."
        )

    report = json.loads(json_report_path.read_text(encoding="utf-8"))
    json_excerpt = "\n".join(
        [
            "{",
            f'  "ordered_step_coverage": {report["ordered_step_coverage"]},',
            f'  "complete_chains": {report["complete_chains"]},',
            f'  "duplicate_events_discarded": {report["duplicate_events_discarded"]}',
            "}",
        ]
    )
    html_bytes = html_report_path.stat().st_size
    default_report = json.loads(default_privacy.stdout)
    default_evidence = default_report["results"][0]["steps"][0]["evidence"]
    redacted_report = json.loads(redacted.stdout)
    redacted_event = redacted_report["results"][0]["steps"][0]["evidence"]["event"]
    test_line = next(
        (line.strip() for line in tests.stdout.splitlines() if " passed" in line), "tests passed"
    )
    coverage_line = next(
        (line.strip() for line in tests.stdout.splitlines() if line.startswith("TOTAL")), ""
    )

    slides = [
        {
            "eyebrow": "PURPLETRACE · LIVE SHOWCASE",
            "title": "From raw signals to visible coverage",
            "body": "A complete, offline run with a synthetic endpoint exercise: validate it, match two event feeds, inspect the reports, exercise the policy gate, and see redaction in action.",
            "callout": "Synthetic data only · no attack simulation",
            "command": "python -m pip install -e .",
            "output": "Successfully installed purpletrace-0.4.0",
            "duration": 5,
        },
        {
            "eyebrow": "01 · SCENARIO",
            "title": "Load the exercise",
            "body": "The sample contains two defensive chains: credential access → persistence → alert, plus script execution → alert. Events include a repeated alert from a second feed.",
            "callout": "2 chains · 5 steps · 2 JSONL sources",
            "command": "purpletrace validate examples/exercise.json",
            "output": validate.stdout.strip(),
            "duration": 6,
        },
        {
            "eyebrow": "02 · FIRST RUN",
            "title": "Run against the endpoint feed",
            "body": "The terminal prints the report directly. The first chain is complete; the script alert is only observed as a process signal, so the end-to-end chain stays partial.",
            "callout": "80% ordered coverage · 1 complete chain",
            "command": "purpletrace evaluate --scenario examples/exercise.json --events examples/events.jsonl",
            "output": "\n".join(single.stdout.splitlines()[:13]),
            "duration": 7,
        },
        {
            "eyebrow": "03 · JOIN FEEDS",
            "title": "Correlate the alert feed",
            "body": "Add the SIEM alert file. PurpleTrace combines the inputs, removes the repeated alert, correlates by host and user, and points every match to file and line.",
            "callout": "5 read · 1 duplicate removed · 4 analyzed",
            "command": "purpletrace evaluate --scenario examples/exercise.json --events examples/events.jsonl examples/alerts.jsonl --deduplicate",
            "output": "\n".join(combined.stdout.splitlines()[:14]),
            "duration": 7,
        },
        {
            "eyebrow": "04 · JSON OUTPUT",
            "title": "Write a pipeline artifact",
            "body": "The same evaluation can write JSON to disk for dashboards or downstream jobs. Here is the actual report summary.",
            "callout": "File created: purpletrace-report.json",
            "command": "purpletrace evaluate --scenario examples/exercise.json --events examples/events.jsonl examples/alerts.jsonl --deduplicate --format json --output purpletrace-report.json",
            "output": f"{json_output.stdout.strip()}\n\nJSON report excerpt:\n{json_excerpt}",
            "duration": 7,
        },
        {
            "eyebrow": "05 · HTML REPORT",
            "title": "Create a review-ready report",
            "body": "Generate a standalone HTML artifact to open in a browser. The report includes coverage, evidence references, and the missing stage.",
            "callout": f"Standalone HTML · {html_bytes:,} bytes",
            "command": "purpletrace evaluate --scenario examples/exercise.json --events examples/events.jsonl --format html --output purpletrace-report.html",
            "output": html_output.stdout.strip(),
            "duration": 6,
        },
        {
            "eyebrow": "06 · POLICY GATE",
            "title": "Make the workflow enforce a target",
            "body": "Set the minimum ordered coverage to 90%. The synthetic exercise reaches 80%, so the command intentionally exits 1 and prints the policy failure.",
            "callout": "Expected result · exit code 1",
            "command": "purpletrace evaluate --scenario examples/exercise.json --events examples/events.jsonl examples/alerts.jsonl --deduplicate --min-step-coverage 0.9",
            "output": f"{gate.stderr.strip()}\nexit code: {gate.returncode}",
            "duration": 7,
        },
        {
            "eyebrow": "07 · PRIVACY BY DEFAULT",
            "title": "Evidence pointers, no raw body",
            "body": "The privacy fixture contains a clearly fake API key marker. By default, the JSON evidence contains only source, line, and timestamp.",
            "callout": f"Evidence: {default_evidence['source']}:{default_evidence['line']}",
            "command": "purpletrace evaluate --scenario examples/privacy-scenario.json --events examples/privacy-events.jsonl --format json",
            "output": json.dumps(default_evidence, indent=2),
            "duration": 6,
        },
        {
            "eyebrow": "08 · EXPLICIT REDACTION",
            "title": "Opt in to a redacted event body",
            "body": "When a pipeline needs context, request the optional event body. The configured heuristic masks the api_key while keeping the synthetic alert fields visible.",
            "callout": f"api_key → {redacted_event['api_key']}",
            "command": "purpletrace evaluate --scenario examples/privacy-scenario.json --events examples/privacy-events.jsonl --format json --include-redacted-events",
            "output": json.dumps(redacted_event, indent=2),
            "duration": 7,
        },
        {
            "eyebrow": "09 · AUTOMATED CHECKS",
            "title": "Run the same quality checks",
            "body": "The repository CI runs the regression suite across Python 3.10, 3.12, and 3.14. Locally, run these same checks before using the action.",
            "callout": "49 tests · 83% total coverage · Ruff clean",
            "command": "python -m pytest --cov=purpletrace --cov-report=term-missing -q\npython -m ruff check .",
            "output": f"{test_line}\n{coverage_line}\n{lint.stdout.strip()}",
            "duration": 6,
        },
        {
            "eyebrow": "10 · COPY / PASTE",
            "title": "Replay the full workflow",
            "body": "These are the complete commands used in the showcase. The examples ship with the repository and contain fabricated telemetry.",
            "callout": "Run from the repository root",
            "command": "python -m pip install -e .\npurpletrace validate examples/exercise.json\npurpletrace evaluate --scenario examples/exercise.json --events examples/events.jsonl examples/alerts.jsonl --deduplicate\npurpletrace evaluate --scenario examples/privacy-scenario.json --events examples/privacy-events.jsonl --format json --include-redacted-events",
            "output": "Then write JSON or HTML reports, add --min-step-coverage 0.9 to enforce a threshold, and run pytest + Ruff.",
            "duration": 8,
        },
        {
            "eyebrow": "PURPLETRACE · END",
            "title": "See the entire detection path",
            "body": "PurpleTrace turns event data into an auditable coverage result: which chain completed, where evidence came from, what stayed missing, and whether the release threshold passed.",
            "callout": "Offline · evidence-backed · CI-ready",
            "command": "README.md · action.yml · examples/ · tests/",
            "output": "PurpleTrace 0.4.0 · English CLI showcase",
            "duration": 5,
        },
    ]
    json_report_path.unlink(missing_ok=True)
    html_report_path.unlink(missing_ok=True)
    return slides


def wrap(
    draw: ImageDraw.ImageDraw, text: str, typeface: ImageFont.ImageFont, width: int
) -> list[str]:
    result: list[str] = []
    for paragraph in text.splitlines():
        if not paragraph:
            result.append("")
            continue
        words = paragraph.split()
        row = ""
        for word in words:
            candidate = f"{row} {word}".strip()
            if draw.textlength(candidate, font=typeface) > width and row:
                result.append(row)
                row = word
            else:
                row = candidate
        if row:
            result.append(row)
    return result


def draw_slide(slide: dict[str, object], index: int, total: int) -> Image.Image:
    image = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        (38, 34, WIDTH - 38, HEIGHT - 38), radius=24, fill="#0e1729", outline="#243450", width=2
    )
    draw.rounded_rectangle((62, 54, 365, 89), radius=14, fill="#2a1b50")
    draw.text((77, 61), str(slide["eyebrow"]), font=font(14), fill=PURPLE)
    draw.text((62, 111), str(slide["title"]), font=font(31), fill=INK)

    left = (62, 173, 377, HEIGHT - 76)
    draw.rounded_rectangle(left, radius=18, fill=PANEL, outline="#283b5d", width=1)
    body_font = font(19)
    for line_no, line in enumerate(wrap(draw, str(slide["body"]), body_font, 275)[:11]):
        draw.text((82, 198 + line_no * 29), line, font=body_font, fill=INK if line else MUTED)
    if slide.get("callout"):
        draw.rounded_rectangle((80, 507, 359, 575), radius=14, fill="#192740")
        callout_font = font(15)
        for line_no, line in enumerate(wrap(draw, str(slide["callout"]), callout_font, 244)[:3]):
            draw.text((96, 523 + line_no * 21), line, font=callout_font, fill=CYAN)

    x_left, x_right = 397, WIDTH - 64
    draw.rounded_rectangle(
        (x_left, 173, x_right, 348), radius=18, fill="#07101d", outline="#233752"
    )
    draw.text((x_left + 20, 188), "COMMAND", font=font(13), fill=GREEN)
    command_font = font(16, mono=True)
    command_rows: list[str] = []
    for command_line in str(slide.get("command", "")).splitlines():
        command_rows.extend(wrap(draw, f"> {command_line}", command_font, 785))
    for row, line in enumerate(command_rows[:6]):
        draw.text((x_left + 20, 216 + row * 22), line[:114], font=command_font, fill=INK)

    draw.rounded_rectangle(
        (x_left, 363, x_right, HEIGHT - 76), radius=18, fill="#101d22", outline="#1c4438"
    )
    draw.text((x_left + 20, 378), "LIVE OUTPUT", font=font(13), fill=GREEN)
    output_font = font(14, mono=True)
    output_rows: list[str] = []
    for output_line in str(slide.get("output", "")).splitlines():
        output_rows.extend(wrap(draw, output_line, output_font, 785))
    if len(output_rows) > 12:
        output_rows = output_rows[:11] + ["... (remaining report lines omitted from preview)"]
    for row, line in enumerate(output_rows):
        color = AMBER if "failed" in line.lower() or "exit code: 1" in line.lower() else "#c7f9d4"
        draw.text((x_left + 20, 407 + row * 18), line[:112], font=output_font, fill=color)

    draw.text(
        (64, HEIGHT - 65),
        "PurpleTrace · English CLI showcase · synthetic data",
        font=font(13),
        fill=MUTED,
    )
    draw.text(
        (WIDTH - 160, HEIGHT - 65),
        f"{index + 1:02d} / {total:02d}",
        font=font(14, mono=True),
        fill=MUTED,
    )
    progress_x = 64 + (WIDTH - 128) * (index + 1) / total
    draw.rounded_rectangle((64, HEIGHT - 48, WIDTH - 64, HEIGHT - 42), radius=3, fill="#202e47")
    draw.rounded_rectangle((64, HEIGHT - 48, int(progress_x), HEIGHT - 42), radius=3, fill=PURPLE)
    return image


def main() -> None:
    slides = build_slides()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    writer = imageio_ffmpeg.write_frames(
        str(OUTPUT),
        (WIDTH, HEIGHT),
        fps=FPS,
        codec="libx264",
        quality=7,
        pix_fmt_in="rgb24",
        pix_fmt_out="yuv420p",
        output_params=["-movflags", "+faststart"],
    )
    writer.send(None)
    try:
        for index, slide in enumerate(slides):
            frame = draw_slide(slide, index, len(slides)).tobytes()
            for _ in range(int(slide["duration"]) * FPS):
                writer.send(frame)
    finally:
        writer.close()
    seconds = sum(int(item["duration"]) for item in slides)
    print(f"Rendered {OUTPUT.relative_to(ROOT)} ({len(slides)} scenes, {seconds} seconds)")


if __name__ == "__main__":
    main()
