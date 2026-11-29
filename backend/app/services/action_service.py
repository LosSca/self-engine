"""Unified action pipeline: the one entry point that changes game state.

Order of operations for one request:
  1. validate the request payload (Pydantic, at the API boundary)
  2. idempotency: a known request_id is replayed, never re-applied
  3. load the authoritative state and its world
  4. rules decide the outcome (deterministic, no LLM, no mutation)
  5. rejected -> explain the refusal, persist the request row, state untouched
  6. accepted -> apply effects, fire events, advance quests on a copy
  7. commit state + request row + domain events in ONE transaction, guarded by
     a compare-and-set on the version the turn was decided from
  8. narrate the turn that is now durable (prose only; cannot change state)

Narration deliberately runs after the commit. It is the expensive part of a turn,
and a turn that loses the compare-and-set race is decided again before any prose
exists, so a lost race costs no model call and no prose describing a version the
database rejected. The narrator receives the committed state and has no write
access. If it raises, times out, or invents a reward the rules did not award, the
prose is replaced by a deterministic description of what actually happened
(NarrativeResult.model == "fallback") and the reason is kept in .error. The turn
stays committed either way, and the outcome - prose written, or prose failed - is
recorded as a narrator.response / narrative.failed domain event next to the change
it describes.
"""
from __future__ import annotations

import contextvars
import inspect
import logging
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from app.db.game_state_store import GameStateStore, StateConflictError
from app.utils.time import utcnow
from app.engines.event_engine import (
    Fact,
    apply_effects,
    condition_holds,
    entity_location,
    run_triggered_events,
)
from app.engines.quest_engine import advance_quests
from app.engines.game_clock import Clock, advance_state, duration_minutes
from app.engines.world_scheduler import catch_up_minute, plan_tick, run_tick
from app.engines.rules_engine import RulesEngine
from app.engines.story_engine import StoryStatus, advance_storyline
from app.models.game import (
    ActionResult,
    ActionRequest,
    Condition,
    Effect,
    GameState,
    NarrativeResult,
    RuleOutcome,
    WorldDefinition,
)
from app.models.knowledge import ScenarioPlayContext
from app.services.knowledge_service import build_context
from app.services.narrative_service import (
    TemplateNarrator,
    capture_diagnostics,
    preset_router,
    render_fallback,
)
from app.services.summary_service import SUMMARY_EVERY_TURNS, summarize


logger = logging.getLogger(__name__)

#: True while this turn is itself the town's answer to a player turn. A
#: contextvar rather than a set: an NPC turn runs inside the player's task, so
#: a concurrent campaign in another request is unaffected.
_ATTENDANCE: contextvars.ContextVar[bool] = contextvars.ContextVar(
    "attendance_in_progress", default=False
)


def default_narrator_prompt() -> str:
    """用户写在设置里的全局写作/文风指令（没有时为空串）。

    读的是同一个 sqlite 设置表，失败不影响叙事：设置只是风格偏好，
    绝不能让一局游戏因为读设置出错而中断。
    """
    try:
        from app.db.prefs_store import get_prefs_store

        store = get_prefs_store()
        try:
            value = store.get("default_narrator_prompt", "")
        finally:
            store.close()
    except Exception:  # noqa: BLE001 - style preferences are advisory
        return ""
    return value if isinstance(value, str) else ""


_STYLE_LABELS = {
    "concise": "用短句、信息密度高，少形容词，节奏快。",
    "balanced": "叙事自然，描写与推进各半。",
    "literary": "用文学化的长句与意象，允许细腻的环境与心理描写。",
    "gothic": "阴郁、潮湿、压抑的氛围，感官细节偏冷。",
    "wuxia": "武侠笔法：动作干脆、场面有江湖气，少解释多呈现。",
    "pulp": "通俗冒险小说节奏：悬念密集、每段都推进冲突。",
}

_PERSPECTIVE_LABELS = {
    "second": "第二人称（你），主角由玩家扮演。",
    "third": "第三人称，叙述主角的行动。",
    "first": "第一人称，以主角口吻叙述。",
}

_LENGTH_LABELS = {
    "short": "每次叙事控制在 2 段以内。",
    "medium": "每次叙事 3-5 段。",
    "long": "每次叙事可以更长，允许分场景铺陈。",
}


def _prefs() -> Dict[str, Any]:
    """一次性读出叙事相关的偏好（缺失时返回空字典）。"""
    try:
        from app.db.prefs_store import get_prefs_store

        store = get_prefs_store()
        try:
            return store.all() or {}
        finally:
            store.close()
    except Exception:  # noqa: BLE001 - style preferences are advisory
        return {}


def narrator_style_notes(prefs: Optional[Dict[str, Any]] = None) -> List[str]:
    """把设置里的风格开关翻译成几行提示词（不改变任何规则判定）。"""
    values = _prefs() if prefs is None else prefs
    notes: List[str] = []
    style = values.get("narrator_style")
    if isinstance(style, str):
        style_text = style.strip()
        if style_text in _STYLE_LABELS:
            notes.append(_STYLE_LABELS[style_text])
        elif style_text:
            # 设置页允许直接写自定义风格；这里按自由文本追加，长度与 prefs 上限一致。
            notes.append(f"叙事风格要求：{style_text[:60]}")
    perspective = values.get("narrator_perspective")
    if perspective in _PERSPECTIVE_LABELS:
        notes.append(_PERSPECTIVE_LABELS[perspective])
    length = values.get("narrator_length")
    if length in _LENGTH_LABELS:
        notes.append(_LENGTH_LABELS[length])
    if values.get("narrator_show_rules"):
        notes.append("可以在叙事里简短点出判定结果（例如「察觉检定失败」），但不要输出数值表。")
    if values.get("narrator_allow_ooc"):
        notes.append("允许用 [] 包裹的场外提示与玩家交流。")
    hint = values.get("narrator_language_hint")
    if isinstance(hint, str) and hint.strip():
        notes.append(f"语气参考：{hint.strip()[:200]}")
    extra = values.get("narrator_extra_rules")
    if isinstance(extra, str) and extra.strip():
        # 用户自己写的额外要求排在最后，与内置开关冲突时以它为准。
        notes.append(f"额外要求：{extra.strip()[:800]}")
    return notes


def _now() -> str:
    return utcnow().isoformat()


#: Which authoritative fact an author-asserted call records from the world.
#: These are the same fact kinds events, quests and the rules engine speak.
FACT_KINDS = {
    "reach": "reach_location",
    "flag": "flag",
    "obtain": "item_gained",
    "open": "door_opened",
    "quest_progress": "quest_progress",
}


def _diagnostics_payload(narrative: NarrativeResult) -> Dict[str, Any]:
    """Describe the narrator call for a stored event, compactly.

    The block excerpts are kept: they are the only record of what the model
    was told, and without them a reviewer cannot explain a surprising line
    after the scenario has been edited. They are already truncated by
    `capture_diagnostics`, so the row stays small.
    """
    diagnostics = getattr(narrative, "diagnostics", None)
    if diagnostics is None:
        return {}
    payload = diagnostics.model_dump(mode="json")
    # An empty capture is not worth a row of nulls.
    if not diagnostics.blocks and not diagnostics.provider and not diagnostics.skipped:
        return {}
    return payload

def _settled_event_rows(
    executions, quest_updates, version: int
) -> List[Dict[str, Any]]:
    """Domain-event rows for what one settled batch triggered.

    Shared by the turn lane and the author/debug lane so both leave the same
    audit trail in the event store.
    """
    rows: List[Dict[str, Any]] = []
    for execution in executions:
        rows.append(
            {
                "event_type": f"event.{execution.status}",
                "payload": {
                    "event_id": execution.event_id,
                    "name": execution.name,
                    "reason": execution.reason,
                    "effects": [e.model_dump(mode="json") for e in execution.effects],
                    "branch": execution.branch,
                    "parent_event_id": execution.parent_event_id,
                    "depth": execution.depth,
                },
                "state_version": version,
            }
        )
    for update in quest_updates:
        if update.error:
            quest_type = "quest.reward_failed"
        elif update.status == "completed":
            quest_type = "quest.completed"
        elif update.status == "failed":
            quest_type = "quest.failed"
        else:
            quest_type = "quest.progressed"
        payload = {"quest_id": update.quest_id, "objectives": update.objectives}
        if update.error:
            payload["error"] = update.error
        if update.rewards_applied:
            payload["rewards"] = [
                effect.model_dump(mode="json") for effect in update.rewards_applied
            ]
        rows.append(
            {
                "event_type": quest_type,
                "payload": payload,
                "state_version": version,
            }
        )
    return rows


@dataclass
class _NarrationInput:
    """Everything narration needs that is settled while the turn is decided.

    These values are computed inside ``_apply`` (the storyline advance is part of
    deciding the turn, not of presenting it) but consumed only after the commit.
    Passing them along keeps narration on the durable side of the write without
    evaluating the storyline twice.
    """

    play: Optional[ScenarioPlayContext] = None
    active_node: Optional[str] = None
    armed_packs: List[str] = field(default_factory=list)
    quest_updates: List[Any] = field(default_factory=list)
    summary: str = ""

