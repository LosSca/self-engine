"""The learned-vocabulary table over HTTP: edits are by id, not by page."""
import sqlite3

from app.db.intent_memory_store import IntentMemoryStore


def _seed(path, count):
    """Create the table and insert `count` learnings directly.

    Going through remember() would commit once per row and make a
    thousand-row fixture needlessly slow; the route only needs ids to exist.
    """
    store = IntentMemoryStore(str(path))
    store.close()
    conn = sqlite3.connect(str(path))
    try:
        conn.executemany(
            "INSERT INTO intent_learnings "
            "(scope_key, lang, phrase, action, fragment, confidence, hits, source, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?)",
            [
                ("world", "", "phrase-%d" % i, "look", "", 0.5, 1, "manual", "2026-01-01", "2026-01-01")
                for i in range(count)
            ],
        )
        conn.commit()
        return conn.execute("SELECT MAX(id) FROM intent_learnings").fetchone()[0]
    finally:
        conn.close()


def test_patch_reaches_a_row_beyond_the_first_thousand(client, tmp_path):
    """PATCH used to build its lookup from list(limit=1000) and 404 past it."""
    db = tmp_path / "scenarios.db"
    last_id = _seed(db, 1005)

    resp = client.patch("/api/intent/%d" % last_id, json={"action": "take"})
    assert resp.status_code == 200, resp.text

    conn = sqlite3.connect(str(db))
    try:
        row = conn.execute(
            "SELECT action, source FROM intent_learnings WHERE id=?", (last_id,)
        ).fetchone()
    finally:
        conn.close()
    assert row == ("take", "manual")


def test_patch_of_a_missing_row_is_still_404(client, tmp_path):
    _seed(tmp_path / "scenarios.db", 3)
    resp = client.patch("/api/intent/999999", json={"action": "take"})
    assert resp.status_code == 404, resp.text
