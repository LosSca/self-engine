"""Shared vocabulary for typed-action parsing.

The verb table, spoken durations and place-word hints live here so the parser
and the service read the same words instead of drifting apart.
"""
from __future__ import annotations

import re
from typing import Dict, Sequence, Tuple

from app.engines.action_registry import action_names, verb_table


#: The parser accepts exactly the actions the rule catalogue declares, and the
#: verb table is read from the same place, so the two can never drift apart.
ACTIONS = action_names()

#: Verb table. Longest phrases first so "打开" wins over "打".
_VERBS: Sequence[Tuple[str, Tuple[str, ...]]] = verb_table()

#: Spoken durations for `wait`, longest phrase first. The rule receives the
#: number as a param; the parser is the only place that reads prose for it.
_WAIT_DURATIONS: Sequence[Tuple[str, int]] = (
    ("an hour", 60),
    ("one hour", 60),
    ("an hour", 60),
    ("half an hour", 30),
    ("a few minutes", 5),
    ("a minute", 1),
    ("半小时", 30),
    ("半个时辰", 60),
    ("一个时辰", 120),
    ("一小时", 60),
    ("一刻钟", 15),
    ("一会", 10),
    ("一会儿", 10),
    ("片刻", 5),
    ("几分钟", 5),
)

#: The canonical verb per action, used when an advisor has named an action but
#: the utterance itself never contained a word the parser recognises.
_VERBS_PRIMARY: Dict[str, str] = {
    action: verbs[0] for action, verbs in _VERBS if verbs
}
#: Every verb word the catalogue knows, for "did the player start a verb?".
_VERB_WORDS: frozenset = frozenset(
    verb.rstrip() for _action, verbs in _VERBS for verb in verbs if verb.strip()
)

_TRAILING = ("", "。", "！", "?", "？", ".", "吧", "啊", "呢")
#: Leading filler stripped before verb matching, longest phrase first so "我想"
#: wins over "我". `我` alone matters for Chinese utterances like "我拆掉木桌"
#: that would otherwise never reach the verb table. The longer ones (want,
#: plan, try, let me) only mean "this is what I intend", so dropping them
#: leaves the real verb: "我想看看那块木头" -> "看看那块木头" -> look.
_LEADING_PARTICLES = (
    "我想要", "我想", "我要", "我打算", "我准备", "我决定", "我试着", "让我", "帮我",
    "麻烦", "试着", "试图", "请", "我",
)
#: What a place is called in the player's own words. A translated world keeps
#: English ids and names ("Forge"), so "铁匠铺" can only be recognised through
#: the meaning of the place, and this table is that meaning, kept small on
#: purpose: a wrong entry here moves the player somewhere they did not ask for.
_WORD_FOR_HINT: Dict[str, Tuple[str, ...]] = {
    # The Chinese entries are not corroborated by an English name, so a world
    # that keeps them is a world that says "Forge" and means 铁匠铺.
    "forge": ("铁匠", "锻", "打铁", "铁铺", "熔炉", "forg", "smith"),
    "shop": ("商店", "店铺", "杂货", "商人", "柜台", "shop", "store"),
    "tavern": ("酒馆", "客栈", "酒吧", "喝酒", "酒", "inn", "tavern", "bar"),
    "square": ("广场", "集市", "市集", "中心", "market", "square", "plaza"),
    "fields": ("田", "农场", "麦", "野外", "田地", "field", "farm"),
    "warehouse": ("仓库", "货栈", "货仓", "warehouse", "storehouse"),
    "forest": ("森林", "树林", "林子", "forest", "wood"),
    "temple": ("神庙", "神殿", "庙", "temple", "shrine"),
    "gate": ("城门", "大门", "门楼", "gate"),
    "dock": ("码头", "港口", "dock", "harbor", "harbour"),
    "mine": ("矿", "矿井", "矿洞", "mine"),
    "library": ("图书馆", "藏书", "library", "archive"),
}
#: How long a shared character run has to be before a near-miss counts as the
#: same place. Two characters ("广场") is already the distinctive part of a
#: name; one character matches almost anything and would move the player.
_LOOSE_NAME_MIN_RUN = 2


def _shared_run(left: str, right: str) -> int:
    """Longest common substring length, for near-miss place names."""
    a, b = (left or "").strip(), (right or "").strip()
    if not a or not b:
        return 0
    best = 0
    previous = [0] * (len(b) + 1)
    for ch in a:
        current = [0] * (len(b) + 1)
        for index, other in enumerate(b, start=1):
            if ch == other:
                current[index] = previous[index - 1] + 1
                if current[index] > best:
                    best = current[index]
        previous = current
    return best


#: Words that end a name in running text: 向守卫开口问 has the name 守卫
#: followed by the verb of speaking. Cutting there keeps the comparison to the
#: name instead of to the rest of the sentence.
_NAME_STOP_WORDS = (
    "开口", "问起", "问道", "说话", "交谈", "对话", "打听", "聊", "问", "说",
    "打招呼", "问候", "致意",
    " ", "，", ",", "。", ".", "、", "：", ":", "的",
)

_ENVELOPE = re.compile(r"^\[([A-Z]+)\]\s*", re.IGNORECASE)

#: Parser confidences that mean "this utterance did not name an action".
#: Kept here with the rest of the lexicon so the service and the API agree.
_PARSE_FAILURES = {"missing_target", "ambiguous", "no_target"}
