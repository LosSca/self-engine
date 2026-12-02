"""Deterministic parser for typed player text.

Turns a short utterance into the same ActionRequest the structured API accepts:
verbs, targets, aliases and world-scoped candidates are resolved against the
world and state, with no model in the loop.
"""
from __future__ import annotations


import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from app.engines.action_registry import action_names, verb_table
from app.engines.event_engine import condition_holds, entity_item_count, entity_location
from app.models.game import ActionRequest, ActionResult, Condition, GameState, WorldDefinition
import logging
import sqlite3

from app.services import intent_advisor, starter_worlds, world_service
from app.services.rejection import rejection_message
from app.services.action_service import ActionService

logger = logging.getLogger(__name__)

from app.services.text_action_lexicon import (  # noqa: E402
    _shared_run,
    _VERBS,
    _WAIT_DURATIONS,
    _VERB_WORDS,
    _TRAILING,
    _LEADING_PARTICLES,
    _WORD_FOR_HINT,
    _LOOSE_NAME_MIN_RUN,
    _NAME_STOP_WORDS,
    _ENVELOPE,
)

_PARSE_FAILURES = {"missing_target", "ambiguous", "no_target"}
#: Public alias: callers that must tell "the rules refused this" apart from
#: "the rules read it fine" (e.g. verifying a generated option) use this set.
PARSE_FAILURES = _PARSE_FAILURES

#: Phrasing that means "I want to talk to X" without using the verb table's
#: words. "向旅人开口" names a person with the verb inside a compound (开口), so
#: the verb table finds nothing and the target was silently dropped. These are
#: *frames*: the person is still resolved against the real world, so a frame
#: can never invent a target.
_ADDRESS_FRAMES = (
    "向", "朝", "对", "跟", "和", "与", "冲",
    "turn to", "say to", "speak to", "speak with", "talk to", "talk with",
    "ask", "tell",
)
#: Openers that only mean "I start speaking"; they are never a target.
#: Order matters: the verb words come first so "问主管" keeps its verb, and the
#: list is only ever applied at the start of an utterance.
_ADDRESS_PARTICLES = (
    "向", "朝", "对着", "对于", "跟", "和", "与", "冲",
    "开口", "问起", "问道",
    "turn to", "say to", "speak to", "speak with", "talk to", "talk with",
)


@dataclass
class ParsedAction:
    action: str
    target_id: Optional[str] = None
    matched_name: str = ""
    confidence: str = "exact"
    candidates: List[str] = field(default_factory=list)
    note: str = ""
    #: Extra ActionRequest params the parse produced (e.g. action_id for a
    #: world-authored custom action).
    params: Dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        return {
            "action": self.action,
            "target_id": self.target_id,
            "matched_name": self.matched_name,
            "confidence": self.confidence,
            "candidates": list(self.candidates),
            "note": self.note,
            "params": dict(self.params),
        }


#: Anything with a CJK ideograph counts as Chinese for the memory key, so a
#: world taught in Chinese is not queried with an English translation.
_CJK = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")


def _lang_key(text: str) -> str:
    """Language bucket of one utterance: only what changes the meaning."""
    return "zh" if _CJK.search(text or "") else ""


def _norm(text: str) -> str:
    value = (text or "").strip()
    envelope = _ENVELOPE.match(value)
    if envelope and envelope[1].upper() in ("DO", "SAY"):
        value = value[envelope.end():].strip()
    for prefix in _LEADING_PARTICLES:
        if value.startswith(prefix):
            value = value[len(prefix):].strip()
    return value


def _verb_prefix(text: str, verb: str) -> bool:
    if not text.startswith(verb):
        return False
    rest = text[len(verb):]
    return not (
        rest and verb[-1].isascii() and verb[-1].isalnum()
        and (rest[0].isalnum() or rest[0] == "_")
    )


#: Verbs that some authors bake into a name ("Open Door", "打开的门").
_VERB_PREFIXES = (
    "open", "unlock", "take", "pick", "use", "talk", "move", "go", "attack",
    "defend", "flee", "buy", "sell", "equip", "unequip", "choose", "look",
    "investigate", "inspect", "examine",
)


def _door_verb(name: str) -> str:
    """'Open Door' -> 'open door'; 'Inner Door' -> '' (no verb baked in)."""
    lowered = " ".join((name or "").lower().split())
    for verb in _VERB_PREFIXES:
        if lowered == verb:
            return ""
        if lowered.startswith(verb + " "):
            return lowered
    return ""


def _clean_target(text: str) -> str:
    value = text.strip().strip("，,、:：")
    for suffix in ("这个", "那个"):
        if value.startswith(suffix):
            value = value[len(suffix):]
    return value.strip()


def _strip_address_particles(text: str, leading: int = 2) -> str:
    """Drop a leading "向/对/跟…开口" scaffold, keeping the verb that follows."""
    value = (text or '').strip()
    # Only a couple of rounds: the scaffold is at the front, and stripping
    # deeper would eat the verb itself ("问主管" must stay "问主管").
    for _ in range(max(0, leading)):
        stripped = False
        for particle in _ADDRESS_PARTICLES:
            if not particle or not value.startswith(particle):
                continue
            rest = value[len(particle):].strip().lstrip('，,、:：')
            if not rest or rest == value:
                continue
            value = rest
            stripped = True
            break
        if not stripped:
            break
    return value


