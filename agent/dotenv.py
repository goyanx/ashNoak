"""Load a gitignored .env without overriding real environment variables.

The OpenRouter key is read from OPENROUTER_API_KEY. A local `.env` is a
convenience for that variable. Values already set in the process win, and
nothing here writes the key back to config or to the repo.
"""
import os


def dotenv_path(root=None):
    if root:
        return os.path.join(root, ".env")
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(os.path.dirname(here), ".env")


def load_dotenv(path=None):
    """Read KEY=VALUE lines into os.environ. Existing keys are left alone."""
    path = path or dotenv_path()
    if not path or not os.path.isfile(path):
        return False
    try:
        with open(path, encoding="utf-8") as handle:
            lines = handle.readlines()
    except OSError as exc:
        print("[env] could not read .env:", exc)
        return False
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.lower().startswith("export "):
            key = key.split(None, 1)[1].strip()
        if not key or key in os.environ:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        os.environ[key] = value
    return True
