"""The streamed /api/game turn and the SSE frame protocol it speaks.

Prose always travels as 'event: narrative'; commands only as 'event: control'
with a JSON body ({"kind": ..., "value": ...}), so model output that happens to
start with a legacy tag can never execute anything in the browser. The compat
lane's [MODE]/[IMAGE]/[SUGGESTIONS] tags are translated server-side into
control frames here (see docs/review-2026-11-26.md P2-23 and
tests/api/test_sse_frames.py).

The routes_game facade mounts this module's router without a prefix, so POST
/api/game/action keeps the exact path, method, status codes and frame order it
had when this code lived in that single module.
"""
import asyncio
import json
import logging

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.api.routes_game_common import (
    _campaign_characters,
    _ensure_session,
    _event_store,
    _game_state_db_path,
    _llm,
    _load_world_for_campaign,
    _scenario_db_path,
    _sessions,
    _trace_store,
    apply_model_policy,
)
from app.db.event_store import EventType
from app.db.game_state_store import GameStateStore
from app.db.scenario_store import ScenarioStore
from app.engines.inventory_engine import InventoryEngine
from app.engines.llm_router import (
    LLMProvider,
    get_call_summary,
    get_call_trace,
    reset_call_log,
)
from app.services.action_service import ActionService
from app.services.narrative_service import LLMNarrator, TemplateNarrator
from app.services.scenario_interpolation import interpolate
from app.services.suggestions import suggestions_for_result, target_directive
from app.services.text_action_service import TextActionService

logger = logging.getLogger(__name__)

router = APIRouter()


class PlayerActionRequest(BaseModel):
    campaign_id: str = Field(..., min_length=1, max_length=64)
    scenario_tone: str = Field(default="", max_length=50000)
    language: str = Field(default="en", max_length=10)
    action: str = Field(..., min_length=1, max_length=20000)
    opening_narrative: str = Field(default="", max_length=50000)
    max_tokens: int = Field(default=2000, ge=256, le=8192)
    provider: str = Field(default="deepseek", max_length=20)
    model: str = Field(default="deepseek-v4-flash", max_length=64)
    temperature: float = Field(default=0.85, ge=0.0, le=2.0)
    combat_enabled: bool | None = None
    #: Optional character/entity the player is aiming this turn at. The rule
    #: lane binds the reaction to it; the narrator lane gets it as a directive.
    target_id: str = Field(default="", max_length=64)
    target_name: str = Field(default="", max_length=200)
    #: Explicit opt-in to the retired legacy lane. It exists only for a saved
    #: campaign whose world can no longer be provisioned; it is never chosen
    #: automatically, so a campaign cannot change its fact authority by itself.
    compat_mode: bool = False


# ---------------------------------------------------------------- unified lane
# The chat surface (/api/game/action) and the structured surface
# (/api/v1/campaigns/{id}/actions) share ONE authority: ActionService. A typed
# utterance is parsed into the same ActionRequest, decided by the same rule
# engine, committed in the same transaction and only then narrated.
#
# Sunset status (see app/services/game_session.py): GameSession.process_action
# is a RETIRED compatibility lane. It is reachable only when the client sends
# `compat_mode: true`, which exists for a saved campaign whose world cannot be
# provisioned. It is never selected automatically: the silent fallback was
# removed because it let one campaign be judged by two different fact models
# depending on whether a world happened to be bound.


#: SSE event names for the retired /game/action lane. Prose always travels as
#: `event: narrative`; commands only as `event: control` with a JSON body.
#: Before this split the client scanned every data line for "[IMAGE]" and
#: friends, so model output that happened to start with one of those tags was
#: executed as a command (load an arbitrary image, replace the prose, ...).
_CONTROL_EVENT = "control"
_NARRATIVE_EVENT = "narrative"

#: tag -> (kind, payload is JSON). Only whole chunks produced by the compat
#: session carry these tags; user-visible prose never does.
_LEGACY_CONTROL_PREFIXES: tuple[tuple[str, str, bool], ...] = (
    ("[SUGGESTIONS]", "suggestions", True),
    ("[TRUNCATE_CLEAN]", "narrative_replace", False),
    ("[USAGE]", "usage", True),
    ("[TRACE]", "trace", True),
    ("[JOURNAL]", "journal", True),
    ("[MODE]", "mode", False),
    ("[CRYSTAL]", "crystal", True),
    ("[PLOT_AUTO]", "plot_auto", True),
    ("[INVENTORY]", "inventory", True),
    ("[IMAGE]", "image", True),
)

