"""Shared LLM client surface used by the director, the forge, and the console.

`make_client` picks Ollama or OpenRouter from `llm.provider`. Callers only
need `chat`, `available`, `resolve_model`, `chat_models`, and `set_model`.
"""
import threading


_SCHEMA_HINTS = ("format", "schema", "grammar", "json", "unsupported", "response_format")


class LLMClient:
    """Bookkeeping every provider shares: diag, errors, the active model name."""

    provider = ""
    config_section = ""

    def __init__(self):
        self._lock = threading.Lock()
        self._local = threading.local()
        self._model = None
        self.preferred = ""
        self.last_error = None
        self.last_diag = {}

    def startup_error(self):
        """A configuration problem that makes every call fail, or None.

        The director turns this into a red lamp instead of looking idle.
        """
        return None

    def _store_diag(self, diag):
        diag.setdefault("provider", self.provider)
        self.last_diag = diag
        self._local.diag = diag

    def _empty_diag(self, model, error, ms):
        return {
            "provider": self.provider,
            "model": model or "",
            "raw": "",
            "thinking": "",
            "text": "",
            "latency_ms": ms,
            "error": error,
        }


def make_client(cfg):
    """Ollama unless config asks for OpenRouter.

    The browser build always uses OpenRouter. Ollama is a local socket
    and is not reachable from WASM.
    """
    from . import runtime

    provider = str((cfg.get("llm") or {}).get("provider") or "ollama").strip().lower()
    if runtime.in_browser() and provider != "openrouter":
        print("[llm] browser build uses OpenRouter only")
        provider = "openrouter"
    if provider == "openrouter":
        from .openrouter_client import OpenRouterClient
        return OpenRouterClient(cfg)
    if provider != "ollama":
        print(f"[llm] unknown provider {provider!r}; using ollama")
    from .ollama_client import OllamaClient
    return OllamaClient(cfg)


def format_rejected(response):
    try:
        text = (response.text or "").lower()
    except Exception:
        return False
    return any(hint in text for hint in _SCHEMA_HINTS)


def error_detail(exc, secret=""):
    detail = str(exc)
    resp = getattr(exc, "response", None)
    if resp is not None:
        try:
            snippet = (resp.text or "").strip().replace("\n", " ")[:200]
        except Exception:
            snippet = ""
        if snippet and snippet not in detail:
            detail = f"{detail}: {snippet}"
    return scrub(detail, secret)


def scrub(text, secret):
    if not text or not secret:
        return text or ""
    return str(text).replace(secret, "***")
