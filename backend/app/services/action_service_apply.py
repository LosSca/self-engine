"""单回合结算：规则结果落地、事件触发、剧情推进与叙事输入组装。"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional
from app.engines.event_engine import (
    Fact,
    apply_effects,
    condition_holds,
    entity_location,
    run_triggered_events,
)
from app.engines.game_clock import Clock, advance_state, duration_minutes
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
from app.services.action_service_support import (
    _now,
    _settled_event_rows,
    logger,
)

from app.services.action_service_narration import _NarrationInput


class ActionServiceApplyMixin:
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
