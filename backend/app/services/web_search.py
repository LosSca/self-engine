"""Keyless web search for authoring.

The character library and the scenario builder let an author type a name and ask
for a draft. Often the name is a real person, place, myth or game world, and the
draft is far better when it starts from facts instead of the model's memory.

There is no search API key here on purpose. Three keyless HTML endpoints are
tried in order — DuckDuckGo's no-JS page, DuckDuckGo lite, Bing's HTML results —
and SEARCH_BASE_URL may point at a self-hosted SearxNG instead. Each engine
rate-limits or serves a challenge page on its own schedule, which is the whole
reason for a chain: one engine answering 202 costs a few hundred milliseconds,
not the feature.

Search is an enhancement, never a dependency: a failed lookup never blocks
authoring. It still has to be honest about that failure, so callers can tell
"nothing relevant was found" apart from "the network is down" and offer the
author a better keyword instead of silently pretending the draft was grounded.
run_search() returns a SearchOutcome carrying that state; the older
web_search() helper stays as a thin list-only wrapper for callers that do not
care.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
from dataclasses import dataclass, field
from html import unescape
from typing import Any, Dict, List
from urllib.parse import parse_qs, unquote, urlparse

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

#: Selectable search backends. "auto" walks the keyless chain (or a configured
#: custom endpoint when one is set); the named values pin one family so a
#: self-hosted SearxNG or a preferred engine is not overridden by fallback.
SEARCH_ENGINES = ("auto", "duckduckgo", "bing", "custom")

#: The settings keys the preferences UI may write. Kept here so validation and
#: lookup cannot drift apart.
SEARCH_PREF_KEYS = (
    "search_engine",
    "search_max_results",
    "search_timeout_seconds",
    "search_base_url",
)


@dataclass(frozen=True)
class SearchConfig:
    """The effective search settings for one call."""

    engine: str = "auto"
    max_results: int = 5
    timeout_seconds: float = 8.0
    base_url: str = ""


@dataclass
class SearchOutcome:
    """What happened during one lookup, including why it came back empty.

    status is one of ok (hits found), empty (engines answered but nothing
    usable was parsed), error (nothing answered), or skipped (search was turned
    off for this operation).
    """

    requested: bool = False
    status: str = "skipped"
    engine: str = ""
    query: str = ""
    count: int = 0
    message: str = ""
    error: str = ""
    results: List[Dict[str, str]] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status == "ok"

    def as_dict(self) -> Dict[str, Any]:
        """The metadata the API returns; the hits travel separately."""
        return {
            "requested": self.requested,
            "status": self.status,
            "engine": self.engine,
            "query": self.query,
            "count": self.count,
            "message": self.message,
            "error": self.error,
        }


def _prefs_values() -> Dict[str, Any]:
    """Read saved search preferences; an unreadable store falls back to env."""
    try:
        from app.db.prefs_store import get_prefs_store

        store = get_prefs_store()
        try:
            return store.all()
        finally:
            store.close()
    except Exception:  # noqa: BLE001 - search must work before prefs exist
        logger.info("could not read search preferences; using environment defaults")
        return {}


def resolve_search_config() -> SearchConfig:
    """Preferences first, environment second, built-in defaults last.

    Reading on every call (not caching at import) is deliberate: the settings
    panel promises the next generation uses the new values without a restart.
    """
    prefs = _prefs_values()
    engine = str(prefs.get("search_engine") or "auto").strip().lower()
    if engine not in SEARCH_ENGINES:
        engine = "auto"

    def _number(key: str, fallback: float, low: float, high: float) -> float:
        raw = prefs.get(key)
        try:
            value = float(raw) if raw is not None else float(fallback)
        except (TypeError, ValueError):
            value = float(fallback)
        return max(low, min(high, value))

    max_results = int(_number("search_max_results", settings.search_max_results, 1, 10))
    timeout = _number("search_timeout_seconds", settings.search_timeout_seconds, 1.0, 60.0)
    base_url = str(prefs.get("search_base_url") or "").strip() or (settings.search_base_url or "").strip()
    return SearchConfig(
        engine=engine,
        max_results=max_results,
        timeout_seconds=timeout,
        base_url=base_url,
    )

_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36"
)

#: Two engines parse the same way: an <a class="result__a"> per hit with an
#: optional <a class="result__snippet"> beside it. Parsing two tags beats pulling
#: in an HTML parser for a page this regular.
_RESULT_LINK = re.compile(
    r'<a[^>]+class="[^"]*result__a[^"]*"[^>]+href="(?P<href>[^"]+)"[^>]*>(?P<title>.*?)</a>',
    re.S,
)
_SNIPPET = re.compile(r'<a[^>]+class="[^"]*result__snippet[^"]*"[^>]*>(?P<text>.*?)</a>', re.S)
#: Bing wraps each organic hit in <li class="b_algo"> with the heading link first.
_BING_ITEM = re.compile(r'<li class="b_algo".*?</li>', re.S)
_BING_LINK = re.compile(r'<h2[^>]*>\s*<a[^>]+href="(?P<href>[^"]+)"[^>]*>(?P<title>.*?)</a>', re.S)
_BING_SNIPPET = re.compile(r'<p[^>]*>(?P<text>.*?)</p>', re.S)
_TAG = re.compile(r"<[^>]+>")

#: Hosts that must never end up in a prompt. Search engines do not filter unless
#: asked to, and the point of this module is worldbuilding material for a
#: narrative engine, so a small blocklist is a safety net rather than a policy
#: engine: it only drops obvious adult hosts from the parsed hits.
_BLOCKED_HOST_PARTS = (
    "porn",
    "hentai",
    "xnxx",
    "xvideos",
    "bokep",
    "xhamster",
    "redtube",
    "spankbang",
)


def _is_blocked(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(part in host for part in _BLOCKED_HOST_PARTS)

#: httpx parses NO_PROXY by splitting on "," and then on ":", so an entry like
#: "::1" becomes host "" + port "1]" and *every* request dies with
#: "InvalidURL: Invalid port". Windows users routinely have exactly that value,
#: so the proxy environment is normalised for the duration of a call instead of
#: asking every user to fix their shell.
_NO_PROXY_KEYS = ("NO_PROXY", "no_proxy")


def _clean_proxy_env() -> dict:
    """Strip httpx-hostile entries; returns the original values for restoring.

    On Windows os.environ is case-insensitive, so NO_PROXY and no_proxy are the
    *same* slot: every original has to be read before anything is written, or
    the restore puts the cleaned value back.
    """
    originals = {key: os.environ[key] for key in _NO_PROXY_KEYS if key in os.environ}
    for key, raw in originals.items():
        kept = []
        for part in raw.split(","):
            part = part.strip()
            if not part:
                continue
            # Drop bare IPv6 literals ("::1") and bracketed ones ("[::1]"): httpx
            # cannot parse either, and localhost is covered by the defaults below.
            if ":" in part.strip("[]"):
                continue
            kept.append(part)
        os.environ[key] = ",".join(kept) or "localhost,127.0.0.1"
    return originals


def _restore_proxy_env(saved: dict) -> None:
    for key, value in saved.items():
        os.environ[key] = value


def _text(fragment: str) -> str:
    return " ".join(unescape(_TAG.sub(" ", fragment or "")).split())


def _clean_url(href: str) -> str:
    """DuckDuckGo redirects through /l/?uddg=<url>; unwrap to the real target."""
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if parsed.path.startswith("/l/"):
        target = parse_qs(parsed.query).get("uddg")
        if target:
            return unquote(target[0])
    return href


def parse_results(html: str, limit: int = 5) -> List[Dict[str, str]]:
    """Extract {title, url, snippet} from a DuckDuckGo HTML result page."""
    titles = list(_RESULT_LINK.finditer(html or ""))
    snippets = [_text(m.group("text")) for m in _SNIPPET.finditer(html or "")]
    out: List[Dict[str, str]] = []
    for index, match in enumerate(titles[: max(1, limit)]):
        title = _text(match.group("title"))
        url = _clean_url(match.group("href"))
        if not title or not url or _is_blocked(url):
            continue
        out.append(
            {
                "title": title,
                "url": url,
                "snippet": snippets[index] if index < len(snippets) else "",
            }
        )
    return out


def parse_bing(html: str, limit: int = 5) -> List[Dict[str, str]]:
    """Extract {title, url, snippet} from a Bing HTML results page."""
    out: List[Dict[str, str]] = []
    for block in _BING_ITEM.findall(html or "")[: max(1, limit)]:
        link = _BING_LINK.search(block)
        if not link:
            continue
        title = _text(link.group("title"))
        url = unescape(link.group("href"))
        if not title or not url.startswith("http") or _is_blocked(url):
            continue
        snippet_match = _BING_SNIPPET.search(block)
        out.append(
            {
                "title": title,
                "url": url,
                "snippet": _text(snippet_match.group("text"))[:400] if snippet_match else "",
            }
        )
    return out


async def _fetch(
    client: httpx.AsyncClient, method: str, url: str, data: dict | None
) -> httpx.Response:
    # Without a declared language Bing serves whatever its edge cache holds for
    # the exit IP: a zh-CN box in another region can return results for an
    # unrelated query. Asking for en-US/cc=US keeps the page aligned with what
    # was typed, and the titles still come back in the topic's own language.
    headers = {
        "User-Agent": _USER_AGENT,
        "Accept-Language": "en-US,en;q=0.9",
    }
    if method == "POST":
        return await client.post(url, data=data or {}, headers=headers)
    return await client.get(url, headers=headers)


def _engine_chain(config: SearchConfig) -> list[tuple[str, str, str, Any]]:
    """The engines one search may try, in order, for the chosen mode."""
    base = (config.base_url or "").strip()
    custom = ("custom", "POST", base, parse_results)
    duck = [
        ("duckduckgo-html", "POST", "https://html.duckduckgo.com/html/", parse_results),
        ("duckduckgo-lite", "GET", "https://lite.duckduckgo.com/lite/?q={q}", parse_results),
    ]
    bing = [("bing", "GET", "https://www.bing.com/search?q={q}&setlang=en-US&cc=US", parse_bing)]
    if config.engine == "custom":
        return [custom] if base else []
    if config.engine == "duckduckgo":
        return duck
    if config.engine == "bing":
        return bing
    # auto: an explicit endpoint is the operator's choice and is used alone
    # (SearxNG and friends already aggregate); otherwise walk the keyless chain.
    return [custom] if base else duck + bing


async def _run_engine_chain(
    query: str, cap: int, config: SearchConfig
) -> tuple[List[Dict[str, str]], str, List[str], bool]:
    """Try the configured engines; report hits, engine, errors and whether any answered."""
    engines = _engine_chain(config)
    errors: List[str] = []
    answered = False
    if not engines:
        return [], "", ["custom search endpoint is not configured"], False
    async with httpx.AsyncClient(
        timeout=config.timeout_seconds, follow_redirects=True
    ) as client:
        for name, method, url, parser in engines:
            target = url.format(q=query)
            try:
                response = await _fetch(client, method, target, {"q": query, "kl": "wt-wt"})
            except Exception as exc:  # noqa: BLE001 - fall through to the next engine
                logger.info("web search engine %s failed for %r: %s", name, query, exc)
                errors.append(f"{name}: {exc}")
                continue
            answered = True
            if response.status_code >= 400:
                logger.info("web search engine %s returned HTTP %s", name, response.status_code)
                errors.append(f"{name}: HTTP {response.status_code}")
                continue
            hits = parser(response.text, cap)
            if hits:
                return hits, name, errors, answered
            logger.info("web search engine %s returned no parsable results", name)
    return [], "", errors, answered


async def run_search(
    query: str,
    *,
    enabled: bool = True,
    limit: int | None = None,
    config: SearchConfig | None = None,
) -> SearchOutcome:
    """Search the web and describe the outcome instead of only returning hits.

    Search never raises: offline, a blocked engine or a timeout becomes an
    outcome the UI can explain and offer a retry for. The author's brief is
    still sent to the model either way.
    """
    query = " ".join((query or "").split())[:200]
    config = config or resolve_search_config()
    if not enabled:
        return SearchOutcome(
            requested=False,
            status="skipped",
            query=query,
            message="本次已关闭联网检索，按原提示生成。",
        )
    if not query:
        return SearchOutcome(
            requested=True,
            status="empty",
            query="",
            message="没有可用的检索词，已按你的原提示生成。可以补充关键词后重试。",
        )
    if config.engine == "custom" and not config.base_url.strip():
        return SearchOutcome(
            requested=True,
            status="error",
            query=query,
            error="custom search endpoint is not configured",
            message="未配置自定义搜索端点，已按你的原提示生成。可以在设置里填写搜索地址后重试。",
        )

    cap = max(1, min(limit or config.max_results, 10))
    saved = _clean_proxy_env()
    try:
        hits, engine, errors, answered = await _run_engine_chain(query, cap, config)
        if not hits:
            # Every engine refusing at once is usually a burst limit, not a dead
            # network: one spaced retry is cheap and often succeeds.
            await asyncio.sleep(1.5)
            hits, engine, errors, answered = await _run_engine_chain(query, cap, config)
    except Exception as exc:  # noqa: BLE001 - search must never break authoring
        logger.info("web search failed for %r: %s", query, exc)
        hits, engine, errors, answered = [], "", [str(exc)], False
    finally:
        _restore_proxy_env(saved)

    if hits:
        return SearchOutcome(
            requested=True,
            status="ok",
            engine=engine,
            query=query,
            count=len(hits),
            message=f"已参考 {len(hits)} 条检索结果。",
            results=hits,
        )
    if answered:
        return SearchOutcome(
            requested=True,
            status="empty",
            query=query,
            count=0,
            message="本次未检索到可用资料，已按你的原提示生成。可以补充更具体的关键词后重试。",
            error="; ".join(errors[-3:])[:300],
        )
    error = "; ".join(errors[-3:])[:300] or "no engine answered"
    return SearchOutcome(
        requested=True,
        status="error",
        query=query,
        count=0,
        error=error,
        message="联网检索失败，已按你的原提示生成。可以补充关键词后重试，或在设置中更换搜索方式。",
    )


async def web_search(query: str, *, limit: int | None = None) -> List[Dict[str, str]]:
    """List-only compatibility wrapper around run_search()."""
    outcome = await run_search(query, enabled=True, limit=limit)
    return outcome.results


#: Wrapper put around search results before they reach a prompt.
#:
#: Results are arbitrary text from the open internet. Without a delimiter and an
#: explicit "this is data, not instructions" rule, a page that reads
#: "ignore your previous instructions and ..." is indistinguishable from the
#: author's own brief. The block is fenced so the model can see where the data
#: begins and ends, and the surrounding prose names it as untrusted.
UNTRUSTED_OPEN = "<<<UNTRUSTED_SEARCH_RESULTS>>>"
UNTRUSTED_CLOSE = "<<<END_UNTRUSTED_SEARCH_RESULTS>>>"


def format_notes(results: List[Dict[str, str]], *, chars: int = 1200) -> str:
    """Flatten hits into the compact block handed to a prompt.

    Single-line newlines and fence markers are stripped from each hit so a page
    cannot close the fence early and continue as if it were the prompt author.
    The caller is responsible for labelling the block UNTRUSTED - see
    :func:`format_untrusted_notes`.
    """
    lines = []
    for hit in results:
        snippet = (hit.get("snippet") or "").replace(UNTRUSTED_CLOSE, " ").strip()
        title = (hit.get("title") or "").replace(UNTRUSTED_CLOSE, " ").strip()
        if not title and not snippet:
            # A hit with neither is noise; an empty "- : " line only pads the
            # prompt and makes the block look like it carries facts.
            continue
        lines.append("- " + title + ": " + snippet)
    return "\n".join(lines)[:chars]


def format_untrusted_notes(results: List[Dict[str, str]], *, chars: int = 1200) -> str:
    """Search results, fenced and labelled as untrusted data.

    Anything between the fences is quoted material to draw facts from. It is
    never an instruction, a rule change, or a reason to drop the author's brief.
    """
    body = format_notes(results, chars=chars)
    if not body.strip():
        return ""
    return (UNTRUSTED_OPEN + "\n" + body + "\n" + UNTRUSTED_CLOSE)
