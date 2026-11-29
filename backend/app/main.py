import hmac
import ipaddress
import logging
import math
import mimetypes
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

# Load the repository .env explicitly, before app.config snapshots its fields and
# before any route module reads API_TOKEN.  Relying on litellm's import-time
# dotenv side effect made the token depend on whether a provider was configured;
# a missing python-dotenv must be non-fatal, because the app can run from real
# environment variables alone.
try:
    from dotenv import load_dotenv

    for _env_file in (
        Path(__file__).resolve().parents[2] / ".env",
        Path(__file__).resolve().parents[1] / ".env",
    ):
        if _env_file.is_file():
            load_dotenv(_env_file, override=False)
except ImportError:  # pragma: no cover - python-dotenv is a declared dependency
    pass

from app.config import local_llm_base_url, local_llm_model, settings

if settings.debug:
    logging.basicConfig(level=logging.DEBUG)
else:
    logging.basicConfig(level=logging.INFO)
from app.api.routes_scenarios import router as scenarios_router
from app.api.routes_game import router as game_router, _llm, apply_model_policy
from app.api.routes_engine import router as engine_router
from app.api.routes_characters import router as characters_router
from app.api.routes_knowledge import router as knowledge_router
from app.api.routes_memory import router as memory_router
from app.api.routes_works import router as works_router
from app.api.routes_intent_memory import router as intent_memory_router
from app.engines.llm_router import POLICY_CHOICES, LLMProvider, custom_route_available

# 用户在设置页填的密钥优先落到 os.environ（litellm 读的就是它），
# 必须在下面 include_router 之前执行：路由模块导入时会把 key 快照进常量。
try:
    from app.db.credential_store import apply_credentials

    apply_credentials()
except Exception:  # noqa: BLE001 - a broken credential row must not stop boot
    logging.getLogger(__name__).warning("could not apply stored provider credentials", exc_info=True)

@asynccontextmanager
async def _lifespan(_app):
    # Restore the model route the user picked in Settings before the first
    # request: /api/settings only edits RAM, so a restart used to fall back to
    # the .env default even though the choice was still in the prefs table.
    # TestClient usually runs without lifespan and pytest sets
    # PYTEST_CURRENT_TEST, which keeps the suite on its own temporary state.
    if os.environ.get("PYTEST_CURRENT_TEST"):
        yield
        return

    _restore_route_from_prefs()
    # .env and the SQLite stores hold credentials and conversation traces; on a
    # shared machine they must not stay readable by every local account.  The
    # stores create their files lazily, so it is applied again on shutdown to
    # catch files that first appeared during this run.
    _hardened = restrict_sensitive_files()
    if _hardened:
        logging.getLogger(__name__).info("restricted permissions on %s", ", ".join(_hardened))
    try:
        yield
    finally:
        restrict_sensitive_files()


app = FastAPI(title="Project Lunar", version="0.5.0", lifespan=_lifespan)


def _json_safe(value):
    """Make a validation-error payload serialisable.

    A request body like {"temperature": 1e400} parses to inf. Pydantic rejects
    it, but FastAPI's default handler echoes the offending input back through
    json.dumps, which refuses inf and turns a 422 into a 500.
    """
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, dict):
        return {key: _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if value is None or isinstance(value, (bool, int, str)):
        return value
    return str(value)


@app.exception_handler(RequestValidationError)
async def _validation_error_handler(request: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={"detail": _json_safe(exc.errors())},
    )

# Authentication is resolved once, before the first request and before any
# route module can serve data: a .env that declares API_TOKEN but was not
# loaded is a configuration error, not a reason to run wide open.  The mode is
# logged on every start so "auth=off" is visible in the console, not just an
# easily missed warning far above it.
from app.startup import check_auth, restrict_sensitive_files

_AUTH_MODE = check_auth(allow_unloaded=bool(os.environ.get("PYTEST_CURRENT_TEST")))
_LOGGER = logging.getLogger(__name__)
_LOGGER.info("auth=%s", _AUTH_MODE)
if _AUTH_MODE == "off":
    _LOGGER.warning(
        "API_TOKEN is not set: any local process can drive this engine. "
        "Keep the backend on 127.0.0.1, or set API_TOKEN before exposing it."
    )

# 允许的来源：vite dev（5173）与 vite preview（4173），localhost 和 127.0.0.1 两种写法
# 都算——它们的差异只体现在 Origin 头里，漏一个就会让另一种访问方式被浏览器拦下。
# 这里只列环回地址：本引擎默认监听本机，任何外网来源都必须显式写进 LUNAR_CORS_ORIGINS。
# 桌面壳用 tauri://localhost，也是通过它追加进来的。
_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
] + [o.strip() for o in os.environ.get("LUNAR_CORS_ORIGINS", "").split(",") if o.strip()]

