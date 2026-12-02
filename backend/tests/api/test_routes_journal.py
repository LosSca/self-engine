from app.utils.time import utcnow
import pytest
from httpx import AsyncClient, ASGITransport
from app.engines.journal_engine import JournalEntry, JournalCategory
from datetime import datetime


@pytest.fixture
def app(tmp_path, monkeypatch):
    # Imported here, not at module scope: routes_game opens its SQLite stores
    # on import, and doing that before the paths are patched leaves the rest of
    # the suite writing into this checkout.
    monkeypatch.setenv("SCENARIO_DB_PATH", str(tmp_path / "scenarios.db"))
    monkeypatch.setenv("GAME_STATE_DB_PATH", str(tmp_path / "game_state.db"))
    monkeypatch.setenv("EVENT_DB_PATH", str(tmp_path / "events.db"))
    monkeypatch.setenv("LLM_TRACE_DB_PATH", str(tmp_path / "traces.db"))
    from app.main import app as application

    # routes_game_common binds its event store at import time, and another test
    # module may have imported it before this fixture patched the env vars. Point
    # the module-level store at this test's own file so journal entries never
    # leak into (or read from) the developer's real backend/events.db.
    from app.api import routes_game_common
    from app.db.event_store import EventStore

    store = EventStore(str(tmp_path / "journal-events.db"))
    monkeypatch.setattr(routes_game_common, "_event_store", store)
    try:
        yield application
    finally:
        store.close()


#: Campaign each journal test writes into. Declared explicitly: guessing it from
#: the test name broke as soon as a name had more than two words.
JOURNAL_CAMPAIGNS = {
    "test_journal_with_entries": "test-j1",
    "test_journal_filter_category": "test-j2",
}


@pytest.fixture
def _journal(request):
    # Entries are written through the engine, which also appends them as
    # JOURNAL_ENTRY events, so the read below rebuilds from the store.
    from app.api import routes_game

    campaign = JOURNAL_CAMPAIGNS.get(request.node.name)
    assert campaign, f"declare a campaign id for {request.node.name}"
    return routes_game._journal_for(campaign)


@pytest.mark.asyncio
async def test_get_journal_empty(app):
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.get("/api/game/no-such-campaign/journal")
    assert r.status_code == 200
    assert r.json() == []


@pytest.mark.asyncio
async def test_journal_with_entries(app, _journal):
    _journal._append_entry("test-j1", JournalCategory.DISCOVERY, "Found a cave")
    _journal._append_entry("test-j1", JournalCategory.COMBAT, "Fought a troll")
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.get("/api/game/test-j1/journal")
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 2
    assert data[0]["category"] == "DISCOVERY"
    assert data[1]["category"] == "COMBAT"


@pytest.mark.asyncio
async def test_journal_filter_category(app, _journal):
    _journal._append_entry("test-j2", JournalCategory.DISCOVERY, "Found cave")
    _journal._append_entry("test-j2", JournalCategory.COMBAT, "Fought troll")
    _journal._append_entry("test-j2", JournalCategory.DISCOVERY, "Found map")
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        r = await c.get("/api/game/test-j2/journal?category=DISCOVERY")
    assert r.status_code == 200
    data = r.json()
    assert len(data) == 2
    assert all(e["category"] == "DISCOVERY" for e in data)
