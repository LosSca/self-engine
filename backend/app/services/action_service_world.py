"""世界时钟与 NPC 回合：到点事件、居民日程与思维记录。"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional
from app.engines.game_clock import Clock, advance_state, duration_minutes
from app.engines.world_scheduler import catch_up_minute, plan_tick, run_tick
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
from app.services.action_service_support import (
    _ATTENDANCE,
    logger,
)


class ActionServiceWorldMixin:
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
