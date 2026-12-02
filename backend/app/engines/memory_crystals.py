"""The crystal data model: tiers, provenance stamps and their prompt text.

Kept apart from the engine so both the memory window and the debug panels can
talk about crystals without pulling in retrieval.
"""
from __future__ import annotations
import hashlib
import json
import logging
import os
import re
from dataclasses import dataclass, field
from enum import Enum
from types import SimpleNamespace

from app.db.event_store import EventStore, Event, EventType
from app.engines.memory_consolidation import (
    consolidation_mode,
    select_merge_batch,
    theme_keywords,
)
from app.models.memory import EvidenceType, evidence_type_of_event, trust_of
from app.services.memory_perspective import (
    BELIEVES,
    Claim,
    NpcPerspective,
    build_perspective,
    facts_for_prompt,
    filter_facts_for_observer,
)
from app.services.retrieval.memory_retrieval import (
    build_crystal_vector_channel,
    build_entity_index_from_store,
    crystal_docs_from_engine,
    fact_docs_from_store,
    hybrid_rank,
)
from app.services.retrieval.query_builder import build_graph_query, build_memory_query
from app.services.retrieval.sqlite_graph import SqliteGraphChannel, graph_channel_enabled
from app.services.retrieval.tokenizer import tokenize_text
from app.utils.json_parsing import parse_json_dict


class CrystalTier(str, Enum):
    SHORT = "SHORT"     # ~4 actions → ultra-compressed recap
    MEDIUM = "MEDIUM"   # 4 SHORTs → consolidated summary
    LONG = "LONG"       # 4 MEDIUMs → high-level arc summary
    MEMORY = "MEMORY"   # 4 LONGs → permanent world facts

    @property
    def consolidation_count(self) -> int:
        """How many of the previous tier are needed to trigger this tier."""
        return 4

    @property
    def previous_tier(self) -> CrystalTier | None:
        _prev = {
            CrystalTier.MEDIUM: CrystalTier.SHORT,
            CrystalTier.LONG: CrystalTier.MEDIUM,
            CrystalTier.MEMORY: CrystalTier.LONG,
        }
        return _prev.get(self)

    @property
    def next_tier(self) -> CrystalTier | None:
        _next = {
            CrystalTier.SHORT: CrystalTier.MEDIUM,
            CrystalTier.MEDIUM: CrystalTier.LONG,
            CrystalTier.LONG: CrystalTier.MEMORY,
        }
        return _next.get(self)


