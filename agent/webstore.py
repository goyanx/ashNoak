"""Browser persistence.

The OpenRouter key and the quicksave live in `localStorage` when the game
is running under pygbag. Nothing here writes a key into config.json, the
save document, or the repo. Desktop play keeps using the environment for
the key and `saves/quicksave.json` for the game; this module's memory
backend exists so tests can stand in for `localStorage`.
"""
from . import runtime

API_KEY = "ashoath.openrouter_api_key"
SAVE_KEY = "ashoath.quicksave"
MODEL_KEY = "ashoath.openrouter_model"

_backend = None


def clean_api_key(text):
    """Strip whitespace and wrapping quotes. Never log the result."""
    raw = str(text or "").strip().strip('"').strip("'").strip()
    kept = [ch for ch in raw if ch.isprintable() and not ch.isspace()]
    return "".join(kept)[:256]


class MemoryStorage:
    """Dict stand-in with the same get/set/remove shape as the JS adapter."""

    def __init__(self):
        self.data = {}

    def get(self, key):
        value = self.data.get(key)
        return None if value is None else str(value)

    def set(self, key, value):
        self.data[str(key)] = str(value)

    def remove(self, key):
        self.data.pop(str(key), None)


class JsLocalStorage:
    """`window.localStorage`. Pass `storage` in tests to fake getItem/setItem."""

    def __init__(self, storage=None):
        self._storage = storage

    def _raw(self):
        if self._storage is not None:
            return self._storage
        import platform
        return platform.window.localStorage

    def get(self, key):
        try:
            value = self._raw().getItem(str(key))
        except Exception:
            return None
        if value is None:
            return None
        text = str(value)
        if text in ("", "null", "undefined", "None"):
            return None
        return text

    def set(self, key, value):
        self._raw().setItem(str(key), str(value))

    def remove(self, key):
        self._raw().removeItem(str(key))


def backend():
    global _backend
    if _backend is None:
        if runtime.in_browser():
            _backend = JsLocalStorage()
        else:
            _backend = MemoryStorage()
    return _backend


def use_backend(store):
    global _backend
    _backend = store


def reset_backend():
    global _backend
    _backend = None


def get_api_key():
    return backend().get(API_KEY)


def set_api_key(value):
    key = clean_api_key(value)
    if not key:
        clear_api_key()
        return ""
    backend().set(API_KEY, key)
    return key


def clear_api_key():
    backend().remove(API_KEY)


def get_model():
    return backend().get(MODEL_KEY)


def set_model(name):
    name = str(name or "").strip()
    if not name:
        backend().remove(MODEL_KEY)
        return
    backend().set(MODEL_KEY, name[:120])


def get_save():
    return backend().get(SAVE_KEY)


def set_save(text):
    backend().set(SAVE_KEY, text)


def clear_save():
    backend().remove(SAVE_KEY)


def has_save():
    return bool(get_save())
