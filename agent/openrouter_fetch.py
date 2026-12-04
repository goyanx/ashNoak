"""Async POST to OpenRouter from the browser.

Uses the Fetch API on `window`, reached through pygbag's `platform.window`
bridge. Custom headers (Authorization, HTTP-Referer, X-Title) are passed
as JSON into a tiny helper so they survive the Python/JS boundary.

The helper does not log the request. The API key is a header, not part of
the body, and this module never prints either one.

Tests replace `post_json`. The JS helper is only installed under Emscripten.
"""
import json

from . import runtime

# Installed once. fetch() is window.fetch. No console logging: the headers
# carry the player's key.
_JS = """
window.__ashOpenRouterPost = async function(url, headersJson, body, timeoutMs) {
  var headers = JSON.parse(headersJson);
  var opts = {method: "POST", headers: headers, body: body};
  if (timeoutMs > 0 && typeof AbortSignal !== "undefined" && AbortSignal.timeout) {
    opts.signal = AbortSignal.timeout(timeoutMs);
  }
  try {
    var resp = await fetch(url, opts);
    var text = await resp.text();
    return JSON.stringify({status: resp.status, text: text});
  } catch (err) {
    var name = (err && err.name) ? err.name : "Error";
    var message = (err && err.message) ? err.message : String(err);
    return JSON.stringify({status: 0, text: name + ": " + message});
  }
};
"""

_installed = False


def _install(window):
    global _installed
    if _installed:
        return
    window.eval(_JS)
    _installed = True


async def post_json(url, headers, body_text, timeout):
    """POST and return `(status, response_text)`.

    status 0 means the browser rejected the call (network or CORS) before
    an HTTP status existed.
    """
    import platform
    window = platform.window
    _install(window)
    timeout_ms = int(float(timeout) * 1000) if timeout else 0
    raw = await runtime.await_js(window.__ashOpenRouterPost(
        str(url),
        json.dumps({str(k): str(v) for k, v in (headers or {}).items()}),
        str(body_text),
        timeout_ms,
    ))
    data = json.loads(str(raw))
    return int(data.get("status") or 0), str(data.get("text") or "")
