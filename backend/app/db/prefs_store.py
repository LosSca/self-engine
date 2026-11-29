"""Cross-browser user preferences.

Settings used to live only in the browser's localStorage, so a user who opened
the app on another machine (or a desktop shell with a fresh WebView profile)
lost the provider, temperature and theme. This module keeps the same values on
the backend, next to the scenario database, so every client sees one truth.

Only non-secret values are stored: API tokens stay in the browser because a
shared backend must never hand a key back to whoever asks for /api/settings.
"""

from app.utils.time import utcnow

import json
import os
import sqlite3
from threading import Lock
from typing import Any, Dict


_BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

#: Keys the frontend may persist. Keep this list explicit: the table is a
#: key/value store, and an unknown key would otherwise be a silent data sink.
ALLOWED_KEYS = (
    "provider",
    "model",
    "temperature",
    "max_tokens",
    "content_policy",
    "nsfw_mode",
    "local_fallback_on_refusal",
    "combat_enabled",
    "theme",
    "custom_model",
    #: 全局写作指令：没有任何游戏内设定时，叙事用它当 system prompt 补充。
    "default_narrator_prompt",
    #: 叙事可调项。takeover 等开关只影响提示词与采样，不改变规则判定，
    #: 所以放在设置里而不是世界数据里：用户随时改，立刻作用于下一次行动。
    "narrator_style",
    "narrator_perspective",
    "narrator_length",
    "narrator_language_hint",
    "narrator_show_rules",
    "narrator_allow_ooc",
    "top_p",
    "presence_penalty",
    "frequency_penalty",
    #: 叙事层的模型参数：留空则沿用世界/预设自带的值，填了就地覆盖。
    "narrator_max_tokens",
    "narrator_temperature",
    "narrator_timeout",
    "narrator_history_turns",
    #: 自由文本的额外写作要求，拼在风格说明之后。
    "narrator_extra_rules",
    #: 选项层（三条可点选项）的生成参数与风格开关。
    "suggestions_count",
    "suggestions_temperature",
    "suggestions_max_tokens",
    "suggestions_timeout",
    "suggestions_extra_rules",
    "suggestions_allow_speech",
    "suggestions_allow_investigate",
    "suggestions_use_story",
    #: 联网生成：引擎、结果数、超时与自定义端点。默认联网，但用户可在这里
    #: 换成某个引擎或自建 SearxNG；保存后下一次生成立即生效，重启后仍保留。
    "search_engine",
    "search_max_results",
    "search_timeout_seconds",
    "search_base_url",
)


#: Numeric preferences and their inclusive bounds. A value outside the range
#: is a client bug, not something to silently clamp: the UI slider and the
#: stored value must agree, otherwise "saved 8" can mean "runs 5".
NUMBER_PREFS = {
    "temperature": (0.0, 2.0, False),
    "max_tokens": (1, 200000, True),
    "top_p": (0.0, 1.0, False),
    "presence_penalty": (-2.0, 2.0, False),
    "frequency_penalty": (-2.0, 2.0, False),
    "narrator_max_tokens": (1, 200000, True),
    "narrator_temperature": (0.0, 2.0, False),
    "narrator_timeout": (1.0, 600.0, False),
    "narrator_history_turns": (0, 100, True),
    "suggestions_count": (2, 5, True),
    "suggestions_temperature": (0.0, 2.0, False),
    "suggestions_max_tokens": (60, 2000, True),
    "suggestions_timeout": (2.0, 120.0, False),
    "search_max_results": (1, 10, True),
    "search_timeout_seconds": (1.0, 60.0, False),
}

BOOL_PREFS = frozenset(
    {
        "nsfw_mode",
        "local_fallback_on_refusal",
        "combat_enabled",
        "narrator_show_rules",
        "narrator_allow_ooc",
        "suggestions_allow_speech",
        "suggestions_allow_investigate",
        "suggestions_use_story",
    }
)

#: Free-text preferences and the longest value the prompt layer will accept.
STRING_PREFS = {
    "provider": 40,
    "model": 200,
    "content_policy": 40,
    "theme": 40,
    "custom_model": 200,
    "default_narrator_prompt": 4000,
    "narrator_style": 60,
    "narrator_perspective": 40,
    "narrator_length": 40,
    "narrator_language_hint": 40,
    "narrator_extra_rules": 4000,
    "suggestions_extra_rules": 600,
    "search_engine": 20,
    "search_base_url": 500,
}

#: Engines the search layer understands. "auto" walks the keyless chain.
SEARCH_ENGINE_CHOICES = ("auto", "duckduckgo", "bing", "custom")