_UNSET = object()


def _sse_event(event: str, data: str) -> str:
    return f"event: {event}\ndata: {data}\n\n"


def _sse_control(kind: str, value=_UNSET) -> str:
    body: dict = {"kind": kind}
    if value is not _UNSET:
        body["value"] = value
    return _sse_event(_CONTROL_EVENT, json.dumps(body, ensure_ascii=False))


def _sse_text(text: str) -> str:
    """One `narrative` event; a `data:` prefix on every source line.

    A bare newline would end the event and the client would silently drop the
    rest; the frontend re-joins the data lines with "\n", so the text survives.
    """
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    body = "".join(f"data: {line}\n" for line in lines)
    return f"event: {_NARRATIVE_EVENT}\n{body}\n"


def _legacy_control(chunk: str):
    """Translate a compat-lane tag chunk into (kind, value), or None for prose."""
    for prefix, kind, is_json in _LEGACY_CONTROL_PREFIXES:
        if not chunk.startswith(prefix):
            continue
        raw = chunk[len(prefix):]
        if not is_json:
            return kind, raw
        try:
            return kind, json.loads(raw)
        except (TypeError, ValueError):
            logger.warning("Dropping malformed compat SSE control %s", kind)
            return None
    return None


def _build_advisor():
    """The optional intent advisor, or None when the switch is off.

    Imported lazily: ``routes_engine`` imports this module, so a module-level
    import here would be circular. Off by default (ENGINE_INTENT_ADVISOR),
    and a router that cannot be built degrades to no advice rather than to a
    broken turn.
    """
    try:
        from app.api.routes_engine import _build_advisor as build

        return build()
    except Exception as exc:  # noqa: BLE001 - advice must never break a turn
        logging.getLogger(__name__).info("intent advisor unavailable: %s", exc)
    return None


def _unified_narrator(language: str, max_tokens: int):
    """Narrator for the chat lane, decided by the shared factory.

    `auto` uses the model only when one is actually reachable-by-configuration:
    a local NInfer server counts even with no cloud key, which is the normal
    setup on this machine. The router is per-narrator for the local provider so
    the request-scoped model policy applied to `_llm` cannot redirect it.
    """
    from app.services import narrator_factory

    if narrator_factory.narrator_choice("ENGINE_UNIFIED_NARRATOR") == "template":
        return TemplateNarrator()
    try:
        if narrator_factory.prefer_local():
            narrator, _provider = narrator_factory.build_narrator(
                "ENGINE_UNIFIED_NARRATOR",
                language=language or "zh",
                max_tokens=max(256, min(int(max_tokens or 600), 900)),
                temperature=0.9,
                timeout=60.0,
            )
            return narrator
        return LLMNarrator(
            _llm,
            max_tokens=max(256, min(int(max_tokens or 600), 900)),
            temperature=0.9,
            timeout=60.0,
            language=language or "zh",
        )
    except Exception:  # noqa: BLE001 - narrator setup must never block play
        logger.warning("Unified narrator setup failed; using template", exc_info=True)
        return TemplateNarrator()


def _knowledge_provider_for(scenario_store: ScenarioStore, campaign_id: str):
    """Read campaign-aware authored context without changing narration authority."""
    from app.services.narrative_service import scenario_play_context

    def provider(scenario_id: str):
        return scenario_play_context(scenario_store, scenario_id, campaign_id)

    return provider


class RulesLaneUnavailable(RuntimeError):
    """Raised when a campaign cannot be served by the rules lane at all.

    The message is the user-facing explanation: it is turned into a 409 by the
    action endpoint so the client can offer `compat_mode` explicitly instead
    of silently receiving a different game.
    """


