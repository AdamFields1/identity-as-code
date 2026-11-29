"""Put the function's directory on sys.path, as the Lambda runtime does with the zip root."""

from __future__ import annotations

import sys
from pathlib import Path

FUNCTION_DIR = Path(__file__).resolve().parents[1] / "identity-center-drift"
if str(FUNCTION_DIR) not in sys.path:
    sys.path.insert(0, str(FUNCTION_DIR))
