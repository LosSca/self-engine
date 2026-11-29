"""The per-turn hook that feeds the structured fact store.

The hook runs after the narration is already streamed, so every failure mode
here has to end in a log line, never in a broken turn.
"""
import asyncio
from types import SimpleNamespace

import pytest

from app.db.event_store import EventStore, EventType
from app.db.memory_fact_store import MemoryFactStore
from app.services.game_session import GameSession

CAMPAIGN = "campaign-hook"


@pytest.fixture
def event_store(tmp_path):
    store = EventStore(str(tmp_path / "events.db"))
    yield store
    store.close()


@pytest.fixture
def fact_store(tmp_path):
    store = MemoryFactStore(str(tmp_path / "memory.db"))
    yield store
    store.close()


def _session(event_store, fact_store):
    session = GameSession.__new__(GameSession)
    session.campaign_id = CAMPAIGN
    session._event_store = event_store
    session._memory = SimpleNamespace(fact_store=fact_store)
    session._narrator = SimpleNamespace(_llm=None)
    session._fact_ingests = []
    return session


def _append_key(event_store):
    return event_store.append(
        campaign_id=CAMPAIGN,
        event_type=EventType.INVENTORY,
        payload={"action": "add", "name": "气闸钥匙"},
        narrative_time_delta=0,
        location="气闸舱",
        entities=[],
    )


def test_turn_events_become_facts(event_store, fact_store):
    _append_key(event_store)
    session = _session(event_store, fact_store)
    asyncio.run(GameSession._ingest_memory_facts(session))

    facts = fact_store.find_facts(CAMPAIGN)
    assert any(
        fact.predicate == "carrying" and fact.object_value == "气闸钥匙" for fact in facts
    )
    assert session._fact_ingests[-1]["consumed"] == 1
    assert session._fact_ingests[-1]["facts"] >= 1
    # The cursor moved, so the next turn starts after this event.
    assert fact_store.get_cursor(CAMPAIGN)["processed_events"] >= 1


def test_the_hook_can_be_switched_off(event_store, fact_store, monkeypatch):
    _append_key(event_store)
    monkeypatch.setenv("MEMORY_FACT_INGEST", "0")
    session = _session(event_store, fact_store)
    asyncio.run(GameSession._ingest_memory_facts(session))
    assert fact_store.find_facts(CAMPAIGN) == []
    assert session._fact_ingests == []


def test_no_fact_store_is_a_no_op(event_store):
    _append_key(event_store)
    session = _session(event_store, None)
    asyncio.run(GameSession._ingest_memory_facts(session))
    assert session._fact_ingests == []


def test_a_broken_store_never_raises(event_store):
    _append_key(event_store)

    class BrokenStore:
        def find_facts(self, *args, **kwargs):
            raise RuntimeError("memory.db is gone")

    session = SimpleNamespace(
        campaign_id=CAMPAIGN,
        _event_store=event_store,
        _memory=SimpleNamespace(fact_store=BrokenStore()),
        _narrator=SimpleNamespace(_llm=None),
        _fact_ingests=[],
    )
    asyncio.run(GameSession._ingest_memory_facts(session))
    assert session._fact_ingests == []


def test_new_facts_invalidate_the_cached_graph(event_store, fact_store, monkeypatch):
    _append_key(event_store)
    import app.services.retrieval.sqlite_graph as sqlite_graph

    calls = []
    monkeypatch.setattr(
        sqlite_graph,
        "invalidate_graph_index",
        lambda campaign_id=None: calls.append(campaign_id),
    )
    session = _session(event_store, fact_store)
    asyncio.run(GameSession._ingest_memory_facts(session))
    assert calls == [CAMPAIGN]