def _aliases(names: Sequence[str]) -> List[str]:
    """Normalised lookup names, including underscore/spaced spellings.

    Authors write ids as iron_key; players type "iron key". Both spellings
    should resolve to the same candidate, so every name also contributes a
    space-joined and an underscore-joined variant.
    """
    out: List[str] = []
    seen = set()
    for name in names:
        if not name:
            continue
        base = name.strip().lower()
        if not base:
            continue
        for variant in (base, base.replace("_", " "), base.replace(" ", "_")):
            cleaned = " ".join(variant.split())
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                out.append(cleaned)
    return out


class _Candidate:
    __slots__ = ("id", "names", "kind", "verb")

    def __init__(self, item_id: str, names: Sequence[str], kind: str, verb: str = ""):
        self.id = item_id
        self.names = _aliases(names)
        self.kind = kind
        #: Names that describe the action as well as the object ("Open Door").
        #: Ordinary matching would strip the verb from the utterance, so these
        #: names are compared against the whole lowered utterance instead.
        self.verb = verb.strip().lower()

    def match(self, fragment: str) -> int:
        fragment = fragment.strip().lower().replace("_", " ")
        if not fragment:
            return 0
        best = 0
        for name in self.names:
            if name == fragment:
                return 1000 + len(name)
            if fragment.startswith(name) or name.startswith(fragment):
                best = max(best, 500 + min(len(name), len(fragment)))
            elif name in fragment:
                best = max(best, 200 + len(name))
        return best


