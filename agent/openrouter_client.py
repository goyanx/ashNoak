"""OpenRouter via its OpenAI-compatible chat completions API.

The API key is OPENROUTER_API_KEY in the environment (or a gitignored
.env). It is never read from config.json and never written back.

Director turns send response_format json_schema. If this model rejects
that, the next attempt is json_object, then a plain completion. The
director's parser and retry stay the same either way.
"""
import json
import os
import sys
import time

# requests talks to the network with blocking sockets. The browser build
# never imports it; achat() uses the Fetch API instead.
if sys.platform != "emscripten":
    import requests
else:
    requests = None

from . import openrouter_fetch
from . import runtime
from . import webstore
from .dotenv import load_dotenv
from .framework import _as_text, visible_reply
from .llm import LLMClient, error_detail, format_rejected
from .trace import TRACE

# Cheap models that follow structured JSON. The configured model is always
# included in the picker even when it is not in this list. gpt-4o-mini is
# the default: inexpensive and reliable with response_format json_schema.
SUGGESTED_MODELS = (
    "openai/gpt-4o-mini",
    "google/gemini-2.5-flash",
    "google/gemini-2.0-flash-001",
    "qwen/qwen-2.5-7b-instruct",
)
DEFAULT_MODEL = SUGGESTED_MODELS[0]
DEFAULT_BASE = "https://openrouter.ai/api/v1"
MISSING_KEY = "OPENROUTER_API_KEY is not set"


class OpenRouterClient(LLMClient):
    provider = "openrouter"
    config_section = "openrouter"

    def __init__(self, cfg):
        super().__init__()
        load_dotenv()
        block = cfg.get("openrouter") or {}
        self.base_url = str(block.get("base_url") or DEFAULT_BASE).rstrip("/")
        self.preferred = str(block.get("model") or DEFAULT_MODEL).strip() or DEFAULT_MODEL
        self.timeout = (cfg.get("ollama") or {}).get("request_timeout_seconds", 120)
        # schema -> json_object -> plain, remembered after a 400.
        self._format_mode = "schema"
        if runtime.in_browser():
            stored = webstore.get_model()
            if stored:
                self.preferred = stored
                self._model = stored

    # ------------------------------------------------------------ discovery

    def api_key(self):
        """Desktop reads the environment. The browser reads localStorage only.

        A key that happened to be in the build environment is ignored in
        the browser, so a packaged game cannot carry one.
        """
        if runtime.in_browser():
            return (webstore.get_api_key() or "").strip()
        return (os.environ.get("OPENROUTER_API_KEY") or "").strip()

    def startup_error(self):
        if self.api_key():
            return None
        self.last_error = MISSING_KEY
        self._store_diag(self._empty_diag(self.preferred, MISSING_KEY, 0))
        return MISSING_KEY

    def resolve_model(self):
        with self._lock:
            if not self._model:
                self._model = self.preferred or DEFAULT_MODEL
            return self._model

    def chat_models(self):
        """A short pickable list. No network — OpenRouter's catalog is huge."""
        names = list(SUGGESTED_MODELS)
        current = self.resolve_model()
        if current and current not in names:
            names.insert(0, current)
        return names

    def set_model(self, name):
        with self._lock:
            self._model = name
            self.preferred = name
            self.last_error = None

    def available(self):
        if self.startup_error():
            return False
        return self.resolve_model() is not None

    def menu_status(self):
        """Title-bar line and whether it should draw as healthy."""
        if not self.api_key():
            if runtime.in_browser():
                return "OpenRouter: no API key (K)", False
            return "OpenRouter: no API key", False
        model = self.resolve_model() or "?"
        text = f"OpenRouter: {model}"
        if len(text) > 42:
            text = text[:41] + "..."
        return text, True

    def picker_hint(self):
        """(subtitle, warn) for the L screen."""
        if not self.api_key():
            if runtime.in_browser():
                return "No key in this browser — K on the title", True
            return "OPENROUTER_API_KEY missing — press R", True
        return "OpenRouter — the key stays out of config", False

    # ------------------------------------------------------------ inference

    def chat(self, messages, json_format=False, temperature=0.9, num_predict=900,
             timeout=None, tag="chat", schema=None, think=False):
        """Same signature as OllamaClient. `think` is ignored.

        Returns text, or None when the key is missing or the request fails.
        Desktop only: this blocks on `requests`. The browser calls `achat`.
        """
        del think  # OpenRouter has no Ollama think flag; the parser strips tags.
        model, missing = self._gate(tag)
        if missing:
            return None
        payload = self._payload(model, messages, temperature, num_predict)
        t0 = time.monotonic()
        secret = self.api_key()
        try:
            body = self._post_chat(payload, timeout or self.timeout, schema, json_format)
            return self._accept(body, model, t0, messages, tag)
        except Exception as exc:
            self._fail(exc, model, t0, tag, secret)
            return None

    async def achat(self, messages, json_format=False, temperature=0.9, num_predict=900,
                    timeout=None, tag="chat", schema=None, think=False):
        """Browser chat. Same fallbacks as `chat`, via `window.fetch`.

        Returns text, or None when the key is missing or the request fails.
        A missing key does not touch the network.
        """
        del think
        model, missing = self._gate(tag)
        if missing:
            return None
        payload = self._payload(model, messages, temperature, num_predict)
        t0 = time.monotonic()
        secret = self.api_key()
        try:
            body = await self._apost_chat(payload, timeout or self.timeout, schema, json_format)
            return self._accept(body, model, t0, messages, tag)
        except Exception as exc:
            self._fail(exc, model, t0, tag, secret)
            return None

    def _gate(self, tag):
        model = self.resolve_model()
        missing = self.startup_error()
        if missing:
            TRACE.log("llm_error", tag=tag, provider=self.provider, model=model, error=missing)
            return model, missing
        return model, None

    def _payload(self, model, messages, temperature, num_predict):
        return {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": num_predict,
        }

    def _accept(self, body, model, started, messages, tag):
        message = _choice_message(body)
        content, thinking = _message_parts(message)
        text = visible_reply(content, thinking)
        ms = int((time.monotonic() - started) * 1000)
        diag = {
            "provider": self.provider,
            "model": model,
            "raw": content if isinstance(content, str) else _as_text(content),
            "thinking": thinking if isinstance(thinking, str) else "",
            "text": text,
            "latency_ms": ms,
            "error": None,
        }
        self._store_diag(diag)
        self.last_error = None
        TRACE.log("llm", tag=tag, provider=self.provider, model=model, ms=ms,
                  prompt=messages, response=text,
                  raw_chars=len(diag["raw"]),
                  thinking_chars=len(diag["thinking"]))
        return text

    def _fail(self, exc, model, started, tag, secret):
        ms = int((time.monotonic() - started) * 1000)
        detail = error_detail(exc, secret)
        self.last_error = f"chat failed: {detail}"
        self._store_diag(self._empty_diag(model, self.last_error, ms))
        print("[openrouter]", self.last_error)
        TRACE.log("llm_error", tag=tag, provider=self.provider, model=model,
                  ms=ms, error=detail)

    def _post_chat(self, payload, timeout, schema, json_format):
        attempts = _format_attempts(self._format_mode, schema, json_format)
        last = None
        for mode in attempts:
            body = _with_format(payload, schema, mode)
            response = requests.post(
                self.base_url + "/chat/completions",
                json=body,
                headers=self._headers(),
                timeout=timeout,
            )
            last = response
            rejected = response.status_code == 400 and mode != "plain" and format_rejected(response)
            if rejected:
                self._downgrade(mode)
                continue
            response.raise_for_status()
            data = response.json()
            if isinstance(data, dict) and data.get("error") and not data.get("choices"):
                err = data["error"]
                message = err.get("message") if isinstance(err, dict) else err
                raise RuntimeError(str(message))
            return data
        if last is not None:
            last.raise_for_status()
        raise RuntimeError("openrouter request was not sent")

    async def _apost_chat(self, payload, timeout, schema, json_format):
        """Same schema -> json_object -> plain ladder as `_post_chat`."""
        attempts = _format_attempts(self._format_mode, schema, json_format)
        last_status, last_text = None, ""
        for mode in attempts:
            body = _with_format(payload, schema, mode)
            status, text = await openrouter_fetch.post_json(
                self.base_url + "/chat/completions",
                self._headers(),
                json.dumps(body),
                timeout,
            )
            last_status, last_text = status, text
            rejected = status == 400 and mode != "plain" and format_rejected(_Text(text))
            if rejected:
                self._downgrade(mode)
                continue
            if status < 200 or status >= 300:
                raise _http_error(status, text)
            try:
                data = json.loads(text) if text else {}
            except ValueError as exc:
                raise RuntimeError(f"openrouter returned non-JSON: {text[:200]}") from exc
            if isinstance(data, dict) and data.get("error") and not data.get("choices"):
                err = data["error"]
                message = err.get("message") if isinstance(err, dict) else err
                raise RuntimeError(str(message))
            return data
        if last_status is not None:
            raise _http_error(last_status, last_text)
        raise RuntimeError("openrouter request was not sent")

    def _downgrade(self, mode):
        if mode == "schema":
            self._format_mode = "json_object"
            print("[openrouter] json_schema rejected; falling back to json_object")
        elif mode == "json_object":
            self._format_mode = "plain"
            print("[openrouter] json_object rejected; sending plain completions")

    def _headers(self):
        return {
            "Authorization": "Bearer " + self.api_key(),
            "Content-Type": "application/json",
            "HTTP-Referer": "https://github.com/goyanx/ashNoak",
            "X-Title": "Ash & Oath",
        }