def _unified_service(req: PlayerActionRequest):
    """Build the rules lane, or raise :class:`RulesLaneUnavailable`.

    Every campaign plays through the rules engine. The old behaviour here was a
    silent `return None` for campaigns without a world, which made
    `POST /api/game/action` fall through to the legacy LLM session: the same
    utterance was then judged by two different systems depending on whether a
    world happened to be bound. That switch is gone - a campaign that cannot be
    bound is reported, never quietly downgraded.
    """
    scenario_store = ScenarioStore(_scenario_db_path())
    game_store = GameStateStore(_game_state_db_path())
    try:
        # The optional intent advisor belongs on *this* lane: it is the only
        # one the web client calls (frontend/src/api.js posts to
        # /api/game/action). Without it here the switch was wired to a route
        # the UI never used, so a sentence no rule could read was always
        # refused even when a model was configured and reachable.
        service = TextActionService(
            game_store,
            scenario_store=scenario_store,
            advisor=_build_advisor(),
        )
        state = game_store.get_state(req.campaign_id)
        try:
            if state is not None:
                world = game_store.get_world(state.world_id)
            else:
                # Binds an authored world for the scenario, or creates a
                # validated starter one, so a new campaign never leaves the
                # rules lane (the legacy session cannot see this state).
                world = service.bindable_world(req.campaign_id)
        except LookupError:
            world = None
        if world is None and state is not None:
            # The campaign keeps its progress; only the world document went away.
            try:
                world = service._world_for_state(state, req.campaign_id)
            except LookupError:
                world = None
        if world is None:
            raise RulesLaneUnavailable(
                "This campaign has no rules world and none could be provisioned. "
                "Logs, crystals and journal stay readable; to keep playing, rebind "
                "a world in the scenario editor, or resend the action with "
                "compat_mode=true to run the retired legacy lane on purpose."
            )
        service.action_service = ActionService(
            game_store,
            narrator=_unified_narrator(req.language or "zh", req.max_tokens),
            context_provider=_knowledge_provider_for(scenario_store, req.campaign_id),
        )
        return service, scenario_store
    except RulesLaneUnavailable:
        game_store.close()
        scenario_store.close()
        raise
    except (LookupError, ValueError, OSError, RuntimeError) as exc:
        game_store.close()
        scenario_store.close()
        logger.warning(
            "Rules lane could not start for campaign %s: %s", req.campaign_id, exc,
            exc_info=True,
        )
        raise RulesLaneUnavailable(
            f"The rules engine could not start for this campaign ({type(exc).__name__}: {exc})."
        ) from exc


def _mirror_unified_turn(req, before, result: dict) -> None:
    """Project one committed rules turn into the legacy readable timeline.

    These events are a *view* of the authoritative state, written after the
    transaction committed. They let the existing UI, journal and context
    rebuild keep working without giving them any authority.
    """
    try:
        state = result.get("state") or {}
        narrative = result.get("narrative") or {}
        text = narrative.get("text") or ""
        _event_store.append(
            campaign_id=req.campaign_id,
            event_type=EventType.PLAYER_ACTION,
            payload={"text": req.action},
            narrative_time_delta=0,
            location=state.get("location_id") or "current",
            entities=[],
        )
        if text:
            _event_store.append(
                campaign_id=req.campaign_id,
                event_type=EventType.NARRATOR_RESPONSE,
                payload={"text": text},
                narrative_time_delta=0,
                location=state.get("location_id") or "current",
                entities=[],
            )
        world_id = state.get("world_id")
        world = _get_state_world(world_id) if world_id else None
        if world is None:
            return
        names = {item.id: item.name for item in world.items}
        before_inv = dict(before.inventory) if before is not None else {}
        after_inv = dict(state.get("inventory") or {})
        # InventoryEngine is a stateless view over the event store: one instance
        # per mirror call keeps that explicit.
        inventory = InventoryEngine(event_store=_event_store)
        for item_id, count in after_inv.items():
            delta = int(count) - int(before_inv.get(item_id, 0))
            name = names.get(item_id, item_id)
            if delta > 0:
                inventory.add_item(req.campaign_id, name, "rules", "确定性规则")
            elif delta < 0:
                inventory.lose_item(req.campaign_id, name)
        for item_id, count in before_inv.items():
            if item_id not in after_inv and int(count) > 0:
                inventory.lose_item(req.campaign_id, names.get(item_id, item_id))
    except Exception:  # noqa: BLE001 - the turn is already committed
        logger.warning("Could not mirror unified turn events", exc_info=True)


