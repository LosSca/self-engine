"""叙事层：提示词组装、叙事调用、降级与回放散文。"""

from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional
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
from app.services.narrative_service import (
    TemplateNarrator,
    capture_diagnostics,
    preset_router,
    render_fallback,
)
from app.services.summary_service import SUMMARY_EVERY_TURNS, summarize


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


class ActionServiceNarrationMixin:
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

    async def _call_narrator(self, *args, **kwargs):
        return await self.narrator.narrate(*args, **kwargs)
