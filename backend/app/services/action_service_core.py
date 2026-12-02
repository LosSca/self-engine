"""对外入口：构造、幂等回放、提交、冲突重试与只读查询。"""

from __future__ import annotations

import sqlite3
from typing import Any, Callable, Dict, List, Optional
from app.db.game_state_store import GameStateStore, StateConflictError
from app.engines.rules_engine import RulesEngine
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
from app.services.narrative_service import (
    TemplateNarrator,
    capture_diagnostics,
    preset_router,
    render_fallback,
)
from app.services.action_service_support import (
    _ATTENDANCE,
    logger,
)


class ActionServiceCoreMixin:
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

    def _base(self, request: ActionRequest) -> Dict[str, Any]:
        return dict(
            request_id=request.request_id,
            campaign_id=request.campaign_id,
            action=request.action,
            actor_id=request.actor_id,
            actor_type=request.actor_type,
            target_id=request.target_id,
        )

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

    def get_state(self, campaign_id: str) -> Optional[GameState]:
        return self.store.get_state(campaign_id)

    def list_events(
        self, campaign_id: str, limit: int = 50, after_version: int = 0
    ) -> List[Dict[str, Any]]:
        return self.store.list_events(campaign_id, limit=limit, after_version=after_version)

    def get_request(self, request_id: str) -> Optional[Dict[str, Any]]:
        return self.store.get_request(request_id)
