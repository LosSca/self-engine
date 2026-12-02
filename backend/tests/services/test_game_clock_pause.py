"""The pause flag lives on campaign state, so it survives a reload and both lanes agree."""
from __future__ import annotations

import pytest

from app.models.game import GameState


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("GAME_STATE_DB_PATH", str(tmp_path / "game.db"))
    monkeypatch.setenv("SCENARIO_DB_PATH", str(tmp_path / "scenario.db"))
    monkeypatch.setenv("EVENT_DB_PATH", str(tmp_path / "events.db"))
    from fastapi.testclient import TestClient
    from app.main import app

    return TestClient(app)


def _bind(campaign_id: str = "c-pause") -> None:
    from app.api.routes_game_common import _game_state_db_path
    from app.db.game_state_store import GameStateStore

    with GameStateStore(_game_state_db_path()) as store:
        store.bind_campaign(GameState(campaign_id=campaign_id, world_id="w1"))


def test_clock_reports_an_unloaded_campaign_as_idle(client):
    payload = client.get("/api/game/nobody/clock").json()
    assert payload["state"] == "idle"
    assert payload["clock_paused"] is False


def test_pause_and_resume_round_trip_through_the_api(client):
    _bind()
    assert client.post("/api/game/c-pause/pause").json()["paused"] is True
    assert client.get("/api/game/c-pause/clock").json()["state"] == "paused"
    assert client.post("/api/game/c-pause/resume").json()["paused"] is False
    assert client.get("/api/game/c-pause/clock").json()["state"] == "running"


def test_the_flag_is_state_not_a_turn(client):
    """Pausing must not bump the optimistic-lock version a client is holding."""
    _bind("c-version")
    from app.api.routes_game_common import _game_state_db_path
    from app.db.game_state_store import GameStateStore

    assert client.post("/api/game/c-version/pause").status_code == 200
    with GameStateStore(_game_state_db_path()) as store:
        paused = store.get_state("c-version")
        assert paused is not None and paused.clock_paused is True
        assert paused.version == 0

    assert client.post("/api/game/c-version/resume").status_code == 200
    with GameStateStore(_game_state_db_path()) as store:
        resumed = store.get_state("c-version")
        assert resumed is not None and resumed.clock_paused is False
        assert resumed.version == 0


def test_pausing_an_unbound_campaign_is_harmless(client):
    payload = client.post("/api/game/nobody/pause").json()
    assert payload["paused"] is True