def validate_prefs(values: Dict[str, Any]) -> Dict[str, Any]:
    """Type-check and range-check a preferences write.

    Raises ValueError with a client-readable message. Unknown keys are dropped
    so a typo cannot become a silent data sink.
    """
    import math

    cleaned: Dict[str, Any] = {}
    for key, value in values.items():
        if key not in ALLOWED_KEYS:
            continue
        if value is None:
            # 显式 null（或数字字段的空串）表示「恢复跟随世界/预设」：删掉这一行，
            # 而不是写一个 0 之类会被当成真实覆盖的值。
            cleaned[key] = None
            continue
        if key in NUMBER_PREFS:
            low, high, integer = NUMBER_PREFS[key]
            if isinstance(value, str) and not value.strip():
                cleaned[key] = None
                continue
            # bool is an int subclass; True is not a temperature.
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{key} must be a number")
            number = float(value)
            if not math.isfinite(number):
                raise ValueError(f"{key} must be finite")
            if integer:
                if number != int(number):
                    raise ValueError(f"{key} must be an integer")
                number = int(number)
            if not low <= number <= high:
                raise ValueError(f"{key} must be between {low} and {high}")
            cleaned[key] = number
        elif key in BOOL_PREFS:
            if not isinstance(value, bool):
                raise ValueError(f"{key} must be true or false")
            cleaned[key] = value
        elif key == "search_engine":
            if not isinstance(value, str):
                raise ValueError("search_engine must be a string")
            value = value.strip().lower()
            if value not in SEARCH_ENGINE_CHOICES:
                raise ValueError(
                    "search_engine must be one of " + ", ".join(SEARCH_ENGINE_CHOICES)
                )
            cleaned[key] = value
        elif key == "search_base_url":
            if not isinstance(value, str):
                raise ValueError("search_base_url must be a string")
            value = value.strip()
            if len(value) > STRING_PREFS[key]:
                raise ValueError(
                    f"search_base_url must be at most {STRING_PREFS[key]} characters"
                )
            if value:
                from urllib.parse import urlsplit

                parsed = urlsplit(value)
                if parsed.scheme not in ("http", "https") or not parsed.netloc:
                    raise ValueError(
                        "search_base_url must be empty or an http(s) URL"
                    )
            cleaned[key] = value
        elif key in STRING_PREFS:
            if not isinstance(value, str):
                raise ValueError(f"{key} must be a string")
            if len(value) > STRING_PREFS[key]:
                raise ValueError(
                    f"{key} must be at most {STRING_PREFS[key]} characters"
                )
            cleaned[key] = value
        else:  # pragma: no cover - every ALLOWED_KEY is classified above
            cleaned[key] = value
    return cleaned


def default_db_path() -> str:
    return os.environ.get(
        "SCENARIO_DB_PATH", os.path.join(_BACKEND_DIR, "scenarios.db")
    )


class PrefsStore:
    """Tiny key/value table on the same sqlite file as the scenarios."""

    def __init__(self, db_path: str | None = None):
        self._conn = sqlite3.connect(db_path or default_db_path(), check_same_thread=False)
        self._lock = Lock()
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS user_prefs ("
            "    key TEXT PRIMARY KEY,"
            "    value TEXT NOT NULL,"
            "    updated_at TEXT NOT NULL"
            ")"
        )
        self._conn.commit()

    def close(self) -> None:
        try:
            self._conn.close()
        except Exception:  # noqa: BLE001 - closing twice must stay harmless
            pass

    def all(self) -> Dict[str, Any]:
        rows = self._conn.execute("SELECT key, value FROM user_prefs").fetchall()
        out: Dict[str, Any] = {}
        for key, raw in rows:
            try:
                out[key] = json.loads(raw)
            except Exception:  # noqa: BLE001 - a corrupt row must not break the API
                continue
        return out

    def latest_updated_at(self) -> str:
        """Newest write across all preference rows, as a naive UTC ISO string.

        The frontend compares this with the moment it last saved locally, so a
        stale backend copy cannot roll back a fresh local change. Empty string
        when nothing has been stored yet.
        """
        row = self._conn.execute("SELECT MAX(updated_at) FROM user_prefs").fetchone()
        return str(row[0]) if row and row[0] else ""

    def get(self, key: str, default: Any = None) -> Any:
        row = self._conn.execute(
            "SELECT value FROM user_prefs WHERE key=?", (key,)
        ).fetchone()
        if not row:
            return default
        try:
            return json.loads(row[0])
        except Exception:  # noqa: BLE001
            return default

    def put(self, values: Dict[str, Any]) -> Dict[str, Any]:
        from datetime import datetime

        now = utcnow().isoformat()
        with self._lock:
            for key, value in values.items():
                if key not in ALLOWED_KEYS:
                    continue
                if value is None:
                    self._conn.execute(
                        "DELETE FROM user_prefs WHERE key=?", (key,)
                    )
                    continue
                self._conn.execute(
                    "INSERT INTO user_prefs (key, value, updated_at) VALUES (?,?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value, "
                    "updated_at=excluded.updated_at",
                    (key, json.dumps(value), now),
                )
            self._conn.commit()
        return self.all()


def get_prefs_store() -> PrefsStore:
    return PrefsStore()
