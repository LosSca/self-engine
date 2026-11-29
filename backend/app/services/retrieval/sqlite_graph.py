"""Multi-hop relationship recall over the SQLite fact store.

Graphiti and Neo4j are optional extras. The structured fact store already keeps
subject -> predicate -> object rows with narrative validity windows, so a
reader that walks those rows two hops at a time gets the relationship recall the
graph channel was designed for, without a graph database, a driver or a
container.

Two adapters expose the same walk:

* :class:`SqliteGraphEngine` speaks the async protocol `GraphRetriever` expects
  (one entity in, fact dicts out), for the knowledge path.
* :class:`SqliteGraphChannel` speaks the sync protocol `RetrievalService` and
  `hybrid_rank` expect (query text in, `RetrievedDoc` objects out), for the
  memory path that feeds the narrator.

The walk itself is deliberately boring: build a bidirectional adjacency map
from the facts a reader may believe right now, breadth-first from the names the
query mentions, and score by hop distance. No Cypher, no inference, no
guessing - an edge the store does not hold cannot be traversed.
"""
from __future__ import annotations

import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from app.models.memory import normalize_alias
from app.services.retrieval.entity_index import EntityIndex, mentioned_names
from app.services.retrieval.memory_retrieval import CHANNEL_GRAPH
from app.services.retrieval.models import RetrievedDoc

logger = logging.getLogger(__name__)

#: How long a built adjacency map may be reused. A turn writes a handful of
#: facts, so a couple of seconds keeps "place then ask" honest without
#: rebuilding a thousand rows for every retrieval call in one turn.
GRAPH_INDEX_TTL_SECONDS = 2.0

DEFAULT_MAX_HOPS = 2
DEFAULT_MIN_HOP = 2
DEFAULT_LIMIT = 12

#: Values that switch the optional channel off. Anything else (including an
#: unset variable) leaves it on, matching MEMORY_FACTS_ENABLED.
_FALSE_VALUES = frozenset({"0", "false", "no", "off", "disabled"})


def graph_channel_enabled() -> bool:
    """Whether the multi-hop channel may run at all in this process."""
    value = os.environ.get("MEMORY_GRAPH_CHANNEL", "1")
    return str(value).strip().lower() not in _FALSE_VALUES


@dataclass(frozen=True)
class GraphEdge:
    """One readable fact, flattened into the fields the walk needs."""

    fact_id: str
    subject: str
    predicate: str
    object_value: str
    importance: float = 0.0
    recorded_at: str = ""

    @property
    def text(self) -> str:
        """The claim as one prompt-ready line.

        `MemoryFact.render_line` is not used on purpose: its "only X knows"
        and validity-window suffixes are provenance, and here the text is also
        the signal a token-overlap score reads.
        """
        return f"{self.subject} {self.predicate} {self.object_value}"


@dataclass(frozen=True)
class GraphHit:
    """One edge reached from the query's entities, with its hop distance."""

    edge: GraphEdge
    hop: int
    score: float


@dataclass
class FactGraphIndex:
    """Bidirectional adjacency built from the facts a reader may believe now."""

    campaign_id: str
    #: normalized name -> the name as written
    nodes: Dict[str, str] = field(default_factory=dict)
    edges: Dict[str, GraphEdge] = field(default_factory=dict)
    #: name -> (neighbour or None for a literal object, edge)
    adjacency: Dict[str, List[Tuple[Optional[str], GraphEdge]]] = field(default_factory=dict)

    def resolve(self, name: str) -> Optional[str]:
        key = normalize_alias(name)
        return self.nodes.get(key) if key else None

    def search(
        self,
        names: Iterable[str],
        *,
        max_hops: int = DEFAULT_MAX_HOPS,
        min_hop: int = 1,
        limit: int = DEFAULT_LIMIT,
    ) -> List[GraphHit]:
        """Edges reachable from `names` within `max_hops`, best first."""
        starts: List[str] = []
        for name in names or ():
            resolved = self.resolve(str(name or ""))
            if resolved and resolved not in starts:
                starts.append(resolved)
        if not starts:
            return []

        # fact id -> the smallest hop count at which it was reached. A fact is
        # reported once even when two paths reach it, because the same claim
        # twice only makes the prompt longer.
        best: Dict[str, int] = {}
        visited: Dict[str, int] = {start: 0 for start in starts}
        frontier = list(starts)
        for hop in range(1, max(0, int(max_hops)) + 1):
            next_frontier: List[str] = []
            for node in frontier:
                for neighbour, edge in self.adjacency.get(node, ()):  # local adjacency
                    best.setdefault(edge.fact_id, hop)
                    if neighbour is None:
                        continue
                    previous = visited.get(neighbour)
                    if previous is not None and previous <= hop:
                        continue
                    visited[neighbour] = hop
                    next_frontier.append(neighbour)
            frontier = next_frontier
            if not frontier:
                break

        hits = [
            GraphHit(edge=self.edges[fact_id], hop=hop, score=0.0)
            for fact_id, hop in best.items()
            if hop >= int(min_hop)
        ]
        hits.sort(key=lambda hit: (hit.hop, -hit.edge.importance, _recency_key(hit.edge.recorded_at)))
        ordered: List[GraphHit] = []
        for position, hit in enumerate(hits):
            score = (2.0 / hit.hop) + (0.5 * hit.edge.importance) - (0.001 * position)
            ordered.append(GraphHit(edge=hit.edge, hop=hit.hop, score=score))
        return ordered[: max(1, int(limit))]


