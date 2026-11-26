# backend/app/config.py
import os

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    deepseek_api_key: str = ""
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = ""
    anthropic_proxy_url: str = ""
    anthropic_proxy_key: str = "proxy"
    openai_proxy_url: str = ""
    openai_proxy_key: str = "proxy"
    # Local OpenAI-compatible inference server (NInfer and friends). Selecting
    # provider "local" sends chat completions to this base URL instead of a cloud
    # provider. The defaults are only a starting point: point LOCAL_LLM_BASE_URL
    # at whatever serves the model on your box (see docs/local_model_ninfer.md).
    local_llm_base_url: str = "http://127.0.0.1:8094/v1"
    local_llm_model: str = "qwen3.8-27b"
    local_llm_api_key: str = ""
    # NInfer on this box is launched with --kv-capacity 34304 and NINFER_KV_WINDOW
    # 32768, so the model can attend over window + retrieval = 49152 tokens.
    local_llm_context_window: int = 49152
    # OpenAI-compatible endpoint + credentials for one *custom* provider. The
    # router builds "openai/<model>" against this base URL, so any vendor that
    # speaks the OpenAI chat-completions dialect (beichenapi, siliconflow, a
    # gateway, DeepSeek itself) works by filling these three in. Empty URL or
    # key means the custom provider is not offered at all.
    custom_llm_base_url: str = ""
    custom_llm_api_key: str = ""
    custom_llm_model: str = ""
    # Web search used by authoring (draft/expand for characters and worlds).
    # Empty means "try the built-in keyless chain" (DuckDuckGo HTML, DuckDuckGo
    # lite, Bing). A non-empty value *replaces* the chain, so a self-hosted
    # SearxNG can be used instead: SEARCH_BASE_URL=https://searxng.local/search
    search_base_url: str = ""
    search_timeout_seconds: float = 8.0
    search_max_results: int = 5
    debug: bool = False
    # Root directory for scenario assets (character cards, art). Served at /media.
    media_dir: str = "../local/media"

    model_config = {"env_file": [".env", "../.env"]}


settings = Settings()


def _runtime_env(name: str, fallback: str) -> str:
    """The environment value when it is set, the settings value otherwise.

    Settings are read once at import; the settings panel and hot-reloaded test
    servers write LOCAL_LLM_* into the environment afterwards. Reading the
    settings object first made those runtime changes invisible - the non-empty
    default always won - so callers resolve through this helper instead.
    """
    value = os.environ.get(name)
    if value is not None and str(value).strip():
        return str(value).strip()
    return str(fallback or "").strip()


def local_llm_base_url() -> str:
    return _runtime_env("LOCAL_LLM_BASE_URL", settings.local_llm_base_url)


def local_llm_api_key() -> str:
    return _runtime_env("LOCAL_LLM_API_KEY", settings.local_llm_api_key)


def local_llm_model() -> str:
    return _runtime_env("LOCAL_LLM_MODEL", settings.local_llm_model)
