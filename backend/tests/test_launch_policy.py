"""launch.py refuses to publish the backend without a token."""
import importlib.util
from pathlib import Path

import pytest

LAUNCH = Path(__file__).resolve().parents[2] / "launch.py"


@pytest.fixture(scope="module")
def launch():
    spec = importlib.util.spec_from_file_location("launch_under_test", LAUNCH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_token_is_read_from_the_environment(launch, monkeypatch):
    monkeypatch.setenv("API_TOKEN", "  s3cret  ")
    assert launch._configured_api_token() == "s3cret"


def test_wildcard_bind_without_token_refuses_to_start(launch, monkeypatch):
    monkeypatch.delenv("API_TOKEN", raising=False)
    assert launch.main(
        ["--host", "0.0.0.0", "--backend-only", "--no-window", "--no-browser"]
    ) == 2
