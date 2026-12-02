"""MemoryEngine 的模块级助手：停用词、关键词抽取、环境开关与 token 估算。

从 memory_engine.py 拆出，保持原有函数名与行为，门面继续 re-export。
"""
from __future__ import annotations

import os
import re

from app.services.retrieval.tokenizer import tokenize_text


# ── Stop words for keyword extraction (EN + PT) ─────────────────────
# Mirrors the set used in game_session._extract_context_keywords so that
# crystal scoring stays consistent with story-card scoring.
_STOP_WORDS: set[str] = {
    "the", "and", "for", "that", "this", "with", "you", "your", "are",
    "was", "were", "has", "have", "had", "been", "will", "not", "but",
    "from", "they", "she", "his", "her", "its", "our", "que", "para",
    "com", "uma", "por", "ele", "ela", "seu", "sua", "dos", "das",
    "nos", "nas", "mais", "como", "não", "está", "isso", "esse",
    "essa", "são", "tem", "foi", "ser", "ter", "mas", "quando",
    "sobre", "entre", "depois", "antes", "muito", "pode", "seus",
    "suas", "ainda", "também", "apenas", "cada", "outro", "outra",
}


def _engine_module():
    """The facade module, for late-bound lookups tests can monkeypatch."""
    from app.engines import memory_engine

    return memory_engine


def _extract_keywords(text: str) -> set[str]:
    """Query keywords, in whatever scripts the text uses.

    The old version matched `[a-zA-ZÀ-ÿ]{3,}` only, so a Chinese query produced
    an empty set and every crystal scored identically - semantic recall silently
    did nothing for the language the game is written in. The shared tokenizer
    emits Latin words and CJK bigrams, so a Chinese scene now has keywords.
    """
    if not text:
        return set()
    return {token for token in tokenize_text(text) if token not in _STOP_WORDS}


def _rag_crystals_enabled() -> bool:
    """Feature flag — defaults ON. Set LUNAR_FEATURE_RAG_CRYSTALS=0/false to disable."""
    raw = os.environ.get("LUNAR_FEATURE_RAG_CRYSTALS", "1").strip().lower()
    return raw not in ("0", "false", "no", "off")


def _retrieval_mode() -> str:
    """How crystal recall is ranked: "hybrid" ranking (default) or "score".

    MEMORY_RETRIEVAL=score keeps the pre-P2 behaviour - rank by _score_crystal
    alone - so the evaluation harness can measure the hybrid channels against
    it on the same corpus. The hybrid path still uses _score_crystal, as one of
    its channels, so the old ranking is never thrown away.
    """
    raw = os.environ.get("MEMORY_RETRIEVAL", "hybrid").strip().lower()
    return "score" if raw in ("score", "legacy", "old", "0", "false", "off") else "hybrid"


def _scoring_mode() -> str:
    """Which ranking formula to use: "hybrid" (default) or "legacy".

    Kept as a runtime switch rather than a rewrite so the evaluation harness
    can rank the same corpus twice and compare, and so a save that suddenly
    recalls differently can be rolled back by setting one variable.
    """
    raw = os.environ.get("MEMORY_SCORING", "hybrid").strip().lower()
    return "legacy" if raw in ("legacy", "old", "0", "false", "off") else "hybrid"


def estimate_tokens_for_crystal(crystal: "MemoryCrystal") -> int:
    """Rough token estimate for a crystal's ai_content payload (~4 chars/token)."""
    text = crystal.ai_content or ""
    return max(1, len(text) // 4)
