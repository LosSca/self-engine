"""Deterministic rules for the supported actions.

Every rule answers one question - may this action happen right now? - and, when
the answer is yes, which effects the world should record. Rules never mutate
state, never call an LLM and never execute configuration as code, so the same
inputs always produce the same decision.
"""
from __future__ import annotations

import hashlib
import random
from typing import Any, Dict, List, Optional, Tuple

from app.engines.action_registry import get_action
from app.engines.event_engine import condition_holds, entity_item_count, entity_location
from app.engines import game_clock
from app.models.game import (
    CombatantState,
    Condition,
    DoorDef,
    Effect,
    EntityDef,
    GameState,
    ItemDef,
    LocationDef,
    RuleOutcome,
    WorldDefinition,
)


from app.engines.rules_support import _line, _end  # noqa: F401  (re-exported)


from app.engines.rules_combat import CombatRules
from app.engines.rules_explore import ExploreRules
from app.engines.rules_items import ItemRules
from app.engines.rules_shop import ShopRules
from app.engines.rules_social import SocialRules


class RulesEngine(ExploreRules, ItemRules, ShopRules, SocialRules, CombatRules):
    """Stateless rule evaluator: (world, state, action) -> RuleOutcome."""

    @staticmethod
    def _is_chinese(world: WorldDefinition) -> bool:
        """Whether this world speaks Chinese, honouring an unset field."""
        from app.utils.language import detect_language

        return detect_language(world) == "zh"

    def evaluate(
        self,
        world: WorldDefinition,
        state: GameState,
        action: str,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        params = params or {}
        kind = str(action)
        # The catalogue, not this method, decides which verbs exist: adding an
        # action means registering an ActionSpec, never editing a branch chain.
        spec = get_action(kind)
        handler = getattr(self, spec.handler, None) if spec is not None else None
        if spec is None or handler is None:
            return RuleOutcome(
                ok=False,
                code="action_not_supported",
                message=f"The action '{kind}' is not supported by the rules engine.",
            )
        outcome = handler(world, state, target_id, params)
        if outcome.ok:
            changed = [
                entity
                for entity in self._entities_present(world, state)
                if entity.id not in state.entities
            ]
            if changed:
                # The world says where entities *start*; the campaign state says
                # where they are now. Materialise who is here first, so their
                # position and health become authoritative (and survive reload)
                # from the first turn of the campaign onwards.
                seeding = [
                    Effect(kind="seed_entity", target=entity.id) for entity in changed
                ]
                outcome = outcome.model_copy(
                    update={"effects": seeding + list(outcome.effects)}
                )
        return outcome

    # -- world-authored actions -------------------------------------------

    def _custom(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        """Decide an action the world declared, using the event engine's checks.

        The world supplies conditions and effects as data; this method is the
        only code involved, so a configuration can never add behaviour.
        """
        params = params or {}
        action_id = str(params.get("action_id") or "").strip()
        if not action_id:
            return RuleOutcome(
                ok=False,
                code="custom_action_missing",
                message=(
                    "A custom action needs params.action_id naming the world's "
                    "custom action."
                ),
            )
        spec = next(
            (item for item in getattr(world, "custom_actions", []) or [] if item.id == action_id),
            None,
        )
        if spec is None:
            return RuleOutcome(
                ok=False,
                code="unknown_custom_action",
                message=f"This world declares no custom action '{action_id}'.",
            )
        label = spec.label or spec.id
        if target_id and spec.target != "none" and not self._known_target(world, state, target_id):
            return RuleOutcome(
                ok=False,
                code="unknown_target",
                message=f"'{target_id}' is not something {label} can act on here.",
            )
        if spec.target == "required" and not target_id:
            return RuleOutcome(
                ok=False,
                code="custom_target_required",
                message=f"{label} needs a target.",
            )
        # Imported lazily so the rules module stays free of an import cycle.
        unmet = [condition for condition in spec.requires if not condition_holds(state, world, condition)]
        if unmet:
            reasons = "; ".join(self._describe_condition(condition) for condition in unmet)
            return RuleOutcome(
                ok=False,
                code="condition_failed",
                message=f"{label} is not possible right now: {reasons}.",
            )
        return RuleOutcome(
            ok=True,
            code="custom_action",
            message=spec.description or label,
            effects=list(spec.effects),
        )

    @staticmethod
    def _known_target(world: WorldDefinition, state: GameState, target_id: str) -> bool:
        if any(item.id == target_id for item in world.items):
            return True
        if any(door.id == target_id for door in world.doors):
            return True
        if any(entity.id == target_id for entity in world.entities):
            return True
        if any(location.id == target_id for location in world.locations):
            return True
        return target_id in state.inventory

    @staticmethod
    def _someone_not_here(entity, world: WorldDefinition, state: GameState) -> str:
        """Say where the person actually is, when the world places them.

        "not here" alone reads like a bug to a player who just named someone
        who exists; naming the room they are standing in turns a dead end into
        a next step.
        """
        where = entity_location(state, world, entity.id)
        place = next((loc.name for loc in world.locations if loc.id == where), None)
        from app.utils.language import detect_language

        # staticmethod: no `self` here, so the language is read directly.
        chinese = detect_language(world) == "zh"
        if place:
            return (
                f"{entity.name}不在这里，在{place}。"
                if chinese
                else f"{entity.name} is not here - they are in {place}."
            )
        return (
            f"{entity.name}不在这里。"
            if chinese
            else f"{entity.name} is not here."
        )

    @staticmethod
    def _describe_condition(condition: Condition) -> str:
        kind = condition.kind
        if kind == "has_item":
            return f"you need '{condition.target}'"
        if kind == "item_count":
            return f"you need {condition.value} x '{condition.target}'"
        if kind == "door_open":
            wanted = "open" if condition.value in (None, True) else "closed"
            return f"door '{condition.target}' must be {wanted}"
        if kind == "at_location":
            return f"you must be at '{condition.target}'"
        if kind == "quest_status":
            return f"quest '{condition.target}' must be {condition.value}"
        if kind == "flag":
            return f"'{condition.target}' must be {condition.value}"
        if kind == "combatant_hp":
            return f"'{condition.target}' health must be {condition.op} {condition.value}"
        if kind == "combatant_alive":
            wanted = "alive" if condition.value in (None, True) else "dead"
            return f"'{condition.target}' must be {wanted}"
        if kind == "entity_at":
            return f"'{condition.target}' must be at '{condition.value}'"
        if kind == "entity_alive":
            wanted = "alive" if condition.value in (None, True) else "dead"
            return f"'{condition.target}' must be {wanted}"
        return f"{kind} '{condition.target}'"

    # -- helpers -----------------------------------------------------------

    @staticmethod
    def _items(world: WorldDefinition) -> Dict[str, ItemDef]:
        return {item.id: item for item in world.items}

    @staticmethod
    def _doors(world: WorldDefinition) -> Dict[str, DoorDef]:
        return {door.id: door for door in world.doors}

    @staticmethod
    def _locations(world: WorldDefinition) -> Dict[str, LocationDef]:
        return {loc.id: loc for loc in world.locations}

    @classmethod
    def _entities_present(cls, world: WorldDefinition, state: GameState) -> List[EntityDef]:
        """Living people and creatures at their current runtime location."""
        return [
            entity
            for entity in world.entities
            if cls._entity_here(state, world, entity) and entity.kind != "object"
            and cls._entity_alive(state, world, entity.id)
        ]

    @staticmethod
    def _entity_here(state: GameState, world: WorldDefinition, entity: EntityDef) -> bool:
        return entity_location(state, world, entity.id) == state.location_id

    @staticmethod
    def _entity_alive(state: GameState, world: WorldDefinition, entity_id: str) -> bool:
        combatant = state.combatants.get(entity_id)
        if combatant is not None and not combatant.alive:
            return False
        record = state.entities.get(entity_id)
        return record.alive if record is not None else True

    @staticmethod
    def _door_is_open(state: GameState, door: DoorDef) -> bool:
        return state.doors.get(door.id, door.opened)

    # -- actions -----------------------------------------------------------



def describe_outcome(outcome: RuleOutcome) -> str:
    """Compact debug rendering used by traces and logs."""
    status = "ok" if outcome.ok else "rejected"
    return f"{status}:{outcome.code} - {outcome.message}"
