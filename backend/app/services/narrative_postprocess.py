"""Post-processing for v1 narration: truncation recovery and the optional auditor.

The legacy chat lane (GameSession) used to finish a cut-off narration with a
second pass and to run a surgical auditor over the finished prose. Both lived
inside that class; when the lane was retired they were not carried over, so an
LLM turn could ship a sentence cut mid-word and no review gate ran before the
player saw it. This module owns both pieces for the single v1 path:

* continuation: detect an unfinished ending, ask the same model to resume, splice
  the second half without duplicating the scene header, and trim the tail only if
  the continuation itself failed;
* audit: call AuditorEngine behind a timeout, releasing the original prose on
  any failure so a turn never breaks on the reviewer.

Nothing here writes state or changes the narrator's contract: it only transforms
prose text that was already produced.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from typing import Mapping, Optional, Sequence

logger = logging.getLogger(__name__)

#: Legacy prompts reused verbatim: a continuation is a completion, not a new
#: beat. Restating this in code keeps the agency ceiling stable across lanes.
CONTINUATION_PROMPT = (
    "Continue the narrative EXACTLY where you stopped. "
    "Do NOT repeat any text and do NOT restate the scene header. "
    "Resume on a whole word; never finish a word left half-written. "
    "Complete the current sentence and paragraph, "
    "then end at a natural pause point. Keep the same tone and language. "
    "STRICT: do NOT take any new actions, decisions, dialogue or "
    "internal thoughts on the player's behalf. If the previous text "
    "already ended at or near a question/prompt directed at the player, "
    "just close the current sentence cleanly and stop — do NOT introduce "
    "new beats, NPC reactions to imagined player actions, or further "
    "narrative progression."
)

#: How many prior history blocks the auditor sees for immediate continuity.
_AUDIT_RECENT_SCENE_BLOCKS = 6
_AUDIT_BLOCK_CHARS = 2000

_AUDIT_DEFAULT_TIMEOUT_S = 210.0


def _env_flag(name: str, default: str = "1") -> bool:
    raw = (os.environ.get(name, default) or default).strip().lower()
    return raw not in ("0", "false", "no", "off", "")


def narrator_audit_enabled() -> bool:
    """Post-hoc auditor switch (default ON); LUNAR_FEATURE_NARRATOR_AUDIT=0 turns it off."""
    return _env_flag("LUNAR_FEATURE_NARRATOR_AUDIT")


def audit_timeout_s() -> float:
    """Auditor timeout, read per call so tests and operators can override it.

    A bad/empty value degrades to the default instead of crashing import; it
    must be positive and finite.
    """
    raw = os.environ.get("LUNAR_AUDIT_TIMEOUT_S", "210") or "210"
    try:
        value = float(raw)
    except ValueError:
        return _AUDIT_DEFAULT_TIMEOUT_S
    if value <= 0 or value != value or value == float("inf"):
        return _AUDIT_DEFAULT_TIMEOUT_S
    return value


def is_response_complete(text: str) -> bool:
    """True when the prose ends at a sentence boundary rather than mid-line.

    Trailing markdown emphasis and whitespace are stripped first: a properly
    closed `**question?**` must not trigger a continuation pass. An odd number
    of quotes on the last line means a speech line was cut open, which the
    trailing-punctuation test would otherwise read as complete.
    """
    if not text:
        return True
    if text.rstrip().rsplit("\n", 1)[-1].count('"') % 2:
        return False
    stripped = text.rstrip(" \t\r\n*_`")
    if not stripped:
        return True
    return stripped[-1] in '.!?…"\u201d»)'


_CONTINUATION_ATTACHES = ',;:.!?…"”»)'


def join_continuation(original: str, continuation: str) -> str:
    """Join two halves of a truncated response, restoring the separating space.

    The token limit cuts the first half mid-phrase and the continuation resumes
    on the next whole word, so the space between them belongs to neither half.
    """
    if not original or not continuation:
        return original + continuation
    left, right = original[-1], continuation[0]
    if not right.isalnum():
        return original + continuation
    if left.isalnum() or left in _CONTINUATION_ATTACHES:
        return f"{original} {continuation}"
    return original + continuation


def splice_continuation(original: str, continuation: str) -> str:
    """Append a continuation pass, dropping a scene header the model re-emitted."""
    text = continuation.lstrip("\n")
    first, sep, rest = text.partition("\n")
    opening = original.lstrip("\n").partition("\n")[0]
    if not (sep and "|" in first and first.count("|") == opening.count("|")):
        return join_continuation(original, continuation)
    rest = rest.lstrip("\n")
    if not rest:
        return original
    return join_continuation(original, rest)


def fix_number_spacing(text: str) -> str:
    """Fix LLM output where numbers and words get glued together."""
    # Fix numbered items FIRST (before general letter→digit spacing)
    text = re.sub(r'([a-zA-ZÀ-ÿ.,;:!?])(\d+[).](?:\s|$))', r'\1\n\2', text)
    # Fix list items glued: '- ' after word without newline
    text = re.sub(r'([a-zA-ZÀ-ÿ.,;:!?])- ([A-ZÀ-ÿ])', r'\1\n- \2', text)
    # Insert space between a letter (including accented) and a digit
    text = re.sub(r'([a-zA-ZÀ-ÿ])(\d)', r'\1 \2', text)
    # Insert space between a digit and an uppercase letter
    text = re.sub(r'(\d)([A-ZÀ-ÿ])', r'\1 \2', text)
    # Portuguese word concatenation (DeepSeek artifact). Only 4+ letter prefixes
    # to avoid false positives inside real words.
    _PT_SAFE_PREFIXES = (
        r'(?:suas|seus|minha|meus|minhas|tuas|teus|'
        r'nossa|nosso|nossas|nossos|'
        r'pela|pelo|pelas|pelos|'
        r'aquela|aquele|'
        r'muito|pouco|outro|outra|outros|outras)'
    )
    text = re.sub(
        rf'(?<![a-zA-ZÀ-ÿ])({_PT_SAFE_PREFIXES})([a-záàâãéèêíïóôõúüç]{{3,}})',
        lambda m: m.group(1) + ' ' + m.group(2),
        text,
    )
    return text


def clean_truncated_response(text: str) -> str:
    """If the response was cut mid-sentence, trim to the last complete sentence."""
    if not text:
        return text
    stripped = text.rstrip()
    if stripped and stripped[-1] in '.!?…"»)\u201d':
        return text
    last_end = -1
    for i in range(len(stripped) - 1, -1, -1):
        if stripped[i] in '.!?…':
            last_end = i
            break
        if stripped[i] in '"\u201d»)' and i > 0 and stripped[i - 1] in '.!?…':
            last_end = i
            break
    if last_end > 0 and last_end > len(stripped) * 0.5:
        return stripped[:last_end + 1]
    return text


def continuation_messages(
    messages: Sequence[Mapping],
    partial: str,
    prompt: str = CONTINUATION_PROMPT,
) -> list[dict]:
    """Build the follow-up request: same prompt, the cut prose, then the resume ask."""
    history = [dict(message) for message in messages]
    history.append({"role": "assistant", "content": partial})
    history.append({"role": "user", "content": prompt})
    return history


def render_recent_scene(
    knowledge: Optional[Sequence[Mapping]],
    limit: int = _AUDIT_RECENT_SCENE_BLOCKS,
) -> str:
    """Prior-turn record for the auditor's immediate-continuity check.

    Only committed history blocks are used: canon is already passed as world
    context, and the current turn is not in the record yet.
    """
    blocks = [
        block
        for block in knowledge or ()
        if isinstance(block, Mapping)
        and str(block.get("kind") or "") == "history"
        and str(block.get("content") or "").strip()
    ][-limit:]
    lines = []
    for block in blocks:
        title = str(block.get("title") or "").strip()
        content = str(block.get("content") or "").strip()[:_AUDIT_BLOCK_CHARS]
        lines.append(f"{title}: {content}" if title else content)
    return "\n\n".join(lines)


def render_world_context(
    knowledge: Optional[Sequence[Mapping]],
    extra_sections: Sequence[str] = (),
) -> str:
    """Established authored facts for the auditor's continuity cross-check."""
    lines = []
    for block in knowledge or ():
        if not isinstance(block, Mapping):
            continue
        if str(block.get("kind") or "") != "canon":
            continue
        title = str(block.get("title") or "").strip()
        content = str(block.get("content") or "").strip()[:_AUDIT_BLOCK_CHARS]
        if not content:
            continue
        lines.append(f"- {title}: {content}" if title else f"- {content}")
    parts = []
    if lines:
        parts.append("ESTABLISHED FACTS:\n" + "\n".join(lines))
    parts.extend(str(section).strip() for section in extra_sections if str(section).strip())
    return "\n\n".join(parts)


