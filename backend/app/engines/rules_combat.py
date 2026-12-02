"""Combat rules.

Part of the deterministic rule evaluator: (world, state, action) -> RuleOutcome.
Rules never mutate state and never call a model, so the same inputs always
produce the same decision.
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


class CombatRules:
    """Combat rules."""

    @staticmethod
    def _seed(state: GameState, action: str, target_id: Optional[str]) -> int:
        """Deterministic RNG seed for one combat turn.

        Combat is resolved as pure arithmetic: the same campaign, the same
        target and the same turn always produce the same rolls, so a replay,
        a snapshot or a test can never disagree with what was committed.
        """
        raw = f"{state.campaign_id}|{state.turn}|{action}|{target_id or ''}"
        return int(hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16], 16)


    @staticmethod
    def _num(entity: EntityDef, key: str, default: float) -> float:
        value = entity.attributes.get(key, default)
        if isinstance(value, bool):
            return float(default)
        if isinstance(value, (int, float)):
            return float(value)
        return float(default)


    @classmethod
    def combatant_for(
        cls, entity: EntityDef, state: GameState
    ) -> CombatantState:
        """Current vitals for an entity, seeded from its authored attributes."""
        existing = state.combatants.get(entity.id)
        if existing is not None:
            return existing
        max_hp = max(1, int(cls._num(entity, "max_hp", cls._num(entity, "hp", 10))))
        return CombatantState(
            entity_id=entity.id,
            name=entity.name,
            hp=max_hp,
            max_hp=max_hp,
            alive=True,
            attack=max(1, int(cls._num(entity, "attack", 3))),
            defense=max(0, int(cls._num(entity, "defense", 1))),
            flee_chance=min(1.0, max(0.0, cls._num(entity, "flee_chance", 0.5))),
        )


    @staticmethod
    def _player_stats(world: WorldDefinition, state: GameState) -> Tuple[int, int]:
        attack = int(state.flags.get("player_attack", 4) or 4)
        defense = int(state.flags.get("player_defense", 1) or 1)
        items = {item.id: item for item in world.items}
        for item_id in state.equipment.values():
            item = items.get(item_id)
            if item is None:
                continue
            attack += int(item.bonus.get("attack", 0) or 0)
            defense += int(item.bonus.get("defense", 0) or 0)
        return attack, defense


    @staticmethod
    def _player_alive(state: GameState) -> bool:
        if state.flags.get("player_defeated"):
            return False
        hp = state.flags.get("player_hp")
        return not (isinstance(hp, int) and hp <= 0)


    def _enemy(
        self, world: WorldDefinition, state: GameState, target_id: Optional[str]
    ) -> Tuple[Optional[EntityDef], Optional[CombatantState], Optional[RuleOutcome]]:
        entities = {entity.id: entity for entity in world.entities}
        if not target_id:
            current = state.combat.get("target_id") or state.flags.get("combat_target")
            entity = entities.get(current) if current else None
            if entity is None:
                return None, None, RuleOutcome(
                    ok=False,
                    code="missing_target",
                    message="attack requires a target_id (the entity id).",
                )
        else:
            entity = entities.get(target_id)
            if entity is None:
                return None, None, RuleOutcome(
                    ok=False,
                    code="unknown_target",
                    message=f"There is no creature called '{target_id}' here.",
                )
        if entity.kind == "object":
            return None, None, RuleOutcome(
                ok=False,
                code="unsupported_target_kind",
                message=f"{entity.name} is not a combatant.",
            )
        if not self._entity_here(state, world, entity):
            return None, None, RuleOutcome(
                ok=False,
                code="entity_not_here",
                message=self._someone_not_here(entity, world, state),
            )
        combatant = self.combatant_for(entity, state)
        if not self._entity_alive(state, world, entity.id):
            return entity, combatant, RuleOutcome(
                ok=False,
                code="target_defeated",
                message=f"{entity.name} is already defeated.",
            )
        return entity, combatant, None


    def _attack(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str],
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        if not self._player_alive(state):
            return RuleOutcome(
                ok=False,
                code="player_defeated",
                message="You are in no shape to fight any more.",
            )
        entity, combatant, error = self._enemy(world, state, target_id)
        if error is not None:
            return error
        assert entity is not None and combatant is not None
        rng = random.Random(self._seed(state, "attack", entity.id))
        player_attack, _player_defense = self._player_stats(world, state)
        # A hit needs more than a lucky swing: compare the attacker's power to
        # the target's guard and fold the remainder into a bounded chance.
        hit_chance = min(0.95, max(0.05, 0.5 + (player_attack - combatant.defense) * 0.1))
        hit = rng.random() < hit_chance
        damage = 0
        if hit:
            base = max(1, player_attack - combatant.defense // 2)
            damage = max(1, base + rng.randint(0, max(0, base // 2)))
            damage = min(damage, combatant.hp)
        remaining = combatant.hp - damage
        defeated = hit and remaining <= 0
        counter = 0
        if not defeated:
            enemy_hit_chance = min(0.9, max(0.05, 0.5 + (combatant.attack - _player_defense) * 0.1))
            if rng.random() < enemy_hit_chance:
                counter = max(1, combatant.attack - _player_defense // 2 + rng.randint(0, 1))
        effects: List[Effect] = [
            Effect(kind="combat_hp", target=entity.id, value=remaining),
            Effect(kind="set_flag", target="combat_target", value=entity.id),
            Effect(kind="set_flag", target="combat_round", value=int(state.turn) + 1),
        ]
        if defeated:
            effects.append(Effect(kind="emit", target="combat_enemy_defeated", value=entity.id))
            effects.append(Effect(kind="set_flag", target="combat_active", value=False))
        else:
            effects.append(Effect(kind="set_flag", target="combat_active", value=True))
        if counter:
            effects.append(Effect(kind="player_damage", target="player", amount=counter))
        effects.append(Effect(kind="adjust_alert", target=entity.id, amount=1))
        if hit:
            effects.append(
                Effect(kind="adjust_relation", target=entity.id, value="player", amount=-1)
            )
        parts = [f"You strike at {entity.name}." if hit else f"You lunge at {entity.name} and miss."]
        if hit:
            parts.append(f"{entity.name} takes {damage} damage.")
        if defeated:
            parts.append(f"{entity.name} is defeated.")
        elif counter:
            parts.append(f"{entity.name} hits back for {counter} damage.")
        else:
            parts.append(f"{entity.name} fails to land a blow.")
        return RuleOutcome(
            ok=True,
            code="enemy_defeated" if defeated else ("player_hit" if hit else "player_missed"),
            message=" ".join(parts),
            effects=effects,
        )


    def _defend(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str],
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        if not self._player_alive(state):
            return RuleOutcome(
                ok=False,
                code="player_defeated",
                message="You are in no shape to fight any more.",
            )
        entity, combatant, error = self._enemy(world, state, target_id)
        if error is not None:
            if error.code in ("missing_target", "unknown_target", "entity_not_here"):
                return RuleOutcome(
                    ok=False,
                    code="not_in_combat",
                    message="There is nothing to defend against here.",
                )
            return error
        assert entity is not None and combatant is not None
        rng = random.Random(self._seed(state, "defend", entity.id))
        _attack, player_defense = self._player_stats(world, state)
        guard = 2 + player_defense
        hit_chance = min(0.9, max(0.05, 0.5 + (combatant.attack - (player_defense + 2)) * 0.1))
        damage = 0
        if rng.random() < hit_chance:
            damage = max(1, combatant.attack - (player_defense + 2) // 2 + rng.randint(0, 1))
        effects: List[Effect] = [
            Effect(kind="combat_hp", target=entity.id, value=combatant.hp),
            Effect(kind="set_flag", target="combat_target", value=entity.id),
            Effect(kind="set_flag", target="combat_active", value=True),
        ]
        if damage:
            effects.append(Effect(kind="player_damage", target="player", amount=damage))
            message = (
                f"You raise your guard (+{guard}). {entity.name} breaks through "
                f"for {damage} damage."
            )
        else:
            message = f"You raise your guard (+{guard}). {entity.name} cannot get past it."
        return RuleOutcome(
            ok=True, code="defended", message=message, effects=effects
        )


    def _flee(
        self,
        world: WorldDefinition,
        state: GameState,
        target_id: Optional[str] = None,
        params: Optional[Dict] = None,
    ) -> RuleOutcome:
        if not self._player_alive(state):
            return RuleOutcome(
                ok=False,
                code="player_defeated",
                message="You are in no shape to run any more.",
            )
        target = state.combat.get("target_id") or state.flags.get("combat_target")
        entity, combatant, error = self._enemy(world, state, target)
        if error is not None:
            if error.code in ("missing_target", "unknown_target", "entity_not_here"):
                return RuleOutcome(
                    ok=False,
                    code="not_in_combat",
                    message="You are not in combat with anyone here.",
                )
            return error
        assert entity is not None and combatant is not None
        rng = random.Random(self._seed(state, "flee", entity.id))
        if rng.random() < combatant.flee_chance:
            return RuleOutcome(
                ok=True,
                code="escaped",
                message=f"You break away from {entity.name}.",
                effects=[
                    Effect(kind="set_flag", target="combat_active", value=False),
                    Effect(kind="emit", target="combat_escaped", value=entity.id),
                ],
            )
        damage = max(1, combatant.attack // 2)
        return RuleOutcome(
            ok=True,
            code="escape_failed",
            message=f"You try to flee, but {entity.name} blocks you for {damage} damage.",
            effects=[
                Effect(kind="set_flag", target="combat_active", value=True),
                Effect(kind="player_damage", target="player", amount=damage),
            ],
        )

