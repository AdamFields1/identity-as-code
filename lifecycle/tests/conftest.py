"""Put the repository root on sys.path and offer a SCIM server per test.

The repository has no Python packaging; the engine runs as a module from the
root (python -m lifecycle.engine.run), and this is the one line of wiring
that lets the tests import it the same way. The server fixtures bind the
loopback address on a free port and are shut down after each test, so tests
never share state and never need a port to be free in advance.
"""

from __future__ import annotations

import sys
import threading
from pathlib import Path
from typing import Iterator

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from lifecycle.scim_server.server import SCIMServer, make_server  # noqa: E402

FIXTURES = REPO_ROOT / "lifecycle" / "fixtures"
BEARER = "CHANGEME-fixture-bearer-0001"


def _serve(seed: Path | None) -> Iterator[SCIMServer]:
    server = make_server("127.0.0.1", 0, BEARER, seed)
    thread = threading.Thread(target=server.serve_forever, name="scim-fixture", daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


@pytest.fixture
def seeded_server() -> Iterator[SCIMServer]:
    yield from _serve(FIXTURES / "directory-seed.json")


@pytest.fixture
def empty_server() -> Iterator[SCIMServer]:
    yield from _serve(None)