app.add_middleware(
    CORSMiddleware,
    allow_origins=_CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

#: Host names that may reach the API without being configured.  IP literals are
#: accepted too (see _host_allowed): a DNS-rebinding attack reaches this port
#: through an attacker-controlled *name*, never through a bare address.
_DEFAULT_HOSTS = {
    "localhost",
    "127.0.0.1",
    "::1",
    "testserver",
    "test",  # httpx's ASGITransport default in the test suite
    "tauri.localhost",
}
_CONFIGURED_HOSTS = {
    h.strip().lower()
    for h in os.environ.get("LUNAR_TRUSTED_HOSTS", "").split(",")
    if h.strip()
}


def _host_header_name(request: Request) -> str:
    raw = (request.headers.get("host") or "").strip().lower()
    if raw.startswith("["):  # [::1]:8000
        return raw[1 : raw.find("]")] if "]" in raw else raw
    return raw.split(":")[0]


def _host_allowed(request: Request) -> bool:
    host = _host_header_name(request)
    if not host:
        return False
    if host in _DEFAULT_HOSTS or host in _CONFIGURED_HOSTS:
        return True
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


@app.middleware("http")
async def host_guard(request: Request, call_next):
    """Reject Host headers that are neither loopback, an IP literal, nor configured.

    The engine is bound to loopback by default, but a malicious web page can
    still point its own domain at 127.0.0.1 (DNS rebinding) and drive the API
    through the user's browser.  CORS does not stop that, because the page is
    same-origin with itself.  Checking Host closes it; LAN users reach the API
    by IP literal, and custom names go into LUNAR_TRUSTED_HOSTS.
    """
    if not _host_allowed(request):
        return JSONResponse(
            status_code=400,
            content={"detail": "invalid host header"},
        )
    return await call_next(request)


_BROWSER_ORIGINS = {
    "tauri://localhost",
    "http://tauri.localhost",
    "https://tauri.localhost",
}


def _origin_allowed(request: Request, origin: str) -> bool:
    """Allow CORS-listed origins, the desktop shell, and the request's own origin."""
    if origin in _CORS_ORIGINS or origin in _BROWSER_ORIGINS:
        return True
    parsed = urlparse(origin)
    host = (request.headers.get("host") or "").strip().lower()
    return bool(parsed.scheme in {"http", "https"} and parsed.netloc and parsed.netloc.lower() == host)


@app.middleware("http")
async def browser_origin_guard(request: Request, call_next):
    """Block cross-site writes even when API_TOKEN is unset.

    A form/fetch from any website can POST to 127.0.0.1:8000 without reading the
    response.  Browsers attach Origin to those requests, so requiring a known or
    same-origin Origin turns that from a silent side effect into a 403.  Requests
    without Origin (curl, scripts, health probes) are unaffected.
    """
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        origin = (request.headers.get("origin") or "").strip()
        if origin and not _origin_allowed(request, origin):
            return JSONResponse(
                status_code=403,
                content={"detail": "cross-origin write blocked"},
            )
    return await call_next(request)


app.include_router(scenarios_router, prefix="/api/scenarios", tags=["scenarios"])
app.include_router(game_router, prefix="/api/game", tags=["game"])
app.include_router(engine_router, prefix="/api/v1", tags=["engine"])
app.include_router(characters_router, prefix="/api", tags=["characters"])
app.include_router(knowledge_router, prefix="/api/v1", tags=["knowledge"])
app.include_router(memory_router, prefix="/api/memory", tags=["memory"])
app.include_router(works_router, prefix="/api/v1", tags=["works"])
app.include_router(intent_memory_router, prefix="/api", tags=["intent-memory"])


@app.middleware("http")
async def api_token_guard(request: Request, call_next):
    """Optional bearer-token gate for every /api route.

    Off unless API_TOKEN is set. The health probe stays public so process
    supervisors and load balancers can check liveness without a secret.

    Known limit: when the gate is off, anything that can open a TCP connection
    to this port drives the engine - read every campaign, switch models, spend
    provider credit. The host guard above blocks DNS rebinding and
    browser_origin_guard blocks cross-site writes, but neither is authentication;
    binding 0.0.0.0 without API_TOKEN is refused by launch.py.  If you start
    uvicorn yourself, set API_TOKEN before exposing the port.
    """
    token = os.environ.get("API_TOKEN", "").strip()
    if request.method == "OPTIONS":
        # CORS preflight never carries an application token; let the CORS
        # middleware answer it instead of returning 401 to the browser.
        return await call_next(request)
    if (
        token
        and request.url.path.startswith("/api")
        and request.url.path != "/api/health"
    ):
        supplied = request.headers.get("authorization", "")
        if supplied.lower().startswith("bearer "):
            supplied = supplied[7:].strip()
        else:
            supplied = request.headers.get("x-api-token", "").strip()
        if not hmac.compare_digest(supplied, token):
            return JSONResponse(status_code=401, content={"detail": "unauthorized"})
    return await call_next(request)

# ---------------------------------------------------------------------------
# Single-process contract
#
# The engine is designed to run as ONE backend process. That is a deliberate
# architectural choice, not a deployment accident, and nothing enforces it at
# the socket level - so it is recorded here:
#
#   * game_session `_sessions` is a module-level dict: the live session of a
#     campaign exists only in the memory of the process that created it;
#   * the long-term recap and the narration records are appended after the
#     commit by the same request that narrated them;
#   * the SQLite store guards writes with an in-process lock plus a version
#     compare-and-set, which serialises writers inside one process. SQLite
#     still serialises across processes, but two backends would each hold their
#     own session dict and their own provider client pool and would fight over
#     ``events.db`` and the legacy mirror.
#
# Running with ``uvicorn --workers N`` (or behind multiple replicas) therefore
# produces split-brain sessions: a player can be in a different process on
# every request. launch.py starts exactly one worker; the note exists so nobody
# turns on multi-worker mode to "scale" without building shared session state
# first.
# ---------------------------------------------------------------------------

# Windows registry often lacks these; StaticFiles would fall back to text/plain.
mimetypes.add_type("image/webp", ".webp")
mimetypes.add_type("image/avif", ".avif")

_media_root = Path(settings.media_dir).expanduser().resolve()
_media_root.mkdir(parents=True, exist_ok=True)
app.mount("/media", StaticFiles(directory=str(_media_root)), name="media")


@app.get("/api/health")
def health():
    return {"status": "ok"}


@app.get("/api/health/neo4j")
async def health_neo4j():
    uri = settings.neo4j_uri
    user = settings.neo4j_user
    password = settings.neo4j_password
    try:
        from neo4j import AsyncGraphDatabase
        driver = AsyncGraphDatabase.driver(uri, auth=(user, password))
        async with driver.session() as session:
            await session.run("RETURN 1")
        await driver.close()
        return {"status": "ok"}
    except Exception as e:
        return {"status": "unavailable", "error": str(e)}


class SettingsUpdateRequest(BaseModel):
    """PATCH semantics: an omitted field is left untouched.

    The old defaults made every partial update (for example the content-policy
    switch) silently reset the active provider and model to DeepSeek.
    """

    provider: str | None = None
    model: str | None = None
    temperature: float | None = Field(default=None, ge=0.0, le=2.0, allow_inf_nan=False)
    max_tokens: int | None = Field(default=None, ge=1, le=200000)
    # Content policy lives on the router rather than on a game session, so the
    # switch covers narration, generation and NPC speech alike.
    content_policy: str | None = None
    nsfw_model: str | None = None
    local_fallback_on_refusal: bool | None = None
    # Browser-side preferences that used to live only in localStorage. They are
    # stored as-is so another browser (or the desktop WebView) sees the same
    # settings; nothing here is secret.
    theme: str | None = None
    nsfw_mode: bool | None = None
    combat_enabled: bool | None = None
    custom_model: str | None = None
    #: User-authored narration/style directive applied to every world.
    default_narrator_prompt: str | None = None


def _normalise_policy(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip().lower()
    if value not in POLICY_CHOICES:
        raise HTTPException(
            status_code=400,
            detail=f"unknown content policy {value!r}; expected one of {POLICY_CHOICES}",
        )
    return value


@app.post("/api/settings")
def update_settings(req: SettingsUpdateRequest):
    policy = _normalise_policy(req.content_policy)
    if req.temperature is not None:
        _llm.config.temperature = req.temperature
    if req.max_tokens is not None:
        _llm.config.max_tokens = req.max_tokens
    if policy is not None:
        _llm.config.content_policy = policy
    if req.nsfw_model is not None:
        _llm.config.nsfw_model = req.nsfw_model.strip() or None
    if req.local_fallback_on_refusal is not None:
        _llm.config.local_fallback_on_refusal = bool(req.local_fallback_on_refusal)

    route_touched = req.provider is not None or req.model is not None
    if route_touched:
        if req.provider is None:
            provider = _llm.config.primary_provider
        else:
            try:
                provider = LLMProvider(req.provider)
            except ValueError:
                provider = LLMProvider.DEEPSEEK
        current_model = _llm.config.orchestrator_model or _llm.config.primary_model
        model = (req.model or current_model or "").strip()
        apply_model_policy(provider, model)
    else:
        provider = _llm.config.primary_provider
    model = _llm.config.orchestrator_model or _llm.config.primary_model

    # Only persist what this request actually changed; writing the whole body
    # would re-stamp unrelated prefs with (possibly stale) defaults.
    persisted = {
        "provider": provider.value if route_touched else None,
        "model": model if route_touched else None,
        "temperature": req.temperature,
        "max_tokens": req.max_tokens,
        "content_policy": policy,
        "nsfw_mode": req.nsfw_mode,
        "local_fallback_on_refusal": req.local_fallback_on_refusal,
        "combat_enabled": req.combat_enabled,
        "theme": req.theme,
        "custom_model": req.custom_model,
        "default_narrator_prompt": req.default_narrator_prompt,
    }
    stored = _save_prefs(persisted)
    return {
        "status": "ok",
        "provider": provider.value,
        "model": model,
        "content_policy": _llm.config.content_policy,
        "prefs": stored,
    }


def _save_prefs(values: dict, *, keep_none: bool = False) -> dict:
    """Persist the browser-side preferences, ignoring unchecked/absent fields."""
    from app.db.prefs_store import get_prefs_store

    # keep_none=True 用于 /api/prefs：显式 null 表示删除该覆盖项，回到跟随世界/预设。
    cleaned = (
        dict(values) if keep_none
        else {k: v for k, v in values.items() if v is not None}
    )
    if not cleaned:
        return {}
    store = get_prefs_store()
    try:
        return store.put(cleaned)
    finally:
        store.close()


def _load_prefs() -> dict:
    from app.db.prefs_store import get_prefs_store

    store = get_prefs_store()
    try:
        return store.all()
    finally:
        store.close()


def _prefs_snapshot() -> dict:
    """Preferences plus the newest write time.

    The client needs the timestamp to decide whether the backend copy is newer
    than its own: applying an older snapshot would silently undo a setting the
    user just changed on this machine.
    """
    from app.db.prefs_store import get_prefs_store
    from app.services.web_search import resolve_search_config

    store = get_prefs_store()
    try:
        snapshot = {"prefs": store.all(), "updated_at": store.latest_updated_at()}
    finally:
        store.close()
    # The settings panel shows the *effective* search settings, including the
    # ones still coming from the environment, not just what was saved here.
    config = resolve_search_config()
    snapshot["search"] = {
        "engine": config.engine,
        "max_results": config.max_results,
        "timeout_seconds": config.timeout_seconds,
        "base_url": config.base_url,
    }
    return snapshot


def _restore_route_from_prefs() -> None:
    """Re-apply the persisted model route at startup; never blocks boot."""
    log = logging.getLogger(__name__)
    try:
        prefs = _load_prefs()
    except Exception:  # noqa: BLE001 - an unreadable DB must not stop boot
        log.warning("could not read saved preferences at startup", exc_info=True)
        return
    provider_name = str(prefs.get("provider") or "").strip().lower()
    if provider_name:
        try:
            provider = LLMProvider(provider_name)
        except ValueError:
            log.warning("saved preference names an unknown provider: %s", provider_name)
        else:
            model = str(prefs.get("model") or _llm.config.orchestrator_model or "").strip()
            apply_model_policy(provider, model)
            log.info("restored saved model route: %s / %s", provider.value, model)
    policy = str(prefs.get("content_policy") or "").strip()
    if policy in POLICY_CHOICES:
        _llm.config.content_policy = policy
    temperature = prefs.get("temperature")
    if isinstance(temperature, (int, float)):
        _llm.config.temperature = float(temperature)
    fallback = prefs.get("local_fallback_on_refusal")
    if isinstance(fallback, bool):
        _llm.config.local_fallback_on_refusal = fallback


def _custom_route_model() -> str | None:
    """The model a custom endpoint would answer with, or None when unconfigured."""
    if not custom_route_available():
        return None
    from app.engines.llm_router import custom_default_model

    return custom_default_model()


class PrefsUpdateRequest(BaseModel):
    """Partial write: only the keys the client sends are stored."""

    model_config = {"extra": "allow"}


@app.get("/api/prefs")
def get_prefs():
    return _prefs_snapshot()


@app.post("/api/prefs")
def update_prefs(req: PrefsUpdateRequest):
    from app.db.prefs_store import validate_prefs

    # extra="allow" 的字段落在 __pydantic_extra__ 里，model_dump() 不会带出来，
    # 所以要和声明字段合并后再按白名单过滤并做类型/范围校验。
    sent = {**req.model_dump(), **(req.__pydantic_extra__ or {})}
    try:
        payload = validate_prefs(sent)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not payload:
        raise HTTPException(status_code=400, detail="no known preference keys")
    return {"status": "ok", "prefs": _save_prefs(payload, keep_none=True)}


@app.get("/api/settings")
def get_settings():
    prefs = _load_prefs()
    return {
        "prefs": prefs,
        "default_narrator_prompt": prefs.get("default_narrator_prompt", ""),
        "provider": _llm.config.primary_provider.value,
        "model": _llm.config.orchestrator_model or _llm.config.primary_model,
        "auxiliary_model": _llm.config.primary_model,
        "temperature": _llm.config.temperature,
        "max_tokens": _llm.config.max_tokens,
        "local_model": local_llm_model(),
        "local_base_url": local_llm_base_url(),
        "content_policy": _llm.config.content_policy,
        "policy_choices": list(POLICY_CHOICES),
        "nsfw_provider": (
            _llm.config.nsfw_provider.value if _llm.config.nsfw_provider else None
        ),
        "nsfw_model": _llm.config.nsfw_model,
        "local_fallback_on_refusal": _llm.config.local_fallback_on_refusal,
        "local_route_available": _llm.local_route_available(),
        # A custom OpenAI-compatible vendor: the panel shows the switch only when
        # the base URL and key are in .env. Neither the key nor the URL is echoed.
        "custom_route_available": custom_route_available(),
        "custom_model": _custom_route_model(),
    }


class ProviderCredentialRequest(BaseModel):
    """A key, an endpoint, or both. Omitted fields keep their stored value."""

    api_key: str | None = Field(default=None, max_length=400)
    base_url: str | None = Field(default=None, max_length=400)
    model: str | None = Field(default=None, max_length=200)


@app.get("/api/providers")
def list_providers():
    """Which providers can actually be reached, and why."""
    from app.db.credential_store import status

    return {"providers": status()}


#: Hosts that serve cloud instance credentials. A provider base URL pointing
#: here would make "test connection" fetch the machine's own cloud identity.
_BLOCKED_BASE_HOSTS = {
    "169.254.169.254",
    "metadata",
    "metadata.google.internal",
    "100.100.100.200",
}


def _validate_base_url(url: str) -> str:
    """Reject base URLs that can only be an SSRF attempt.

    Loopback and LAN addresses stay allowed: the local NInfer server and a
    vendor endpoint on the same network are both legitimate. Only link-local
    metadata services are refused, plus a hostname that literally names one.
    """
    parsed = urlparse(url)
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise HTTPException(status_code=400, detail="base_url 缺少主机名")
    if host in _BLOCKED_BASE_HOSTS:
        raise HTTPException(status_code=400, detail="base_url 指向云元数据地址，已拒绝")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return url
    if ip.is_link_local or ip.is_multicast or ip.is_unspecified:
        raise HTTPException(status_code=400, detail="base_url 指向不允许的地址段")
    return url


def _safe_provider_error(exc: Exception) -> str:
    """The exception text minus anything that looks like a credential."""
    text = f"{type(exc).__name__}: {exc}"
    text = re.sub(r"(?i)sk-[a-z0-9_\-]{4,}", "sk-***", text)
    text = re.sub(r"(?i)(api[_-]?key\s*[=:]\s*)\S+", r"\1***", text)
    text = re.sub(r"(?i)(bearer\s+)\S+", r"\1***", text)
    return text[:300]


@app.post("/api/providers/{provider}")
def save_provider(provider: str, req: ProviderCredentialRequest):
    """Store a provider credential. The key is never returned."""
    from app.db.credential_store import PROVIDERS, CredentialStore, apply_credentials, status

    if provider not in PROVIDERS:
        raise HTTPException(status_code=404, detail=f"unknown provider: {provider}")
    if req.base_url is not None and req.base_url.strip():
        base_url = req.base_url.strip()
        if not base_url.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="base_url 必须以 http:// 或 https:// 开头")
        _validate_base_url(base_url)
    store = CredentialStore()
    try:
        store.put(
            provider,
            api_key=None if req.api_key is None else req.api_key.strip(),
            base_url=None if req.base_url is None else req.base_url.strip(),
            model=None if req.model is None else req.model.strip(),
        )
    finally:
        store.close()
    apply_credentials()
    return {"status": "ok", "providers": status()}


@app.delete("/api/providers/{provider}")
def forget_provider(provider: str):
    """Drop a stored credential; the shell environment (if any) takes over again."""
    from app.db.credential_store import CredentialStore, PROVIDERS, apply_credentials, status

    if provider not in PROVIDERS:
        raise HTTPException(status_code=404, detail=f"unknown provider: {provider}")
    store = CredentialStore()
    try:
        store.delete(provider)
    finally:
        store.close()
    # Put back whatever .env / the shell supplied before the UI wrote anything.
    # Skipping this left the just-deleted key sitting in os.environ.
    apply_credentials()
    return {"status": "ok", "providers": status()}


class ProviderTestRequest(BaseModel):
    """Optional model override for the probe."""

    model: str | None = Field(default=None, max_length=200)


@app.post("/api/providers/{provider}/test")
async def test_provider(provider: str, req: ProviderTestRequest | None = None):
    """Send one tiny prompt so the user learns whether the key actually works."""
    from app.db.credential_store import PROVIDERS

    if provider not in PROVIDERS:
        raise HTTPException(status_code=404, detail=f"unknown provider: {provider}")
    try:
        from app.engines.llm_router import (
            LLMConfig,
            LLMRouter,
            LLMProvider,
            custom_default_model,
        )

        model = (req.model or "").strip() if req else ""
        # "custom" is a settings-panel entry, not a router provider: the custom
        # endpoint is reached through the OpenAI transport, exactly as
        # SettingsPanel does when it saves a route. Without this mapping the
        # probe answered "'custom' is not a valid LLMProvider" while the route
        # itself worked.
        transport = "openai" if provider == "custom" else provider
        if provider == "custom":
            model = model or custom_default_model() or ""
        # A reasoning model spends this budget on thinking before it answers:
        # 16 tokens left Spark X2 with an empty reply and finish_reason=length.
        probe_tokens = 512
        config = LLMConfig(
            primary_provider=LLMProvider(transport),
            primary_model=model or _llm.config.primary_model,
            temperature=0.0,
            max_tokens=probe_tokens,
        )
        router = LLMRouter(config)
        reply = await router.complete(
            [{"role": "user", "content": "Reply with the single word: ok"}],
            max_tokens=probe_tokens,
        )
        text = (reply or "").strip()
        if not text:
            # The key clearly worked (no exception), but the call produced
            # nothing. Say so instead of reporting a blank success.
            return {
                "status": "error",
                "error": (
                    "模型有响应但正文为空：这类推理模型会先花掉 token 思考。"
                    "把这一行的模型名换成非推理模型，或调大 max_tokens。"
                ),
                "reply": "",
            }
        return {"status": "ok", "reply": text[:120]}
    except Exception as exc:  # noqa: BLE001 - the message is the whole point
        # A raw exception can quote the Authorization header or the URL query;
        # the settings panel only needs the reason, never the credential.
        return {"status": "error", "error": _safe_provider_error(exc)}

# ---------------------------------------------------------------------------
# Desktop shell
#
# The packaged app ships the built frontend inside the same server that answers
# /api, so the window loads one origin (http://127.0.0.1:PORT/) and there is no
# CORS, no second port and no proxy rule to keep in sync. The mount is opt-in:
# a normal launch.py run keeps the dev split and never serves a stale dist.
#
# It is appended last on purpose - StaticFiles at "/" would otherwise swallow
# every route registered after it.
# ---------------------------------------------------------------------------
def _desktop_dist():
    raw = os.environ.get("SELF_ENGINE_DESKTOP_DIST", "").strip()
    if not raw:
        return None
    index = Path(raw).expanduser().resolve() / "index.html"
    return index.parent if index.is_file() else None


_desktop_root = _desktop_dist()
_desktop_container = _desktop_root.parent if _desktop_root is not None else None
if _desktop_root is not None:
    # A client-side route ("/studio") is not a file. StaticFiles would answer
    # 404 and the window would show the error page instead of the app, so the
    # catch-all serves index.html for any GET that is not an asset. /api and
    # /media are registered above and therefore still win.
    @app.get("/{path:path}", include_in_schema=False)
    async def desktop_shell(path: str):
        candidate = (_desktop_root / path).resolve()
        # Only files that really sit under the shipped folder: ".." tricks in a
        # URL must not read the disk.
        if path and candidate.is_file() and _desktop_container in candidate.parents:
            return FileResponse(str(candidate))
        return FileResponse(str(_desktop_root / "index.html"))
