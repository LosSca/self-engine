"""Fold committed turns into the structured fact store.

This is the per-turn hook the retired chat lane used to run from inside its
session object. It lives on its own now because the hook has nothing to do with
who narrated the turn: every lane commits events into the same store, and the
fact layer is a derived index over those events.

The hook runs after the narration has already been streamed, so every failure
mode here has to end in a log line, never in a broken turn. Deterministic
extraction is the default: no model call, no network.
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Optional

logger = logging.getLogger(__name__)

_BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

#: Values that switch the derived index off without touching the game rules.
_OFF_VALUES = frozenset({"0", "false", "no", "off"})
_ON_VALUES = frozenset({"1", "true", "yes", "on"})


def enabled() -> bool:
    """Whether the per-turn fact fold is switched on (it is, by default)."""
    return os.environ.get("MEMORY_FACT_INGEST", "1").strip().lower() not in _OFF_VALUES


def facts_layer_enabled() -> bool:
    """Whether the structured fact layer exists at all (default: yes)."""
    return os.environ.get("MEMORY_FACTS_ENABLED", "1").strip().lower() not in _OFF_VALUES


def llm_extraction_enabled() -> bool:
    """Whether extraction may ask a model; off by default (deterministic only)."""
    return os.environ.get("MEMORY_FACT_LLM_EXTRACT", "0").strip().lower() in _ON_VALUES


def _event_db_path() -> str:
    return os.environ.get("EVENT_DB_PATH", os.path.join(_BACKEND_DIR, "events.db"))


async def ingest_turn_facts(
    campaign_id: str,
    *,
    event_store: Any = None,
    fact_store: Any = None,
    llm: Any = None,
) -> Optional[dict[str, int]]:
    """Fold this campaign's unprocessed events into the fact store.

    Returns the report (consumed events, facts written, extractor errors), or
    None when the hook is off, there is no fact store, or the pipeline failed.
    Stores supplied by the caller are left open; stores opened here are closed.
    """
    if not enabled():
        return None
    if fact_store is None and not facts_layer_enabled():
        return None

    from app.db.event_store import EventStore
    from app.db.memory_fact_store import MemoryFactStore, default_db_path
    from app.services.memory_ingestion import build_pipeline

    owns_event = event_store is None
    owns_fact = fact_store is None
    try:
        if owns_event:
            event_store = EventStore(_event_db_path())
        if owns_fact:
            fact_store = MemoryFactStore(default_db_path())
        if not hasattr(fact_store, "find_facts"):
            # The fact layer is optional: an install that never migrated
            # memory.db keeps playing, it just has no derived index.
            return None
        extractor_llm = llm if llm is not None else (
            _default_llm() if llm_extraction_enabled() else None
        )
        report = await build_pipeline(event_store, fact_store, llm=extractor_llm).ingest(campaign_id)
    except Exception:  # noqa: BLE001 - a derived index, never a lost turn
        logger.warning(
            "Structured fact ingestion failed for %s", campaign_id, exc_info=True
        )
        return None
    finally:
        if owns_fact and fact_store is not None:
            try:
                fact_store.close()
            except Exception:  # noqa: BLE001 - closing must not raise
                logger.debug("could not close the fact store", exc_info=True)
        if owns_event and event_store is not None:
            try:
                event_store.close()
            except Exception:  # noqa: BLE001 - closing must not raise
                logger.debug("could not close the event store", exc_info=True)

    summary = {
        "consumed": report.consumed_events,
        "facts": len(report.fact_ids),
        "errors": len(report.extractor_errors),
    }
    if report.fact_ids:
        _invalidate_graph(campaign_id)
    return summary


def _default_llm() -> Any:
    """The default router, or None when no model is configured."""
    try:
        from app.engines.llm_router import LLMConfig, LLMRouter

        return LLMRouter(LLMConfig())
    except Exception:  # noqa: BLE001 - extraction degrades to deterministic
        logger.info("fact extraction runs without a model", exc_info=True)
        return None


def _invalidate_graph(campaign_id: str) -> None:
    """New facts make the cached adjacency stale; a failure is not fatal."""
    try:
        from app.services.retrieval.sqlite_graph import invalidate_graph_index
    except ImportError:  # pragma: no cover - import-time only
        return
    try:
        invalidate_graph_index(campaign_id)
    except Exception:  # noqa: BLE001 - the cache is an optimisation
        logger.debug("could not invalidate the graph cache", exc_info=True)


def schedule_turn_ingest(campaign_id: str) -> None:
    """Queue the fold for after this turn's response; never block or raise.

    Called by the write routes once a turn is committed. When the switch is off
    or no loop is running (a sync caller, a shutdown) it does nothing.
    """
    if not enabled():
        return

    async def _run() -> None:
        await ingest_turn_facts(campaign_id)

    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:  # no loop: nothing to schedule on
        return
    try:
        loop.create_task(_run())
    except RuntimeError:  # loop closed mid-request
        logger.debug("could not schedule fact ingestion", exc_info=True)