def _get_state_world(world_id: str):
    try:
        store = GameStateStore(_game_state_db_path())
        try:
            return store.get_world(world_id)
        finally:
            store.close()
    except Exception:  # noqa: BLE001 - projection only
        return None


def _next_step_suggestions(req: PlayerActionRequest, result: dict) -> list[dict]:
    """Three advisory next steps for a rule-lane turn (never committed).

    Everything comes from the state the turn just committed: the room the
    player is standing in, the exits the rules would actually let them walk,
    the doors still shut and their keys, and the people who are *here*. The
    whole helper used to hand the builder the authored world, so the buttons
    described a room the player had already left and offered walks a locked
    door would refuse. `suggestions_for_result` now owns that derivation for
    both API lanes, so there is one answer instead of two.
    """
    payload = result if isinstance(result, dict) else {}
    world = payload.get("world")
    if world is None:
        world = _load_world_for_campaign(req.campaign_id)
    return suggestions_for_result(
        {**payload, "world": world},
        characters=_campaign_characters(req.campaign_id),
        language=req.language or "zh",
    )


async def _unified_event_stream(req: PlayerActionRequest, service, scenario_store):
    """SSE adapter: commit first, then describe, then stream one narrative."""
    reset_call_log()
    game_store = service.game_store
    try:
        before = game_store.get_state(req.campaign_id)
        # The turn commits inside the task; prose reaches the player through the
        # queue as the model writes it, so the first words arrive while the rest
        # of the answer is still being generated. Nothing is sent twice: the
        # final `[TRUNCATE_CLEAN]` event replaces the incremental copy with the
        # authoritative, cleaned text below.
        queue: "asyncio.Queue[str]" = asyncio.Queue()

        def on_delta(piece: str) -> None:
            if piece:
                queue.put_nowait(piece)

        task = asyncio.create_task(
            service.execute(req.campaign_id, req.action, on_delta=on_delta)
        )
        streamed = 0
        try:
            while True:
                getter = asyncio.ensure_future(queue.get())
                done, _pending = await asyncio.wait(
                    {getter, task}, return_when=asyncio.FIRST_COMPLETED
                )
                if getter in done:
                    piece = getter.result()
                    streamed += len(piece)
                    yield _sse_text(piece)
                    continue
                getter.cancel()
                break
            # Anything the producer queued just before finishing belongs to the
            # player too; only then is the result safe to read.
            while not queue.empty():
                piece = queue.get_nowait()
                streamed += len(piece)
                yield _sse_text(piece)
            error = None if task.cancelled() else task.exception()
        except asyncio.CancelledError:
            task.cancel()
            raise
        if error is None and task.cancelled():
            yield _sse_control("done")
            return
        if isinstance(error, LookupError):
            # The turn never started: show the reason, then close the stream the
            # same way a normal turn does so the reader stops waiting.
            yield _sse_control("error", f"无法继续：{error}")
            yield _sse_control("done")
            return
        if error is not None:
            raise error
        payload = task.result()
        result = payload.get("result") or {}
        narrative = result.get("narrative") or {}
        text = (narrative.get("text") or "").strip()
        if not text:
            if narrative.get("status") == "failed":
                detail = narrative.get("error") or "未知错误"
                text = (
                    f"（本回合叙事生成失败：{detail}。行动结果与状态已经提交，"
                    f"当前状态版本 {result.get('state_version')}。）"
                )
            elif result.get("status") == "rejected":
                text = result.get("message") or "这件事没有发生。"
            elif result.get("status") == "duplicate":
                text = "这条行动之前已经处理过，本次没有产生新的变化。"
        if streamed and text:
            # The incremental copy above was raw model output; this replaces it
            # with the same cleaned prose a non-streamed turn would have sent.
            yield _sse_control("narrative_replace", text)
        elif text:
            yield _sse_text(text)
        _mirror_unified_turn(req, before, result)
        # The rule lane never asks the model for next steps, so without this the
        # player would sit in front of an empty input box with no options.
        next_steps = _next_step_suggestions(req, result)
        if next_steps:
            yield _sse_control("suggestions", next_steps)
        summary = get_call_summary()
        yield _sse_control("usage", summary)
        trace = get_call_trace()
        if trace:
            try:
                _trace_store.append(req.campaign_id, action=req.action, entries=trace, summary=summary)
            except (AttributeError, KeyError, TypeError, ValueError, OSError) as exc:
                logger.warning("Failed to persist LLM trace for campaign %s: %s", req.campaign_id, exc)
        yield _sse_control("done")
    finally:
        try:
            game_store.close()
        finally:
            scenario_store.close()