@dataclass
class MemoryCrystal:
    campaign_id: str
    tier: CrystalTier
    content: str           # Player-facing executive summary
    ai_content: str        # Ultra-compressed memory for LLM context
    event_count: int
    consumed: bool = False  # True when consolidated into a higher tier
    source_start_created_at: str | None = None
    source_end_created_at: str | None = None
    # Every source must be witnessed; an empty audience is narrator/player-only.
    witnessed_by: list[str] = field(default_factory=list)
    audience_resolved: bool = field(default=False, repr=False, compare=False)
    # ── provenance (why this memory exists and how far to trust it) ──
    #: Stable id derived from the sources, so a rebuilt crystal keeps its id.
    memory_id: str = ""
    #: Where the content came from: "events" (crystallised), "consolidation"
    #: (merged from lower tiers) or "" for crystals that predate this field.
    source: str = ""
    #: Who the memory belongs to: "player" for the shared record, or an NPC
    #: name for a record only that character witnessed.
    observer: str = "player"
    #: 0..1 confidence in the content. Consolidated tiers are less certain
    #: about wording, never about whose memory it is.
    confidence: float = 1.0
    #: 0..1 salience, from the scorer's rank when available.
    importance: float = 0.0
    #: "player" (shared) or "npc" (witnessed-only).
    visibility: str = "player"
    #: Proper names the content mentions, for scene-scoped retrieval.
    related_entities: list[str] = field(default_factory=list)
    #: "candidate" until the tier is settled, "committed" afterwards.
    status: str = "committed"
    #: What kind of authority this memory carries (see
    #: app.models.memory.EvidenceType). A crystal built only from committed
    #: actions is a record of what happened; one built from narration is prose
    #: *about* a record, and the weakest source governs the whole.
    evidence_type: str = ""
    #: Callers that must never lose this memory (authored canon, a pinned
    #: commitment) set this; retrieval keeps it before scoring.
    always_include: bool = False
    #: Witness names as written, before case folding. `witnessed_by` is
    #: normalised for comparison, so the display label needs its own copy.
    witnessed_names: list[str] = field(default_factory=list, repr=False, compare=False)
    #: The plot thread this crystal belongs to (an entity or place name), or ""
    #: for a crystal that predates theme-driven consolidation.
    theme_key: str = ""
    #: Words shared by the crystals a merge replaced. Kept because a paraphrase
    #: can drop a proper name the original prose carried.
    theme_keywords: list[str] = field(default_factory=list)
    #: memory_ids of the crystals this one replaced. A merge is always traceable
    #: back to the summaries it paraphrases, and from those to raw events.
    source_memory_ids: list[str] = field(default_factory=list)

    def provenance_label(self) -> str:
        """Short "(source; whose; trust)" label, or "" for legacy crystals."""
        if not self.source and not self.witnessed_by:
            return ""
        if self.witnessed_by:
            names = list(self.witnessed_names or self.witnessed_by)[:3]
            whose = "witnessed by " + ", ".join(names)
        elif self.observer == "player":
            whose = "player account"
        else:
            whose = f"observed by {self.observer}"
        if self.confidence < 0.5:
            trust = "uncertain - a lead, not a fact"
        elif self.confidence < 0.85:
            trust = "paraphrased"
        else:
            trust = "verbatim record"
        return f"({self.source or 'record'}; {whose}; {trust})"

    @property
    def memory_type(self) -> str:
        """The five-way classification this tier maps onto.

        SHORT/MEDIUM/LONG are all episodic - they differ in compression, not in
        kind. MEMORY is the permanent knowledge tier, which is semantic.
        """
        name = self.tier.value if isinstance(self.tier, CrystalTier) else str(self.tier)
        return "semantic" if name == CrystalTier.MEMORY.value else "episodic"


def _normalized_witnesses(names) -> set[str]:
    if not isinstance(names, (list, tuple, set)):
        return set()
    return {name.strip().casefold() for name in names if isinstance(name, str) and name.strip()}


def _common_witnesses(sources) -> list[str]:
    audiences = [_normalized_witnesses(source.witnessed_by) for source in sources]
    return sorted(set.intersection(*audiences)) if audiences else []


def _display_witnesses(sources, normalized: list[str]) -> list[str]:
    """Spell the shared audience the way its witnesses were first written."""
    wanted = set(normalized)
    names: list[str] = []
    for source in sources or ():
        for name in getattr(source, "witnessed_by", None) or ():
            if not isinstance(name, str):
                continue
            cleaned = name.strip()
            if cleaned and cleaned.casefold() in wanted and cleaned not in names:
                names.append(cleaned)
    return names


def _matched_witnesses(sources) -> list[str]:
    """Witnesses as written, when every source agrees on at least one."""
    shared = _common_witnesses(sources)
    return _display_witnesses(sources, shared) if shared else []


#: Confidence per tier. Consolidation paraphrases more aggressively the
#: higher it goes, so a merged memory is worth less as literal wording —
#: never less as a record of who witnessed it.
TIER_CONFIDENCE = {
    "SHORT": 1.0,
    "MEDIUM": 0.9,
    "LONG": 0.8,
    "MEMORY": 0.7,
}


def derive_memory_id(campaign_id: str, tier: str, source_start: str | None, source_end: str | None) -> str:
    """Idempotent crystal id: the same span in the same campaign is one memory."""
    raw = "|".join([campaign_id or "", tier or "", source_start or "", source_end or ""])
    return "mem_" + hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _related_entities(sources) -> list[str]:
    """Proper names the source events mention, most frequent first."""
    counts: dict[str, int] = {}
    for source in sources or ():
        for name in getattr(source, "entities", None) or ():
            if not isinstance(name, str) or not name.strip():
                continue
            counts[name.strip()] = counts.get(name.strip(), 0) + 1
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0].casefold()))
    return [name for name, _ in ordered[:12]]