def _committed_outcome(result: ActionResult) -> RuleOutcome:
    """The rule outcome a committed turn actually produced.

    Narration runs after the commit now, so the ``RuleOutcome`` that decided the
    turn is no longer in scope. The committed result carries everything the
    narrator may legitimately claim: the engine code, the message and the
    effects that were applied. Rebuilding it here keeps a failed model call
    degrading to a deterministic description (``_degrade_story`` keys off
    ``outcome.ok``) instead of silently dropping the prose.
    """
    return RuleOutcome(
        ok=True,
        code=result.code or "applied",
        message=result.message or "",
        effects=list(result.effects_applied or []),
    )

def _recap_line(state: GameState, narrative: NarrativeResult) -> str:
    """The one-line recap a narrated turn contributes to the long-term summary."""
    text = (narrative.text or "").strip() if narrative is not None else ""
    if not text:
        return ""
    return f"[T{state.turn}] {text[:200]}"


def _diagnostics_payload(narrative: NarrativeResult) -> Dict[str, Any]:
    """Serialise the capture a narrator attached to its answer.

    The diagnostics are kept next to the prose - or next to the failure - so the
    debug panel can show the route, the sampling and the blocks a turn was
    actually given, long after the narrator object is gone.
    """
    capture = getattr(narrative, "diagnostics", None)
    if capture is None:
        return {}
    try:
        return capture.model_dump(mode="json")
    except AttributeError:
        return dict(capture) if isinstance(capture, dict) else {}

def _narration_events(
    request: ActionRequest,
    state: GameState,
    result: ActionResult,
    narrative: NarrativeResult,
) -> List[Dict[str, Any]]:
    """The domain events a narration leaves behind, appended after the commit.

    ``narrator.response`` marks prose that was actually written;
    ``narrative.failed`` records that the narrator did not deliver, next to the
    change it failed to describe. A skipped narration records nothing, because
    "the caller asked for no prose" is not an event.
    """
    status = getattr(narrative, "status", "") or ""
    if status == "skipped":
        return []
    if status == "ok":
        # ``text`` is the prose itself, not a summary of it: the recap channel
        # reads this event back as what the narrator said, and it is the only
        # place that prose is stored once the narrator object is gone.
        return [
            {
                "event_type": "narrator.response",
                "state_version": state.version,
                "payload": {
                    "request_id": request.request_id,
                    "action": request.action,
                    "model": getattr(narrative, "model", ""),
                    "text": narrative.text or "",
                    "chars": len(narrative.text or ""),
                    "diagnostics": _diagnostics_payload(narrative),
                    "state_version": state.version,
                },
            }
        ]
    return [
        {
            "event_type": "narrative.failed",
            "state_version": state.version,
            "payload": {
                "request_id": request.request_id,
                "action": request.action,
                "status": status,
                "model": getattr(narrative, "model", ""),
                "error": getattr(narrative, "error", ""),
                # The capture travels with the failure: it is what tells a
                # reviewer which route and what prompt produced it.
                "diagnostics": _diagnostics_payload(narrative),
                "message": result.message,
                "state_version": state.version,
            },
        }
    ]