def _recency_key(value: str) -> float:
    """Sort helper: newest timestamp first, unparseable stamps last but stable."""
    text = str(value or "").strip().replace("Z", "+00:00")
    if not text:
        return 0.0
    try:
        return -datetime.fromisoformat(text).timestamp()
    except (TypeError, ValueError):
        return 0.0


def _fact_id(fact, subject: str, object_value: str) -> str:
    stored = str(getattr(fact, "id", "") or "").strip()
    if stored:
        return stored
    return f"{subject}|{getattr(fact, 'predicate', '')}|{object_value}"


def build_fact_graph(
    fact_store,
    campaign_id: str,
    *,
    fact_limit: int = 2000,
    entity_limit: int = 1000,
) -> FactGraphIndex:
    """Build the adjacency map for one campaign from live facts.

    Only facts the reader may see right now (`find_facts` defaults to
    LIVE_STATUSES) enter the map: a retracted claim must not bridge two hops.
    """
    index = FactGraphIndex(campaign_id=campaign_id)
    if fact_store is None:
        return index
    facts = list(fact_store.find_facts(campaign_id, limit=fact_limit) or ())
    entities: Sequence = ()
    try:
        entities = list(fact_store.list_entities(campaign_id, limit=entity_limit) or ())
    except (AttributeError, RuntimeError, ValueError, TypeError, KeyError, LookupError, OSError):
        logger.debug("entity list unavailable for %s; walking subjects only", campaign_id)

    for entity in entities:
        canonical = str(getattr(entity, "canonical_name", "") or "").strip()
        if not canonical:
            continue
        index.nodes.setdefault(normalize_alias(canonical), canonical)
        for alias in getattr(entity, "aliases", None) or ():
            key = normalize_alias(alias)
            if key:
                index.nodes.setdefault(key, canonical)

    # A fact whose subject is not a registered entity still has to be walkable,
    # otherwise the first scene after a fresh install has no starting points.
    for fact in facts:
        subject = str(getattr(fact, "subject_id", "") or "").strip()
        if subject:
            index.nodes.setdefault(normalize_alias(subject), subject)

    for fact in facts:
        subject = index.resolve(str(getattr(fact, "subject_id", "") or "")) or str(
            getattr(fact, "subject_id", "") or ""
        ).strip()
        object_value = str(getattr(fact, "object_value", "") or "").strip()
        if not subject or not object_value:
            continue
        edge = GraphEdge(
            fact_id=_fact_id(fact, subject, object_value),
            subject=subject,
            predicate=str(getattr(fact, "predicate", "") or "").strip(),
            object_value=object_value,
            importance=float(getattr(fact, "importance", 0.0) or 0.0),
            recorded_at=str(
                getattr(fact, "recorded_at", "") or getattr(fact, "created_at", "") or ""
            ),
        )
        target = index.resolve(object_value)
        index.edges[edge.fact_id] = edge
        index.adjacency.setdefault(subject, []).append((target, edge))
        # The reverse entry is what makes "who is Mira's brother?" work. A
        # literal object ("carrying keycard") has no node to walk back from.
        if target is not None and target != subject:
            index.adjacency.setdefault(target, []).append((subject, edge))
    return index


_CACHE: Dict[str, Tuple[float, FactGraphIndex]] = {}
_CACHE_LOCK = threading.Lock()


def _cache_key(fact_store, campaign_id: str) -> str:
    return f"{id(fact_store)}:{campaign_id}"


def get_fact_graph(fact_store, campaign_id: str) -> FactGraphIndex:
    """The cached adjacency map for `campaign_id`, rebuilt when stale."""
    key = _cache_key(fact_store, campaign_id)
    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
    if cached is not None and now - cached[0] <= GRAPH_INDEX_TTL_SECONDS:
        return cached[1]

    index = build_fact_graph(fact_store, campaign_id)
    with _CACHE_LOCK:
        _CACHE[key] = (time.monotonic(), index)
        if len(_CACHE) > 64:
            stale = sorted(_CACHE.items(), key=lambda item: item[1][0])[:16]
            for stale_key, _entry in stale:
                _CACHE.pop(stale_key, None)
    return index