def _evidence_type_for_sources(sources) -> str:
    """The evidence kind a memory carries, as its weakest source.

    A crystal is prose written by a model, but the *claim* it records came from
    specific events. If every source is a settled event the memory speaks with
    the authority of the engine; one narration source is enough to demote the
    whole memory to prose, because a reader cannot tell which clause came from
    where. Taking the minimum matches how the rest of this module treats
    provenance: a merge inherits the lowest confidence, and audiences intersect
    rather than union.
    """
    weakest = EvidenceType.ENGINE_STATE.value
    weakest_trust = 2.0
    seen = False
    for source in sources or ():
        raw = getattr(source, "evidence_type", "") or ""
        if raw:
            kind = str(raw)
        elif hasattr(source, "event_type"):
            kind = evidence_type_of_event(getattr(source, "event_type")).value
        elif getattr(source, "tier", None) is not None:
            # A lower-tier crystal that predates this field: it was written by
            # a model from a model's paraphrase, so treat it as prose.
            kind = EvidenceType.LLM_NARRATIVE.value
        else:
            continue
        seen = True
        trust = trust_of(kind)
        if trust < weakest_trust:
            weakest, weakest_trust = kind, trust
    return weakest if seen else EvidenceType.LLM_NARRATIVE.value


def stamp_provenance(crystal: MemoryCrystal, *, sources=(), source: str = "events", importance: float = 0.0) -> MemoryCrystal:
    """Fill the provenance fields a caller knows, leaving the rest intact."""
    tier_name = crystal.tier.value if isinstance(crystal.tier, CrystalTier) else str(crystal.tier)
    crystal.memory_id = crystal.memory_id or derive_memory_id(
        crystal.campaign_id, tier_name, crystal.source_start_created_at, crystal.source_end_created_at,
    )
    crystal.source = crystal.source or source
    crystal.observer = crystal.observer or "player"
    crystal.visibility = "npc" if crystal.witnessed_by else "player"
    if not crystal.witnessed_names:
        crystal.witnessed_names = _display_witnesses(sources, crystal.witnessed_by or [])
    crystal.confidence = TIER_CONFIDENCE.get(tier_name, 1.0)
    if importance:
        crystal.importance = round(float(importance), 4)
    if not crystal.related_entities:
        crystal.related_entities = _related_entities(sources)
    crystal.status = "committed"
    if not crystal.evidence_type:
        crystal.evidence_type = _evidence_type_for_sources(sources)
    return crystal


# ── Compression prompts per tier ────────────────────────────────────
# Each tier consolidates the previous tier into a richer structured-JSON
# memory entry. The format is fact-preserving — proper names, physical
# descriptions, mission details, dialogue intent are kept verbatim. The
# pyramid (SHORT→MEDIUM→LONG→MEMORY) widens scope, not lossiness.

_CRYSTAL_SCHEMA_DOC = (
    "Return ONLY valid JSON (no markdown fences) with this exact schema:\n"
    "{\n"
    '  "ai": {\n'
    '    "events": [\n'
    '      {"who": "<actor names>", "action": "<what they did>", "where": "<location>", "result": "<outcome / state change>"}\n'
    '    ],\n'
    '    "characters": {\n'
    '      "<Character Name>": {\n'
    '        "description": "<physical traits, age, distinguishing features — verbatim from source>",\n'
    '        "state": "<current condition / what just happened to them>",\n'
    '        "relationship_to_player": "<ally|enemy|neutral|hired-by|hired-player|family|...>",\n'
    '        "knows_player_as": "<name/identity the NPC associates with the player>"\n'
    '      }\n'
    '    },\n'
    '    "items": [\n'
    '      {"name": "<item name>", "owner": "<current owner>", "status": "acquired|used|lost|given|destroyed"}\n'
    '    ],\n'
    '    "promises_or_missions": [\n'
    '      "<verbatim text of any open commitment, deal, quest, or threat — include who promised what to whom>"\n'
    '    ],\n'
    '    "world_facts": [\n'
    '      "<lasting facts revealed this scene: location names, faction info, lore, rules>"\n'
    '    ]\n'
    '  },\n'
    '  "summary": "<short human-readable text for the player UI>"\n'
    "}\n"
)

