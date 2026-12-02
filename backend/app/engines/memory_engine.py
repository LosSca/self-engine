"""分层记忆：晶体金字塔、召回排序与 NPC 视角。

实现按职责拆在 memory_engine_*.py；本模块保留 MemoryEngine 组合、类常量，
并 re-export 原有 CrystalTier / MemoryCrystal / 助手，外部导入路径不变。
"""
from __future__ import annotations

from app.db.event_store import EventStore, Event, EventType
from app.engines.memory_crystals import (  # noqa: F401  (re-exported)
    TIER_CONFIDENCE,
    _CRYSTAL_INTEGRITY_RULES,
    _CRYSTAL_PROMPTS,
    _CRYSTAL_SCHEMA_DOC,
    CrystalTier,
    MemoryCrystal,
    _common_witnesses,
    _display_witnesses,
    _evidence_type_for_sources,
    _matched_witnesses,
    _normalized_witnesses,
    _related_entities,
    derive_memory_id,
    stamp_provenance,
)
from app.services.retrieval.memory_retrieval import (  # noqa: F401  (re-exported for tests)
    build_crystal_vector_channel,
    build_entity_index_from_store,
    crystal_docs_from_engine,
    fact_docs_from_store,
    hybrid_rank,
)
from app.engines.memory_engine_support import (  # noqa: F401  (re-exported)
    _STOP_WORDS,
    _extract_keywords,
    _rag_crystals_enabled,
    _retrieval_mode,
    _scoring_mode,
    estimate_tokens_for_crystal,
)

from app.engines.memory_engine_core import MemoryEngineCoreMixin
from app.engines.memory_engine_store import MemoryEngineStoreMixin
from app.engines.memory_engine_crystallize import MemoryEngineCrystallizeMixin
from app.engines.memory_engine_recall import MemoryEngineRecallMixin
from app.engines.memory_engine_context import MemoryEngineContextMixin
from app.engines.memory_engine_audience import MemoryEngineAudienceMixin
from app.engines.memory_engine_perspective import MemoryEnginePerspectiveMixin


class MemoryEngine(MemoryEngineCoreMixin, MemoryEngineStoreMixin, MemoryEngineCrystallizeMixin, MemoryEngineRecallMixin, MemoryEngineContextMixin, MemoryEngineAudienceMixin, MemoryEnginePerspectiveMixin):
    AUTO_CRYSTALLIZE_THRESHOLD = 4  # events before creating a SHORT crystal
    MAX_CRYSTALLIZE_EVENTS = 200
    NPC_RAW_EVENT_LIMIT = 20
    AUDIENCE_POLICY = "source-intersection-v1"
    CONSOLIDATION_COUNT = 4  # N crystals of tier X → 1 crystal of tier X+1
    CRYSTALLIZE_EVENT_TYPES = (
        EventType.PLAYER_ACTION,
        EventType.NARRATOR_RESPONSE,
        EventType.WORLD_TICK,
        EventType.COMBAT_RESULT,
        EventType.TIMESKIP,
    )

    # ── LLM compression ────────────────────────────────────────────

    # Soft character limits per tier for ai_content. With structured-JSON
    # crystals on a 1M-context provider these are headroom guardrails, not
    # hard cuts — exceeding them logs a warning but the full JSON is kept,
    # because mid-cutting JSON corrupts the parse downstream.
    _AI_CHAR_LIMITS = {
        CrystalTier.SHORT: 2_000,
        CrystalTier.MEDIUM: 5_000,
        CrystalTier.LONG: 10_000,
        CrystalTier.MEMORY: 20_000,
    }

    # ── Crystal scoring (RAG) ──────────────────────────────────────
    # Bonus weights mirror the story-card RAG in game_session so that
    # both retrieval layers rank facts the same way.
    _ACTIVE_NPC_BONUS = 50      # crystal mentions an NPC currently in scene
    _LOCATION_BONUS = 30        # crystal mentions current location
    _KEYWORD_MATCH_SCORE = 5    # per query-keyword hit in ai_content
    _RECENCY_BONUS_MAX = 10     # newest unconsumed crystal of its tier gets this

    # Tier base scores: higher tier means broader (and usually older) context,
    # so without query signal we still bias toward recent/specific tiers but
    # never let a tier dominate purely by being old. These are tiebreakers.
    _TIER_BASE_SCORE = {
        CrystalTier.SHORT: 4.0,
        CrystalTier.MEDIUM: 3.0,
        CrystalTier.LONG: 2.0,
    }

    #: Hybrid scoring: how much the provenance signals move the rank. They are
    #: deliberately smaller than the "this NPC is in the scene" bonus (50) so a
    #: well-provenanced memory cannot outrank a scene-critical one, and larger
    #: than a single keyword hit so an important one-off event survives a query
    #: that happens to share more words with a trivial memory.
    _CONFIDENCE_WEIGHT = 6.0
    _IMPORTANCE_WEIGHT = 12.0
    _ENTITY_MATCH_SCORE = 15.0
    _ENTITY_MATCH_CAP = 2
    _TASK_MATCH_SCORE = 15.0
    _TASK_MATCH_CAP = 2
    _OBSERVER_BONUS = 20.0

    # ── Hybrid recall (P2) ──────────────────────────────────────────

    #: How many candidates the fused ranking may return per tier. The token
    #: budget still decides what reaches the prompt; this only bounds the work.
    _HYBRID_CANDIDATE_LIMIT = 40
    _VECTOR_CACHE_LIMIT = 8

    # ── Context window budget ──────────────────────────────────────
    # Allocate ~10% of provider context window to crystal recall (separate
    # from story cards' 15%). Floor / ceiling keep behavior sane on small
    # providers and prevent runaway on 1M-token windows.
    _CRYSTALS_CONTEXT_FRACTION = 0.10
    _CRYSTALS_MIN_BUDGET_TOKENS = 4_000
    _CRYSTALS_MAX_BUDGET_TOKENS = 100_000
