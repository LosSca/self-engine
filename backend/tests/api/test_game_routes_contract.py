"""/api/game's wire contract: the module split moved code, not routes.

routes_game.py used to carry the whole lane. It is now a facade over
routes_game_stream (the streamed turn and the SSE frame protocol) and
routes_game_read (the read-only panels), with the shared singletons in
routes_game_common. This test pins what the client actually sees: every path
under /api/game and the exact set of methods on each.

The baseline below was snapshotted from app.main.app.openapi() before the
split (24 paths, 27 operations) and is inlined on purpose - a contract test
that reads a scratch file cannot do its job on a machine where the file is
gone.
"""
import pytest

#: Path -> methods, exactly as the pre-split router published them.
GAME_PATHS = {
    "/api/game/action": ["post"],
    "/api/game/{campaign_id}/scenario-view": ["get"],
    "/api/game/{campaign_id}/setup-state": ["get"],
    "/api/game/{campaign_id}/pause": ["post"],
    "/api/game/{campaign_id}/resume": ["post"],
    "/api/game/{campaign_id}/clock": ["get"],
    "/api/game/{campaign_id}/settings": ["patch"],
    "/api/game/{campaign_id}/setup-answers": ["post"],
    "/api/game/{campaign_id}/regenerate-opening": ["post"],
    "/api/game/{campaign_id}/history": ["get"],
    "/api/game/{campaign_id}/traces": ["delete","get"],
    "/api/game/{campaign_id}/rewind": ["post"],
    "/api/game/{campaign_id}/journal": ["get"],
    "/api/game/{campaign_id}/npc-minds": ["get"],
    "/api/game/{campaign_id}/npc-minds/{npc_name}": ["delete","put"],
    "/api/game/{campaign_id}/characters": ["get"],
    "/api/game/{campaign_id}/memory-crystals": ["get"],
    "/api/game/{campaign_id}/crystallize": ["post"],
    "/api/game/{campaign_id}/generate": ["post"],
    "/api/game/{campaign_id}/inject-npc-seed": ["post"],
    "/api/game/{campaign_id}/timeskip": ["post"],
    "/api/game/{campaign_id}/inventory": ["get","post"],
    "/api/game/{campaign_id}/graph-search": ["get"],
    "/api/game/{campaign_id}/world-graph": ["get"],
}

#: The same totals the split brief quoted, so dropping a route cannot hide
#: behind an edit to the dict above.
EXPECTED_PATH_COUNT = 24
EXPECTED_OPERATION_COUNT = 27

_HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options"}


@pytest.fixture()
def app_module(tmp_path, monkeypatch):
    """app.main imported with its SQLite stores pointed at a temp directory."""
    for name, filename in (
        ("SCENARIO_DB_PATH", "scenarios.db"),
        ("EVENT_DB_PATH", "events.db"),
        ("GAME_STATE_DB_PATH", "game_state.db"),
        ("LLM_TRACE_DB_PATH", "traces.db"),
    ):
        monkeypatch.setenv(name, str(tmp_path / filename))
    import app.main as main

    return main


@pytest.fixture()
def schema(app_module) -> dict:
    return app_module.app.openapi()


def _game_surface(schema: dict) -> dict[str, list[str]]:
    """Every /api/game path with the HTTP methods the schema exposes on it."""
    return {
        path: sorted(method for method in operations if method in _HTTP_METHODS)
        for path, operations in schema["paths"].items()
        if path.startswith("/api/game")
    }


def test_every_game_path_and_method_is_unchanged(schema):
    assert _game_surface(schema) == GAME_PATHS


def test_game_surface_totals_match_the_baseline(schema):
    surface = _game_surface(schema)
    assert len(surface) == EXPECTED_PATH_COUNT
    assert sum(len(methods) for methods in surface.values()) == EXPECTED_OPERATION_COUNT


def _flatten_router(routes):
    """Leaf routes of a router tree, however FastAPI stores an include.

    FastAPI 0.162 keeps an included router as an _IncludedRouter wrapper that
    expands lazily (its routes live on .original_router); older versions store
    the leaf routes directly. Both shapes flatten to the same leaves here.
    """
    for route in routes:
        included = getattr(route, "original_router", None)
        if included is not None:
            yield from _flatten_router(included.routes)
        elif hasattr(route, "methods"):
            yield route


def test_the_game_router_registers_each_operation_exactly_once(app_module):
    """The facade mounts each sub-router once, so every operation appears once.

    app.openapi() collapses duplicate registrations silently (a path is a dict
    key), so this checks the router tree itself, with the /api/game prefix
    stripped to compare against the same baseline.
    """
    from app.api import routes_game

    leaves = list(_flatten_router(routes_game.router.routes))
    registered = [
        (route.path, method.lower())
        for route in leaves
        for method in route.methods
    ]
    expect = [
        (path.removeprefix("/api/game"), method)
        for path, methods in GAME_PATHS.items()
        for method in methods
    ]
    assert len(registered) == EXPECTED_OPERATION_COUNT
    assert sorted(registered) == sorted(expect)
