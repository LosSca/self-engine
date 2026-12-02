"""The per-turn hook that feeds the structured fact store.

The hook runs after the narration is already streamed, so every failure mode
here has to end in a log line, never in a broken turn. It used to hang off the
retired chat session; these tests pin it to the standalone service the rules
lane now calls.
"""
import asyncio

import pytest

from app.db.event_store import EventStore, EventType
from app.db.memory_fact_store import MemoryFactStore
from app.services import fact_ingest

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


def _append_key(event_store):
    return event_store.append(
        campaign_id=CAMPAIGN,
        event_type=EventType.INVENTORY,
        payload={"action": "add", "name": "气闸钥匙"},
        narrative_time_delta=0,
        location="气闸舱",
        entities=[],
    )


def _ingest(event_store, fact_store):
    return asyncio.run(
        fact_ingest.ingest_turn_facts(
            CAMPAIGN, event_store=event_store, fact_store=fact_store
        )
    )


def test_turn_events_become_facts(event_store, fact_store):
    _append_key(event_store)
    report = _ingest(event_store, fact_store)

    facts = fact_store.find_facts(CAMPAIGN)
    assert any(
        fact.predicate == "carrying" and fact.object_value == "气闸钥匙" for fact in facts
    )
    assert report["consumed"] == 1
    assert report["facts"] >= 1
    # The cursor moved, so the next turn starts after this event.
    assert fact_store.get_cursor(CAMPAIGN)["processed_events"] >= 1


def test_the_hook_can_be_switched_off(event_store, fact_store, monkeypatch):
    _append_key(event_store)
    monkeypatch.setenv("MEMORY_FACT_INGEST", "0")
    assert _ingest(event_store, fact_store) is None
    assert fact_store.find_facts(CAMPAIGN) == []


def test_a_store_without_the_fact_tables_is_a_no_op(event_store):
    _append_key(event_store)

    class NotAFactStore:
        """Stands in for an install whose memory.db layer was never built."""

    assert _ingest(event_store, NotAFactStore()) is None


def test_a_broken_store_never_raises(event_store):
    _append_key(event_store)

    class BrokenStore:
        def find_facts(self, *args, **kwargs):
            raise RuntimeError("memory.db is gone")

        def get_cursor(self, *args, **kwargs):
            raise RuntimeError("memory.db is gone")

    assert _ingest(event_store, BrokenStore()) is None


def test_new_facts_invalidate_the_cached_graph(event_store, fact_store, monkeypatch):
    _append_key(event_store)
    import app.services.retrieval.sqlite_graph as sqlite_graph

    calls = []
    monkeypatch.setattr(
        sqlite_graph,
        "invalidate_graph_index",
        lambda campaign_id=None: calls.append(campaign_id),
    )
    _ingest(event_store, fact_store)
    assert calls == [CAMPAIGN]


def test_the_rule_lane_queues_the_fold_without_blocking(monkeypatch):
    """A committed turn schedules the fold; the request never awaits it."""
    scheduled = []
    monkeypatch.setattr(fact_ingest, "enabled", lambda: True)

    class FakeLoop:
        def create_task(self, coro):
            scheduled.append(coro)
            coro.close()

    monkeypatch.setattr(fact_ingest.asyncio, "get_running_loop", lambda: FakeLoop())
    fact_ingest.schedule_turn_ingest(CAMPAIGN)
    assert len(scheduled) == 1
