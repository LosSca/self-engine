from __future__ import annotations
from app.services.retrieval.memory_retrieval import build_crystal_vector_channel, build_entity_index_from_store, crystal_docs_from_engine, fact_docs_from_store, hybrid_rank
from app.services.retrieval.sqlite_graph import SqliteGraphChannel, graph_channel_enabled
from app.services.retrieval.tokenizer import tokenize_text
import logging
from app.engines.memory_crystals import (
    MemoryCrystal,
)
from app.engines.memory_engine_support import (
    _STOP_WORDS,
    _engine_module,
    _extract_keywords,
    _retrieval_mode,
    _scoring_mode,
)


logger = logging.getLogger(__name__)


class MemoryEngineRecallMixin:
    def _score_crystal(
        self,
        crystal: MemoryCrystal,
        rank_within_tier: int,
        tier_size: int,
        query_keywords: set[str],
        active_npc_names: set[str],
        location_keywords: set[str],
        scene_entities: set[str] | None = None,
        task_keywords: set[str] | None = None,
    ) -> float:
        """Score a crystal's relevance to the current scene.

        The legacy terms - which the old algorithm used, unchanged, so a
        comparison run is possible - are:

        - Keyword overlap between query and crystal ai_content (weight 5/hit).
        - Active NPC names appearing in the crystal (weight 50/match).
        - Location keywords appearing in the crystal (weight 30/match).
        - Recency within tier: most-recent crystal of its tier gets a small
          bonus, decaying linearly toward 0 for the oldest in that tier.
        - Tier base: small constant per tier as a tiebreaker.

        With MEMORY_SCORING=hybrid (the default) five more signals are added,
        all of them from provenance the crystal already carries:

        - confidence (0..1, weight 6) - a paraphrase is worth less than a record;
        - importance (0..1, weight 12) - a one-off pivotal event must not sink;
        - related_entities matched against the scene (weight 15, at most 2);
        - an active NPC being one of the witnesses (weight 20) - stronger than
          the name merely appearing in the prose;
        - task keywords (weight 15, at most 2).

        Set MEMORY_SCORING=legacy to score exactly as before, which is what the
        baseline comparison test does.

        MEMORY tier crystals are scored only when a query exists; without one
        the caller keeps the historical "include everything" behavior.
        """
        ai = (crystal.ai_content or "").lower()
        if not ai:
            return 0.0

        score = self._TIER_BASE_SCORE.get(crystal.tier, 0.0)

        # Keyword overlap. We tokenize the crystal's ai_content the same way
        # the query is tokenized so that quoted JSON keys ("characters",
        # "events", etc.) become noise-immune via the stop list.
        if query_keywords:
            crystal_words = {token for token in tokenize_text(ai) if token not in _STOP_WORDS}
            hits = len(query_keywords & crystal_words)
            score += hits * self._KEYWORD_MATCH_SCORE

        # Active NPC presence: substring match (NPC names can be multi-word).
        if active_npc_names:
            for name in active_npc_names:
                name = name.strip().lower()
                if name and name in ai:
                    score += self._ACTIVE_NPC_BONUS

        # Location overlap.
        if location_keywords:
            for loc in location_keywords:
                loc = loc.strip().lower()
                if loc and loc in ai:
                    score += self._LOCATION_BONUS

        # Recency within tier: linearly decay from RECENCY_BONUS_MAX (newest)
        # to 0 (oldest). rank_within_tier is 0-based from oldest → newest.
        if tier_size > 1:
            recency = (rank_within_tier / (tier_size - 1)) * self._RECENCY_BONUS_MAX
        else:
            recency = self._RECENCY_BONUS_MAX
        score += recency

        if _scoring_mode() == "legacy":
            return score

        # ── provenance-aware terms (hybrid) ──────────────────────────
        score += self._CONFIDENCE_WEIGHT * max(0.0, min(1.0, float(crystal.confidence or 0.0)))
        score += self._IMPORTANCE_WEIGHT * max(0.0, min(1.0, float(crystal.importance or 0.0)))

        if scene_entities and crystal.related_entities:
            wanted = {name.strip().casefold() for name in scene_entities if name and name.strip()}
            matched = {
                name.strip().casefold()
                for name in crystal.related_entities
                if name and name.strip() and name.strip().casefold() in wanted
            }
            score += min(len(matched), self._ENTITY_MATCH_CAP) * self._ENTITY_MATCH_SCORE

        if active_npc_names:
            observers = {name.strip().casefold() for name in (crystal.witnessed_by or []) if name}
            if observers & {name.strip().casefold() for name in active_npc_names if name}:
                score += self._OBSERVER_BONUS

        if task_keywords:
            matched_task = len(
                {token for token in task_keywords if token} & {token for token in tokenize_text(ai) if token not in _STOP_WORDS}
            )
            score += min(matched_task, self._TASK_MATCH_CAP) * self._TASK_MATCH_SCORE

        return score


    def _entity_cache_for(self) -> dict:
        cache = getattr(self, "_entity_cache", None)
        if cache is None:
            cache = self._entity_cache = {}
        return cache


    def _entity_index(self, campaign_id: str):
        """Entity index for this campaign, or an empty one without a fact store."""
        cache = self._entity_cache_for()
        hit = cache.get(campaign_id)
        if hit is not None:
            return hit
        index = build_entity_index_from_store(self._facts, campaign_id)
        cache[campaign_id] = index
        return index


    def invalidate_vector_cache(self) -> None:
        """Forget cached semantic channels (after a retraction or a model change)."""
        self._vector_cache.clear()


    def invalidate_entity_cache(self, campaign_id: str | None = None) -> None:
        """Drop cached entity indexes after ingestion taught the store new names."""
        cache = getattr(self, "_entity_cache", None)
        if not cache:
            return
        if campaign_id is None:
            cache.clear()
        else:
            cache.pop(campaign_id, None)


    def _vector_channel(self, campaign_id: str, docs: list):
        """Semantic channel for these crystals, or None when embeddings are off.

        Corpus identity is the doc-id set, not the document list: crystals do
        not change between two turns of the same recency window, and the
        retrieval_embedding layer already caches per (model, corpus size).
        Any failure here means "keyword recall only", never a failed turn.
        """
        corpus = ",".join(sorted(str(getattr(doc, "doc_id", "")) for doc in docs))
        cached = self._vector_cache.get(corpus)
        if cached is not None:
            # A channel that is not usable right now (backend gone) is kept in
            # the cache as None so the next turn does not rebuild it, but the
            # caller must still see "no channel".
            return cached or None
        channel = _engine_module().build_crystal_vector_channel(docs)
        self._vector_cache[corpus] = channel
        if channel is None:
            return None
        if len(self._vector_cache) > self._VECTOR_CACHE_LIMIT:
            self._vector_cache.pop(next(iter(self._vector_cache)))
        return channel



    def _graph_channel(self, campaign_id: str):
        """The multi-hop relationship channel, or None when it cannot run.

        Built per turn on purpose: the channel holds a small cached adjacency
        map, and a None here simply means the fusion ran without relationships
        exactly as it did before this channel existed.
        """
        if not graph_channel_enabled():
            return None
        fact_store = self._facts
        if fact_store is None:
            return None
        try:
            return SqliteGraphChannel(
                fact_store,
                campaign_id,
                entity_index=self._entity_index(campaign_id),
            )
        except (ImportError, RuntimeError, ValueError, TypeError, KeyError, LookupError, OSError) as exc:
            logger.warning("graph recall unavailable for %s: %s", campaign_id, exc)
            return None


    def _hybrid_recall(
        self,
        campaign_id: str,
        crystals: list[MemoryCrystal],
        *,
        query_text: str,
        active_npc_names: set[str],
        location_keywords: set[str],
        scene_entities: set[str],
        task_keywords: set[str],
    ) -> list[MemoryCrystal] | None:
        """Fuse the retrieval channels for these crystals, or None when off.

        None (not an empty list) means "this path is disabled" - the caller
        then uses the legacy ordering, and a genuinely empty result stays
        distinguishable from a switched-off feature in the trace.
        """
        if _retrieval_mode() != "hybrid":
            return None
        if not crystals:
            return None

        docs = crystal_docs_from_engine(crystals)
        by_id = {
            doc.doc_id: crystal
            for doc, crystal in zip(docs, crystals)
        }
        # Position lookup instead of crystals.index(crystal) inside a
        # comprehension: list.index is linear and compares crystals by value,
        # so a tier of hundreds of similar summaries paid O(n^2) comparisons
        # per cached conversation turn.
        positions = {id(crystal): rank for rank, crystal in enumerate(crystals)}
        tier_size = len(crystals)

        def engine_score(crystal: MemoryCrystal, rank: int) -> float:
            try:
                return self._score_crystal(
                    crystal=crystal,
                    rank_within_tier=rank,
                    tier_size=tier_size,
                    query_keywords=_extract_keywords(query_text),
                    active_npc_names=active_npc_names,
                    location_keywords=location_keywords,
                    scene_entities=scene_entities,
                    task_keywords=task_keywords,
                )
            except (AttributeError, TypeError, ValueError, KeyError):
                logger.warning("crystal scoring failed for %s", crystal.memory_id, exc_info=True)
                return 0.0

        engine_scores = {
            doc_id: engine_score(crystal, positions.get(id(crystal), 0))
            for doc_id, crystal in by_id.items()
        }
        try:
            result = hybrid_rank(
                query_text,
                docs,
                engine_scores=engine_scores,
                facts=fact_docs_from_store(self._facts, campaign_id),
                entity_index=self._entity_index(campaign_id),
                pinned=[doc.doc_id for doc in docs if doc.always_include],
                focus=sorted(scene_entities | set(task_keywords)),
                limit=self._HYBRID_CANDIDATE_LIMIT,
                vector=self._vector_channel(campaign_id, docs),
                graph=self._graph_channel(campaign_id),
            )
        except (RuntimeError, ValueError, TypeError, KeyError, LookupError, OSError) as exc:
            # A retrieval bug must not cost the player their recap: fall back
            # to the legacy ordering and record why.
            logger.warning("hybrid recall failed for %s: %s", campaign_id, exc, exc_info=True)
            self._last_retrieval[campaign_id] = {
                "query": query_text,
                "degraded": ["hybrid"],
                "errors": [f"hybrid: {type(exc).__name__}: {exc}"],
            }
            return None

        fused = result.as_dict()
        fused["engine_scores"] = {
            doc_id: round(score, 3) for doc_id, score in engine_scores.items()
        }
        self._last_retrieval[campaign_id] = fused

        ranked = [by_id[doc_id] for doc_id in result.doc_ids() if doc_id in by_id]
        # Chronological again for the narrator, and stable when two crystals
        # share a timestamp (the reason for memory_id in the key).
        ranked.sort(
            key=lambda c: (
                c.source_start_created_at or "",
                c.source_end_created_at or "",
                c.memory_id,
            )
        )
        return ranked
