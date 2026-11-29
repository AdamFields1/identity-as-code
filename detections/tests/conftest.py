"""Put the repository root on sys.path so the tests import the harness as detections.harness."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

RULES = REPO_ROOT / "detections" / "sigma"
CASES = REPO_ROOT / "detections" / "tests" / "cases"
