"""Authentication can no longer be off without anyone noticing.

Before this guard, a token declared in .env but not loaded (missing
python-dotenv, unreadable file, an empty override in the shell) left every
endpoint open with only a warning in the console.  `auth=` is now logged on
every start and a declared-but-unloaded token stops the process.
"""
import logging

import pytest

from app.startup import (
    auth_mode,
    check_auth,
    restrict_sensitive_files,
    sensitive_paths,
)


def test_auth_mode_reads_non_empty_token():
    assert auth_mode({"API_TOKEN": "secret"}) == "on"
    assert auth_mode({"API_TOKEN": "   "}) == "off"
    assert auth_mode({}) == "off"


def test_check_auth_accepts_environment_token(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("API_TOKEN=from-file\n", encoding="utf-8")

    assert (
        check_auth({"API_TOKEN": "from-shell"}, [env_file], allow_unloaded=False)
        == "on"
    )


def test_check_auth_refuses_declared_but_unloaded_token(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# comment\nDEBUG=1\nAPI_TOKEN = 'declared-secret'\n", encoding="utf-8"
    )

    with pytest.raises(RuntimeError, match="API_TOKEN is declared"):
        check_auth({}, [env_file], allow_unloaded=False)


def test_check_auth_ignores_empty_declaration(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("API_TOKEN=\n# API_TOKEN=commented-out\n", encoding="utf-8")

    assert check_auth({}, [env_file], allow_unloaded=False) == "off"


def test_check_auth_allow_unloaded_logs_instead_of_raising(tmp_path, caplog):
    env_file = tmp_path / ".env"
    env_file.write_text("API_TOKEN=declared\n", encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="app.startup"):
        assert check_auth({}, [env_file], allow_unloaded=True) == "off"

    assert "continuing without enforcement" in caplog.text


def test_sensitive_paths_follow_environment_overrides(tmp_path):
    env_file = tmp_path / "env"
    trace = tmp_path / "trace.db"
    state = tmp_path / "state.db"

    paths = sensitive_paths(
        {"LLM_TRACE_DB_PATH": str(trace), "GAME_STATE_DB_PATH": str(state)},
        [env_file],
    )

    assert paths == [env_file, trace, state]


def test_restrict_sensitive_files_skips_missing_and_hardens_existing(tmp_path, monkeypatch):
    existing = tmp_path / "traces.db"
    existing.write_bytes(b"")
    missing = tmp_path / "game_state.db"
    calls = []

    from app.db import credential_store

    monkeypatch.setattr(
        credential_store, "_restrict_to_owner", lambda path: calls.append(path)
    )

    done = restrict_sensitive_files([existing, missing])

    assert done == [str(existing)]
    assert calls == [str(existing)]
