from __future__ import annotations
from app.db.event_store import EventStore, Event
from app.engines.memory_crystals import (
    MemoryCrystal,
)


class MemoryEngineCoreMixin:
    def __init__(
        self,
        event_store: EventStore,
        llm,
        graphiti_engine=None,
        fact_store=None,
        minds=None,
    ):
        self._store = event_store
        #: Optional NPC mind store (app.engines.npc_mind_engine). Only used to
        #: read back beliefs a character was told; memory works without it.
        self._minds = minds
        self._llm = llm
        self._graphiti = graphiti_engine
        #: Optional structured-fact layer (app.db.memory_fact_store). It is a
        #: derived index over the events this engine already keeps, so the
        #: engine works identically without it: facts only ever add channels.
        self._facts = fact_store
        self._crystals: dict[str, list[MemoryCrystal]] = {}
        self._crystallizing: set[str] = set()
        self._last_crystal_cursor: dict[str, str] = {}
        #: Last hybrid ranking, kept for the debug panel and for tests that
        #: assert *why* a crystal was recalled.
        self._last_retrieval: dict[str, dict] = {}
        self._vector_cache: dict[str, object] = {}


    def set_mind_store(self, minds) -> None:
        """Attach the NPC mind store so characters can be told things."""
        self._minds = minds


    @property
    def mind_store(self):
        return self._minds


    def set_fact_store(self, fact_store) -> None:
        self._facts = fact_store


    @property
    def fact_store(self):
        return self._facts


    def set_graphiti(self, graphiti_engine) -> None:
        if self._graphiti is None:
            self._graphiti = graphiti_engine


    def get_raw_context(self, campaign_id: str, limit: int = 10) -> list[Event]:
        return self._store.get_recent(campaign_id, limit=limit)


    # ── Crystal accessors ───────────────────────────────────────────

    def get_crystals(self, campaign_id: str) -> list[MemoryCrystal]:
        return self._crystals.get(campaign_id, [])