@router.post("/action")
async def player_action(req: PlayerActionRequest):
    # Apply the user's LLM settings per-request first: both lanes narrate with
    # the same router, and the unified lane has no legacy session to configure.
    try:
        provider = LLMProvider(req.provider)
    except ValueError:
        provider = _llm.config.primary_provider
    apply_model_policy(provider, req.model)
    _llm.config.temperature = req.temperature
    _llm.config.max_tokens = req.max_tokens

    # The rules lane is the only automatic path: the utterance is parsed,
    # decided and committed by the rule engine, and only then narrated.
    if not req.compat_mode:
        try:
            service, scenario_store = _unified_service(req)
        except RulesLaneUnavailable as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        # Drop the cached legacy session so returning to it rebuilds from events.
        _sessions.pop(req.campaign_id, None)
        return StreamingResponse(
            _unified_event_stream(req, service, scenario_store),
            media_type="text/event-stream",
        )

    # Retired lane, reachable only through an explicit compat_mode request.
    # Its prose can no longer mutate items: see app/engines/item_proposals.py.
    session = _ensure_session(req.campaign_id)
    # Update session with request-specific values that may differ per action.
    # The frontend may send the raw tone template — re-interpolate against the
    # session's setup answers so {var} tokens never reach the narrator.
    if req.scenario_tone:
        session.scenario_tone = interpolate(
            req.scenario_tone, session._setup_answers,
            context=f"campaign:{req.campaign_id}:tone",
        )
    session.language = req.language or session.language
    if req.combat_enabled is not None:
        session.set_combat_enabled(req.combat_enabled)
    # A turn aimed at a named character: the free-form lane has no rule engine
    # to bind the reaction, so the binding has to be stated in the prompt.
    if req.target_name:
        directive = target_directive(req.target_name, req.language or session.language)
        if directive:
            # Scenario tone is the one per-session instruction block the
            # narrator already receives; append rather than replace so the
            # world's own directions survive.
            base_tone = getattr(session, "scenario_tone", "") or ""
            session.scenario_tone = (
                f"{base_tone}\n\n{directive}" if base_tone else directive
            )

    async def event_stream():
        reset_call_log()
        async for chunk in session.process_action(req.action, max_tokens=req.max_tokens):
            text = str(chunk)
            control = _legacy_control(text)
            if control is not None:
                yield _sse_control(*control)
                continue
            yield _sse_text(text)
        # Per-turn token summary. Reflects the synchronous calls drained by the
        # stream (detect_mode + narrator, ~90% of the turn's tokens); fire-and-forget
        # side effects log separately and are not in this snapshot.
        summary = get_call_summary()
        logger.warning(
            "📊 ACTION COMPLETE: %d LLM calls, %d input, %d output, "
            "%d cache_read, %d cache_creation, %.1fs total",
            summary["call_count"], summary["total_input_tokens"],
            summary["total_output_tokens"], summary["total_cache_read_tokens"],
            summary["total_cache_creation_tokens"], summary["total_time_s"],
        )
        # Typed frame: the client no longer scans prose for control tags.
        yield _sse_control("usage", summary)
        # Full per-call trace (input sections + output) so the devtools panel can
        # show exactly what each synchronous call sent. json.dumps escapes newlines,
        # so the whole payload stays on one SSE data line.
        trace = get_call_trace()
        if trace:
            try:
                _trace_store.append(req.campaign_id, action=req.action, entries=trace, summary=summary)
            except (AttributeError, KeyError, TypeError, ValueError, OSError) as exc:
                logger.warning("Failed to persist LLM trace for campaign %s: %s", req.campaign_id, exc)
        yield _sse_control("trace", trace)
        yield _sse_control("done")

    return StreamingResponse(event_stream(), media_type="text/event-stream")