class ActionService:
    """Deterministic, transactional action processing."""

    def __init__(
        self,
        store: GameStateStore,
        rules: Optional[RulesEngine] = None,
        narrator=None,
        context_provider=None,
        history_provider=None,
        settled_sink=None,
        clock_paused=None,
        tick_handlers: Optional[Dict[str, Any]] = None,
        tick_advice: Optional[Callable[[Any], Any]] = None,
        event_store=None,
    ):
        self.store = store
        self.rules = rules or RulesEngine()
        self.narrator = narrator or TemplateNarrator()
        #: Callable[[scenario_id], Optional[ScenarioPlayContext]] - authored
        #: knowledge, play mode and model preset for a world's scenario.
        self.context_provider = context_provider
        #: Callable[[campaign_id, GameState], Sequence[dict]] - read-only recap of
        #: what this campaign has already committed. Injected by the API layer so
        #: the domain service never reaches into the event store directly.
        self.history_provider = history_provider
        #: Callable[[str], bool] - whether the campaign's clock is frozen. A
        #: paused campaign is one the player left; time must not move in it.
        self.clock_paused = clock_paused
        #: The event stream NPC minds are stored in (`NPC_THOUGHT` events).
        #: Optional: a service without one simply records no minds.
        self.event_store = event_store
        #: Callable[[str, GameState, str], None] - runs after a turn commits,
        #: outside the transaction. Only for work that may fail freely: the
        #: knowledge graph mirrors prose and must never roll a turn back.
        self.settled_sink = settled_sink
        #: `{kind: handler}` for events that come due while an action's own
        #: elapsed time passes (see `_tick_with_clock`). Empty means only the
        #: clock advances and the events are recorded, not interpreted.
        self.tick_handlers = dict(tick_handlers or {})
        #: How many scheduled events to apply inside one turn's commit. The
        #: loop never advances the clock past the action's own cost, so this is
        #: a safety valve against a pathological schedule, not a time cap.
        self.max_ticks_per_action = 32
        #: Callable[[ActionService], Any] - called after a committed turn, once
        #: the world has had its say. It may only propose (it gets a service it
        #: cannot lie through: every proposal is an ordinary ActionRequest), so
        #: it can never write state. None means nobody is asked.
        self.tick_advice: Optional[Callable[[Any], Any]] = tick_advice
        #: Callable[[ActionService, str], Awaitable] - lets the NPCs of a world
        #: take their turn after a committed action. They go through this very
        #: service, so an NPC is held to the same rules and the same transaction
        #: boundary as the player; injected rather than imported to keep the
        #: dependency pointing one way.
        self.npc_round = None
        #: Puts the next days of authored routines on the calendar. Injected for
        #: the same reason as `npc_round`: this module knows *what* a turn
        #: costs, not what a town's day looks like.
        self.npc_clock = None

    def _commit_turn(
        self,
        *,
        request: ActionRequest,
        payload: Dict[str, Any],
        result: ActionResult,
        state: GameState,
        base_version: int,
        events: List[Dict[str, Any]],
        fired_ids: List[str],
    ) -> None:
        """Write the turn and the world events it carried in ONE transaction.

        Marking a due event as fired has to travel with the state it produced:
        commit them separately and a crash between the two re-fires the event on
        the next turn, which duplicates its effects in the authority.
        """
        if fired_ids:
            self.store.commit_simulation_tick(
                campaign_id=request.campaign_id,
                request_id=request.request_id,
                request_payload=payload,
                result_payload=result.model_dump(mode="json"),
                state=state,
                events=events,
                fired_event_ids=fired_ids,
                expected_version=base_version,
            )
            return
        self.store.commit_action(
            campaign_id=request.campaign_id,
            request_id=request.request_id,
            request_payload=payload,
            status="applied",
            result_payload=result.model_dump(mode="json"),
            state=state,
            events=events,
            expected_version=base_version,
        )

    def _queue_ticks(
        self,
        campaign_id: str,
        state: GameState,
        schedules: List[Dict[str, Any]],
    ) -> None:
        """Persist the follow-up events a tick asked to leave for later.

        Runs after the transaction that recorded the tick. A failure here is
        logged, not raised: the turn really did happen, and losing one future
        intention must not turn a successful action into an error.
        """
        if self.store is None or not schedules:
            return
        stamp = int(state.day or 0) * 1440 + int(state.minute or 0)
        for entry in schedules:
            try:
                kind = str(entry.get("kind") or "")
                if not kind:
                    continue
                self.store.schedule_event(
                    campaign_id,
                    due_abs_minute=int(entry.get("due_abs_minute", stamp)),
                    kind=kind,
                    payload=dict(entry.get("payload") or {}),
                    priority=int(entry.get("priority", 100)),
                    created_abs_minute=stamp,
                )
            except (OSError, ValueError, TypeError, KeyError) as exc:
                logger.warning(
                    "could not queue a follow-up event for %s: %s", campaign_id, exc
                )

    # ------------------------------------------------------------------ utils
    @staticmethod
    def _payload(request: ActionRequest) -> Dict[str, Any]:
        """Gameplay identity of the request, used for idempotency.

        Presentation flags such as `narrate` are deliberately excluded: asking
        for narration on a replay must not turn the replay into a conflict.
        """
        payload = request.model_dump(mode="json", exclude_none=True)
        payload.pop("narrate", None)
        return payload

    @staticmethod
    def _load_result(row: Dict[str, Any]) -> ActionResult:
        try:
            return ActionResult.model_validate(row["result"])
        except Exception:  # noqa: BLE001 - stored shape may predate a model change
            return ActionResult(
                request_id=row["request_id"],
                campaign_id=row["campaign_id"],
                status=row["status"],
                action=str(row.get("request", {}).get("action", "")),
                actor_id=str(row.get("request", {}).get("actor_id", "player")),
                actor_type=str(row.get("request", {}).get("actor_type", "player")),
                state_version=row.get("state_version", 0),
            )

    async def _tick_with_clock(
        self,
        state: GameState,
        target_minutes: int,
        *,
        advice: Any = None,
    ) -> Tuple[int, List[Dict[str, Any]], List[Dict[str, Any]], List[str]]:
        """Apply whatever comes due while this action's own time passes.

        Returns `(minutes_actually_used, domain_events, new_schedules,
        fired_event_ids)`.

        Every event is applied at the state as it stands when the clock reaches
        that event's minute: the loop re-plans after each hop, so a handler that
        changes the world invalidates a plan built before it ran. The reported
        duration never exceeds the verb's own cost - a sleep of two hours is two
        hours, even if the forge it passes opened at nine.

        With nothing scheduled this is a single lookup, which is why it can sit
        inside the commit path.
        """
        if self.store is None:
            return target_minutes, [], [], []
        campaign_id = state.campaign_id
        if target_minutes > 0:
            try:
                if self.store.next_due_minute(campaign_id) is None:
                    return target_minutes, [], [], []
            except (OSError, ValueError) as exc:
                logger.warning("could not read the schedule for %s: %s", campaign_id, exc)
                return target_minutes, [], [], []

        handlers = self.tick_handlers
        events: List[Dict[str, Any]] = []
        schedules: List[Dict[str, Any]] = []
        fired_ids: List[str] = []
        start_abs = Clock.from_state(state).abs_minute
        target_abs = start_abs + max(0, target_minutes)
        proposed = False
        # The loop must run at least once when there is a planner: a turn that
        # takes no time still happens, and the town still answers it.
        hops = self.max_ticks_per_action if advice is not None else 1
        for _hop in range(hops):

            reached = Clock.from_state(state).abs_minute
            if advice is not None and not proposed:
                proposed = True
                # Once per turn, before the first hop: the planner's answer is
                # "what should happen next", not a running commentary on every
                # minute the clock passes. It is consulted with the clock
                # already spent and the state already solved, so what it
                # proposes is later than the turn it answers.
                produced = advice(self, state)
                if hasattr(produced, "__await__"):
                    await produced
            stop = catch_up_minute(self.store, campaign_id, target_abs)
            if stop <= reached:
                break
            # The events due at `stop` run at `stop`, and this tick is the step
            # that carries the clock there. Ordering is by minute, then priority,
            # then insertion, so the loop ends only when it has reached the
            # target or run dry - never because the next event looked 'earlier
            # than now', which is what being due next means.
            plan = plan_tick(self.store, campaign_id, stop)
            if plan.empty:
                break
            ticked, fired, scheduled, _ids = await run_tick(
                self.store,
                state,
                plan,
                handlers,
                from_abs_minute=reached,
                to_abs_minute=min(stop, target_abs),
            )
            # _apply owns `state`; the tick decides what the world did, so its
            # result is folded back in rather than rebinding the name (which the
            # rest of the turn would never see). The tick already placed the
            # clock at the event it ran, so the caller's own duration has to be
            # measured from there - otherwise a sleep that passes a shift counts
            # its minutes twice.
            for field_name in type(ticked).model_fields:
                if field_name in ("version", "turn", "updated_at", "day", "minute"):
                    continue
                setattr(state, field_name, getattr(ticked, field_name))
            state.day = ticked.day
            state.minute = ticked.minute
            reached_abs = Clock.from_state(ticked).abs_minute
            # The tick placed the clock at the event, so what is left of the
            # turn is measured from there. Whatever is left is spent by the
            # caller (advance_state), and a further hop may be needed for an
            # event that came due between here and the target.
            target_minutes = max(0, target_abs - reached_abs)
            events.extend(fired)
            schedules.extend(scheduled)
            fired_ids.extend(_ids)
        return target_minutes, events, schedules, fired_ids

    def _base(self, request: ActionRequest) -> Dict[str, Any]:
        return dict(
            request_id=request.request_id,
            campaign_id=request.campaign_id,
            action=request.action,
            actor_id=request.actor_id,
            actor_type=request.actor_type,
            target_id=request.target_id,
        )

    # -------------------------------------------------------------- context
    def _focus_tokens(
        self, world: WorldDefinition, state: GameState, request: ActionRequest
    ) -> List[str]:
        """Place, present NPCs and the target: who this turn can 'see'."""
        focus = [state.location_id] if state.location_id else []
        for entity in world.entities:
            if entity.kind == "object":
                continue
            if entity_location(state, world, entity.id) != state.location_id:
                continue
            if not condition_holds(
                state, world, Condition(kind="entity_alive", target=entity.id)
            ):
                continue
            focus.append(entity.id)
        if request.target_id:
            focus.append(request.target_id)
        seen: set[str] = set()
        ordered: List[str] = []
        for token in focus:
            key = token.strip().casefold()
            if key and key not in seen:
                seen.add(key)
                ordered.append(token)
        return ordered

    def _load_play_context(
        self, world: WorldDefinition, campaign_id: str = ""
    ) -> Optional[ScenarioPlayContext]:
        """Authored context for this world, or None when unavailable.

        Authored configuration must never be able to break a turn: a missing or
        broken context degrades to "no extra knowledge and no story nodes".
        """
        if self.context_provider is None:
            return None
        scenario_id = getattr(world, "scenario_id", "") or ""
        if not scenario_id:
            return None
        try:
            if campaign_id:
                try:
                    return self.context_provider(scenario_id, campaign_id)
                except TypeError:
                    pass
            return self.context_provider(scenario_id)
        except Exception:  # noqa: BLE001 - degrade instead of failing the action
            return None

    @staticmethod
    def _preset_sampling(preset) -> Dict[str, Any]:
        if preset is None:
            return {}
        values = {
            "temperature": preset.temperature,
            "max_tokens": preset.max_tokens,
        }
        for key in (
            "top_p", "top_k", "min_p", "repetition_penalty",
            "presence_penalty", "frequency_penalty", "seed",
        ):
            value = getattr(preset, key, None)
            if value is not None:
                values[key] = value
        if getattr(preset, "stop", None):
            values["stop"] = list(preset.stop)
        return values

    def _knowledge(
        self,
        play: Optional[ScenarioPlayContext],
        story_node: Optional[str],
        state: Optional[GameState] = None,
        story_nodes: Optional[List[str]] = None,
        focus: Optional[List[str]] = None,
        query: str = "",
        armed_packs: Optional[List[str]] = None,
        summary: Optional[str] = None,
    ) -> tuple[List[Dict[str, Any]], List[str], Optional[Dict[str, Any]]]:
        """Assemble the blocks the narrator may read.

        "summary" overrides the long-term recap carried by "state".
        That matters after a commit: "state" is then the committed snapshot and
        the recap for the turn being narrated is appended afterwards.

        Timing does not change what is returned: only the recap and the record
        channels can depend on it, and the recap is supplied explicitly. Authored
        canon is a property of the world, not of the version being written.
        """
        provider = self.history_provider
        blocks: List[Dict[str, Any]] = []
        recap = (
            summary
            if summary is not None
            else (state.summary if state is not None else "")
        )
        if state is not None and recap:
            blocks.append(
                {
                    "id": f"longterm:{state.campaign_id}",
                    "layer": "history",
                    "title": "长期摘要",
                    "content": recap,
                    "kind": "history",
                }
            )
        if play is None and (state is None or provider is None):
            # Nothing authored and no record to recall: only long-term memory.
            # The narrating settings still apply: they are the user's, not the
            # scenario's, so a world without canon is narrated the same way.
            return (
                blocks,
                [block["id"] for block in blocks],
                self._apply_sampling_prefs(None),
            )
        if play is not None:
            try:
                if play.config.mode == "storyline":
                    # Both accepted and refused narration use already-entered
                    # nodes, never a fresh progression evaluation. Branch and
                    # side knowledge stays relevant alongside the main line.
                    if story_nodes is None and state is not None:
                        story_nodes = [
                            node_id for node_id in (state.story_nodes or []) if node_id
                        ]
                else:
                    story_node = None
                    story_nodes = None
                context = build_context(
                    play.entries,
                    mode=play.config.mode,
                    max_depth=play.config.max_depth,
                    story_node=story_node,
                    storyline=play.config.storyline,
                    scenario_id=play.scenario_id,
                    story_nodes=story_nodes,
                    armed_packs=armed_packs,
                    focus=focus,
                    budget_chars=play.config.context_budget_chars,
                    query=query,
                )
                blocks.extend(
                    dict(block, kind="canon") for block in context.prompt_blocks()
                )
            except (ValueError, TypeError, KeyError, AttributeError, LookupError) as exc:
                # Knowledge is advisory, never fatal: keep the long-term
                # summary already collected above. But it is logged now - the
                # previous bare `pass` hid real bugs behind a silently shorter
                # prompt, which is indistinguishable from "the author wrote no
                # entries".
                logger.warning(
                    "knowledge context skipped for scenario %s: %s",
                    getattr(play, "scenario_id", ""),
                    exc,
                )
        #: Committed history is a separate channel from authored canon: it is
        #: written by the engine after each turn, never by the player or an editor,
        #: and the narrator is told it is a record rather than an instruction.
        if state is not None and provider is not None:
            try:
                history = provider(state.campaign_id, state) or []
            except (ValueError, TypeError, KeyError, AttributeError, LookupError) as exc:
                # A broken log must not fail a turn, but it must be visible.
                logger.warning("history provider failed for %s: %s", state.campaign_id, exc)
                history = []
            for block in history:
                # Code-written records (the request log, the committed recap)
                # arrive here; they are a record of what happened, never
                # authored canon, so the kind stays "history" no matter what
                # the provider labelled them. Tagging by the channel - not by
                # block identity - is what keeps a provider-supplied block out
                # of the canon list.
                blocks.append(dict(block, kind="history"))
        options: Optional[Dict[str, Any]] = None
        if play is not None and play.preset is not None:
            options = self._preset_sampling(play.preset)
            if play.preset.role in ("narrator", "any"):
                if play.preset.provider:
                    options["provider"] = play.preset.provider
                if play.preset.model:
                    options["model"] = play.preset.model
        if play is not None and play.language:
            options = {**(options or {}), "language": play.language}
        prompt_parts = []
        if play is not None and play.preset is not None and play.preset.system_prompt:
            prompt_parts.append(play.preset.system_prompt)
        directive = play.config.narrator_prompt if play is not None else ""
        if not directive:
            # A world without its own directive inherits the global one the user
            # writes in settings, so their voice follows them across worlds.
            directive = default_narrator_prompt()
        if directive:
            prompt_parts.append(directive)
        # 设置面板里的风格开关（体裁/人称/长度/OOC）同样是 advisory：
        # 拼在用户指令之后，一起作为 system prompt 的补充。
        style_notes = narrator_style_notes()
        if style_notes:
            prompt_parts.append("\n".join(style_notes))
        if prompt_parts:
            options = {**(options or {}), "system_prompt": "\n\n".join(prompt_parts)}
        options = self._apply_sampling_prefs(options)
        if not blocks:
            # Sampling settings are authored too: they apply even when the
            # scenario has no knowledge entries to hand over.
            return [], [], options
        return blocks, [block["id"] for block in blocks], options

    @staticmethod
    def _apply_sampling_prefs(options: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """Overlay the settings panel's sampling values on the preset's.

        Only keys the user actually set are touched; an empty field keeps the
        world/preset value, which is why every entry is checked for None and
        for "" before it is parsed. A value that does not parse is ignored
        rather than failing a turn.
        """
        prefs_for_sampling = _prefs()
        if not prefs_for_sampling:
            return options
        out = dict(options or {})
        changed = False
        for key in ("top_p", "presence_penalty", "frequency_penalty"):
            value = prefs_for_sampling.get(key)
            if value is None or value == "":
                continue
            try:
                out[key] = float(value)
                changed = True
            except (TypeError, ValueError):
                continue
        for pref_key, option_key, cast in (
            ("narrator_temperature", "temperature", float),
            ("narrator_timeout", "timeout", float),
            ("narrator_max_tokens", "max_tokens", int),
        ):
            value = prefs_for_sampling.get(pref_key)
            if value is None or value == "":
                continue
            try:
                converted = cast(float(value))
            except (TypeError, ValueError):
                continue
            if converted > 0:
                out[option_key] = converted
                changed = True
        return out if (changed or options is not None) else None

    def _narrate_options(
        self,
        knowledge: List[Dict[str, Any]],
        options: Optional[Dict[str, Any]],
        world: Optional[WorldDefinition] = None,
        on_delta: Optional[Callable[[str], None]] = None,
    ) -> Dict[str, Any]:
        """Pass authored knowledge only to narrators that accept it.

        Third-party or older narrators keep working unchanged: an unsupported
        keyword would raise TypeError mid-turn, which must never fail an action.
        """
        if world is not None:
            # The world decides the prose language, so a scene authored in
            # Chinese reads in Chinese even when no preset sets one.
            options = self._language_option(world, options)
        if not knowledge and options is None and on_delta is None:
            return {}
        try:
            params = inspect.signature(self.narrator.narrate).parameters
        except (TypeError, ValueError):  # pragma: no cover - exotic callables
            return {}
        if any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()):
            return {"knowledge": knowledge, "options": options}
        extra: Dict[str, Any] = {}
        if "knowledge" in params:
            extra["knowledge"] = knowledge
        if "options" in params:
            extra["options"] = options
        if on_delta is not None and "on_delta" in params:
            extra["on_delta"] = on_delta
        return extra

    @staticmethod
    def _language_option(
        world: WorldDefinition, options: Optional[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """Fill in the prose language from the world when nothing set it.

        A scene preset or an explicit option still wins: this only supplies the
        default, and only when the world actually says what language it is in.
        """
        language = (world.language or "").strip()
        if not language:
            return dict(options or {})
        merged = dict(options or {})
        if not merged.get("language"):
            merged["language"] = "zh" if language.lower().startswith("zh") else language
        return merged

    # --------------------------------------------------------------- execute
    async def execute(
        self,
        request: ActionRequest,
        on_delta: Optional[Callable[[str], None]] = None,
    ) -> ActionResult:
        payload = self._payload(request)
        duplicate = self._replay(request, payload)
        if duplicate is not None:
            return duplicate

        state = self.store.get_state(request.campaign_id)
        if state is None:
            raise LookupError(
                f"campaign '{request.campaign_id}' has no game state; bind a world first"
            )
        world = self.store.get_world(state.world_id)
        if world is None:
            raise LookupError(
                f"world '{state.world_id}' for campaign '{request.campaign_id}' is missing"
            )

        outcome = self.rules.evaluate(
            world, state, request.action, request.target_id, request.params
        )
        if not outcome.ok:
            return await self._reject(
                request, payload, state, world, outcome, on_delta=on_delta
            )

        (
            result,
            new_state,
            events,
            context_entries,
            narration_input,
            schedules,
            fired_ids,
        ) = await self._apply(request, payload, state, world, outcome)
        if result.status != "applied":
            return result

        try:
            self._commit_turn(
                request=request,
                payload=payload,
                result=result,
                state=new_state,
                base_version=state.version,
                events=events,
                fired_ids=fired_ids,
            )
            self._queue_ticks(request.campaign_id, new_state, schedules)
        except sqlite3.IntegrityError:
            raced = self._replay(request, payload)
            if raced is None:
                raise
            return raced
        except StateConflictError as exc:
            # Another request committed first. Nothing of this turn was
            # written (the failed transaction also rolled back the request
            # row), so the same request_id can safely be decided again
            # from the new state; no side effect can be applied twice.
            retried = await self._retry_on_conflict(
                request, payload, attempts=1, on_delta=on_delta
            )
            if retried is not None:
                return retried
            return self._conflict(request, payload, exc)
        # The turn is durable now, so prose can finally be written against the
        # state everyone will read. A lost race no longer costs a model call.
        result = await self._narrate_committed(
            request,
            result,
            new_state,
            narration_input,
            context_entries=context_entries,
            on_delta=on_delta,
        )
        # Anything mirroring the turn elsewhere happens after the fact and is
        # not allowed to affect the answer.
        self._notify_settled(
            request.campaign_id, new_state, getattr(result, "narrative", None)
        )
        # The world answers last: the other actors of the town act on the state
        # this turn produced, never on a state they only half saw. Their own
        # turns go through this function too, so the recursion stops at the
        # first NPC that acts and the caller still gets ITS result, not the
        # last thing the town did.
        if request.actor_type == "player" and not _ATTENDANCE.get():
            # The host's world clock is part of the answer too: a town that has
            # a routine has a day, and the day starts being kept the first time
            # anyone acts in it - not only when the planner is switched on.
            self._ensure_world_clock(request.campaign_id)
            if self._town_has_routine(request.campaign_id):
                await self._run_npc_round(request)
                await self._record_town_minds(request.campaign_id)
        return result

    async def _record_town_minds(self, campaign_id: str) -> None:
        """Write down what the town is currently doing, as NPC memories.

        Without this the NPC panel reads an event type nobody writes: the
        legacy session used to record thoughts and the rules lane never did.
        What matters here is behaviour already decided by the utility function,
        so this is a record of a real state, not a second personality layer.
        """
        try:
            if self.event_store is None:
                return
            state = self.store.get_state(campaign_id)
            if state is None:
                return
            world = self.store.get_world(state.world_id)
            if world is None:
                return
            from app.services import npc_turns  # local: keeps the import graph flat

            npc_turns.record_minds(self.event_store, campaign_id, world, state)
        except Exception as exc:  # noqa: BLE001 - the turn is already durable
            logger.warning("town minds for %s not recorded: %s", campaign_id, exc)

    def _ensure_world_clock(self, campaign_id: str) -> None:
        """Queue the first day or two of authored routines, if not already done.

        Scheduling is idempotent (`npc_schedule.schedule_day` skips slots that
        are already queued or already past), so this costs one query per turn
        and is the difference between a world that merely *has* routines and one
        that actually lives through them. A failure here may not fail the turn:
        the player's action is already durable.
        """
        if not callable(self.npc_clock):
            return
        try:
            self.npc_clock(self.store, campaign_id)
        except Exception as exc:  # noqa: BLE001 - the turn is already durable
            logger.warning("world clock for %s not started: %s", campaign_id, exc)

    def _town_has_routine(self, campaign_id: str) -> bool:
        """Whether any NPC in this campaign has an authored routine.

        Routines are the authored statement of "this person lives here and has
        a day". Without one there is nothing for a round to carry out, and
        letting the NPCs improvise would turn every ordinary action into a
        second, unrequested turn.
        """
        state = self.store.get_state(campaign_id)
        if state is None:
            return False
        world = self.store.get_world(state.world_id)
        if world is None:
            return False
        for entity in getattr(world, "entities", []) or []:
            if getattr(entity, "schedule", None):
                return True
        return False

    async def _run_npc_round(self, request: ActionRequest) -> None:
        """Let the other actors of the world respond to a committed turn.

        Runs after the player's turn is durable, so a caller that gets a result
        also gets a world in which the NPCs have already acted. It sits outside
        the commit on purpose: a world where an NPC fails to decide is still a
        world where the player's action happened. The acting NPC is excluded -
        it does not get a second move on the back of the player's input.
        """
        if not callable(self.npc_round) or request.actor_type != "player":
            return
        if not self._town_has_routine(request.campaign_id):
            # A world nobody lives in is not a town that stays quiet: it is a
            # world with no NPC turns at all. Deciding that up front keeps a
            # lone guard from "waiting" the afternoon away on every look.
            return
        # The acting NPC is excluded: it does not get a second move on the back
        # of the player's input. "player" is the default actor id, not a
        # villager, so it is never an exclusion.
        actor = request.actor_id or ""
        exclude = [actor] if actor and actor != "player" else []
        # The world answers exactly once per player turn. The contextvar stops
        # the re-entrant turns (an NPC acting inside the round) from starting a
        # round of their own; they are the answer, not a question.
        token = _ATTENDANCE.set(True)
        try:
            await self.npc_round(self, request.campaign_id, exclude=exclude)
        except Exception as exc:  # noqa: BLE001 - the player's turn is already durable
            logger.warning(
                "npc round after %s failed: %s", request.request_id, exc, exc_info=True
            )
        finally:
            _ATTENDANCE.reset(token)

    async def _narrate_committed(
        self,
        request: ActionRequest,
        result: ActionResult,
        new_state: GameState,
        narration_input: "_NarrationInput",
        context_entries: Optional[List[str]] = None,
        on_delta: Optional[Callable[[str], None]] = None,
    ) -> ActionResult:
        """Write the prose for a turn that is already durable.

        Called only from ``execute()`` once ``commit_action`` returned, so the
        narrator reads the state the next reader will load. The expensive part of
        a turn therefore sits on the durable side of the write: a turn that loses
        the compare-and-set race is retried before this runs, so it never pays for
        a model call and its prose can never describe a version the database
        rejected.

        Narration still cannot fail the turn. A timeout, a refusal or a bad payload
        degrades to a deterministic description of the committed facts.
        """
        world = self.store.get_world(new_state.world_id)
        executions = list(result.events_fired)
        outcome = _committed_outcome(result)
        narrative = NarrativeResult()
        try:
            narrative, _ = await self._narrate_applied(
                request,
                outcome,
                new_state,
                world,
                executions,
                narration_input.quest_updates,
                narration_input.play,
                narration_input.active_node,
                narration_input.armed_packs,
                # The recap written by this very turn must not be handed back
                # to the narrator as if it were earlier history.
                summary=narration_input.summary,
                on_delta=on_delta,
            )
            narrative = self._degrade_story(narrative, outcome, new_state, world, executions)
        except Exception as exc:  # noqa: BLE001 - prose must never fail a turn
            narrative = self._degrade_story(
                NarrativeResult(status="failed", error=f"{type(exc).__name__}: {exc}"),
                outcome,
                new_state,
                world,
                executions,
            )
        # Both remaining facts are about presentation: the recap quoting this
        # prose, and whether the narrator managed to write it at all. They are
        # appended to the committed row, because a failure to describe a turn
        # must be visible in the domain log next to the change.
        recap = self._record_narrated_turn(
            new_state,
            {
                "campaign_id": request.campaign_id,
                "request_id": request.request_id,
                "recap": _recap_line(new_state, narrative),
                "events": _narration_events(request, new_state, result, narrative),
            },
        )
        # ``new_state`` is the object that was serialised into the row, so the
        # recap has to be copied onto the answer as well: a caller reading
        # ``result.state.summary`` expects the same text the next load returns.
        answered_state = (
            new_state.model_copy(update={"summary": recap}) if recap else new_state
        )
        return result.model_copy(
            update={
                "narrative": narrative,
                "context_entries": list(context_entries or []),
                "state": answered_state,
                "state_version": answered_state.version,
            }
        )
    def _record_narrated_turn(
        self,
        state: GameState,
        campaign: Dict[str, Any],
    ) -> Optional[str]:
        """Store the recap and the narration outcome of a turn that is durable.

        This runs after the commit, which is the first moment both facts exist:
        the prose that the recap quotes, and whether the narrator managed to
        write it. Neither may change the version - the rules already decided the
        turn - so they are appended to the committed row instead of re-committed.

        A failure here costs only the recap and the debug trace: the turn itself
        stays applied and the caller keeps its answer.
        """
        recap = campaign.get("recap") or ""
        try:
            self.store.record_turn_outcome(
                campaign_id=campaign["campaign_id"],
                request_id=campaign["request_id"],
                events=list(campaign["events"]),
                recap=recap,
            )
        except Exception:  # noqa: BLE001 - presentation is not worth a 500
            logger.debug(
                "turn outcome record failed for %s", campaign["campaign_id"], exc_info=True
            )
            return None
        if not recap:
            return None
        # The caller holds the pre-append state, so hand back the recap it now
        # has in the database instead of making it re-read the row.
        return "\n".join(p for p in ((state.summary or ""), recap) if p)
    def _notify_settled(
        self, campaign_id: str, state: GameState, narrative: NarrativeResult
    ) -> None:
        """Hand a committed turn to external mirrors (knowledge graph, logs).

        This runs after the transaction, so a mirror that is down or slow can
        never roll a turn back; failures are reported to the sink itself.
        """
        if self.settled_sink is None:
            return
        try:
            self.settled_sink(campaign_id, state, narrative)
        except Exception:  # noqa: BLE001 - mirrors are best effort
            logger.warning("settled sink failed for %s", campaign_id, exc_info=True)

    async def _retry_on_conflict(
        self,
        request: ActionRequest,
        payload: Dict[str, Any],
        attempts: int,
        on_delta: Optional[Callable[[str], None]] = None,
    ) -> Optional[ActionResult]:
        """Re-decide one write that lost a race, at most ``attempts`` times."""
        for _ in range(attempts):
            state = self.store.get_state(request.campaign_id)
            if state is None:
                return None
            world = self.store.get_world(state.world_id)
            if world is None:
                return None
            outcome = self.rules.evaluate(
                world, state, request.action, request.target_id, request.params
            )
            if not outcome.ok:
                return None
            (
                result,
                new_state,
                events,
                context_entries,
                narration_input,
                schedules,
                fired_ids,
            ) = await self._apply(
                request, payload, state, world, outcome, record_rejection=False
            )
            if result.status != "applied":
                return None
            try:
                self._commit_turn(
                    request=request,
                    payload=payload,
                    result=result,
                    state=new_state,
                    base_version=state.version,
                    events=events,
                    fired_ids=fired_ids,
                )
                self._queue_ticks(request.campaign_id, new_state, schedules)
            except StateConflictError:
                continue
            except sqlite3.IntegrityError:
                return self._replay(request, payload)
            # The retried turn is durable, so it gets the same prose as any
            # other committed turn: the request that won the race described a
            # different action, and returning this one without narration left
            # the player looking at a scene that never mentioned what happened.
            result.message = (result.message + " (re-resolved after a concurrent change)").strip()
            result = await self._narrate_committed(
                request,
                result,
                new_state,
                narration_input,
                context_entries=context_entries,
                on_delta=on_delta,
            )
            self._notify_settled(
                request.campaign_id, new_state, getattr(result, "narrative", None)
            )
            return result
        return None

    def _conflict(
        self,
        request: ActionRequest,
        payload: Dict[str, Any],
        exc: Optional[StateConflictError],
    ) -> ActionResult:
        current = self.store.get_state(request.campaign_id)
        return ActionResult(
            **self._base(request),
            status="conflict",
            ok=False,
            code="version_conflict",
            message=(
                "the campaign state changed while this request was being resolved; "
                "retry with a new request_id"
            ),
            state_version=(
                current.version
                if current is not None
                else (exc.actual_version if exc is not None else 0)
            ),
            state=current,
        )

    def _replay(
        self, request: ActionRequest, payload: Dict[str, Any]
    ) -> Optional[ActionResult]:
        existing = self.store.get_request(request.request_id)
        if existing is None:
            return None
        current = self.store.get_state(request.campaign_id)
        version = current.version if current is not None else existing["state_version"]
        if existing["campaign_id"] != request.campaign_id or existing["request"] != payload:
            return ActionResult(
                **self._base(request),
                status="conflict",
                ok=False,
                code="request_id_conflict",
                message=(
                    f"request_id '{request.request_id}' was already used for a "
                    "different campaign or payload"
                ),
                state_version=version,
                state=current,
            )
        replay = self._load_result(existing)
        replay.status = "duplicate"
        replay.message = "duplicate request ignored; no side effects were applied"
        # The stored row predates narration: prose is written after the commit
        # and lives in the event stream, so a client that retried after losing
        # the response would otherwise get an empty scene.
        try:
            prose = self.store.narrator_prose(request.request_id)
        except Exception:  # noqa: BLE001 - an old database may lack the table
            logger.debug("prose lookup for replayed request failed", exc_info=True)
            prose = ""
        if prose and getattr(replay.narrative, "status", "") != "ok":
            replay.narrative = NarrativeResult(status="ok", text=prose)
        replay.state_version = version
        if current is not None:
            replay.state = current
        return replay

    async def _reject(
        self,
        request: ActionRequest,
        payload: Dict[str, Any],
        state: GameState,
        world: WorldDefinition,
        outcome: RuleOutcome,
        on_delta: Optional[Callable[[str], None]] = None,
    ) -> ActionResult:
        # A refused action also gets prose, but only as explanation of the
        # refusal: the state it describes is untouched either way.
        knowledge: List[Dict[str, Any]] = []
        context_entries: List[str] = []
        options: Optional[Dict[str, Any]] = None
        narrative = NarrativeResult(status="skipped")
        if request.narrate:
            try:
                blocks, context_entries, options = self._knowledge(
                    self._load_play_context(world, state.campaign_id),
                    None,
                    state,
                    focus=self._focus_tokens(world, state, request),
                    query=str(request.params.get("text") or ""),
                )
                knowledge = blocks
                narrative = await self.narrator.narrate(
                    request,
                    outcome,
                    state,
                    world,
                    **self._narrate_options(knowledge, options, world, on_delta=on_delta),
                )
            except Exception as exc:  # noqa: BLE001 - prose must never fail a turn
                narrative = NarrativeResult(
                    status="failed", error=f"{type(exc).__name__}: {exc}"
                )
        # Whatever the prose layer managed, the rejection itself is the answer,
        # and its error text stays available to the debug panel.
        narrative = self._degrade_story(narrative, outcome, state, world, [])
        result = ActionResult(
            **self._base(request),
            status="rejected",
            ok=False,
            code=outcome.code,
            message=outcome.message,
            state_version=state.version,
            context_entries=context_entries,
            narrative=narrative,
            state=state,
        )
        try:
            self.store.record_request(
                campaign_id=request.campaign_id,
                request_id=request.request_id,
                request_payload=payload,
                status="rejected",
                result_payload=result.model_dump(mode="json"),
                state_version=state.version,
            )
        except sqlite3.IntegrityError:
            raced = self._replay(request, payload)
            if raced is None:
                raise
            return raced
        return result

    @staticmethod
    def _combat_round(
        request: ActionRequest,
        state: GameState,
        new_state: GameState,
        applied,
    ) -> Optional[Dict[str, Any]]:
        """Describe the deterministic combat turn this request resolved.

        The round record is built from settled state, so it can be stored in
        the same transaction as the change it describes and replayed verbatim
        on a duplicate request.
        """
        if request.action not in ("attack", "defend", "flee"):
            return None
        target_id = request.target_id or str(state.combat.get("target_id") or "")
        before = state.combatants.get(target_id)
        after = new_state.combatants.get(target_id)
        return {
            "round": int(new_state.flags.get("combat_round", 0) or 0),
            "action": request.action,
            "target_id": target_id,
            "target_hp_before": before.hp if before else None,
            "target_hp_after": after.hp if after else None,
            "target_alive": after.alive if after else None,
            "player_hp_before": state.flags.get("player_hp"),
            "player_hp_after": new_state.flags.get("player_hp"),
            "player_defeated": bool(new_state.flags.get("player_defeated")),
            "in_combat": bool(new_state.combat.get("active")),
            "facts": [fact.kind for item in applied for fact in item.facts],
        }

    @staticmethod
    def _degrade_story(narrative, outcome, state, world, executions) -> NarrativeResult:
        """Keep a successful turn's status when the prose could not be written.

        "The turn was applied but the narrator timed out" is exactly the case
        the diagnostics panel has to show, so a failure before state was
        produced stays "failed" and keeps its error. A refusal is different:
        the refusal itself is the answer, so it still gets one sentence.
        """
        if narrative.status == "ok":
            return narrative
        if outcome.ok:
            try:
                from app.services.narrative_service import render_fallback

                text = render_fallback(world, state, outcome, executions)
            except Exception:  # noqa: BLE001 - the error text is still true
                text = ""
            return narrative.model_copy(
                update={"model": "fallback", "text": text or narrative.text}
            )
        return NarrativeResult(
            status="ok",
            text=outcome.message or outcome.code,
            model="fallback",
            error=narrative.error,
        )

    async def _call_narrator(self, *args, **kwargs):
        return await self.narrator.narrate(*args, **kwargs)

    async def _maybe_llm_summary(self, state: GameState, play) -> None:
        if play is None or play.summary_preset is None:
            return
        if play.summary_preset.role not in ("summary", "any"):
            return
        if state.turn % SUMMARY_EVERY_TURNS != 0:
            return
        router = preset_router(
            {
                "provider": play.summary_preset.provider,
                "model": play.summary_preset.model,
            }
        )
        if router is None:
            return
        summarized = await summarize(router, state.summary)
        if summarized:
            state.summary = summarized

    async def _narrate_applied(
        self,
        request: ActionRequest,
        outcome: RuleOutcome,
        new_state: GameState,
        world: WorldDefinition,
        executions: List[Any],
        quest_updates: List[Any],
        play: Optional[ScenarioPlayContext],
        active_node: Optional[str],
        armed_packs: Optional[List[str]] = None,
        summary: Optional[str] = None,
        on_delta: Optional[Callable[[str], None]] = None,
    ) -> tuple[NarrativeResult, List[str]]:
        """Describe a settled turn, never decide it.

        The state handed in here is already the committed result. Any failure
        of the narrator is reported in the returned NarrativeResult instead of
        propagating, so a flaky model cannot undo a rules-decided turn.
        """
        if outcome is None:
            # Narration now runs after the commit, where the RuleOutcome that
            # decided the turn is gone. _degrade_story only reads this to know
            # whether the turn was applied at all, and only an applied turn ever
            # reaches this path.
            outcome = RuleOutcome(ok=True, code="applied", message="", effects=[])
        if not request.narrate:
            # Record that the caller asked for no prose, so the debug panel can
            # tell "narrate=false" apart from "the narrator was configured",
            # while the capture itself still costs nothing.
            cap = capture_diagnostics(None, None, skipped=True)
            return NarrativeResult(
                status="skipped", diagnostics=cap
            ), []
        knowledge: List[Dict[str, Any]] = []
        context_entries: List[str] = []
        options: Optional[Dict[str, Any]] = None
        try:
            # Every entered node contributes its knowledge, plus the event packs
            # currently armed for this point of the story.
            blocks, context_entries, options = self._knowledge(
                play,
                active_node,
                new_state,
                story_nodes=[n for n in (new_state.story_nodes or []) if n],
                focus=self._focus_tokens(world, new_state, request),
                query=str(request.params.get("text") or ""),
                armed_packs=armed_packs or [],
                summary=summary,
            )
        except Exception as exc:  # noqa: BLE001 - context is advisory only
            return (
                NarrativeResult(status="failed", error=f"{type(exc).__name__}: {exc}"),
                [],
            )
        knowledge = blocks
        if (
            play is not None
            and request.action == "talk"
            and play.dialogue_preset is not None
            and play.dialogue_preset.role in ("dialogue", "any")
            and play.dialogue_preset.provider
        ):
            options = {
                **(options or {}),
                **self._preset_sampling(play.dialogue_preset),
                "provider": play.dialogue_preset.provider,
                "model": play.dialogue_preset.model,
            }
            if play.dialogue_preset.system_prompt:
                options["system_prompt"] = "\n\n".join(
                    filter(
                        None,
                        [
                            play.dialogue_preset.system_prompt,
                            play.config.narrator_prompt,
                        ],
                    )
                )
        event_effects = [
            effect for execution in executions for effect in getattr(execution, "effects", ())
        ]
        try:
            narrative = await self.narrator.narrate(
                request,
                outcome,
                new_state,
                world,
                executions,
                [update.quest_id for update in quest_updates],
                **self._narrate_options(knowledge, options, world, on_delta=on_delta),
                executions_effects=event_effects,
            )
        except TypeError as exc:
            # A narrator written before event effects were accounted for still
            # gets the call, without the newer keyword.
            if "executions_effects" not in str(exc):
                return (
                    NarrativeResult(status="failed", error=f"{type(exc).__name__}: {exc}"),
                    context_entries,
                )
            try:
                narrative = await self.narrator.narrate(
                    request,
                    outcome,
                    new_state,
                    world,
                    executions,
                    [update.quest_id for update in quest_updates],
                    **self._narrate_options(knowledge, options, world, on_delta=on_delta),
                )
            except Exception as inner:  # noqa: BLE001
                return (
                    NarrativeResult(status="failed", error=f"{type(inner).__name__}: {inner}"),
                    context_entries,
                )
        except Exception as exc:  # noqa: BLE001 - prose must never fail a turn
            narrative = NarrativeResult(
                status="failed",
                error=f"{type(exc).__name__}: {exc}",
                # The call never reached the narrator, so there is no live
                # capture; record what the reviewer would have seen anyway
                # (route, sampling, context) instead of an empty row.
                diagnostics=capture_diagnostics(
                    knowledge, options
                ).model_copy(update={"skipped": True}),
            )
        # A broken or refused narrator is not fatal: the engine can always
        # describe its own committed result. What it must not do is hide the
        # failure, so the status and error stay on the record and only the
        # text and model label change.
        return self._degrade_story(narrative, outcome, new_state, world, executions), context_entries

    def _reject_effects(
        self,
        request: ActionRequest,
        payload: Dict[str, Any],
        state: GameState,
        failed,
        record_rejection: bool,
    ) -> tuple[ActionResult, GameState, List[Dict[str, Any]]]:
        result = ActionResult(
            **self._base(request),
            status="rejected",
            ok=False,
            code="effect_failed",
            message=failed[0].error,
            state_version=state.version,
            state=state,
        )
        if record_rejection:
            try:
                self.store.record_request(
                    campaign_id=request.campaign_id,
                    request_id=request.request_id,
                    request_payload=payload,
                    status="rejected",
                    result_payload=result.model_dump(mode="json"),
                    state_version=state.version,
                )
            except sqlite3.IntegrityError:
                raced = self._replay(request, payload)
                if raced is None:
                    raise
                return raced, state, []
        return result, state, []

    def _settle_facts(
        self,
        world: WorldDefinition,
        new_state: GameState,
        request: ActionRequest,
        facts: List[Fact],
        processed: set[str],
        forced: set[str],
        origins: dict,
        attempted_quests: set[str],
    ):
        """Run events and quests for one settled movement/action step."""
        executions = []
        quest_updates = []
        new_state, first_executions, event_facts = run_triggered_events(
            world, new_state, request.action, request.target_id, facts,
            processed=processed, forced=forced, origins=origins,
        )
        executions.extend(first_executions)
        new_state, updates, reward_facts = advance_quests(
            world, new_state, facts + event_facts, attempted=attempted_quests
        )
        quest_updates.extend(updates)
        for _ in range(len(world.events) + len(world.quests) + 1):
            if not reward_facts:
                break
            new_state, more_executions, event_facts = run_triggered_events(
                world, new_state, request.action, request.target_id,
                reward_facts, processed=processed, forced=forced, origins=origins,
            )
            executions.extend(more_executions)
            if not event_facts:
                break
            # Reward facts were consumed inside advance_quests; only events are new.
            new_state, more_updates, reward_facts = advance_quests(
                world, new_state, event_facts, attempted=attempted_quests
            )
            quest_updates.extend(more_updates)
        return new_state, executions, quest_updates

    async def _apply(
        self,
        request: ActionRequest,
        payload: Dict[str, Any],
        state: GameState,
        world: WorldDefinition,
        outcome: RuleOutcome,
        record_rejection: bool = True,
    ) -> tuple[
        ActionResult,
        GameState,
        List[Dict[str, Any]],
        List[Any],
        Any,
        List[Dict[str, Any]],
        List[str],
    ]:
        new_state = state.model_copy(deep=True)
        processed: set[str] = set()
        forced: set[str] = set()
        origins: dict = {}
        attempted_quests: set[str] = set()
        executions = []
        quest_updates = []

        raw_path = (
            request.params.get("path") if isinstance(request.params, dict) else None
        )
        multi_path = (
            request.action == "move"
            and isinstance(raw_path, list)
            and len(raw_path) > 1
        )
        if multi_path:
            applied = []
            stopped = ""
            for step in raw_path:
                segment = self.rules.evaluate(world, new_state, "move", step)
                if not segment.ok:
                    if not applied:
                        refused = await self._reject(
                            request, payload, state, world, segment
                        )
                        return refused, state, [], [], _NarrationInput(), [], []
                    stopped = segment.message
                    break
                segment_applied = apply_effects(new_state, world, segment.effects)
                failed = [item for item in segment_applied if not item.ok]
                if failed:
                    rejected = self._reject_effects(
                        request, payload, state, failed, record_rejection
                    )
                    return (*rejected[:3], [], _NarrationInput(), [], [])
                applied.extend(segment_applied)
                step_facts = [
                    fact for item in segment_applied for fact in item.facts
                ]
                new_state, step_executions, step_updates = self._settle_facts(
                    world, new_state, request, step_facts,
                    processed, forced, origins, attempted_quests,
                )
                executions.extend(step_executions)
                quest_updates.extend(step_updates)
                if (
                    new_state.combat.get("active")
                    or new_state.flags.get("combat_active")
                    or new_state.flags.get("player_defeated")
                ):
                    stopped = "Combat interrupts the journey."
                    break
            if not applied:  # pragma: no cover - the full path was validated above
                refused = await self._reject(request, payload, state, world, outcome)
                return refused, state, [], [], _NarrationInput(), [], []
            if stopped:
                here = next(
                    (loc for loc in world.locations if loc.id == new_state.location_id),
                    None,
                )
                message = f"You stop at {here.name}. {stopped}" if here else stopped
            else:
                here = next(
                    (loc for loc in world.locations if loc.id == new_state.location_id),
                    None,
                )
                message = (
                    f"You end up at {here.name}."
                    if here is not None and here.id != request.target_id
                    else outcome.message
                )
            outcome = outcome.model_copy(
                update={
                    "effects": [item.effect for item in applied],
                    "message": message,
                }
            )
        else:
            applied = apply_effects(new_state, world, outcome.effects)
            failed = [item for item in applied if not item.ok]
            if failed:
                rejected = self._reject_effects(
                    request, payload, state, failed, record_rejection
                )
                return (*rejected[:3], [], _NarrationInput(), [], [])
            facts = [fact for item in applied for fact in item.facts]
            new_state, executions, quest_updates = self._settle_facts(
                world, new_state, request, facts,
                processed, forced, origins, attempted_quests,
            )

        combat_round = self._combat_round(request, state, new_state, applied)
        play = self._load_play_context(world, state.campaign_id)
        story_status: Optional[StoryStatus] = None
        story_entered: List[str] = []
        active_node: Optional[str] = None
        story_error = ""
        if play is not None and play.config.mode == "storyline":
            try:
                story_status = advance_storyline(play.config.storyline, new_state, world)
                story_entered = list(story_status.newly_entered)
                active_node = story_status.active
            except Exception as exc:  # noqa: BLE001 - story data is authored input
                story_error = f"{type(exc).__name__}: {exc}"
        new_state.version = state.version + 1
        new_state.turn = state.turn + 1
        new_state.updated_at = _now()
        # In-game time moves with the turn it belongs to and nowhere else.
        # The same clock is written into the transaction below, so a save can
        # never disagree with the facts it recorded.
        clock_paused = False
        if callable(self.clock_paused):
            try:
                clock_paused = bool(self.clock_paused(new_state.campaign_id))
            except Exception:  # noqa: BLE001 - a broken probe freezes nothing
                clock_paused = False
        minutes_spent = duration_minutes(request.action, request.params)
        if getattr(outcome, "minutes", None) is not None:
            # The rule overrides the catalogue: a wait knows its own length, and
            # the player asked for exactly that many minutes.
            try:
                minutes_spent = max(0, int(outcome.minutes))
            except (TypeError, ValueError):
                logger.warning(
                    "ignoring non-numeric duration %r on %s",
                    outcome.minutes,
                    request.action,
                )
        if clock_paused:
            minutes_spent = 0
        # The world clock is no longer a side effect of typing alone: it belongs
        # to everyone, so anything due inside this action's own elapsed time
        # fires here, before the turn commits. A sleep through the night hands
        # you a world where the baker really did open at dawn.
        world_events: List[Dict[str, Any]] = []
        world_schedules: List[Dict[str, Any]] = []
        world_fired: List[str] = []
        # An NPC is an actor, not a schedule: giving it the high-level planner
        # too would let one turn produce two competing plans for the same town.
        advisor = None if request.actor_type == "npc" else self.tick_advice
        # A paused clock is a frozen world: nothing may come due in a game where
        # time does not pass, so the tick is skipped rather than run for zero.
        if clock_paused:
            spent, world_events, world_schedules, world_fired = 0, [], [], []
        else:
            spent, world_events, world_schedules, world_fired = await self._tick_with_clock(
                new_state, minutes_spent, advice=advisor
            )
        clock = advance_state(new_state, spent, paused=clock_paused)

        # Narration is NOT produced here. It is presentation only, but it is
        # also the expensive part of a turn, and this state has not been
        # committed yet: if another writer wins the race, a model call made now
        # is paid for and thrown away, and the prose describes a version of the
        # world that never existed.
        #
        # The knowledge assembly, on the other hand, belongs here. It reads what
        # the turn did not touch - authored canon and the committed record - so
        # it is valid either way, and computing it before the write keeps the
        # compare-and-set window as short as it was: the write never waits on a
        # knowledge query. `execute()` narrates from these blocks once the commit
        # has landed (`_narrate_committed`).
        try:
            _, context_entries, _ = self._knowledge(
                play,
                active_node,
                new_state,
                story_nodes=[n for n in (new_state.story_nodes or []) if n],
                focus=self._focus_tokens(world, new_state, request),
                query=str(request.params.get("text") or ""),
                armed_packs=(
                    list(story_status.armed_packs) if story_status is not None else []
                ),
            )
        except Exception:  # noqa: BLE001 - knowledge is advisory, never fatal
            context_entries = []
        await self._maybe_llm_summary(new_state, play)

        result = ActionResult(
            **self._base(request),
            status="applied",
            ok=True,
            code=outcome.code,
            message=outcome.message,
            state_version=new_state.version,
            effects_applied=outcome.effects,
            events_fired=executions,
            quests={qid: progress.status for qid, progress in new_state.quests.items()},
            story_nodes_entered=story_entered,
            context_entries=context_entries,
            combat_round=combat_round,
            # Filled in by execute() after a successful commit.
            narrative=NarrativeResult(),
            minutes_spent=minutes_spent,
            clock=clock.label,
            state=new_state,
        )
        events: List[Dict[str, Any]] = [
            {
                "event_type": "action.applied",
                "payload": {
                    "action": request.action,
                    "target": request.target_id,
                    "code": outcome.code,
                    "effects": [e.model_dump(mode="json") for e in outcome.effects],
                },
                "state_version": new_state.version,
            }
        ]
        events.extend(
            _settled_event_rows(executions, quest_updates, new_state.version)
        )
        # World events fired inside this action's elapsed time, in the order the
        # scheduler produced them: both the applied facts (shift started, forge
        # opened) and the `world_tick` bookkeeping rows that say it happened.
        events.extend(world_events)
        if story_status is not None:
            node_map = play.config.storyline.node_map() if play is not None else {}
            for node_id in story_entered:
                node = node_map.get(node_id)
                events.append(
                    {
                        "event_type": "story.entered",
                        "payload": {
                            "node_id": node_id,
                            "title": node.title if node else "",
                            "kind": node.kind if node else "",
                        },
                        "state_version": new_state.version,
                    }
                )
        if story_error:
            events.append(
                {
                    "event_type": "story.error",
                    "payload": {"error": story_error},
                    "state_version": new_state.version,
                }
            )
        # Narration input travels with the decision but is not used until the
        # commit lands. Handing it back keeps the expensive part of the turn on
        # the durable side of the write without re-deriving the storyline.
        narration_input = _NarrationInput(
            play=play,
            active_node=active_node,
            armed_packs=(
                list(story_status.armed_packs) if story_status is not None else []
            ),
            quest_updates=list(quest_updates),
            summary=new_state.summary or "",
        )
        return (
            result,
            new_state,
            events,
            context_entries,
            narration_input,
            world_schedules,
            world_fired,
        )

    async def record_quest_progress(
        self,
        campaign_id: str,
        action: str,
        target_id: str,
        request_id: str,
        params: Optional[Dict[str, Any]] = None,
    ) -> ActionResult:
        """Commit facts an author asserted, through the normal write path.

        Debug tooling (a manual quest nudge, an author's simulation being
        promoted) needs to move the world forward without pretending a player
        performed a rules-checked action. It therefore skips the rule engine
        but keeps everything that makes the write trustworthy: the facts are
        ordinary validated facts, they settle through the same event/quest
        pipeline as a turn, the commit is one transaction against an expected
        version, the request row keeps it idempotent, and the narrated answer
        is generated afterwards from the committed state only.
        """
        fact_kind = FACT_KINDS.get(action)
        if fact_kind is None:
            raise ValueError(f"unsupported fact action '{action}'")
        amount = 1
        raw_amount = (params or {}).get("amount")
        if raw_amount is not None:
            try:
                amount = int(raw_amount)
            except (TypeError, ValueError):
                raise ValueError("amount must be an integer") from None
        if isinstance(raw_amount, bool):
            raise ValueError("amount must be an integer")
        if amount < 1 or amount > 100:
            raise ValueError("amount must be between 1 and 100")

        request = ActionRequest(
            campaign_id=campaign_id,
            request_id=request_id,
            # The request carries the fact being asserted, not a player verb:
            # this path cannot pretend a rules-checked action happened.
            action="custom",
            target_id=target_id,
            params={**dict(params or {}), "kind": action},
            narrate=False,
        )
        payload = self._payload(request)
        duplicate = self._replay(request, payload)
        if duplicate is not None:
            return duplicate

        state = self.store.get_state(campaign_id)
        if state is None:
            raise LookupError(
                f"campaign '{campaign_id}' has no game state; bind a world first"
            )
        world = self.store.get_world(state.world_id)
        if world is None:
            raise LookupError(
                f"world '{state.world_id}' for campaign '{campaign_id}' is missing"
            )
        new_state = state.model_copy(deep=True)
        if fact_kind == "quest_progress":
            # An objective is not advanced by a fact in this engine: the
            # `quest_progress` effect is what moves the counter (it is how a
            # configured event moves it too), so the tool reuses that effect
            # and only feeds the resulting fact into the quest/event lane.
            quest_id, _, objective_id = target_id.partition(":")
            progress_effect = Effect(
                kind="quest_progress", target=quest_id, value=objective_id, amount=amount
            )
            applied = apply_effects(new_state, world, [progress_effect])
            if not applied[0].ok:
                refused, _, _ = self._reject_effects(
                    request, payload, state, applied, record_rejection=True
                )
                return refused
            facts = [fact for item in applied for fact in item.facts]
        else:
            facts = [Fact(fact_kind, target_id)]
        # An authored fact is not a player attempt: events armed on the custom
        # verb fire, so a designer can hang a hook on "something was asserted"
        # without inventing a fake player action.
        outcome = RuleOutcome(
            ok=True,
            code="author_asserted",
            message=f"author asserted {action} {target_id}",
            effects=[],
            facts=[],
        )

        new_state, executions, quest_updates = self._settle_facts(
            world, new_state, request, facts,
            set(), set(), {}, set(),
        )
        new_state.version = state.version + 1
        new_state.turn = state.turn + 1
        new_state.updated_at = _now()

        result = ActionResult(
            **self._base(request),
            status="applied",
            ok=True,
            code=outcome.code,
            message=outcome.message,
            state_version=new_state.version,
            effects_applied=[],
            events_fired=executions,
            quests={qid: progress.status for qid, progress in new_state.quests.items()},
            state=new_state,
        )
        events: List[Dict[str, Any]] = [
            {
                "event_type": "debug.asserted",
                "payload": {
                    "action": action,
                    "target": target_id,
                    "amount": amount,
                    "fact": fact_kind,
                },
                "state_version": new_state.version,
            }
        ]
        events.extend(_settled_event_rows(executions, quest_updates, new_state.version))
        try:
            self.store.commit_action(
                campaign_id=campaign_id,
                request_id=request_id,
                request_payload=payload,
                status="applied",
                result_payload=result.model_dump(mode="json"),
                state=new_state,
                events=events,
                expected_version=state.version,
            )
        except sqlite3.IntegrityError:
            raced = self._replay(request, payload)
            if raced is None:
                raise
            return raced
        except StateConflictError as exc:
            return self._conflict(request, payload, exc)
        self._notify_settled(campaign_id, new_state, None)
        return result

    # ------------------------------------------------------------- read side
    def get_state(self, campaign_id: str) -> Optional[GameState]:
        return self.store.get_state(campaign_id)

    def list_events(
        self, campaign_id: str, limit: int = 50, after_version: int = 0
    ) -> List[Dict[str, Any]]:
        return self.store.list_events(campaign_id, limit=limit, after_version=after_version)

    def get_request(self, request_id: str) -> Optional[Dict[str, Any]]:
        return self.store.get_request(request_id)