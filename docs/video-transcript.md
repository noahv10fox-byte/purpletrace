# PurpleTrace live showcase

This English showcase runs the shipped synthetic exercises and displays the actual CLI output. Rebuild the MP4 after installing the optional extras:

```console
python -m pip install -e ".[demo,test,lint]"
python tools/render_demo.py
```

## Commands shown

```console
python -m pip install -e .
purpletrace validate examples/exercise.json
purpletrace evaluate --scenario examples/exercise.json --events examples/events.jsonl
purpletrace evaluate --scenario examples/exercise.json --events examples/events.jsonl examples/alerts.jsonl --deduplicate
purpletrace evaluate --scenario examples/exercise.json --events examples/events.jsonl examples/alerts.jsonl --deduplicate --format json --output purpletrace-report.json
purpletrace evaluate --scenario examples/exercise.json --events examples/events.jsonl --format html --output purpletrace-report.html
purpletrace evaluate --scenario examples/exercise.json --events examples/events.jsonl examples/alerts.jsonl --deduplicate --min-step-coverage 0.9
purpletrace evaluate --scenario examples/privacy-scenario.json --events examples/privacy-events.jsonl --format json --include-redacted-events
python -m pytest --cov=purpletrace --cov-report=term-missing -q
python -m ruff check .
```

The 90% coverage command intentionally exits with code 1 because the synthetic run reaches 80%. It demonstrates the policy gate. The privacy example contains only a fake marker and shows how the optional report redacts its `api_key` field.

The showcase renderer runs validation, the example evaluations, the privacy example, the tests, and Ruff before encoding. It writes the resulting 1280×720 H.264 MP4 to `media/purpletrace-tour.mp4`.
