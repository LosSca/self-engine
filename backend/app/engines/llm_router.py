from __future__ import annotations

from app.utils.time import utcnow
import asyncio
import inspect
import json
import logging
import os
import re
import time
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import AsyncIterator

import litellm

# Forensic dump of every LLM call for cost / cache investigation.
# Activate by setting LUNAR_DUMP_LLM_CALLS=1 — writes one JSON per call to
# logs/llm_calls/<utc-ts>_<short-id>_<caller>.json. Files contain the full
# request (messages, model, max_tokens) + response + timing, so we can
# reconstruct exactly what every provider received without depending on
# upstream dashboards.
_DUMP_ENABLED = os.environ.get("LUNAR_DUMP_LLM_CALLS", "0") == "1"
_DUMP_DIR = Path(os.environ.get("LUNAR_DUMP_LLM_DIR", "logs/llm_calls"))

# Devtools trace: capture the full input (prompt sections) + output text of every
# LLM call so the frontend panel can show exactly what each turn sent. Heavier than
# the token counters, so it is gated and per-section capped.
_TRACE_ENABLED = os.environ.get("LUNAR_DEVTOOLS_TRACE", "1") == "1"
_TRACE_MAX_CHARS = int(os.environ.get("LUNAR_DEVTOOLS_TRACE_MAX", "20000"))

# Retry delays (seconds) for transient proxy/upstream failures.
# Total attempts = len(_PROXY_RETRY_DELAYS) + 1.
_PROXY_RETRY_DELAYS: tuple[float, ...] = (0.5, 1.5)

logger = logging.getLogger(__name__)

# ── Token Debug Tracking ────────────────────────────────────────────
# Accumulates per-action stats across all LLM calls.
_call_log: list[dict] = []


def reset_call_log():
    """Reset the per-action call log. Call at the start of each action."""
    _call_log.clear()


def get_call_log() -> list[dict]:
    """Return accumulated LLM call stats for the current action."""
    return list(_call_log)


def get_call_summary() -> dict:
    """Return a summary of all LLM calls in the current action."""
    total_input = sum(c.get("input_tokens", 0) for c in _call_log)
    total_output = sum(c.get("output_tokens", 0) for c in _call_log)
    total_cache_read = sum(c.get("cache_read", 0) for c in _call_log)
    total_cache_creation = sum(c.get("cache_creation", 0) for c in _call_log)
    total_time = sum(c.get("elapsed_s", 0) for c in _call_log)
    return {
        "call_count": len(_call_log),
        "total_input_tokens": total_input,
        "total_output_tokens": total_output,
        "total_cache_read_tokens": total_cache_read,
        "total_cache_creation_tokens": total_cache_creation,
        "total_tokens": total_input + total_output,
        "total_time_s": round(total_time, 2),
        "calls": [
            {
                "caller": c.get("caller", "?"),
                "input_tokens": c.get("input_tokens", 0),
                "output_tokens": c.get("output_tokens", 0),
                "cache_read": c.get("cache_read", 0),
                "cache_creation": c.get("cache_creation", 0),
                "max_tokens": c.get("max_tokens", 0),
                "elapsed_s": c.get("elapsed_s", 0),
                "msg_count": c.get("msg_count", 0),
                "system_chars": c.get("system_chars", 0),
            }
            for c in _call_log
        ],
    }


def get_call_trace() -> list[dict]:
    """Full per-call trace (input sections + output + usage) for the devtools panel."""
    trace: list[dict] = []
    for i, c in enumerate(_call_log):
        trace.append({
            "seq": i + 1,
            "tag": _trace_tag(c.get("caller", "")),
            "label": c.get("caller", "?"),
            "model": c.get("model", ""),
            "instructions_chars": c.get("system_chars", 0),
            "elapsed_s": c.get("elapsed_s", 0),
            "usage": {
                "input": c.get("input_tokens", 0),
                "output": c.get("output_tokens", 0),
                "cache_read": c.get("cache_read", 0),
                "cache_creation": c.get("cache_creation", 0),
                "reasoning": c.get("reasoning_tokens", 0),
            },
            "input": c.get("input", []),
            "output": c.get("output", ""),
        })
    return trace


def _get_caller() -> str:
    """Walk the stack to find the meaningful caller (skip llm_router frames)."""
    for frame_info in inspect.stack()[2:6]:
        module = frame_info.filename
        if "llm_router" not in module:
            fname = os.path.basename(module).replace(".py", "")
            return f"{fname}:{frame_info.function}:{frame_info.lineno}"
    return "unknown"


def _count_message_chars(messages: list[dict]) -> tuple[int, int]:
    """Return (system_chars, total_chars) from messages."""
    system_chars = 0
    total_chars = 0
    for msg in messages:
        content = msg.get("content", "")
        if isinstance(content, list):
            chars = sum(len(p.get("text", "")) for p in content if isinstance(p, dict))
        else:
            chars = len(content)
        total_chars += chars
        if msg.get("role") == "system":
            system_chars += chars
    return system_chars, total_chars


def _serialize_messages(messages: list[dict]) -> list[dict]:
    """Return a deep-copied, JSON-safe view of the LLM messages."""
    out: list[dict] = []
    for msg in messages:
        content = msg.get("content", "")
        if isinstance(content, list):
            content = [
                {k: v for k, v in part.items()} if isinstance(part, dict) else str(part)
                for part in content
            ]
        out.append({"role": msg.get("role", ""), "content": content})
    return out


def _trace_sections(messages: list[dict]) -> list[dict]:
    """Render each message into a titled, length-capped section for the devtools panel."""
    sections: list[dict] = []
    for i, msg in enumerate(messages):
        role = msg.get("role", "?")
        content = msg.get("content", "")
        cached = False
        if isinstance(content, list):
            parts = []
            for part in content:
                if isinstance(part, dict):
                    if part.get("cache_control"):
                        cached = True
                    parts.append(part.get("text", "") or json.dumps(part, ensure_ascii=False))
                else:
                    parts.append(str(part))
            body = "\n".join(parts)
        else:
            body = str(content)
        truncated = len(body) > _TRACE_MAX_CHARS
        if truncated:
            body = body[:_TRACE_MAX_CHARS] + f"\n… [+{len(body) - _TRACE_MAX_CHARS} chars truncated]"
        title = f"#{i} · {role}" + (" · cache_control" if cached else "")
        sections.append({"title": title, "body": body, "truncated": truncated})
    return sections


def _trace_tag(caller: str) -> str:
    """Short semantic tag from a caller string for the panel badge."""
    head = caller.split(":", 1)[0].split("(", 1)[0]
    return head.replace("_engine", "") or "llm"


