"""The replay harness: load a Sigma rule, compile its detection, run it over JSON events.

    python -m detections.harness.replay check --rules detections/sigma --cases detections/tests/cases
    python -m detections.harness.replay match --rules detections/sigma --events events.json
    python -m detections.harness.replay lint  --rules detections/sigma

PyYAML is the one dependency, because Sigma is YAML (docs/adr/0024).
"""
