"""Thin client for a local Ollama server with model-fallback.

Thinking models (Qwen3, DeepSeek-R1, and abliterated variants of them)
spend `num_predict` on a hidden chain of thought and often return an
empty `message.content`, or a `<think>` block with the JSON trapped
inside. Every chat sends `think: false`. Director turns also send a
JSON schema as `format`; if this server rejects schemas, that call is
retried once as `format: "json"` and later calls skip the schema.
"""
import time

import requests

from .framework import visible_reply
from .llm import LLMClient, error_detail, format_rejected
from .trace import TRACE


class OllamaClient(LLMClient):
    provider = "ollama"
    config_section = "ollama"

    def __init__(self, cfg):
        super().__init__()
        o = cfg["ollama"]
        self.host = o["host"].rstrip("/")
        self.preferred = o["model"]
        self.fallback_any = o.get("fallback_to_any_model", True)
        self.timeout = o.get("request_timeout_seconds", 120)
        self._schema_supported = True

    # ------------------------------------------------------------ discovery

    def installed_models(self):
        try:
            r = requests.get(self.host + "/api/tags", timeout=5)
            r.raise_for_status()
            return [m["name"] for m in r.json().get("models", [])]
        except Exception as e:
            self.last_error = f"ollama unreachable: {e}"
            return []

    def resolve_model(self):
        """Preferred model if installed, else first non-embedding model."""
        with self._lock:
            if self._model:
                return self._model
            names = self.installed_models()
            if not names:
                return None
            for n in names:
                if n == self.preferred or n.split(":")[0] == self.preferred:
                    self._model = n
                    break
            else:
                if self.fallback_any:
                    chat_models = [n for n in names if "embed" not in n.lower()]
                    if chat_models:
                        self._model = chat_models[0]
                        print(f"[ollama] preferred model not installed; falling back to {self._model}")
            return self._model

    def chat_models(self):
        """Installed models minus embedding models — the pickable list."""
        return [n for n in self.installed_models() if "embed" not in n.lower()]

    def set_model(self, name):
        """Pin the active model explicitly (from the in-game picker)."""
        with self._lock:
            self._model = name
            self.preferred = name
            self.last_error = None

    def available(self):
        return self.resolve_model() is not None

    def menu_status(self):
        model = self.resolve_model()
        if model:
            return f"LLM: {model.split(':')[0][:34]}", True
        return "LLM offline — scribe's reserve stories", False

    # ------------------------------------------------------------ inference

    def chat(self, messages, json_format=False, temperature=0.9, num_predict=900,
             timeout=None, tag="chat", schema=None, think=False):
        """Non-streaming chat completion. Returns text or None on failure.

        `tag` names the caller (director/forge/console) in the session trace.
        `think` defaults off so a thinking model cannot spend the whole
        budget before `message.content`. `schema`, when given, is sent as
        Ollama's structured-output `format`.
        """
        model = self.resolve_model()
        if not model:
            diag = self._empty_diag(None, "no model resolved", 0)
            self._store_diag(diag)
            TRACE.log("llm_error", tag=tag, error="no model resolved")
            return None
        payload = {
            "model": model,
            "messages": messages,
            "stream": False,
            "think": bool(think),
            "options": {"temperature": temperature, "num_predict": num_predict},
        }
        if schema is not None and self._schema_supported:
            payload["format"] = schema
        elif schema is not None or json_format:
            payload["format"] = "json"
        t0 = time.monotonic()
        try:
            body = self._post_chat(payload, timeout or self.timeout)
            message = body.get("message") or {}
            content = message.get("content")
            thinking = message.get("thinking")
            text = visible_reply(content, thinking if thinking is not None else "")
            ms = int((time.monotonic() - t0) * 1000)
            diag = {
                "model": model,
                "raw": content if isinstance(content, str) else ("" if content is None else str(content)),
                "thinking": thinking if isinstance(thinking, str) else "",
                "text": text,
                "latency_ms": ms,
                "error": None,
            }
            self._store_diag(diag)
            self.last_error = None
            TRACE.log("llm", tag=tag, model=model, ms=ms, think=bool(think),
                      prompt=messages, response=text,
                      raw_chars=len(diag["raw"]),
                      thinking_chars=len(diag["thinking"]))
            return text
        except Exception as e:
            ms = int((time.monotonic() - t0) * 1000)
            detail = error_detail(e)
            self.last_error = f"chat failed: {detail}"
            self._store_diag(self._empty_diag(model, self.last_error, ms))
            print("[ollama]", self.last_error)
            TRACE.log("llm_error", tag=tag, model=model, ms=ms, error=detail)
            return None

    def _post_chat(self, payload, timeout):
        r = requests.post(self.host + "/api/chat", json=payload, timeout=timeout)
        if r.status_code == 400 and isinstance(payload.get("format"), dict):
            if format_rejected(r):
                self._schema_supported = False
                print("[ollama] server rejected JSON schema; falling back to format=json")
            fallback = dict(payload)
            fallback["format"] = "json"
            r = requests.post(self.host + "/api/chat", json=fallback, timeout=timeout)
        r.raise_for_status()
        return r.json()