class TextActionParser:
    """Deterministic utterance -> (action, target) mapping."""

    def parse(
        self,
        text: str,
        world: WorldDefinition,
        state: GameState,
        *,
        improvise: bool = True,
    ) -> Optional[ParsedAction]:
        """Map an utterance to an action.

        `improvise=False` is for the advisor's second look: it must be able to
        tell "I mapped nothing" from "I would record an attempt", otherwise a
        model would never get the chance to name a real action first.
        """
        envelope = _ENVELOPE.match((text or "").strip())
        mode = envelope[1].upper() if envelope else "DO"
        if mode not in ("DO", "SAY"):
            return None
        raw = _norm(text)
        if not raw:
            return None
        lowered = raw.lower()
        for suffix in _TRAILING:
            if suffix and lowered.endswith(suffix):
                lowered = lowered[: -len(suffix)].strip()
        if mode == "SAY":
            # Speech may lead with the listener and put the verb inside a
            # compound ("向旅人开口，问…"). Dropping the address particles here
            # leaves either a bare verb ("问…") or a bare listener ("旅人…"),
            # both of which the tables below can read.
            lowered = _strip_address_particles(lowered)
        action, fragment = self._split_verb(lowered)
        if action is None and mode == "DO":
            # "向旅人问好": the frame was leading, so the verb sits behind the
            # listener instead of in front of it. Reading the sentence again
            # with the frame removed finds it; without this, plainly worded
            # speech is filed as an improvised attempt.
            bare = _strip_address_particles(lowered)
            if bare and bare != lowered:
                # Two readings of the same sentence: the verb may be bare
                # ("问旅人好") or the listener may lead ("旅人问好"). The
                # second only counts when the name really is a world entity,
                # otherwise "问旅人好" would be read as talking to "旅人好".
                bare_action, bare_fragment = self._split_verb(bare)
                if bare_action != "talk":
                    split_action, listener, bare_fragment = self._split_address_verb(bare)
                    if split_action == "talk" and self._names_world_entity(listener, world):
                        bare_action = "talk"
                if bare_action == "talk":
                    # Keep the listener in the fragment: the talk branch below
                    # resolves it, and "旅人问好" names the listener more
                    # clearly than the leftover "好" does.
                    action, fragment = bare_action, bare
        if mode == "SAY" and action not in (None, "talk"):
            return None
        #: True when a rule did read this sentence and found it impossible
        #: ("开着的那把铁钥匙", "拿起月亮"). Such a sentence must not become an
        #: attempt: "明确动作不许被猜" cuts both ways, and it also keeps the
        #: advisor from re-reading a sentence that already has an answer.
        #: Every `return None` below happens *before* that rule reads anything.
        explained = False
        if action is None:
            if mode == "DO":
                custom = self._split_custom_verb(lowered, world)
                if custom is not None:
                    return self._resolve_custom(custom[0], custom[1], world, state)
            guessed = self._guess_without_verb(lowered, world, state)
            if guessed is not None and (mode == "DO" or guessed.action == "talk"):
                # A guess is only a hint: if the words did not really name the
                # thing, the attempt is still an attempt.
                if guessed.confidence not in _PARSE_FAILURES:
                    return guessed
            if mode == "SAY":
                # "老板，这块铁怎么卖？" is speech. The rule for talking needs
                # somebody here, and it says who is - the same answer the
                # advisor would give, without paying for a model call.
                return self._addressable(state, world, "talk", raw, lowered)
            if mode == "DO" and improvise and not explained and self._improvise_allowed(lowered):
                return self._improvise(lowered, world, state)
            return None
        parsed = self._resolve(action, fragment, world, state, utterance=text)
        if parsed is not None:
            return parsed
        if action in ("move", "travel") and fragment:
            # "去铁匠铺" is how people actually name a place: they shorten it.
            # This runs after the exact resolver so an ordinary name always
            # wins; it only stops a shortened place name from becoming
            # missing_target. Stop at the place name: "去铁匠铺看看" is a move,
            # not a look - the suffix names the errand, not the verb.
            loose = self._loose_place(fragment, world, state)
            if loose is not None:
                return loose
        # The rule behind this verb ran and refused the sentence. This is a
        # complete answer, not an unmapped one.
        explained = True
        return ParsedAction(
            action=action,
            confidence="missing_target",
            note=f"could not resolve a target from '{fragment}'",
        )

    @classmethod
    def _addressable(
        cls,
        state: GameState,
        world: WorldDefinition,
        action: str,
        text: str,
        lowered: str = '',
    ) -> Optional[ParsedAction]:
        """Who the speech was addressed to, or an honest "nobody heard it".

        A player who types speech expects the person in front of them to hear
        it. Two things used to go wrong here: the name in the sentence was
        never resolved, so the rule saw a talk with no target and only listed
        who was around; and when nobody was around, speech came back as a plain
        rejection, as if the player had typed nonsense. Naming a listener is
        resolving a target like any other verb's, so it goes through the same
        candidate table, and a listener who is named but not here says so
        instead of being silently dropped.
        """
        named = cls._addressed_entity(lowered or _norm(text), world, state)
        if named is not None:
            return ParsedAction(
                action=action,
                target_id=named.id,
                matched_name=cls._display(named, world, action),
                confidence="exact",
                note="spoke to the listener in the sentence",
            )
        here = cls._talk_candidates(world, state)
        if not here:
            absent = cls._named_but_absent(lowered or _norm(text), world, state)
            if absent is not None:
                # Naming a real person who is elsewhere is a different answer
                # from an empty room, and the player deserves the one that is
                # true: the rule layer says they are not here.
                return ParsedAction(
                    action=action,
                    target_id=absent.id,
                    matched_name=cls._display(absent, world, action),
                    confidence="exact",
                    note="the listener named is somewhere else",
                )
            return ParsedAction(
                action=action,
                confidence="missing_target",
                note="nobody is here to hear it",
            )
        if len(here) == 1:
            return ParsedAction(
                action=action,
                target_id=here[0].id,
                matched_name=cls._display(here[0], world, action),
                confidence="spoken",
                note="the only person here hears it",
            )
        return ParsedAction(
            action=action,
            confidence="spoken",
            note="said it out loud here",
            candidates=[candidate.id for candidate in here],
        )

    @classmethod
    def _addressed_entity(
        cls, text: str, world: WorldDefinition, state: GameState
    ) -> Optional["_Candidate"]:
        """The person named right after an address frame, if the world has one.

        The frame matters: a place mentioned elsewhere in the same sentence
        ("去指挥中心问主管") must not be mistaken for the listener. Only a name
        that sits immediately after the frame counts, and it must resolve to a
        real, living entity - a speech frame can never invent one.
        """
        lowered = (text or '').lower().replace('_', ' ')
        here = cls._talk_candidates(world, state)
        # Two readings, and the frame is the better evidence: a name right
        # after an address frame ("向旅人", "ask the traveler") is the listener.
        # Inside speech, naming a person at all usually means speaking to them
        # ("问主管…"), so a mention counts only when the room has one person
        # and the sentence does not frame somebody else.
        best = None
        best_span = -1
        for frame in _ADDRESS_FRAMES:
            start = lowered.find(frame)
            while start >= 0:
                after = start + len(frame)
                for candidate in here:
                    name = cls._name_after(lowered, after, candidate)
                    if name is not None and len(name) > best_span:
                        best, best_span = candidate, len(name)
                start = lowered.find(frame, start + 1)
        if best is not None:
            return best
        # Falling back to *any* entity would resolve to people who are not in
        # the room; then the rule refuses with "not here" for someone the
        # player never doubted was present. A missing listener is still worth
        # reporting, so the absent-named branch below looks at all of them.
        return cls._only_named_person(lowered, here)

    @classmethod
    def _named_but_absent(
        cls, text: str, world: WorldDefinition, state: GameState
    ) -> Optional["_Candidate"]:
        """A person the sentence names who is real but is not in this room."""
        everywhere = cls._talk_candidates(world, state, anywhere=True)
        if not everywhere:
            return None
        lowered = (text or '').lower().replace('_', ' ')
        for frame in _ADDRESS_FRAMES:
            start = lowered.find(frame)
            while start >= 0:
                after = start + len(frame)
                for candidate in everywhere:
                    if cls._name_after(lowered, after, candidate) is not None:
                        return candidate
                start = lowered.find(frame, start + 1)
        return cls._only_named_person(lowered, everywhere)

    @staticmethod
    def _only_named_person(
        text: str, candidates: Sequence["_Candidate"]
    ) -> Optional["_Candidate"]:
        """The single person the sentence names, when it names exactly one."""
        named = [c for c in candidates if c.match(text) >= 200]
        if len(named) <= 1:
            return named[0] if named else None
        # More than one name in the sentence: pick the one it names most
        # precisely (a full name beats a shared prefix), and only if that is
        # unambiguous. Two genuinely different people means the sentence did
        # not choose, so it stays unresolved.
        ranked = sorted(named, key=lambda c: c.match(text), reverse=True)
        first, second = ranked[0].match(text), ranked[1].match(text)
        first_id, second_id = ranked[0].id, ranked[1].id
        del first_id, second_id
        return ranked[0] if first > second else None

    @staticmethod
    def _name_after(
        text: str, offset: int, candidate: "_Candidate"
    ) -> Optional[str]:
        """The candidate's name starting right after `offset`.

        A player who writes 守卫 for 守林人 has named a real person with the
        wrong word - the same word the game itself would use loosely. Refusing
        it as "there is nothing by that name" is technically true and useless,
        so a window that shares enough characters with a name resolves to it.
        The threshold is deliberately high: two shared characters, and the
        candidate must be the closest one, or an off-hand word could decide
        who the player is talking to.
        """
        window = text[offset: offset + 24].lstrip('，,、 \t')
        if not window:
            return None
        for name in candidate.names:
            if window.startswith(name):
                return name
        # Cut the window at the first verb or particle: 向守卫开口 has the name
        # 守卫 followed by 开口, and comparing the whole window would compare
        # the verb too.
        head = window
        for stop in _NAME_STOP_WORDS:
            cut = head.find(stop)
            if 0 < cut < len(head):
                head = head[:cut]
        head = head.strip()
        if not head:
            return None
        best_name, best_run = None, 0
        for name in candidate.names:
            run = _shared_run(head, name)
            if run > best_run:
                best_name, best_run = name, run
        if best_name is not None and best_run >= _LOOSE_NAME_MIN_RUN:
            return head[: len(head)]
        return None

    @staticmethod
    def _improvise_allowed(lowered: str) -> bool:
        """Whether an unmapped sentence is worth recording as an attempt.

        Two utterances are deliberately *not* improvised:

        * one that names a thing here and nothing else ("iron") - the player
          already named the object, they just have not said what to do with it;
        * one that spells a real verb with a prefix ("takeover iron_key",
          "lookout guard") - that is a slip, and recording "takeover" as an
          attempt teaches the player nothing while it looks like it worked.
        """
        text = (lowered or "").strip()
        # One clause is enough: Chinese has no spaces, so the word count says
        # nothing about whether a sentence was written. A single Latin word is
        # not one - it is a bare name, and naming a thing is not an attempt.
        if not text:
            return False
        if text.isascii() and len(text.split()) < 2:
            return False
        if not text.isascii() and len(text) < 2:
            return False
        words = text.split()
        first = words[0].strip(",.;:!?，。；：") if words else ""
        if (
            len(first) > 2
            and first not in _VERB_WORDS
            and any(
                # English verbs are space-delimited, so the "word" has to be
                # understood without spaces: "openly", "guardrail", "takeover".
                first.startswith(verb) and first[len(verb):].isalpha()
                for verb in _VERB_WORDS
                if verb.isascii()
            )
        ):
            # A real verb with something stuck to it: the writer meant a verb,
            # just not as one. Recording that as a free attempt would swallow
            # the typo silently, so it stays a parse error.
            return False
        for _action, verbs in _VERBS:
            for verb in verbs:
                verb = verb.rstrip()
                if verb and any(
                    text.startswith(verb + extra) for extra in ("over", "out", "ing")
                ):
                    return False
        return True

    def _improvise(
        self, lowered: str, world: WorldDefinition, state: GameState
    ) -> Optional[ParsedAction]:
        """Anything else the player described: attempt it, do not reject it.

        Free text is the point of a text adventure. The rule engine still owns
        the outcome - `_improvise` records the attempt and changes nothing
        else - so this is not a bypass, it is a verb the world always has.
        """
        text = (lowered or "").strip()
        if not text:
            return None
        # The envelope ([DO], [SAY]) is our own syntax: it is stripped here so
        # the recorded attempt reads like what the player wrote.
        text = _ENVELOPE.sub("", text).strip()
        text = text.strip("[]").strip()
        return ParsedAction(
            action="improvise",
            confidence="improvised",
            note="not a defined verb: attempted as written",
            params={"attempt": text[:280]},
        )

    def _loose_place(
        self, fragment: str, world: WorldDefinition, state: GameState
    ) -> Optional[ParsedAction]:
        """Resolve a shortened place name, but only when exactly one place fits.

        "铁匠铺" against "Forge" is not a name match; it is a meaning match. The
        cheap approximation is a shared character run with the place's name or
        the words in that place's own description, and only a unique hit is
        accepted - an ambiguous one stays a rejection, because guessing between
        two places would move the player somewhere they never asked for.
        """
        names = {fragment}
        for prefix in ("去", "到", "前往", "走"):
            if fragment.startswith(prefix):
                names.add(fragment[len(prefix):].strip())
        # A place's own name is the best evidence there is: if one place is
        # named anywhere in the utterance, the errand after it ("看看", "一趟")
        # changes nothing.
        for location in world.locations:
            for alias in (location.name, location.id):
                alias = (alias or "").strip().lower()
                if alias and alias in fragment:
                    return ParsedAction(
                        action="move",
                        target_id=location.id,
                        matched_name=location.name,
                        confidence="named",
                        note=f"named {location.name} inside '{fragment}'",
                    )
        for enclitic in ("那里", "那儿", "去看看", "看看", "看看去", "一趟"):
            for name in list(names):
                if name.endswith(enclitic):
                    names.add(name[: -len(enclitic)].strip())
        scored: List[Tuple[int, str]] = []
        for location in world.locations:
            haystack = f"{location.id} {location.name}".lower()
            for name in names:
                if not name:
                    continue
                if name in haystack:
                    scored.append((1000 + len(name), location.id))
                    break
                # A place the player half-remembers: the same place said with
                # one different character ("村子广场" for "村口广场") is not a
                # name match, but it is the same intent, and rejecting it
                # tells the player their words were wrong when they were not.
                # Only a unique, high-overlap hit counts, so two places that
                # both look similar stay a rejection.
                overlap = _shared_run(name, location.name)
                if overlap >= _LOOSE_NAME_MIN_RUN:
                    scored.append((500 + overlap, location.id))
                    break
                # The player's own word for a place ("铁匠铺") is not in its
                # English name, so the Chinese description an author wrote is
                # part of the evidence. Without it a translated world would
                # reject every shortened name.
                hint = (
                    f"{getattr(location, 'description', '') or ''}"
                    f" {getattr(location, 'name', '')}"
                ).lower()
                # The player's word has to be inside the utterance, and it has
                # to actually mean this place: a table entry that no world word
                # corroborates is not evidence.
                corroborated = [
                    word
                    for word in _WORD_FOR_HINT.get(location.id, ())
                    if not word.isascii() or word in hint or word in location.id.lower()
                ]
                if any(word in name for word in corroborated):
                    scored.append((40, location.id))
                    break
        if not scored:
            return None
        scored.sort(reverse=True)
        if len(scored) > 1 and scored[0][0] == scored[1][0]:
            return None
        location_id = scored[0][1]
        target = next((l for l in world.locations if l.id == location_id), None)
        return ParsedAction(
            action="move",
            target_id=location_id,
            matched_name=getattr(target, "name", location_id),
            confidence="loose",
            note=f"matched a place from '{fragment}'",
        )

    def _split_verb(self, text: str) -> Tuple[Optional[str], str]:
        for action, verbs in _VERBS:
            for verb in verbs:
                verb = verb.rstrip()
                if _verb_prefix(text, verb):
                    return action, _clean_target(text[len(verb):])
        return None, text

    @staticmethod
    def _named_anywhere(
        name: str, world: WorldDefinition
    ) -> Optional["_Candidate"]:
        """The person a bare name refers to, wherever they are standing."""
        needle = (name or "").strip().lower()
        if not needle:
            return None
        for entity in world.entities:
            if needle in (entity.name.lower(), entity.id.lower()):
                if entity.kind == "object":
                    return None
                return _Candidate(entity.id, [entity.name, entity.id], entity.kind)
        return None

    @staticmethod
    def _names_world_entity(text: str, world: WorldDefinition) -> bool:
        """Whether a word is actually a name in this world (not just any word)."""
        needle = (text or "").strip().lower()
        if not needle:
            return False
        for entity in world.entities:
            if needle in (entity.name.lower(), entity.id.lower()):
                return True
        for location in world.locations:
            if needle in (location.name.lower(), location.id.lower()):
                return True
        return False

    @staticmethod
    def _split_address_verb(
        text: str,
    ) -> Tuple[Optional[str], str, str]:
        """Split "listener + talk verb" ("旅人问好") into its two parts.

        Speech puts the listener first more often than a verb table allows
        for, and the verb then sits *after* a name the parser only learns
        about from the world. Only talk-shaped verbs take this reading, and
        the word before the verb has to be a name in this world - otherwise
        "问旅人好" would be read as listener "问" talking to "旅人好".
        """
        for action, verbs in _VERBS:
            if action != "talk":
                continue
            for verb in verbs:
                verb = verb.rstrip()
                if not verb:
                    continue
                index = text.find(verb)
                if index <= 0:
                    continue
                listener = text[:index].strip()
                if not listener:
                    continue
                rest = _clean_target(text[index + len(verb):])
                return action, listener, rest
        return None, "", text

    # -- world-authored actions --------------------------------------------
    @staticmethod
    def _custom_verbs(world: WorldDefinition) -> List[Tuple[str, str]]:
        """(verb, custom action id) pairs, longest phrase first."""
        pairs: List[Tuple[str, str]] = []
        for spec in getattr(world, "custom_actions", []) or []:
            for verb in spec.verbs:
                cleaned = (verb or "").strip().lower()
                if cleaned:
                    pairs.append((cleaned, spec.id))
        pairs.sort(key=lambda pair: len(pair[0]), reverse=True)
        return pairs

    def _split_custom_verb(
        self, text: str, world: WorldDefinition
    ) -> Optional[Tuple[str, str]]:
        for verb, action_id in self._custom_verbs(world):
            if _verb_prefix(text, verb):
                return action_id, _clean_target(text[len(verb):])
        return None

    def _resolve_custom(
        self, action_id: str, fragment: str, world: WorldDefinition, state: GameState
    ) -> Optional[ParsedAction]:
        spec = next(
            (
                item
                for item in getattr(world, "custom_actions", []) or []
                if item.id == action_id
            ),
            None,
        )
        if spec is None:
            return None
        label = spec.label or spec.id
        params = {"action_id": spec.id}
        if spec.target == "none" or not fragment:
            if spec.target == "required":
                return ParsedAction(
                    action="custom",
                    confidence="missing_target",
                    note=f"{label} needs a target.",
                    params=params,
                )
            return ParsedAction(action="custom", confidence="verb_only", params=params)
        matched = self._best(fragment, self._custom_candidates(world, state))
        if matched is None:
            if spec.target == "required":
                return ParsedAction(
                    action="custom",
                    confidence="missing_target",
                    note=f"could not resolve a target from '{fragment}'",
                    params=params,
                )
            return ParsedAction(action="custom", confidence="verb_only", params=params)
        return ParsedAction(
            action="custom",
            target_id=matched.id,
            matched_name=matched.names[0] if matched.names else matched.id,
            confidence="exact",
            params=params,
        )

    def _custom_candidates(
        self, world: WorldDefinition, state: GameState
    ) -> List[_Candidate]:
        """Anything the player could name as the target of a world action."""
        candidates: List[_Candidate] = []
        seen = set()
        for candidate in (
            self._move_candidates(world, state)
            + self._item_candidates(world, state)
            + self._door_candidates(world, state)
            + self._entity_candidates(world, state)
            + self._talk_candidates(world, state)
        ):
            if candidate.id in seen:
                continue
            seen.add(candidate.id)
            candidates.append(candidate)
        return candidates

    @staticmethod
    def _free_form_look(text: str) -> Optional[ParsedAction]:
        """把一句规则表外的自然语言降级成「看清这地方」。

        只对 DO（或无信封的自由输入）生效：SAY/META/CONTINUE 是玩家在聊天或
        跳过，硬掰成动作反而是替玩家做主。理由写在 execute() 调用处。
        """
        raw = (text or "").strip()
        envelope = _ENVELOPE.match(raw)
        mode = envelope[1].upper() if envelope else "DO"
        if mode != "DO":
            return None
        body = _norm(raw)
        if len(body) < 2:
            return None
        return ParsedAction(
            action="look",
            confidence="verb_only",
            note="",
            params={"free_form": body[:400]},
        )

    def _guess_without_verb(
        self, text: str, world: WorldDefinition, state: GameState
    ) -> Optional[ParsedAction]:
        candidates: List[Tuple[str, _Candidate]] = []
        candidates.extend(("move", c) for c in self._move_candidates(world, state))
        candidates.extend(("take", c) for c in self._item_candidates(world, state))
        candidates.extend(("talk", c) for c in self._talk_candidates(world, state))
        candidates.extend(("open", c) for c in self._door_candidates(world, state))
        matches = {
            (action, candidate.id): candidate
            for action, candidate in candidates
            if candidate.match(text) >= 1000
        }
        if len(matches) != 1:
            return None
        (action, _target_id), candidate = next(iter(matches.items()))
        return ParsedAction(
            action=action,
            target_id=candidate.id,
            matched_name=self._display(candidate, world, action),
            confidence="name_only",
        )

    def _resolve(
        self,
        action: str,
        fragment: str,
        world: WorldDefinition,
        state: GameState,
        utterance: str = "",
    ) -> Optional[ParsedAction]:
        if action == "look":
            if fragment in ("", "around", "周围", "四周"):
                return ParsedAction(action="look", confidence="verb_only")
            # Looking *at* something is not looking around: a named target has
            # to reach the rule layer as an inspection, otherwise the NPC/item
            # is silently dropped, the room is described instead, and the
            # player is told nothing about what they asked about.
            candidates = (
                self._entity_candidates(world, state)
                + self._item_candidates(world, state)
                + self._door_candidates(world, state)
            )
            matched = self._best(fragment, candidates)
            if matched is not None:
                return ParsedAction(
                    action="investigate",
                    target_id=matched.id,
                    matched_name=self._display(matched, world, "investigate"),
                    confidence="exact",
                    note=f"looking at {matched.id} from '{fragment}'",
                )
            return ParsedAction(action="look", target_id=fragment)
        if action == "flee":
            return ParsedAction(action="flee", confidence="verb_only")
        if action in ("attack", "defend"):
            enemies = self._enemy_candidates(world, state)
            matched = None
            if fragment:
                candidates = self._entity_candidates(world, state)
                matched = self._best(fragment, candidates, exact_only=True)
                if matched is None and fragment.startswith("the "):
                    matched = self._best(fragment[4:], candidates, exact_only=True)
                if matched is None:
                    return ParsedAction(
                        action=action,
                        confidence="missing_target",
                        note=f"could not resolve an unambiguous target from '{fragment}'",
                    )
            elif action == "attack":
                matched = enemies[0] if len(enemies) == 1 else None
                if matched is None:
                    return ParsedAction(
                        action=action,
                        confidence="ambiguous" if enemies else "no_target",
                        note="Name one living enemy here to attack.",
                    )
            return ParsedAction(
                action=action,
                target_id=matched.id if matched else None,
                matched_name=self._display(matched, world, action) if matched else "",
                confidence="exact" if matched else "verb_only",
            )
        if action in ("buy", "sell"):
            candidates = (
                self._shop_candidates(world, state)
                if action == "buy"
                else self._item_candidates(world, state)
            )
            matched = self._best(fragment, candidates) if fragment else None
            if matched is None:
                return ParsedAction(
                    action=action,
                    confidence="missing_target",
                    note=f"could not resolve a target from '{fragment}'",
                )
            return ParsedAction(
                action=action,
                target_id=matched.id,
                matched_name=self._display(matched, world, action),
                confidence="exact",
            )
        if action == "investigate":
            if not fragment:
                return ParsedAction(action="investigate", confidence="verb_only")
            candidates = (
                self._entity_candidates(world, state)
                + self._item_candidates(world, state)
                + self._door_candidates(world, state)
                + self._move_candidates(world, state)
            )
            matched = self._best(fragment, candidates)
            if matched is None:
                return ParsedAction(
                    action="investigate",
                    confidence="missing_target",
                    note=f"could not resolve a target from '{fragment}'",
                )
            return ParsedAction(
                action="investigate",
                target_id=matched.id,
                matched_name=self._display(matched, world, "investigate"),
                confidence="exact",
            )
        if action == "talk" and not fragment:
            return ParsedAction(action="talk", confidence="verb_only")
        if action == "talk":
            # "旅人问好": no frame at all, just a name and the verb. The name
            # is world knowledge, so this reading is tried against every
            # person in the world - but the resolved id still reaches the
            # rule layer, which is what decides whether they are here.
            bare_action, bare_listener, _bare_rest = self._split_address_verb(
                fragment
            )
            if bare_action == "talk" and self._names_world_entity(
                bare_listener, world
            ):
                speaker = self._named_anywhere(bare_listener, world)
                if speaker is not None:
                    return ParsedAction(
                        action="talk",
                        target_id=speaker.id,
                        matched_name=self._display(speaker, world, action),
                        confidence="exact",
                        note="the listener led the sentence",
                    )
            # whatever the remainder names. Resolving it here keeps speech on
            # the same candidate table as every other verb instead of falling
            # through to a nameless talk.
            #
            # The listener may also come first ("向旅人问好"), where the verb
            # sits behind the address frame rather than in front of it. Strip
            # the frame and try both readings, so either word order resolves.
            listener = self._addressed_entity(fragment, world, state)
            if listener is None:
                bare = _strip_address_particles(fragment)
                if bare and bare != fragment:
                    listener = self._addressed_entity(bare, world, state)
            if listener is None:
                # "旅人问好": the verb sat inside the sentence, so the address
                # frame is gone and only a bare name leads. Still a listener,
                # and still only if this world actually has that name.
                action_word, listener_name, _rest = self._split_address_verb(
                    fragment
                )
                if action_word == "talk" and self._names_world_entity(
                    listener_name, world
                ):
                    listener = self._addressed_entity(listener_name, world, state)
            if listener is not None:
                return ParsedAction(
                    action="talk",
                    target_id=listener.id,
                    matched_name=self._display(listener, world, action),
                    confidence="exact",
                )
        if action == "wait":
            # Waiting has no target: the duration lives in params so the rule
            # never has to parse prose.
            params = {}
            for word, value in _WAIT_DURATIONS:
                if word in fragment or word in utterance:
                    params["minutes"] = value
                    break
            return ParsedAction(action="wait", confidence="verb_only", params=params)
        if action in ("dismantle", "combine"):
            if not fragment:
                return ParsedAction(
                    action=action,
                    confidence="missing_target",
                    note=f"{action} needs a target.",
                )
            # dismantle acts on what you hold; combine names what you want to
            # build, which by definition you do not hold yet. Both stay inside
            # the rule engine's authority: the parser only resolves an id.
            candidates = self._carried_candidates(world, state)
            if action == "combine":
                held = {candidate.id for candidate in candidates}
                candidates = candidates + [
                    _Candidate(item.id, [item.name, item.id], "item")
                    for item in world.items
                    if item.craftable and item.id not in held
                ]
            matched = self._best(
                fragment, candidates, whole=utterance or fragment
            )
            if matched is None:
                return None
            return ParsedAction(
                action=action,
                target_id=matched.id,
                matched_name=self._display(matched, world, action),
                confidence="exact",
            )
        if action == "move":
            rules = ("move", self._move_candidates(world, state))
        elif action in ("take", "use", "equip"):
            rules = (action, self._item_candidates(world, state))
        elif action == "unequip":
            if not fragment:
                return ParsedAction(action="unequip", confidence="verb_only")
            rules = ("unequip", self._item_candidates(world, state))
        elif action == "open":
            rules = ("open", self._door_candidates(world, state))
        elif action == "talk":
            rules = ("talk", self._talk_candidates(world, state))
        else:
            return None
        matched = self._best(fragment, rules[1], whole=utterance or fragment)
        if matched is None:
            return None
        return ParsedAction(
            action=rules[0],
            target_id=matched.id,
            matched_name=self._display(matched, world, rules[0]),
            confidence="exact",
        )

    @staticmethod
    def _best(
        fragment: str,
        candidates: List[_Candidate],
        exact_only: bool = False,
        whole: str = "",
    ) -> Optional[_Candidate]:
        def score(candidate: "_Candidate") -> int:
            best = candidate.match(fragment)
            if whole and candidate.verb:
                # The authored name already contains the verb, so the verb was
                # stripped from the utterance before matching; compare against
                # the full sentence instead.
                if _norm(whole) == _norm(candidate.verb) or _norm(whole).startswith(candidate.verb + " "):
                    if not fragment or fragment in candidate.verb or candidate.verb.endswith(fragment):
                        best = max(best, 900)
            return best

        ranked = sorted(
            ((score(candidate), candidate) for candidate in candidates),
            key=lambda pair: pair[0],
            reverse=True,
        )
        if not ranked or ranked[0][0] == 0:
            return None
        if exact_only and ranked[0][0] < 1000:
            return None
        if len(ranked) > 1 and ranked[1][0] == ranked[0][0] and ranked[0][0] > 0:
            return None  # ambiguous, let the caller report candidates
        return ranked[0][1]

    @staticmethod
    def _display(candidate: _Candidate, world: WorldDefinition, action: str) -> str:
        if action in ("buy", "sell"):
            candidates = (
                self._shop_candidates(world, state)
                if action == "buy"
                else self._item_candidates(world, state)
            )
            matched = self._best(fragment, candidates) if fragment else None
            if matched is None:
                return ParsedAction(
                    action=action,
                    confidence="missing_target",
                    note=f"could not resolve a target from '{fragment}'",
                )
            return ParsedAction(
                action=action,
                target_id=matched.id,
                matched_name=self._display(matched, world, action),
                confidence="exact",
            )
        if action == "investigate":
            for collection in (world.entities, world.items, world.doors, world.locations):
                for entry in collection:
                    if entry.id == candidate.id:
                        return entry.name
        if action == "move":
            for location in world.locations:
                if location.id == candidate.id:
                    return location.name
        if action in ("take", "use", "equip", "unequip", "buy", "sell"):
            for item in world.items:
                if item.id == candidate.id:
                    return item.name
        if action == "open":
            for door in world.doors:
                if door.id == candidate.id:
                    return door.name
        if action in ("talk", "attack", "defend"):
            for entity in world.entities:
                if entity.id == candidate.id:
                    return entity.name
        return candidate.id

    @staticmethod
    def _move_candidates(world: WorldDefinition, state: GameState) -> List[_Candidate]:
        locations = {location.id: location for location in world.locations}
        here = locations.get(state.location_id)
        if here is None:
            return []
        candidates = []
        for exit_def in here.exits:
            target = locations.get(exit_def.target_id)
            if target is not None:
                candidates.append(_Candidate(target.id, [target.name, target.id, exit_def.label], "location"))
        # The room the player is standing in is a real destination too: "去村子
        # 广场" while already in the square is the player naming where they are,
        # and no exit points back at its own source. Offering it here lets the
        # rule answer "you are already there" instead of "I could not match
        # that to anything", which blamed the player for a correct place name.
        candidates.append(
            _Candidate(state.location_id, [here.name, here.id], "location")
        )
        return candidates

    @staticmethod
    def _item_candidates(world: WorldDefinition, state: GameState) -> List[_Candidate]:
        items = []
        for item in world.items:
            if state.inventory.get(item.id, 0) > 0:
                items.append(_Candidate(item.id, [item.name, item.id], "item"))
            elif state.item_locations.get(item.id) == state.location_id:
                items.append(_Candidate(item.id, [item.name, item.id], "item"))
            elif any(
                entity_location(state, world, entity.id) == state.location_id
                and entity_item_count(state, world, entity.id, item.id) > 0
                for entity in world.entities
            ):
                items.append(_Candidate(item.id, [item.name, item.id], "item"))
        return items

    @staticmethod
    def _carried_candidates(world: WorldDefinition, state: GameState) -> List[_Candidate]:
        """Only what the player is holding: dismantle/combine act on inventory.

        The `take` table also lists items lying on the floor; offering them here
        would make "拆掉木桌" resolve to a table the player is not holding and
        then fail in the rule instead of in the parser.
        """
        return [
            _Candidate(item.id, [item.name, item.id], "item")
            for item in world.items
            if state.inventory.get(item.id, 0) > 0
        ]

    @staticmethod
    def _shop_candidates(world: WorldDefinition, state: GameState) -> List[_Candidate]:
        items = {item.id: item for item in world.items}
        seen = set()
        candidates = []
        for entity in world.entities:
            if entity_location(state, world, entity.id) != state.location_id:
                continue
            for item_id in entity.shop_items:
                if item_id in seen or item_id not in items:
                    continue
                seen.add(item_id)
                candidates.append(
                    _Candidate(item_id, [items[item_id].name, item_id], "item")
                )
        return candidates

    @staticmethod
    def _door_candidates(world: WorldDefinition, state: GameState) -> List[_Candidate]:
        return [
            _Candidate(door.id, [door.name, door.id], "door", verb=_door_verb(door.name))
            for door in world.doors
            if door.location_id == state.location_id
        ]

    @staticmethod
    def _entity_candidates(world: WorldDefinition, state: GameState) -> List[_Candidate]:
        return [
            _Candidate(entity.id, [entity.name, entity.id], entity.kind)
            for entity in world.entities
            if entity_location(state, world, entity.id) == state.location_id
            and condition_holds(state, world, Condition(kind="entity_alive", target=entity.id))
        ]

    @staticmethod
    def _all_entity_candidates(world: WorldDefinition) -> List[_Candidate]:
        """Every living entity in the world, wherever it is standing."""
        return [
            _Candidate(entity.id, [entity.name, entity.id], entity.kind)
            for entity in world.entities
            if entity.kind != "object"
        ]

    @staticmethod
    def _living_candidates(
        world: WorldDefinition, state: GameState, anywhere: bool
    ) -> List[_Candidate]:
        """Every entity that still exists, optionally restricted to this room.

        The room filter used to be an id comparison on EntityDef.location_id,
        which is only the *starting* position. An NPC who walked away still
        looked present, so "talk to the one who is here" offered someone who
        had left - and the rule then refused with "not here" for a person the
        player was told was standing in front of them.
        """
        out: List[_Candidate] = []
        for entity in world.entities:
            if entity.kind == "object":
                continue
            if not condition_holds(
                state, world, Condition(kind="entity_alive", target=entity.id)
            ):
                continue
            if not anywhere and entity_location(state, world, entity.id) != state.location_id:
                continue
            out.append(_Candidate(entity.id, [entity.name, entity.id], entity.kind))
        return out

    @classmethod
    def _enemy_candidates(cls, world: WorldDefinition, state: GameState) -> List[_Candidate]:
        eligible = {
            entity.id for entity in world.entities
            if entity.kind != "object"
            and (entity.kind == "creature" or entity.hostile
                 or entity.id == state.combat.get("target_id"))
        }
        return [c for c in cls._entity_candidates(world, state) if c.id in eligible]

    @classmethod
    def _talk_candidates(
        cls, world: WorldDefinition, state: GameState, anywhere: bool = False
    ) -> List[_Candidate]:
        """People the player can address, by default only those in this room.

        The room filter has to be optional: resolving a listener who is named
        but elsewhere is how "not here" gets reported, instead of being
        flattened into "nobody here" and blaming the wrong thing.
        """
        candidates = cls._living_candidates(world, state, anywhere)
        # A room may list an id the world never defined. Such a person cannot
        # be located, so they are only assumed present where they are listed.
        if not anywhere:
            known = {entity.id for entity in world.entities}
            location = next(
                (loc for loc in world.locations if loc.id == state.location_id), None
            )
            for npc_id in getattr(location, "npc_ids", []) if location else []:
                if npc_id not in known:
                    candidates.append(_Candidate(npc_id, [npc_id], "entity"))
        return candidates