_AUDIT_LANGUAGES = {
    "en": "en",
    "english": "en",
    "zh": "zh",
    "zh-cn": "zh",
    "zh_cn": "zh",
    "chinese": "zh",
    "simplified chinese": "zh",
    "中文": "zh",
    "简体中文": "zh",
    "pt": "pt-br",
    "pt-br": "pt-br",
    "portuguese": "pt-br",
    "brazilian portuguese": "pt-br",
    "brazilian portuguese (pt-br)": "pt-br",
}


def audit_language(language: Optional[str]) -> str:
    """Normalise a world/narrator language into an auditor system-prompt key."""
    raw = str(language or "").strip().lower()
    if raw in _AUDIT_LANGUAGES:
        return _AUDIT_LANGUAGES[raw]
    if raw.startswith("zh") or "chinese" in raw:
        return "zh"
    if raw.startswith("pt") or "portuguese" in raw:
        return "pt-br"
    return "en"


async def audit_prose(
    auditor,
    prose: str,
    *,
    player_input: str = "",
    language: str = "en",
    tone_instructions: str = "",
    max_tokens: int = 2000,
    recent_scene: str = "",
    world_context: str = "",
    timeout: Optional[float] = None,
) -> str:
    """Run the auditor with a hard timeout; any failure reveals the original prose.

    The caller owns this timeout so a slow audit never holds the turn: the player
    sees untouched prose rather than an empty bubble.
    """
    if not prose or not prose.strip():
        return prose
    try:
        final_prose, report = await asyncio.wait_for(
            auditor.audit(
                prose=prose,
                player_input=player_input,
                language=audit_language(language),
                tone_instructions=tone_instructions,
                max_tokens=max_tokens,
                recent_scene=recent_scene,
                world_context=world_context,
            ),
            timeout=timeout if timeout is not None else audit_timeout_s(),
        )
    except Exception:  # noqa: BLE001 - the reviewer must never break the turn
        logger.warning("Narrator audit timed out or failed; revealing original prose", exc_info=True)
        return prose
    if not final_prose or not final_prose.strip():
        logger.warning("Narrator audit returned empty prose; revealing original prose")
        return prose
    corrections = report.get("corrections") if isinstance(report, Mapping) else None
    if isinstance(report, Mapping) and report.get("prose_rewritten"):
        logger.info(
            "Narrator audit corrected prose (%d correction(s))",
            len(corrections or ()),
        )
    return final_prose
