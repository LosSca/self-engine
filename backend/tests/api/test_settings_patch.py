"""Partial /api/settings updates must not rewrite untouched fields."""
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SCENARIO_DB_PATH", str(tmp_path / "scenarios.db"))
    monkeypatch.setenv("EVENT_DB_PATH", str(tmp_path / "events.db"))
    monkeypatch.setenv("GAME_STATE_DB_PATH", str(tmp_path / "game_state.db"))
    monkeypatch.delenv("API_TOKEN", raising=False)
    from app.main import app

    return TestClient(app)


def test_content_policy_only_keeps_the_active_route(client):
    assert client.post(
        "/api/settings", json={"provider": "anthropic", "model": "claude-opus-5"}
    ).status_code == 200
    before = client.get("/api/settings").json()

    res = client.post("/api/settings", json={"content_policy": "nsfw"})
    assert res.status_code == 200
    after = client.get("/api/settings").json()
    assert after["provider"] == "anthropic"
    assert after["model"] == before["model"]
    assert after["content_policy"] == "nsfw"

    # Restore shared router state for the rest of the suite.
    client.post(
        "/api/settings", json={"provider": "deepseek", "model": "deepseek-v4-flash"}
    )


def test_temperature_only_update_does_not_touch_the_route(client):
    client.post("/api/settings", json={"provider": "deepseek", "model": "deepseek-v4-flash"})
    res = client.post("/api/settings", json={"temperature": 0.25})
    assert res.status_code == 200
    body = client.get("/api/settings").json()
    assert body["provider"] == "deepseek"
    assert body["model"] == "deepseek-v4-flash"
    assert body["temperature"] == 0.25


def test_explicit_invalid_provider_still_falls_back(client):
    res = client.post(
        "/api/settings", json={"provider": "not-a-provider", "model": "some-model"}
    )
    assert res.status_code == 200
    assert res.json()["provider"] == "deepseek"
    client.post("/api/settings", json={"provider": "deepseek", "model": "deepseek-v4-flash"})
