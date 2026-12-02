"""知识上下文与采样：场景知识、焦点词与模型参数解析。"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional
from app.engines.event_engine import (
    Fact,
    apply_effects,
    condition_holds,
    entity_location,
    run_triggered_events,
)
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
from app.services.action_service_support import (
    _prefs,
    default_narrator_prompt,
    narrator_style_notes,
    logger,
)


class ActionServiceKnowledgeMixin:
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
