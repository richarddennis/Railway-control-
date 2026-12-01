import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("RCC_DATA_DIR", tempfile.mkdtemp(prefix="rcc-test-"))

from app.config import Settings                       # noqa: E402
from app.core.events import EventLog                  # noqa: E402
from app.core.simulation import SimulationEngine      # noqa: E402
from app.demo_layout import build_demo_layout, demo_locos, populate_demo_trains  # noqa: E402
from app.hardware.simulated_dcc_ex import SimulatedDCCEX  # noqa: E402
from app.main import create_app                        # noqa: E402


@pytest.fixture()
def engine() -> SimulationEngine:
    """Fresh deterministic engine with the demo layout and trains."""
    eng = SimulationEngine(build_demo_layout(), SimulatedDCCEX(), EventLog(),
                           tick_hz=20.0)
    populate_demo_trains(eng)
    eng.autorun = False
    return eng


@pytest.fixture()
def settings() -> Settings:
    d = tempfile.mkdtemp(prefix="rcc-test-app-")
    return Settings(data_dir=d, secret_key="test-secret-key-0123456789abcdef", sim_tick_hz=50.0)


@pytest.fixture()
def app(settings):
    return create_app(settings)


@pytest.fixture()
def client(app):
    from starlette.testclient import TestClient
    with TestClient(app) as c:
        yield c


def login(client, username="admin", password="admin123"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


@pytest.fixture()
def admin_headers(client):
    return login(client)
