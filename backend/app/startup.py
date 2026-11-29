"""Start-up checks that run before the API serves a single request.

Two failures used to be silent here.  Authentication is opt-in: without
`API_TOKEN` the engine trusts every local process, and the only signal was a
warning that scrolled away.  Worse, a token written into `.env` was applied by
python-dotenv's import side effect, so a missing dotenv install left the engine
wide open even though the operator *had* configured a token.  This module makes
the mode explicit and refuses to boot when a declared token could not be loaded.

The same module tightens the file mode of the files that hold secrets: `.env`
and the SQLite databases beside it.  Hardening is best effort; it must never be
the reason a desktop user cannot start the game.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Iterable, List, Mapping, Optional, Sequence, Union

_LOGGER = logging.getLogger(__name__)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_DIR = _REPO_ROOT / "backend"

#: Files that may declare a token, in the order the app loads them.
ENV_FILES: tuple[Path, ...] = (_REPO_ROOT / ".env", _BACKEND_DIR / ".env")


def auth_mode(environ: Optional[Mapping[str, str]] = None) -> str:
    """Return `"on"` when a non-empty API_TOKEN is in the environment."""
    env = os.environ if environ is None else environ
    return "on" if (env.get("API_TOKEN") or "").strip() else "off"


def _declared_token(env_files: Iterable[Path]) -> Optional[Path]:
    """Return the first env file that declares a non-empty API_TOKEN."""
    for path in env_files:
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        for raw in text.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            key, sep, value = line.partition("=")
            if sep and key.strip() == "API_TOKEN" and value.strip().strip("'\""):
                return path
    return None


def check_auth(
    environ: Optional[Mapping[str, str]] = None,
    env_files: Optional[Sequence[Path]] = None,
    allow_unloaded: bool = False,
) -> str:
    """Resolve the authentication mode or refuse to start.

    A .env that names a token but did not make it into the environment means the
    dotenv loader was missing or the file could not be read.  Starting anyway
    would expose every endpoint, so the process fails loudly instead.  The test
    suite keeps its own temporary environment and is exempt: it runs without a
    token on purpose.
    """
    env = os.environ if environ is None else environ
    mode = auth_mode(env)
    if mode == "on":
        return mode
    declared = _declared_token(ENV_FILES if env_files is None else env_files)
    if declared is None:
        return mode
    message = (
        f"API_TOKEN is declared in {declared} but was not loaded into the "
        "environment; refusing to start with authentication silently disabled. "
        "Install python-dotenv (pip install -r backend/requirements.txt) or "
        "export API_TOKEN before starting the engine."
    )
    if allow_unloaded:
        _LOGGER.warning("%s (continuing without enforcement)", message)
        return mode
    raise RuntimeError(message)


def sensitive_paths(
    environ: Optional[Mapping[str, str]] = None,
    env_files: Optional[Sequence[Path]] = None,
) -> List[Path]:
    """Files that hold credentials or conversation traces, existing or not."""
    env = os.environ if environ is None else environ
    paths: List[Path] = list(ENV_FILES if env_files is None else env_files)
    for variable, default in (
        ("LLM_TRACE_DB_PATH", _BACKEND_DIR / "traces.db"),
        ("GAME_STATE_DB_PATH", _BACKEND_DIR / "game_state.db"),
    ):
        configured = (env.get(variable) or "").strip()
        paths.append(Path(configured) if configured else default)
    return paths


def restrict_sensitive_files(
    paths: Optional[Sequence[Union[str, Path]]] = None,
) -> List[str]:
    """Make credential files readable only by the owning account.

    Only existing files are touched: creating them here would move the
    databases away from the stores that own them.  Returns the paths that were
    successfully hardened, which keeps start-up logs honest.
    """
    from app.db.credential_store import _restrict_to_owner

    done: List[str] = []
    for raw in sensitive_paths() if paths is None else paths:
        path = Path(raw)
        if not path.is_file():
            continue
        _restrict_to_owner(str(path))
        done.append(str(path))
    return done