def _format_attempts(mode, schema, json_format):
    """How to ask, from most structured to plain, given what still works."""
    if schema and mode == "schema":
        return ("schema", "json_object", "plain")
    if (schema or json_format) and mode != "plain":
        return ("json_object", "plain")
    return ("plain",)


def _with_format(payload, schema, mode):
    body = dict(payload)
    if mode == "schema" and schema is not None:
        body["response_format"] = {
            "type": "json_schema",
            "json_schema": {
                "name": "director_calls",
                "strict": False,
                "schema": schema,
            },
        }
    elif mode == "json_object":
        body["response_format"] = {"type": "json_object"}
    return body


class _Text:
    """Just enough of a response for `format_rejected` and `error_detail`."""

    def __init__(self, text):
        self.text = text or ""
        self.status_code = 0


def _http_error(status, text):
    message = f"{status} Client Error: {(text or '')[:200]}"
    err = RuntimeError(message)
    err.response = _Text(text)
    err.response.status_code = status
    return err


def _choice_message(body):
    choices = body.get("choices") if isinstance(body, dict) else None
    if not choices:
        return {}
    message = choices[0].get("message") or {}
    return message if isinstance(message, dict) else {}


def _message_parts(message):
    content = message.get("content")
    thinking = (
        message.get("reasoning")
        or message.get("reasoning_content")
        or message.get("thinking")
        or ""
    )
    if not _as_text(content).strip() and message.get("tool_calls"):
        content = json.dumps({"tool_calls": message["tool_calls"]})
    return content, thinking