def _extract_response_text(response) -> str:
    """Pull the assistant text from a litellm response (best-effort)."""
    try:
        choice = response.choices[0]
        msg = getattr(choice, "message", None)
        if msg is not None:
            return getattr(msg, "content", "") or ""
        delta = getattr(choice, "delta", None)
        if delta is not None:
            return getattr(delta, "content", "") or ""
    except Exception:
        pass
    return ""


def _cache_tokens(usage) -> tuple[int, int]:
    """(cache_read, cache_creation) from a litellm/Anthropic usage object.

    Zero until FASE 2 wires cache_control; the fields make cache hits measurable."""
    if usage is None:
        return 0, 0
    read = getattr(usage, "cache_read_input_tokens", None)
    if read is None:
        details = getattr(usage, "prompt_tokens_details", None)
        read = getattr(details, "cached_tokens", 0) if details else 0
    creation = getattr(usage, "cache_creation_input_tokens", 0)
    return int(read or 0), int(creation or 0)


def _dump_call(
    caller: str,
    model: str,
    messages: list[dict],
    max_tokens: int,
    response_text: str,
    input_tokens: int,
    output_tokens: int,
    elapsed: float,
    streamed: bool,
    cache_read: int = 0,
    cache_creation: int = 0,
) -> None:
    """If enabled, write a full record of this LLM call to disk."""
    if not _DUMP_ENABLED:
        return
    try:
        _DUMP_DIR.mkdir(parents=True, exist_ok=True)
        ts = utcnow().strftime("%Y%m%dT%H%M%S_%f")[:-3]
        short_id = uuid.uuid4().hex[:6]
        safe_caller = caller.replace(":", "_").replace("/", "_")[:60]
        path = _DUMP_DIR / f"{ts}_{short_id}_{safe_caller}.json"
        record = {
            "timestamp_utc": utcnow().isoformat(),
            "caller": caller,
            "model": model,
            "max_tokens": max_tokens,
            "input_tokens": input_tokens,
            "output_tokens": output_tokens,
            "cache_read": cache_read,
            "cache_creation": cache_creation,
            "elapsed_s": round(elapsed, 3),
            "streamed": streamed,
            "msg_count": len(messages),
            "messages": _serialize_messages(messages),
            "response_text": response_text,
        }
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        logger.exception("Failed to dump LLM call to disk")


def _log_call(caller: str, messages: list[dict], max_tokens: int, response, elapsed: float, model: str = ""):
    """Log a completed LLM call with token usage."""
    system_chars, total_chars = _count_message_chars(messages)
    usage = getattr(response, "usage", None)
    input_tokens = getattr(usage, "prompt_tokens", 0) if usage else 0
    output_tokens = getattr(usage, "completion_tokens", 0) if usage else 0
    cache_read, cache_creation = _cache_tokens(usage)

    try:
        finish_reason = getattr(response.choices[0], "finish_reason", "") or ""
    except Exception:
        finish_reason = ""
    try:
        details = getattr(usage, "completion_tokens_details", None) if usage else None
        reasoning_tokens = getattr(details, "reasoning_tokens", 0) or 0
    except Exception:
        reasoning_tokens = 0

    # Fallback: estimate from chars if usage not available
    if not input_tokens:
        input_tokens = total_chars // 4  # rough estimate

    response_text = _extract_response_text(response)

    entry = {
        "caller": caller,
        "model": model,
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "cache_read": cache_read,
        "cache_creation": cache_creation,
        "max_tokens": max_tokens,
        "elapsed_s": round(elapsed, 2),
        "msg_count": len(messages),
        "system_chars": system_chars,
        "finish_reason": finish_reason,
        "reasoning_tokens": reasoning_tokens,
    }
    if _TRACE_ENABLED:
        entry["input"] = _trace_sections(messages)
        entry["output"] = response_text
    _call_log.append(entry)
    logger.warning(
        "🔥 LLM CALL [%s] input=%d output=%d cache_r=%d cache_w=%d max=%d time=%.1fs msgs=%d sys_chars=%d",
        caller, input_tokens, output_tokens, cache_read, cache_creation, max_tokens, elapsed,
        len(messages), system_chars,
    )
    if not response_text.strip():
        logger.error(
            "🚨 LLM EMPTY OUTPUT [%s] model=%s max_tokens=%d finish_reason=%s "
            "output_tokens=%d reasoning_tokens=%d — model spent the budget before writing an answer",
            caller, model, max_tokens, finish_reason, output_tokens, reasoning_tokens,
        )
    _dump_call(
        caller=caller,
        model=model,
        messages=messages,
        max_tokens=max_tokens,
        response_text=response_text,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        elapsed=elapsed,
        streamed=False,
        cache_read=cache_read,
        cache_creation=cache_creation,
    )


