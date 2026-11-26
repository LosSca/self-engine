"""Host and Origin guards: loopback-only default, no cross-site writes.

These close the "token is optional" hole described in the review: a web page the
user visits can reach 127.0.0.1 through DNS rebinding or a plain form POST, and
CORS alone does not stop either.
"""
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


def test_rebinding_host_is_rejected(client):
    res = client.get("/api/health", headers={"Host": "evil.example"})
    assert res.status_code == 400
    assert res.json()["detail"] == "invalid host header"


def test_loopback_and_lan_ip_literals_are_accepted(client):
    for host in ("127.0.0.1:8000", "localhost:8000", "192.168.1.20:8000", "[::1]:8000"):
        assert client.get("/api/health", headers={"Host": host}).status_code == 200, host


def test_cross_site_write_is_blocked(client):
    res = client.post(
        "/api/prefs",
        json={"theme": "dark"},
        headers={"Origin": "https://evil.example"},
    )
    assert res.status_code == 403
    assert res.json()["detail"] == "cross-origin write blocked"


def test_same_origin_and_dev_origin_writes_are_allowed(client):
    same = client.post(
        "/api/prefs", json={"theme": "dark"}, headers={"Origin": "http://testserver"}
    )
    dev = client.post(
        "/api/prefs",
        json={"theme": "dark"},
        headers={"Origin": "http://localhost:5173"},
    )
    assert same.status_code == 200
    assert dev.status_code == 200


def test_cross_site_reads_are_not_blocked(client):
    # Reads already require the attacker to know the target and cannot mutate
    # state; CORS decides whether the page may read the response.
    res = client.get("/api/scenarios/", headers={"Origin": "https://evil.example"})
    assert res.status_code == 200


def test_desktop_shell_origin_is_allowed(client):
    res = client.post(
        "/api/prefs", json={"theme": "dark"}, headers={"Origin": "tauri://localhost"}
    )
    assert res.status_code == 200
