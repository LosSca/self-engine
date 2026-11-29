import pytest
from fastapi.testclient import TestClient
from unittest.mock import AsyncMock
from types import SimpleNamespace


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SCENARIO_DB_PATH", str(tmp_path / "scenarios.db"))
    monkeypatch.setenv("EVENT_DB_PATH", str(tmp_path / "events.db"))
    # routes_game opens its trace store at import time, so a module loaded by an
    # earlier test file would otherwise keep that file's (deleted) database.
    monkeypatch.setenv("LLM_TRACE_DB_PATH", str(tmp_path / "traces.db"))
    from app.main import app
    return TestClient(app)


def test_get_settings(client):
    r = client.get("/api/settings")
    assert r.status_code == 200
    data = r.json()
    assert "provider" in data
    assert "model" in data
    assert "temperature" in data
    assert "max_tokens" in data


def test_update_settings(client, monkeypatch):
    # With a custom endpoint configured, OpenAI means "that vendor" and the model
    # name is taken literally. This test is about the built-in OpenAI default,
    # which only applies when no custom route exists.
    from app.engines import llm_router

    monkeypatch.setattr(llm_router, "_CUSTOM_LLM_URL", "")
    monkeypatch.setattr(llm_router, "_CUSTOM_LLM_KEY", "")
    r = client.post("/api/settings", json={
        "provider": "openai",
        "model": "legacy-openai-model",
        "temperature": 0.5,
        "max_tokens": 4096,
    })
    assert r.status_code == 200
    assert r.json()["provider"] == "openai"
    assert r.json()["model"] == "gpt-5.6-sol"

    r2 = client.get("/api/settings")
    data = r2.json()
    assert data["provider"] == "openai"
    assert data["model"] == "gpt-5.6-sol"
    assert data["auxiliary_model"] == "gpt-5.6-sol"
    assert data["temperature"] == 0.5


def test_update_settings_invalid_provider_falls_back(client):
    r = client.post("/api/settings", json={
        "provider": "invalid_provider",
        "model": "some-model",
    })
    assert r.status_code == 200
    assert r.json()["provider"] == "deepseek"


def test_update_settings_anthropic_splits_narrative_and_auxiliary_model(client):
    r = client.post("/api/settings", json={
        "provider": "anthropic",
        "model": "claude-opus-5",
    })
    assert r.status_code == 200

    r2 = client.get("/api/settings")
    data = r2.json()
    assert data["model"] == "claude-opus-5"
    assert data["auxiliary_model"] == "claude-sonnet-5"

    # Restore the shared _llm state so later tests in this module don't
    # inherit the Anthropic provider.
    client.post("/api/settings", json={
        "provider": "deepseek",
        "model": "deepseek-v4-flash",
    })


def test_update_settings_deepseek_uses_same_model_everywhere(client):
    r = client.post("/api/settings", json={
        "provider": "deepseek",
        "model": "deepseek-v4-flash",
    })
    assert r.status_code == 200

    r2 = client.get("/api/settings")
    data = r2.json()
    assert data["model"] == "deepseek-v4-flash"
    assert data["auxiliary_model"] == "deepseek-v4-flash"


def test_get_npc_minds_empty(client):
    r = client.get("/api/game/test-campaign/npc-minds")
    assert r.status_code == 200
    assert r.json() == []


def test_get_memory_crystals_empty(client):
    r = client.get("/api/game/test-campaign/memory-crystals")
    assert r.status_code == 200
    assert r.json() == []


class _JournalSpy:
    """Stands in for a session journal and records evaluate_and_log calls."""

    def __init__(self, awaitable):
        self._awaitable = awaitable

    async def evaluate_and_log(self, *args, **kwargs):
        return await self._awaitable(*args, **kwargs)


def test_timeskip_logs_world_changes_in_journal(client, monkeypatch):
    from app.api import routes_game

    async def fake_process_tick(campaign_id, narrative_seconds, world_context, language="en", **kwargs):
        # The production call site passes language=; the double mirrors the real
        # signature so an extra keyword can never silently swallow the tick.
        return "Factions shift in the capital."

    journal_spy = AsyncMock(return_value=None)
    monkeypatch.setattr(routes_game._world_reactor, "process_tick", fake_process_tick)
    monkeypatch.setattr(
        routes_game, "_journal_for", lambda campaign_id: _JournalSpy(journal_spy)
    )

    r = client.post("/api/game/camp-timeskip/timeskip", json={"seconds": 86400})
    assert r.status_code == 200
    assert "summary" in r.json()
    journal_spy.assert_awaited_once_with("camp-timeskip", "Factions shift in the capital.")


def test_graph_search_falls_back_to_world_graph(client, monkeypatch):
    # The graph panels live in routes_game_read, so patch the module whose
    # globals the handler resolves at call time.
    from app.api import routes_game_read

    class DummyGraphiti:
        async def search(self, campaign_id, query):  # pragma: no cover - simple test stub
            return []

    class DummyGraph:
        async def initialize(self):
            return None

        async def get_all_nodes(self):
            return [
                SimpleNamespace(
                    id="n1",
                    name="Lady Seraphine",
                    node_type=SimpleNamespace(value="NPC"),
                    attributes={"title": "Leader of the Moonsworn"},
                ),
                SimpleNamespace(
                    id="n2",
                    name="Moonsworn Rebellion",
                    node_type=SimpleNamespace(value="FACTION"),
                    attributes={},
                ),
            ]

        async def get_all_relationships(self):
            return [{"source_id": "n1", "target_id": "n2", "rel_type": "LEADS", "strength": 1.0}]

    monkeypatch.setattr(routes_game_read, "_get_graphiti_engine", lambda: DummyGraphiti())
    monkeypatch.setattr(routes_game_read, "_get_graph_engine", lambda campaign_id: DummyGraph())

    r = client.get("/api/game/camp-search/graph-search?q=Seraphine")
    assert r.status_code == 200
    facts = r.json()["facts"]
    assert len(facts) >= 1
    assert any("Seraphine" in f["fact"] for f in facts)
