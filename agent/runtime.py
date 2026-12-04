"""Desktop Python vs the pygbag / Emscripten build.

`sys.platform == "emscripten"` is the browser. Threads, blocking sockets,
and subprocesses are not available there. The game loop is async on both
sides; only the browser path schedules the director and the forge as
asyncio tasks.
"""
import sys


def in_browser():
    return sys.platform == "emscripten"


def schedule(coro):
    """Queue `coro` on the running loop.

    Returns the task, or None when nothing is running (the coroutine is
    closed). Callers that need a result anyway should fall back themselves.
    """
    import asyncio
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        coro.close()
        return None
    return loop.create_task(coro)


async def await_js(value):
    """Await a JavaScript promise through pygbag's bridge.

    `platform.jsprom` / `platform.jsiter` poll the promise. A value that is
    already a Python awaitable is awaited directly.
    """
    import platform
    jsprom = getattr(platform, "jsprom", None)
    if callable(jsprom):
        return await jsprom(value)
    jsiter = getattr(platform, "jsiter", None)
    window = getattr(platform, "window", None)
    iterator = getattr(window, "iterator", None) if window is not None else None
    if callable(jsiter) and callable(iterator):
        return await jsiter(iterator(value))
    return await value