def invalidate_graph_index(campaign_id: Optional[str] = None) -> None:
    """Drop the cached map after an ingestion run wrote new facts."""
    with _CACHE_LOCK:
        if campaign_id is None:
            _CACHE.clear()
            return
        suffix = f":{campaign_id}"
        for key in [cached_key for cached_key in _CACHE if cached_key.endswith(suffix)]:
            _CACHE.pop(key, None)


_latin_pattern_cache: Dict[str, re.Pattern] = {}


def _latin_pattern(key: str) -> re.Pattern:
    pattern = _latin_pattern_cache.get(key)
    if pattern is None:
        pattern = re.compile(rf"(?<![0-9a-z]){re.escape(key)}(?![0-9a-z])")
        if len(_latin_pattern_cache) > 256:
            _latin_pattern_cache.clear()
        _latin_pattern_cache[key] = pattern
    return pattern


class SqliteGraphChannel:
    """Sync graph channel for `hybrid_rank` and `RetrievalService`."""

    def __init__(
        self,
        fact_store,
        campaign_id: str,
        *,
        entity_index: Optional[EntityIndex] = None,
        max_hops: int = DEFAULT_MAX_HOPS,
        min_hop: int = DEFAULT_MIN_HOP,
        limit: int = DEFAULT_LIMIT,
    ):
        self._facts = fact_store
        self._campaign_id = str(campaign_id or "")
        self._entity_index = entity_index
        self._max_hops = max(1, int(max_hops))
        self._min_hop = max(1, int(min_hop))
        self._limit = max(1, int(limit))

    def search(self, query_text: str = "") -> List[RetrievedDoc]:
        if not graph_channel_enabled() or self._facts is None or not self._campaign_id:
            return []
        text = str(query_text or "").strip()
        if not text:
            return []
        index = get_fact_graph(self._facts, self._campaign_id)
        if not index.nodes:
            return []
        names = self._mentions(text, index)
        if not names:
            return []
        hits = index.search(
            names,
            max_hops=self._max_hops,
            min_hop=self._min_hop,
            limit=self._limit,
        )
        return [
            RetrievedDoc(
                doc_id=f"graph:{hit.edge.fact_id}",
                score=hit.score,
                channel=CHANNEL_GRAPH,
                text=hit.edge.text,
                metadata={
                    "hop": hit.hop,
                    "fact_id": hit.edge.fact_id,
                    "subject": hit.edge.subject,
                    "predicate": hit.edge.predicate,
                    "object": hit.edge.object_value,
                    "importance": hit.edge.importance,
                },
                provenance=f"graph:{hit.hop}hop",
            )
            for hit in hits
        ]

    def _mentions(self, text: str, index: FactGraphIndex) -> List[str]:
        names: List[str] = []
        if self._entity_index is not None:
            try:
                names.extend(mentioned_names(text, self._entity_index))
            except (RuntimeError, ValueError, TypeError, KeyError, LookupError) as exc:
                logger.debug("entity resolution failed for a graph query: %s", exc)
        for name in self._scan_nodes(text, index):
            if name not in names:
                names.append(name)
        return names

    @staticmethod
    def _scan_nodes(text: str, index: FactGraphIndex) -> List[str]:
        """Names written in the query, longest first, when resolution missed them."""
        haystack = normalize_alias(text)
        found: List[str] = []
        for key, name in sorted(index.nodes.items(), key=lambda item: -len(item[0])):
            if len(key) < 2 or name in found:
                continue
            if key.isascii():
                if _latin_pattern(key).search(haystack):
                    found.append(name)
            elif key in haystack:
                found.append(name)
            if len(found) >= 8:
                break
        return found


class SqliteGraphEngine:
    """Async graph engine for `GraphRetriever` (the knowledge path).

    Graphiti returns edges with wall-clock validity windows and relies on
    `filter_valid` to hide expired ones. Narrative timestamps are not wall
    clock, so this engine reports no window at all and lets the store's
    status filter decide what is current - the same rule the memory path uses.
    """

    def __init__(self, fact_store):
        self._facts = fact_store

    async def search(self, campaign_id: str, entity: str, limit: int = 8) -> List[Dict[str, object]]:
        if not graph_channel_enabled() or self._facts is None or not str(entity or "").strip():
            return []
        try:
            index = get_fact_graph(self._facts, campaign_id)
            hits = index.search(
                [entity],
                max_hops=DEFAULT_MAX_HOPS,
                min_hop=1,
                limit=max(1, int(limit)),
            )
        except (AttributeError, RuntimeError, ValueError, TypeError, KeyError, LookupError, OSError) as exc:
            logger.warning("sqlite graph search failed for %s: %s", campaign_id, exc)
            return []
        return [
            {
                "fact": hit.edge.text,
                "valid_at": None,
                "invalid_at": None,
                "fact_id": hit.edge.fact_id,
                "hop": hit.hop,
            }
            for hit in hits
        ]
