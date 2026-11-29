"""Multi-hop recall over the SQLite fact store (no Neo4j).

Each test pins one property the walk has to keep:

* two hops reach the sister of the person who rescued me;
* the reverse direction works, because the same fact is an edge both ways;
* a literal object ("carrying keycard") is a dead end, not a hub;
* a retracted fact does not bridge two otherwise unrelated entities;
* one hop is left to the flat fact channel, so fusion never counts it twice;
* the two adapters speak the protocols their callers already expect.
"""
import asyncio

import pytest

from app.db.memory_fact_store import MemoryFactStore
from app.models.memory import FactStatus, MemoryEntity, MemoryFact
from app.services.retrieval.entity_index import build_entity_index
from app.services.retrieval.sqlite_graph import (
    SqliteGraphChannel,
    SqliteGraphEngine,
    build_fact_graph,
    get_fact_graph,
    invalidate_graph_index,
)

CAMPAIGN = "campaign-multihop"


@pytest.fixture
def store(tmp_path):
    invalidate_graph_index()
    fact_store = MemoryFactStore(str(tmp_path / "memory.db"))
    yield fact_store
    fact_store.close()
    invalidate_graph_index()


def _entity(store, name, aliases=(), campaign=CAMPAIGN):
    store.upsert_entity(
        MemoryEntity(
            campaign_id=campaign,
            canonical_name=name,
            entity_type="person",
            aliases=list(aliases),
        )
    )


def _fact(store, subject, predicate, obj, *, importance=0.5, status=FactStatus.VERIFIED, campaign=CAMPAIGN):
    fact, _created = store.add_fact(
        MemoryFact(
            campaign_id=campaign,
            subject_id=subject,
            predicate=predicate,
            object_value=obj,
            status=status,
            importance=importance,
            confidence=1.0,
        )
    )
    return fact


@pytest.fixture
def chain(store):
    for name, aliases in (("凯", ["Kai"]), ("艾琳", ["Eileen"]), ("米拉", ["Mira"])):
        _entity(store, name, aliases)
    _fact(store, "凯", "rescued_by", "艾琳", importance=0.6)
    _fact(store, "艾琳", "sister_of", "米拉", importance=0.8)
    _fact(store, "米拉", "located_in", "医务室", importance=0.4)
    return store


def _texts(hits):
    return [hit.edge.text for hit in hits]


def test_two_hop_walk_reaches_the_sister(chain):
    hits = build_fact_graph(chain, CAMPAIGN).search(["凯"], max_hops=2, min_hop=2)
    assert "艾琳 sister_of 米拉" in _texts(hits)
    assert all(hit.hop == 2 for hit in hits)


def test_the_same_fact_walks_backwards(chain):
    hits = build_fact_graph(chain, CAMPAIGN).search(["米拉"], max_hops=2, min_hop=2)
    assert "凯 rescued_by 艾琳" in _texts(hits)


def test_an_alias_is_a_starting_point(chain):
    hits = build_fact_graph(chain, CAMPAIGN).search(["Kai"], max_hops=1)
    assert "凯 rescued_by 艾琳" in _texts(hits)


def test_a_literal_object_is_a_dead_end(chain):
    index = build_fact_graph(chain, CAMPAIGN)
    assert "米拉 located_in 医务室" in _texts(index.search(["米拉"], max_hops=1))
    # 医务室 is a value, not an entity, so nothing may walk out of it.
    assert index.search(["医务室"], max_hops=2) == []


def test_a_retracted_fact_does_not_bridge_two_hops(store):
    campaign = "campaign-retracted"
    for name in ("A", "B", "C"):
        _entity(store, name, campaign=campaign)
    _fact(store, "A", "linked", "B", status=FactStatus.REJECTED, campaign=campaign)
    _fact(store, "B", "linked", "C", campaign=campaign)
    assert build_fact_graph(store, campaign).search(["A"], max_hops=2) == []


def test_channel_reports_second_hop_docs(chain):
    index = build_entity_index(chain.list_entities(CAMPAIGN))
    channel = SqliteGraphChannel(chain, CAMPAIGN, entity_index=index, min_hop=2, limit=5)
    docs = channel.search("Kai 救了我，她妹妹呢？")
    assert docs
    assert all(doc.channel == "graph" for doc in docs)
    assert all(doc.metadata["hop"] == 2 for doc in docs)
    assert any("sister_of" in doc.text for doc in docs)
    # The direct edge is the flat fact channel's job; counting it here too
    # would inflate it in RRF.
    assert all("rescued_by" not in doc.text for doc in docs)


def test_engine_speaks_the_graph_retriever_protocol(chain):
    facts = asyncio.run(SqliteGraphEngine(chain).search(CAMPAIGN, "Kai", limit=5))
    assert facts
    assert {"fact", "valid_at", "invalid_at"} <= set(facts[0])
    assert facts[0]["valid_at"] is None
    assert any("rescued_by" in fact["fact"] for fact in facts)


def test_the_cache_rebuilds_after_invalidation(store):
    first = get_fact_graph(store, CAMPAIGN)
    assert get_fact_graph(store, CAMPAIGN) is first
    _fact(store, "米拉", "friend_of", "凯")
    invalidate_graph_index(CAMPAIGN)
    second = get_fact_graph(store, CAMPAIGN)
    assert second is not first
    assert "米拉 friend_of 凯" in _texts(second.search(["米拉"], max_hops=1))


def test_the_channel_can_be_switched_off(chain, monkeypatch):
    monkeypatch.setenv("MEMORY_GRAPH_CHANNEL", "0")
    index = build_entity_index(chain.list_entities(CAMPAIGN))
    assert SqliteGraphChannel(chain, CAMPAIGN, entity_index=index).search("Kai") == []
    assert asyncio.run(SqliteGraphEngine(chain).search(CAMPAIGN, "Kai")) == []


def test_missing_store_is_quietly_empty():
    assert build_fact_graph(None, CAMPAIGN).search(["Kai"]) == []
    assert SqliteGraphChannel(None, CAMPAIGN).search("Kai") == []