_CRYSTAL_INTEGRITY_RULES = (
    "INTEGRITY RULES (violations are failures):\n"
    "- Preserve proper names EXACTLY as in source. Do not normalize, translate, or abbreviate.\n"
    "- NEVER substitute a character's name with a similar-sounding canonical name from "
    "popular fiction. If the source says 'Lena', the output says 'Lena' — never 'Nami', "
    "'Lana', etc. The same applies to every other name.\n"
    "- Preserve physical descriptions exactly: hair color, eye color, age, height, scars, "
    "clothing, voice traits. These details are critical for narrative continuity.\n"
    "- Preserve mission, quest, and promise details exactly: who hired whom, the target, "
    "the conditions, the payment, the deadline. Open promises must survive consolidation.\n"
    "- When a character introduces themselves or reveals identity, keep the verbatim phrasing.\n"
    "- Do NOT invent details that are not in the source.\n"
    "- Do NOT abbreviate words, drop vowels, or use telegraph-style symbols. Write full words.\n"
    "- Do NOT remove information just because it seems descriptive — descriptions are facts.\n"
)

_CRYSTAL_PROMPTS = {
    CrystalTier.SHORT: (
        "You are a structured memory recorder for an RPG AI engine.\n"
        "Record the recent events into a fact-preserving JSON memory entry.\n\n"
        + _CRYSTAL_SCHEMA_DOC + "\n"
        + _CRYSTAL_INTEGRITY_RULES + "\n"
        "SCOPE for SHORT tier:\n"
        "- Covers ~4 recent actions in a single scene.\n"
        "- Include every named character that appears, even briefly.\n"
        "- Include physical descriptions the first time they are mentioned, and keep them "
        "if mentioned again with new detail.\n"
        "- Include short verbatim quotes when they reveal intent, identity, or plot info.\n"
        "- 'summary': 1-2 short sentences in normal language for the player UI."
    ),
    CrystalTier.MEDIUM: (
        "You are a structured memory consolidator for an RPG AI engine.\n"
        "Merge several SHORT crystal JSON entries into a single MEDIUM-tier consolidated entry.\n"
        "Same schema. Wider scope (multiple scenes / a sub-arc).\n\n"
        + _CRYSTAL_SCHEMA_DOC + "\n"
        + _CRYSTAL_INTEGRITY_RULES + "\n"
        "CONSOLIDATION RULES for MEDIUM tier:\n"
        "- Preserve causal order of events. Group closely-related events into one richer "
        "entry only if they share who/where/result.\n"
        "- Merge per-character entries: if the same character appears across multiple SHORTs, "
        "produce a single entry that keeps every distinct descriptor and the latest known state.\n"
        "- Drop only true duplicates. Do not drop a fact just because it seems minor.\n"
        "- Keep every open promise/mission until it is explicitly resolved.\n"
        "- 'summary': 2-3 sentences in normal language for the player UI."
    ),
    CrystalTier.LONG: (
        "You are a structured memory consolidator for an RPG AI engine.\n"
        "Merge MEDIUM crystal JSON entries into a single LONG-tier story-arc entry.\n"
        "Same schema. Covers a major story arc (dozens of actions).\n\n"
        + _CRYSTAL_SCHEMA_DOC + "\n"
        + _CRYSTAL_INTEGRITY_RULES + "\n"
        "CONSOLIDATION RULES for LONG tier:\n"
        "- Group events into the major beats of the arc, but keep enough specificity that "
        "the narrator can reconstruct what happened.\n"
        "- Keep every named character that appeared, with their key descriptors and final "
        "state at the end of the arc.\n"
        "- Keep every open promise/mission. Mark resolved ones with result in 'state'.\n"
        "- 'summary': 3-4 sentences in normal language for the player UI."
    ),
    CrystalTier.MEMORY: (
        "You are a structured memory consolidator for an RPG AI engine.\n"
        "Merge LONG crystal JSON entries into a single PERMANENT-tier world-facts entry.\n"
        "Same schema. Covers the player's permanent identity, completed arcs, lasting world state.\n\n"
        + _CRYSTAL_SCHEMA_DOC + "\n"
        + _CRYSTAL_INTEGRITY_RULES + "\n"
        "CONSOLIDATION RULES for MEMORY tier:\n"
        "- Keep the player's permanent identity, origin, core abilities, and reputation.\n"
        "- Keep every named character ever met, with their description and final state.\n"
        "- Keep all completed major arcs as one event entry each, with the resolution.\n"
        "- Keep all lasting allies, enemies, and faction standings.\n"
        "- 'summary': 4-5 sentences in normal language for the player UI — full story recap."
    ),
}
