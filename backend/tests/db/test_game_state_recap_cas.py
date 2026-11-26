"""Post-commit recap writes must not clobber a newer committed turn.

Regression for the review finding P0-2: ``record_turn_outcome`` selected
``state_json``, then updated the row by campaign id alone. A turn committed
between those two statements was silently replaced by the older snapshot, and
the version column and JSON diverged forever.
"""
import json
import sqlite3

from app.db import game_state_store as store_module
from app.db.game_state_store import GameStateStore

from tests.support import bound_world


def _bind(store):
    bound_world(store)


def test_recap_does_not_overwrite_a_turn_committed_after_the_read(tmp_path, monkeypatch):
    db_path = str(tmp_path / "state.db")
    store = GameStateStore(db_path)
    try:
        _bind(store)
        base = store.get_state("camp-1")
        assert base.version == 0

        # A newer turn (version 1) is built here, but is only written by the
        # hook below - i.e. after record_turn_outcome has read version 0.
        newer = base.model_copy(deep=True)
        newer.version = 1
        newer.flags["marker"] = "second"
        newer.summary = "second turn summary"

        raced = {"done": False}
        real_append = store_module._append_bounded_recap

        def racing_append(summary, text, budget):
            if not raced["done"]:
                raced["done"] = True
                other = sqlite3.connect(db_path)
                try:
                    other.execute(
                        "UPDATE campaign_state SET version = ?, state_json = ?"
                        " WHERE campaign_id = ?",
                        (newer.version, newer.model_dump_json(), "camp-1"),
                    )
                    other.commit()
                finally:
                    other.close()
            return real_append(summary, text, budget)

        monkeypatch.setattr(store_module, "_append_bounded_recap", racing_append)
        assert store.record_turn_outcome("camp-1", "req-recap", [], "RECAP-TEXT") is True

        final = store.get_state("camp-1")
        assert final.version == 1, "the column version must survive the recap write"
        assert final.flags.get("marker") == "second", "the newer turn was overwritten"
        assert "second turn summary" in final.summary
        assert "RECAP-TEXT" in final.summary
    finally:
        store.close()


def test_get_state_trusts_the_version_column_when_json_drifted(tmp_path):
    db_path = str(tmp_path / "state.db")
    store = GameStateStore(db_path)
    try:
        _bind(store)
        state = store.get_state("camp-1")
        drifted = state.model_copy(deep=True)
        drifted.version = 7
        store._conn.execute(
            "UPDATE campaign_state SET version = ?, state_json = ? WHERE campaign_id = ?",
            (state.version + 3, drifted.model_dump_json(), "camp-1"),
        )
        store._conn.commit()

        repaired = store.get_state("camp-1")
        assert repaired.version == state.version + 3, (
            "readers must use the column that writers compare-and-set against"
        )
    finally:
        store.close()


def test_snapshot_anchor_versions_survive_pruning(tmp_path, monkeypatch):
    """Every SNAPSHOT_KEEP_EVERY-th middle version is a rollback anchor."""
    monkeypatch.setattr(store_module, "SNAPSHOT_KEEP_RECENT", 3)
    monkeypatch.setattr(store_module, "SNAPSHOT_KEEP_OLDEST", 1)
    monkeypatch.setattr(store_module, "SNAPSHOT_KEEP_EVERY", 5)
    store = GameStateStore(str(tmp_path / "state.db"))
    try:
        _bind(store)
        base = store.get_state("camp-1")
        for version in range(1, 31):
            state = base.model_copy(deep=True)
            state.version = version
            state.turn = version
            store.commit_action(
                campaign_id="camp-1",
                request_id=f"req-{version}",
                request_payload={"action": "look"},
                status="applied",
                result_payload={"status": "applied"},
                state=state,
                events=[],
            )
        versions = {row["version"] for row in store.list_snapshots("camp-1", limit=200)}
        assert 10 in versions and 15 in versions and 20 in versions, (
            f"anchor snapshots were pruned: kept={sorted(versions)}"
        )
        assert 11 not in versions
    finally:
        store.close()