class LLMProvider(str, Enum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    DEEPSEEK = "deepseek"
    # Local OpenAI-compatible server (NInfer). Not a cloud provider: requests are
    # posted verbatim to LOCAL_LLM_BASE_URL with the local bearer key.
    LOCAL = "local"
    # Synthetic provider: never sent anywhere. It only labels the frame that tells
    # a running stream "the upstream cut this off" (see \`refusal_signal\`), so a
    # caller can route the same turn to another provider without a new enum.
    REFUSAL = "refusal"


#: The one-frame refusal signal. It travels through the same channel as text, so
#: an existing stream consumer keeps working untouched; a consumer that wants the
#: safety net just compares each frame against this constant.
REFUSAL_SIGNAL = "\u26a0\u26a0REFUSAL\u26a0\u26a0"

#: Accepted values for the router content policy. "standard" is the normal
#: safety envelope; "nsfw" asks for the NSFW route (local model by default) and
#: is also what the passive reroute switches to after an upstream refusal.
POLICY_STANDARD = "standard"
POLICY_NSFW = "nsfw"
POLICY_CHOICES = (POLICY_STANDARD, POLICY_NSFW)


def _is_spark_model(model: str) -> bool:
    """True for iFlytek Spark / 星辰 MaaS model ids (e.g. "spark-x2.6").

    Spark exposes its own thinking switch and ignores reasoning_effort entirely
    (its MaaS docs say reasoning_effort applies only to OpenAI OSS models). It is
    only reachable through the custom OpenAI-compatible route, where the model
    string has already been flattened to the bare id by then.
    """
    return "spark" in (model or "").split("/")[-1].lower()


def _reasoning_kwargs(provider: LLMProvider, reasoning: bool, model: str = "") -> dict:
    """Turn reasoning off per provider.

    Every current provider bills reasoning against max_tokens and leaves it on when
    unset, so a narrative budget can be spent thinking and stream back empty.
    Anthropic needs an explicit disable because Opus 5 and Sonnet 5 default to
    adaptive thinking; earlier Claude models ignore the flag harmlessly.
    """
    if reasoning:
        return {}
    if provider == LLMProvider.LOCAL:
        # NInfer is launched with --default-reasoning-effort none and rejects
        # unknown OpenAI params; do not forward reasoning_effort.
        return {}
    if provider == LLMProvider.ANTHROPIC:
        return {"thinking": {"type": "disabled"}}
    if provider == LLMProvider.DEEPSEEK:
        # The DeepSeek API rejects reasoning_effort with UnsupportedParamsError
        # ("deepseek does not support parameters: ['reasoning_effort']"), which
        # killed every narrative call that asked for reasoning=False. Reasoning is
        # already off by default there, so the parameter is simply not sent.
        return {}
    if _is_spark_model(model):
        # Spark's thinking defaults to enabled and is billed against
        # max_completion_tokens; reasoning_effort is silently ignored there.
        # A top-level `thinking` kwarg is dropped by litellm for the OpenAI
        # protocol ("openai does not support thinking"), which silently kept
        # reasoning on. Only extra_body reaches the vendor: with it the first
        # prose frame arrives in ~1.7s instead of waiting ~13s of reasoning.
        return {"extra_body": {"thinking": {"type": "disabled"}}}
    return {"reasoning_effort": "none"}


# Context window sizes (in tokens) per provider/model.
# Used to calculate dynamic context budgets.
_CONTEXT_WINDOWS: dict[str, int] = {
    # DeepSeek V4 (1M context)
    "deepseek/deepseek-v4-flash": 1_000_000,
    "deepseek/deepseek-v4-pro": 1_000_000,
    # Legacy aliases — map to DeepSeek-V4-Flash (non-thinking / thinking modes)
    "deepseek/deepseek-chat": 1_000_000,
    "deepseek/deepseek-reasoner": 1_000_000,
    # Anthropic Claude 5 (1M context)
    "anthropic/claude-opus-5": 1_000_000,
    "anthropic/claude-sonnet-5": 1_000_000,
    # Anthropic Claude 4.6 (1M context)
    "anthropic/claude-opus-4-6": 1_000_000,
    "anthropic/claude-sonnet-4-6": 1_000_000,
    # Anthropic — Claude 4.5 / 4.0 / Haiku (200k context)
    "anthropic/claude-haiku-4-5-20251001": 200_000,
    "anthropic/claude-haiku-4-5": 200_000,
    "anthropic/claude-sonnet-4-5-20250929": 200_000,
    "anthropic/claude-sonnet-4-5": 200_000,
    "anthropic/claude-opus-4-5-20251101": 200_000,
    "anthropic/claude-opus-4-5": 200_000,
    "anthropic/claude-opus-4-1-20250805": 200_000,
    "anthropic/claude-opus-4-1": 200_000,
    "anthropic/claude-sonnet-4-20250514": 200_000,
    "anthropic/claude-sonnet-4-0": 200_000,
    "anthropic/claude-opus-4-20250514": 200_000,
    "anthropic/claude-opus-4-0": 200_000,
    # OpenAI GPT-5.6 Sol
    "openai/gpt-5.6-sol": 372_000,
    # iFlytek Spark X2.6 (星辰 MaaS): context expanded from 256K to 1M.
    # Reachable through the custom OpenAI-compatible route, where the router
    # keys on the bare model id -> "openai/spark-x2.6".
    "openai/spark-x2.6": 1_000_000,
}
_DEFAULT_CONTEXT_WINDOW = 200_000  # reasonable fallback

# FASE 2 prompt caching transport.
# Narrator emits its system prompt as text blocks with cache_control on the stable
# zones. On the Anthropic (CLIProxyAPI) path those blocks are cloaked into the first
# user message so caching survives the proxy's OAuth handling; the extended-cache-ttl
# beta header enables the 1h TTL. Other providers get a flat system string.
_CACHE_HEADERS = {"anthropic-beta": "extended-cache-ttl-2025-04-11"}
_CLOAK_TAG = "narrator-instructions"

# Models that 400 on non-default sampling params (temperature/top_p/top_k).
# Opus 4.6 and Sonnet 4.6 still accept them.
_NO_SAMPLING_MODELS = (
    "claude-opus-4-8",
    "claude-opus-4-7",
    "claude-opus-5",
    "claude-sonnet-5",
    "claude-fable-5",
    "claude-mythos-5",
    "gpt-5.6-sol",
)


# Sentences a model writes when its safety layer ends the turn instead of the
# story. Matched case-insensitively and only when they are most of the answer: a
# narrator may legitimately put "I can't help with that" in a character's mouth,
# so a long paragraph that merely contains one of these is not a refusal.
_REFUSAL_PATTERNS = (
    r"i (?:can|can't|cannot|can not|could)['\u2019]?t? (?:help|assist) with (?:that|this|your request|the request)",
    r"i['\u2019]?m (?:sorry|unable to|not able to)[^.]{0,60}",
    r"i apologi[sz]e,? but",
    r"as an ai(?: language model)?",
    r"this request (?:violates|cannot be (?:fulfilled|processed|completed))",
    r"^\s*sorry[,.!]?\s*$",
    r"(?:很抱歉|抱歉)[,，]?\s*(?:我|本模型)?\s*(?:无法|不能|没有办法)",
    r"作为(?:一个)?\s*(?:AI|人工智能|语言模型)",
    r"我(?:无法|不能)(?:协助|帮助|提供|满足|继续)",
)
_REFUSAL_MAX_CHARS = 400


def _looks_like_refusal(text: str) -> bool:
    """True when an answer is a refusal rather than prose."""
    body = (text or "").strip()
    if not body:
        return False
    if len(body) > _REFUSAL_MAX_CHARS:
        # A real narration is longer than any of these openers; a refusal bot
        # that pads to 2 KB is not this router's problem.
        return False
    lowered = body.lower()
    return any(re.search(pattern, lowered, re.IGNORECASE | re.MULTILINE)
               for pattern in _REFUSAL_PATTERNS)


def _accepts_temperature(model: str) -> bool:
    """False for models that reject sampling params. Handles the 'provider/model' form."""
    bare = model.split("/")[-1]
    if _is_spark_model(model):
        # Spark's MaaS docs pin temperature at 1 (and top_p at 0.95): the field is
        # accepted but ignored, so sending the config default only pretends to
        # have an effect. Leave it out.
        return False
    return not any(bare.startswith(p) for p in _NO_SAMPLING_MODELS)


def _is_cached_form(messages: list[dict]) -> bool:
    """True when messages carry the FASE 2 cached form: a leading system message
    whose content is a list of text blocks (zones)."""
    return bool(messages) and messages[0].get("role") == "system" and isinstance(
        messages[0].get("content"), list
    )


def _cloak_messages_for_anthropic(messages: list[dict]) -> list[dict]:
    """Move the leading system blocks into a cloaked user message, preserving
    cache_control. Block 0 is wrapped in <narrator-instructions> tags."""
    system = messages[0]
    blocks = system.get("content", [])
    cloaked: list[dict] = []
    for i, b in enumerate(blocks):
        text = b.get("text", "")
        if i == 0:
            text = f"<{_CLOAK_TAG}>\n{text}\n</{_CLOAK_TAG}>"
        new_block: dict = {"type": "text", "text": text}
        if "cache_control" in b:
            new_block["cache_control"] = b["cache_control"]
        cloaked.append(new_block)
    return [{"role": "user", "content": cloaked}] + messages[1:]


_SYSTEM_CLOAK_TAG = "system-instructions"
_SYSTEM_CACHE_MIN_CHARS = 5000
_SYSTEM_CACHE_CONTROL = {"type": "ephemeral", "ttl": "1h"}


def _fold_system_into_user(messages: list[dict]) -> tuple[list[dict], bool]:
    """Proxy OAuth mode replaces the system field, so carry system text as a leading
    user block instead. Returns (messages, cached) — cached is True when the folded
    block got cache_control."""
    system_msgs = [m for m in messages if m.get("role") == "system"]
    if not system_msgs:
        return messages, False
    parts: list[str] = []
    for m in system_msgs:
        content = m.get("content", "")
        if isinstance(content, list):
            parts.append("\n".join(b.get("text", "") for b in content if isinstance(b, dict)))
        else:
            parts.append(content or "")
    text = "\n".join(parts)
    wrapped = f"<{_SYSTEM_CLOAK_TAG}>\n{text}\n</{_SYSTEM_CLOAK_TAG}>"
    block: dict = {"type": "text", "text": wrapped}
    cached = len(text) >= _SYSTEM_CACHE_MIN_CHARS
    if cached:
        block["cache_control"] = _SYSTEM_CACHE_CONTROL
    folded = [{"role": "user", "content": [block]}]
    rest = [m for m in messages if m.get("role") != "system"]
    return folded + rest, cached


def _flatten_system_for_openai(messages: list[dict]) -> list[dict]:
    """Collapse the leading system blocks into a single plain system string."""
    system = messages[0]
    blocks = system.get("content", [])
    text = "\n".join(b.get("text", "") for b in blocks if b.get("text"))
    return [{"role": "system", "content": text}] + messages[1:]


def _has_cache_control(messages: list[dict]) -> bool:
    """True when any message content block carries cache_control (FASE 2 cloaked form)."""
    for m in messages:
        content = m.get("content")
        if isinstance(content, list):
            for b in content:
                if isinstance(b, dict) and b.get("cache_control"):
                    return True
    return False


# litellm 1.43.0 strips content-block cache_control before it reaches the proxy, so the
# FASE 2 cached narrator path is routed through the anthropic SDK directly. Adapters below
# reshape the SDK response into the litellm-shaped object _log_call/_cache_tokens expect.
@dataclass
class _SDKUsage:
    prompt_tokens: int
    completion_tokens: int
    cache_read_input_tokens: int
    cache_creation_input_tokens: int


@dataclass
class _SDKMessage:
    content: str


@dataclass
class _SDKChoice:
    message: _SDKMessage


@dataclass
class _SDKResponse:
    choices: list
    usage: _SDKUsage


_anthropic_clients: dict = {}


def _get_anthropic_client(base_url: str, api_key: str):
    """Lazily build and cache an AsyncAnthropic client keyed by (base_url, api_key)."""
    key = (base_url, api_key)
    client = _anthropic_clients.get(key)
    if client is None:
        from anthropic import AsyncAnthropic
        client = AsyncAnthropic(base_url=base_url, api_key=api_key, max_retries=0)
        _anthropic_clients[key] = client
    return client


def _as_provider(value, default: LLMProvider | None):
    """Coerce a provider name (or any unknown value) to a real provider.

    Accepts an LLMProvider, its string value, or None; anything else falls back
    to default instead of raising later, at call time, in the middle of a turn.
    """
    if isinstance(value, LLMProvider):
        return value
    if value is None or value == "":
        return default
    try:
        return LLMProvider(str(value).strip().lower())
    except ValueError:
        return default


@dataclass
class LLMConfig:
    primary_provider: LLMProvider = LLMProvider.DEEPSEEK
    primary_model: str = "deepseek-v4-flash"
    orchestrator_model: str | None = None
    fallback_provider: LLMProvider | None = None
    fallback_model: str | None = None
    temperature: float = 0.85
    max_tokens: int = 2000
    # Content policy for a turn. "standard" is the historical behaviour. "nsfw"
    # routes the turn to nsfw_provider (the machine-local server by default) so
    # adult content never leaves the box and never depends on whether a cloud
    # vendor is willing to answer it.
    content_policy: str = "standard"
    nsfw_provider: LLMProvider | None = None
    nsfw_model: str | None = None
    # When True, a turn whose primary hit the refusal signal is retried once on
    # local_provider (the machine-local server). Off by default: an operator with
    # no local model should not pay a second doomed call on every refusal.
    local_fallback_on_refusal: bool = False
    local_provider: LLMProvider = LLMProvider.LOCAL
    local_model: str | None = None

    def __post_init__(self) -> None:
        # This object is edited live from /api/settings and built ad hoc by
        # tests; an unknown name must not reach LLMProvider(...) at call time.
        self.primary_provider = _as_provider(self.primary_provider, LLMProvider.DEEPSEEK)
        self.fallback_provider = _as_provider(self.fallback_provider, None)
        self.nsfw_provider = _as_provider(self.nsfw_provider, None)
        self.local_provider = _as_provider(self.local_provider, LLMProvider.LOCAL)

    def get_context_window(self) -> int:
        """Return the context window size (tokens) for the orchestrator model."""
        if self.primary_provider == LLMProvider.LOCAL:
            # Local context is decided by the server launch flags, not a model
            # catalogue: NInfer window 32768 + retrieval 16384 on this box.
            return _LOCAL_CONTEXT_WINDOW or _DEFAULT_CONTEXT_WINDOW
        model = self.orchestrator_model or self.primary_model
        model_key = f"{self.primary_provider.value}/{model}"
        return _CONTEXT_WINDOWS.get(model_key, _DEFAULT_CONTEXT_WINDOW)


# When ANTHROPIC_PROXY_URL is set, Anthropic requests route through the
# Claude Max Proxy (uses Pro/Max subscription instead of API rate limits).
# Read from settings (which loads .env) before falling back to the shell env,
# otherwise editing .env alone has no effect — pydantic-settings populates the
# settings object but never writes back into os.environ.
from app.config import settings as _settings
from app.config import (
    local_llm_api_key as _configured_local_key,
    local_llm_base_url as _configured_local_url,
    local_llm_model as _configured_local_model,
)

_ANTHROPIC_PROXY_URL = _settings.anthropic_proxy_url or os.environ.get("ANTHROPIC_PROXY_URL", "")
_ANTHROPIC_PROXY_KEY = _settings.anthropic_proxy_key or os.environ.get("ANTHROPIC_PROXY_KEY", "proxy")
_OPENAI_PROXY_URL = _settings.openai_proxy_url or os.environ.get("OPENAI_PROXY_URL", "")
_OPENAI_PROXY_KEY = _settings.openai_proxy_key or os.environ.get("OPENAI_PROXY_KEY", "proxy")

# Local OpenAI-compatible inference server (NInfer). Pydantic settings win over
# the shell environment, matching the proxy constants above so editing .env works.
# These are resolved per call (not at import): tests and hot-reloaded servers set
# LOCAL_LLM_* after this module is loaded, and an import-time snapshot would keep
# the local route permanently invisible.
# Import-time values stay as the fallback so callers (and tests) may still pin
# them on the module, but the environment is consulted first at call time.
_LOCAL_LLM_URL = _settings.local_llm_base_url or os.environ.get("LOCAL_LLM_BASE_URL", "")
_LOCAL_LLM_KEY = _settings.local_llm_api_key or os.environ.get("LOCAL_LLM_API_KEY", "")
_LOCAL_LLM_MODEL = _settings.local_llm_model or os.environ.get("LOCAL_LLM_MODEL", "")


def _local_llm_url() -> str:
    # config.local_llm_base_url() reads the environment before the settings
    # object, so a value written at runtime (settings panel, tests) applies.
    return _configured_local_url() or _LOCAL_LLM_URL


def _local_llm_key() -> str:
    return _configured_local_key() or _LOCAL_LLM_KEY


def _local_llm_model() -> str:
    return _configured_local_model() or _LOCAL_LLM_MODEL
# One custom OpenAI-compatible vendor (see app/config.py). It reuses the OPENAI
# transport - litellm only needs the model string and api_base - so nothing else
# in the router has to learn a new provider.
#
# The environment is read at call time, not only at import: the settings panel
# writes these variables when the player enters an endpoint, and a value frozen
# at import would make a UI-configured provider invisible until a restart.
_CUSTOM_LLM_URL = (_settings.custom_llm_base_url or os.environ.get("CUSTOM_LLM_BASE_URL", "")).rstrip("/")
_CUSTOM_LLM_KEY = _settings.custom_llm_api_key or os.environ.get("CUSTOM_LLM_API_KEY", "")
_CUSTOM_LLM_MODEL = _settings.custom_llm_model or os.environ.get("CUSTOM_LLM_MODEL", "")


def _custom_llm_url() -> str:
    # os.environ first, module values after: the settings panel writes the
    # environment at runtime, and tests pin the module attribute.
    return (_settings.custom_llm_base_url or os.environ.get("CUSTOM_LLM_BASE_URL", "") or _CUSTOM_LLM_URL or "").rstrip("/")


def _custom_llm_key() -> str:
    return _settings.custom_llm_api_key or os.environ.get("CUSTOM_LLM_API_KEY", "") or _CUSTOM_LLM_KEY


def _custom_llm_model() -> str:
    return _settings.custom_llm_model or os.environ.get("CUSTOM_LLM_MODEL", "") or _CUSTOM_LLM_MODEL


def custom_route_available() -> bool:
    """True when a custom OpenAI-compatible endpoint is configured.

    The key is optional on purpose: a local Ollama, an intranet gateway or a
    vendor that authenticates by address are all reachable without one. A key
    still wins when present — litellm needs a bearer string, so keyless routes
    send a placeholder.
    """
    return bool(_custom_llm_url())


def custom_default_model() -> str | None:
    """The model a custom endpoint was configured with, if any."""
    return _custom_llm_model() or None


_LOCAL_CONTEXT_WINDOW = int(
    _settings.local_llm_context_window or os.environ.get("LOCAL_LLM_CONTEXT_WINDOW", 0)
)


class LLMRouter:
    def __init__(self, config: LLMConfig):
        self.config = config

    def _build_model_string(self, provider: LLMProvider, model: str) -> str:
        if provider in (LLMProvider.LOCAL, LLMProvider.OPENAI) and self._get_api_base(provider):
            # litellm's OpenAI transport strips the prefix and posts the bare model
            # id to api_base, which is what a local server or a custom vendor
            # expects. Only do it when a base URL is actually configured.
            return f"openai/{model}"
        return f"{provider.value}/{model}"

    def _active_model(self, orchestrator: bool) -> str:
        """Orchestrator calls use the dedicated model when one is configured."""
        if orchestrator and self.config.orchestrator_model:
            return self.config.orchestrator_model
        return self.config.primary_model

    def _get_api_base(self, provider: LLMProvider) -> str | None:
        """Return custom api_base for providers that use a local proxy."""
        if provider == LLMProvider.ANTHROPIC and _ANTHROPIC_PROXY_URL:
            return _ANTHROPIC_PROXY_URL
        if provider == LLMProvider.OPENAI and _OPENAI_PROXY_URL:
            return _OPENAI_PROXY_URL
        if provider == LLMProvider.LOCAL:
            return _local_llm_url() or None
        if provider == LLMProvider.OPENAI and not _OPENAI_PROXY_URL and custom_route_available():
            return _custom_llm_url()
        return None

    def _get_api_key(self, provider: LLMProvider) -> str | None:
        if provider == LLMProvider.ANTHROPIC and _ANTHROPIC_PROXY_URL:
            return _ANTHROPIC_PROXY_KEY
        if provider == LLMProvider.OPENAI and _OPENAI_PROXY_URL:
            return _OPENAI_PROXY_KEY
        if provider == LLMProvider.OPENAI and not _OPENAI_PROXY_URL and custom_route_available():
            # Keyless endpoints are real; litellm still wants a value here, and
            # an empty string would be sent as "Authorization: Bearer ".
            return _custom_llm_key() or "none"
        if provider == LLMProvider.LOCAL:
            if not _local_llm_key():
                raise RuntimeError(
                    "LOCAL_LLM_API_KEY is not configured; copy the key from the "
                    "NInfer api-key.txt into .env (see .env.example)."
                )
            return _local_llm_key()
        return None

    def refusal_signal(self, text: str) -> str | None:
        """The signal frame for this text, or None when nothing was refused.

        A stream cannot raise: the client is already reading frames. So when the
        upstream stops on content policy, an empty completion, or a bare refusal
        sentence, the router emits one sentinel frame instead. The turn itself is
        not decided here - the caller decides whether to reroute it.
        """
        if not text or not text.strip():
            return REFUSAL_SIGNAL
        if _looks_like_refusal(text):
            return REFUSAL_SIGNAL
        return None

    def local_route_available(self) -> bool:
        """True when a local OpenAI-compatible server is configured and answers."""
        try:
            if not _local_llm_url() or not _local_llm_key():
                return False
            from app.services import narrator_factory

            return bool(narrator_factory.local_llm_reachable())
        except Exception:  # noqa: BLE001 - routing must never break a turn
            return False

    def with_content_policy(self, options: dict | None) -> "LLMRouter":
        """The router this turn should run on.

        An "nsfw" policy goes to the explicitly configured local model, or - when
        the local server is up - to the local one, so the platform sits out of the
        routing decision. Anything else keeps the current router.
        """
        policy = str((options or {}).get("content_policy") or "").strip().lower()
        if policy != "nsfw":
            return self
        if self.config.nsfw_provider:
            config = replace(self.config)
            config.primary_provider = self.config.nsfw_provider
            config.primary_model = self.config.nsfw_model or self._local_default_model()
            return LLMRouter(config)
        if self.local_route_available() and self.config.primary_provider != LLMProvider.LOCAL:
            config = replace(self.config)
            config.primary_provider = LLMProvider.LOCAL
            config.primary_model = self.config.local_model or self._local_default_model()
            return LLMRouter(config)
        return self

    @staticmethod
    def _local_default_model() -> str:
        return _local_llm_model() or "local"

    @staticmethod
    def _sanitize_messages_for_anthropic(messages: list[dict]) -> list[dict]:
        """Anthropic requires the first non-system message to have role=user.

        Legacy campaigns persisted the AI opening as a leading assistant
        message; drop any leading assistant messages so the request is
        accepted. The opening is now injected as system context, so no
        information is lost.
        """
        out: list[dict] = []
        seen_first_non_system = False
        for msg in messages:
            role = msg.get("role")
            if role == "system":
                out.append(msg)
                continue
            if not seen_first_non_system and role == "assistant":
                continue
            seen_first_non_system = True
            out.append(msg)
        return out

    def _sampling_kwargs(
        self, model: str, provider: LLMProvider | None = None
    ) -> dict:
        """Sampling params for models that accept them; empty for the rest."""
        provider = provider or self.config.primary_provider
        params: dict = {}
        if _accepts_temperature(model):
            params["temperature"] = self.config.temperature
        if provider in (LLMProvider.LOCAL, LLMProvider.DEEPSEEK):
            # NInfer validates OpenAI fields strictly; let litellm drop params the
            # local server does not implement instead of failing the whole call.
            # DeepSeek reports unsupported params (reasoning_effort) as a hard
            # error, so it gets the same treatment: drop unknown fields instead
            # of failing the whole narrative call.
            params["drop_params"] = True
        return params

    def _prepare_cached_messages(self, messages: list[dict], call_kwargs: dict) -> list[dict]:
        """Apply the FASE 2 provider transform to cached-form messages.

        Anthropic path: cloak zones into the first user message and set the
        extended-cache-ttl beta header. Other providers: flatten to a system
        string. Plain (non-cached-form) messages pass through untouched.
        """
        if not _is_cached_form(messages):
            return messages
        if self.config.primary_provider == LLMProvider.ANTHROPIC:
            call_kwargs["extra_headers"] = {
                **_CACHE_HEADERS,
                **call_kwargs.get("extra_headers", {}),
            }
            return _cloak_messages_for_anthropic(messages)
        return _flatten_system_for_openai(messages)

    async def _complete_anthropic_sdk(
        self, messages: list[dict], max_tokens: int, model: str,
        api_base: str, extra_headers: dict | None, caller: str,
    ) -> _SDKResponse:
        """Send a cached-form Anthropic request through the anthropic SDK, preserving
        cache_control (which litellm drops). Retries transient failures; returns a
        litellm-shaped adapter so _log_call reads real cache usage."""
        messages, _ = _fold_system_into_user(messages)
        client = _get_anthropic_client(api_base, _ANTHROPIC_PROXY_KEY)
        bare_model = model.split("/")[-1]
        last_exc: Exception | None = None
        total_attempts = len(_PROXY_RETRY_DELAYS) + 1
        for attempt in range(total_attempts):
            try:
                msg = await client.messages.create(
                    model=bare_model,
                    max_tokens=max_tokens,
                    messages=messages,
                    extra_headers=extra_headers or None,
                    **self._sampling_kwargs(bare_model),
                )
                text = "".join(
                    getattr(b, "text", "") for b in msg.content
                    if getattr(b, "type", None) == "text"
                )
                u = msg.usage
                usage = _SDKUsage(
                    prompt_tokens=getattr(u, "input_tokens", 0) or 0,
                    completion_tokens=getattr(u, "output_tokens", 0) or 0,
                    cache_read_input_tokens=getattr(u, "cache_read_input_tokens", 0) or 0,
                    cache_creation_input_tokens=getattr(u, "cache_creation_input_tokens", 0) or 0,
                )
                return _SDKResponse(choices=[_SDKChoice(_SDKMessage(text))], usage=usage)
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "Anthropic SDK call failed (attempt %d/%d) [%s] err=%s: %s",
                    attempt + 1, total_attempts, caller, type(exc).__name__, exc,
                )
                if attempt < len(_PROXY_RETRY_DELAYS):
                    await asyncio.sleep(_PROXY_RETRY_DELAYS[attempt])
        assert last_exc is not None
        raise last_exc

    async def complete(self, messages: list[dict], **kwargs) -> str:
        caller = _get_caller()
        orchestrator = kwargs.pop("orchestrator", False)
        # A content policy moves this call to another provider (usually the local
        # model); every step below must therefore use the routed provider.
        policy = kwargs.pop("content_policy", None)
        routed = self.with_content_policy({"content_policy": policy})
        provider = routed.config.primary_provider
        model = routed._build_model_string(provider, routed._active_model(orchestrator))
        max_tokens = kwargs.pop("max_tokens", routed.config.max_tokens)
        reasoning = kwargs.pop("reasoning", True)
        api_base = routed._get_api_base(provider)
        call_kwargs = {**kwargs}
        # Authored sampler presets may contain fields a provider rejects
        # (top_k on OpenAI, repetition_penalty, ...). Let litellm drop the
        # unsupported ones instead of failing the whole narrated turn.
        call_kwargs.setdefault("drop_params", True)
        call_kwargs.update(_reasoning_kwargs(provider, reasoning, model))
        if provider == LLMProvider.ANTHROPIC:
            messages = self._sanitize_messages_for_anthropic(messages)
        messages = self._prepare_cached_messages(messages, call_kwargs)
        if api_base and provider == LLMProvider.ANTHROPIC:
            messages, folded_cached = _fold_system_into_user(messages)
            if folded_cached:
                call_kwargs["extra_headers"] = {
                    **_CACHE_HEADERS,
                    **call_kwargs.get("extra_headers", {}),
                }
        if api_base:
            call_kwargs["api_base"] = api_base
            call_kwargs["api_key"] = routed._get_api_key(provider)
        if (api_base and provider == LLMProvider.ANTHROPIC
                and _has_cache_control(messages)):
            t0 = time.monotonic()
            resp = await self._complete_anthropic_sdk(
                messages, max_tokens, model, api_base,
                call_kwargs.get("extra_headers"), caller,
            )
            _log_call(caller + "(anthropic-sdk)", messages, max_tokens, resp,
                      time.monotonic() - t0, model=model)
            return resp.choices[0].message.content
        t0 = time.monotonic()
        try:
            # Merge instead of splatting twice: an explicit temperature= from the
            # caller must override the config default, and duplicate keywords
            # would raise TypeError before the request is even sent.
            response = await litellm.acompletion(
                model=model,
                messages=messages,
                max_tokens=max_tokens,
                **{**self._sampling_kwargs(model, provider), **call_kwargs},
            )
            _log_call(caller, messages, max_tokens, response, time.monotonic() - t0, model=model)
            text = response.choices[0].message.content
            if (self.config.local_fallback_on_refusal
                    and _looks_like_refusal(text or "")
                    and self.local_route_available()):
                # Passive nsfw routing, primary half: the upstream answered, but
                # only to copy out. Retry the same turn once on the local model.
                local = self.with_content_policy({"content_policy": "nsfw"})
                if local is not self:
                    logger.warning(
                        "LLM refusal on %s [%s] - retrying on the local model",
                        model, caller,
                    )
                    return await local.complete(messages, max_tokens=max_tokens,
                                                reasoning=reasoning, **kwargs)
            return text
        except Exception as exc:
            if routed is not self:
                # A policy turn on a dead local server degrades to the primary
                # instead of failing the turn outright (see with_content_policy).
                logger.warning(
                    "LLM policy route failed [%s] %s: %s - falling back to the primary provider",
                    caller, type(exc).__name__, exc,
                )
                return await self.complete(messages, max_tokens=max_tokens,
                                           reasoning=reasoning, **kwargs)
            if self.config.fallback_provider and self.config.fallback_model:
                # Complete the interrupted turn on the configured fallback. An
                # exception is not a refusal: the fallback provider usually can
                # answer, which is the whole point of configuring it.
                fallback_model = self._build_model_string(
                    self.config.fallback_provider, self.config.fallback_model
                )
                fb_api_base = self._get_api_base(self.config.fallback_provider)
                fb_kwargs = {**kwargs}
                fb_kwargs.setdefault("drop_params", True)
                # Pass the fallback model: Spark needs extra_body, and the old
                # call used the empty default, leaving thinking on for a fallback
                # model whose narration would then stall behind the reasoning.
                fb_kwargs.update(
                    _reasoning_kwargs(
                        self.config.fallback_provider, reasoning, fallback_model
                    )
                )
                if fb_api_base:
                    fb_kwargs["api_base"] = fb_api_base
                    fb_kwargs["api_key"] = self._get_api_key(self.config.fallback_provider)
                response = await litellm.acompletion(
                    model=fallback_model,
                    messages=messages,
                    max_tokens=self.config.max_tokens,
                    # The fallback provider has its own capability profile; using the
                    # primary model string here sent unsupported params (e.g.
                    # reasoning_effort to deepseek) on the retry path too.
                    **{**self._sampling_kwargs(fallback_model, self.config.fallback_provider), **fb_kwargs},
                )
                _log_call(caller, messages, max_tokens, response, time.monotonic() - t0, model=fallback_model)
                text = response.choices[0].message.content
                if (self.config.local_fallback_on_refusal
                        and _looks_like_refusal(text or "")
                        and self.local_route_available()):
                    # Passive nsfw routing, fallback half: the upstream error is
                    # not a refusal, so the configured fallback answers. If that
                    # answer is itself a refusal, the local model gets one try;
                    # a local refusal is final - there is nowhere left to go.
                    local = self.with_content_policy({"content_policy": "nsfw"})
                    if local is not self:
                        logger.warning(
                            "LLM refusal on %s [%s] - retrying on the local model",
                            model, caller,
                        )
                        return await local.complete(messages, max_tokens=max_tokens,
                                                    reasoning=reasoning, **kwargs)
                return text
            raise

    async def complete_routed(
        self, messages: list[dict], policy: str = "standard", **kwargs
    ) -> str:
        """`complete` under a content policy.

        The policy route is itself an explicit choice, so the answer it returns
        is the answer of this turn: no second opinion, no retry. An "nsfw" turn
        that fails on the local server already degrades to the primary inside
        `complete`.
        """
        router = self.with_content_policy({"content_policy": policy})
        return await router.complete(messages, **kwargs)

    async def stream(self, messages: list[dict], **kwargs) -> AsyncIterator[str]:
        caller = _get_caller()
        orchestrator = kwargs.pop("orchestrator", False)
        # A content policy moves the request to another provider (usually the
        # local model), so the whole preparation below must use that provider,
        # not the configured primary.
        policy = kwargs.pop("content_policy", None)
        routed = self.with_content_policy({"content_policy": policy})
        provider = routed.config.primary_provider
        model = routed._build_model_string(provider, routed._active_model(orchestrator))
        # The routed config owns the budget too: a local policy model usually runs
        # a smaller window than the cloud primary.
        max_tokens = kwargs.pop("max_tokens", routed.config.max_tokens)
        reasoning = kwargs.pop("reasoning", True)
        api_base = routed._get_api_base(provider)
        call_kwargs = {**kwargs}
        call_kwargs.setdefault("drop_params", True)
        call_kwargs.update(_reasoning_kwargs(provider, reasoning, model))
        if provider == LLMProvider.ANTHROPIC:
            messages = self._sanitize_messages_for_anthropic(messages)
        messages = self._prepare_cached_messages(messages, call_kwargs)
        if api_base and provider == LLMProvider.ANTHROPIC:
            messages, folded_cached = _fold_system_into_user(messages)
            if folded_cached:
                call_kwargs["extra_headers"] = {
                    **_CACHE_HEADERS,
                    **call_kwargs.get("extra_headers", {}),
                }
        if api_base:
            call_kwargs["api_base"] = api_base
            call_kwargs["api_key"] = routed._get_api_key(provider)
        # The block below is the CLIProxyAPI workaround (non-streaming). A local
        # OpenAI-compatible server streams SSE natively, so it falls through to
        # the normal streaming path at the end of this method.
        # A custom vendor endpoint (Spark and friends) speaks the OpenAI SSE
        # protocol natively, so it must not take the CLIProxyAPI non-streaming
        # workaround below. `live_stream` also tells the tail of this method to
        # forward frames as they arrive instead of buffering the whole answer.
        live_stream = bool(
            api_base
            and provider == LLMProvider.OPENAI
            and not _OPENAI_PROXY_URL
            and _custom_llm_url()
            and api_base.rstrip("/") == _custom_llm_url()
        )
        if api_base and provider != LLMProvider.LOCAL and not live_stream:
            # FASE 2: cached-form Anthropic requests go through the anthropic SDK
            # directly. litellm strips content-block cache_control, killing the cache.
            if provider == LLMProvider.ANTHROPIC and _has_cache_control(messages):
                t0 = time.monotonic()
                resp = await self._complete_anthropic_sdk(
                    messages, max_tokens, model, api_base,
                    call_kwargs.get("extra_headers"), caller,
                )
                _log_call(caller + "(anthropic-sdk)", messages, max_tokens, resp,
                          time.monotonic() - t0, model=model)
                content = resp.choices[0].message.content
                if content:
                    yield content
                return
            # CLIProxyAPI streaming adds extra fields that confuse litellm's
            # SSE parser, so fall back to non-streaming and yield the result.
            # Retry on transient proxy/upstream failures so a single hiccup
            # doesn't surface the hardcoded English fallback to the player.
            t0 = time.monotonic()
            last_exc: Exception | None = None
            response = None
            total_attempts = len(_PROXY_RETRY_DELAYS) + 1
            for attempt in range(total_attempts):
                try:
                    response = await litellm.acompletion(
                        model=model,
                        messages=messages,
                        max_tokens=max_tokens,
                        stream=False,
                        **{**self._sampling_kwargs(model), **call_kwargs},
                    )
                    last_exc = None
                    break
                except Exception as exc:
                    last_exc = exc
                    logger.warning(
                        "LLM proxy call failed (attempt %d/%d) [%s] err=%s: %s",
                        attempt + 1, total_attempts, caller, type(exc).__name__, exc,
                    )
                    if attempt < len(_PROXY_RETRY_DELAYS):
                        await asyncio.sleep(_PROXY_RETRY_DELAYS[attempt])
            if last_exc is not None:
                logger.error(
                    "LLM proxy call exhausted %d attempts [%s]; raising %s",
                    total_attempts, caller, type(last_exc).__name__, exc_info=last_exc,
                )
                raise last_exc
            _log_call(caller + "(stream→sync)", messages, max_tokens, response, time.monotonic() - t0, model=model)
            content = response.choices[0].message.content
            if content:
                yield content
            return
        t0 = time.monotonic()
        try:
            response = await litellm.acompletion(
                model=model,
                messages=messages,
                max_tokens=max_tokens,
                stream=True,
                **{**self._sampling_kwargs(model), **call_kwargs},
            )
        except Exception:
            # Local-first nsfw turn on a dead local server: the safety net runs it
            # on the primary provider rather than failing the turn outright.
            if routed is not self and self.config.primary_provider != provider:
                async for frame in self.stream(messages, max_tokens=max_tokens,
                                               reasoning=reasoning, **kwargs):
                    yield frame
                return
            raise
        output_chars = 0
        accumulated = ""
        first_delta_at: float | None = None
        # Frames are buffered until the end so a refusal that arrives as prose
        # can be replaced by the refusal frame instead of reaching the client as
        # narration. Nothing is lost for a normal answer: the text was never
        # going out before the terminal frame anyway (the SSE consumer reads
        # whole answers, not keystrokes).
        async for chunk in response:
            delta = chunk.choices[0].delta.content
            if delta:
                output_chars += len(delta)
                accumulated += delta
                if first_delta_at is None:
                    first_delta_at = time.monotonic() - t0
                if live_stream:
                    # The custom vendor is only ever reached through a caller
                    # that asked for increments, so the frame goes out now. The
                    # client's final replace still uses the accumulated text.
                    yield delta
        signal = self.refusal_signal(accumulated)
        if signal is not None:
            logger.warning(
                "🚫 LLM REFUSAL [%s] model=%s empty=%s - routing decision belongs to the caller",
                caller, model, not accumulated.strip(),
            )
            if not live_stream:
                yield signal
                return
        if accumulated and not live_stream:
            yield accumulated
        # For streaming, estimate tokens from output chars
        system_chars, total_chars = _count_message_chars(messages)
        elapsed = round(time.monotonic() - t0, 2)
        entry = {
            "caller": caller + "(stream)",
            "model": model,
            "input_tokens": total_chars // 4,
            "output_tokens": output_chars // 4,
            "cache_read": 0,
            "cache_creation": 0,
            "max_tokens": max_tokens,
            "elapsed_s": elapsed,
            "msg_count": len(messages),
            "system_chars": system_chars,
        }
        if _TRACE_ENABLED:
            entry["input"] = _trace_sections(messages)
            entry["output"] = accumulated
        _call_log.append(entry)
        logger.warning(
            "🔥 LLM CALL [%s] input≈%d output≈%d max=%d time=%.1fs ttft=%.1fs msgs=%d sys_chars=%d",
            entry["caller"], entry["input_tokens"], entry["output_tokens"],
            max_tokens, entry["elapsed_s"], first_delta_at or 0.0, len(messages), system_chars,
        )
        if not accumulated.strip():
            logger.error(
                "🚨 LLM EMPTY OUTPUT [%s] model=%s max_tokens=%d finish_reason=%s "
                "output_tokens=%d reasoning_tokens=%d — model spent the budget before writing an answer",
                entry["caller"], model, max_tokens, "", entry["output_tokens"], 0,
            )
        _dump_call(
            caller=caller + "(stream)",
            model=model,
            messages=messages,
            max_tokens=max_tokens,
            response_text=accumulated,
            input_tokens=total_chars // 4,
            output_tokens=output_chars // 4,
            elapsed=elapsed,
            streamed=True,
        )
