"""Minimal agentic framework: perceive -> reason -> act with typed tools.

The Agent builds a prompt from its persona + rolling memory + a fresh
observation, asks the LLM for a JSON list of tool calls, validates them
against the registry, and returns them. Execution is the caller's job
(the game thread owns all game state), which keeps the loop pure and
thread-safe by construction.

Model output is not trusted to be one clean array. Thinking models hide
the answer in `<think>` blocks or a separate channel, and smaller models
wrap calls (`tool_calls`, `actions`, `function`) or flatten arguments
onto the call object. `interpret_calls` accepts those shapes and rejects
`say` / `narrate` that would put an empty line on screen.
"""
import json
import re
import threading
from collections import deque
from dataclasses import dataclass, field

from .trace import TRACE

# First turn keeps the game master's voice. A parse failure gets one
# colder retry so the grammar, not the prose, wins.
STEP_TEMPERATURE = 0.9
RETRY_TEMPERATURE = 0.2
STEP_NUM_PREDICT = 1200

RETRY_NUDGE = (
    "That reply was not a usable list of tool calls. "
    "Reply with ONLY JSON, no markdown and no thinking, shaped like "
    '{"calls": [{"tool": "narrate", "args": {"text": "..."}}]}. '
    "A bare array of those objects is also fine. "
    "say and narrate must include a non-empty args.text. "
    "Use {\"calls\": []} if nothing should happen."
)

WRAPPER_KEYS = ("calls", "tool_calls", "actions", "tools", "response", "result", "output")
_THINK_CLOSED = re.compile(r"<think(?:ing)?>\s*(.*?)\s*</think(?:ing)?>", re.I | re.S)
_THINK_OPEN = re.compile(r"<think(?:ing)?>", re.I)
_FENCE = re.compile(r"```(?:json|JSON)?")
_TRAILING_COMMA = re.compile(r",\s*([\]}])")


@dataclass
class Tool:
    name: str
    description: str
    params: dict = field(default_factory=dict)  # param name -> description

    def signature(self):
        args = ", ".join(f"{k}: {v}" for k, v in self.params.items())
        return f"- {self.name}({args}) — {self.description}"


class Memory:
    def __init__(self, limit=24):
        self.events = deque(maxlen=limit)
        self._lock = threading.Lock()

    def add(self, text):
        with self._lock:
            self.events.append(text)

    def render(self):
        with self._lock:
            events = list(self.events)
        if not events:
            return "(nothing yet)"
        return "\n".join(f"- {e}" for e in events)

    def snapshot(self):
        with self._lock:
            return list(self.events)


def _as_text(content):
    """Ollama content is usually a string; some builds send a list of parts."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict):
                parts.append(str(part.get("text") or part.get("content") or ""))
        return "".join(parts)
    return str(content)


def split_think(text):
    """Split model text into (visible answer, hidden think-block text)."""
    if not text:
        return "", ""
    hidden = []

    def grab(match):
        hidden.append(match.group(1))
        return ""

    visible = _THINK_CLOSED.sub(grab, text)
    opened = _THINK_OPEN.search(visible)
    if opened:
        hidden.append(visible[opened.end():])
        visible = visible[:opened.start()]
    hidden_text = "\n".join(part.strip() for part in hidden if part and part.strip())
    return visible.strip(), hidden_text


def visible_reply(content, thinking=""):
    """Text the parser should see.

    Prefer the answer outside think-tags. A draft JSON call inside the
    reasoning must not shadow that answer. When the body is empty, fall
    back to the think block or Ollama's separate `thinking` channel.
    """
    content = _as_text(content)
    thinking = _as_text(thinking)
    visible, hidden = split_think(content)
    think_visible, think_hidden = split_think(thinking)
    if visible.strip():
        return visible.strip()
    if think_visible.strip():
        return think_visible.strip()
    blob = "\n".join(
        part for part in (hidden, think_hidden, thinking) if part and str(part).strip()
    )
    return blob.strip()


def _strip_fences(text):
    return _FENCE.sub("", text).replace("```", "")


def _loads_lenient(chunk):
    return json.loads(_TRAILING_COMMA.sub(r"\1", chunk))


def _balanced_end(text, start):
    opener = text[start]
    closer = "]" if opener == "[" else "}"
    if opener not in "{[":
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        c = text[i]
        if esc:
            esc = False
            continue
        if c == "\\":
            esc = True
            continue
        if c == '"':
            in_str = not in_str
            continue
        if in_str:
            continue
        if c == opener:
            depth += 1
        elif c == closer:
            depth -= 1
            if depth == 0:
                return i + 1
    return None


def _scan_json_values(text):
    """Every balanced JSON value in `text`, skipping fragments that don't parse."""
    values = []
    i = 0
    n = len(text)
    while i < n:
        if text[i] not in "{[":
            i += 1
            continue
        end = _balanced_end(text, i)
        if end is None:
            i += 1
            continue
        try:
            values.append(_loads_lenient(text[i:end]))
            i = end
        except (ValueError, TypeError):
            i += 1
    return values


def _values_in(text):
    if not text:
        return []
    text = _strip_fences(text).strip()
    if not text:
        return []
    try:
        value = _loads_lenient(text)
    except (ValueError, TypeError):
        return _scan_json_values(text)
    # Some models double-encode the array as a JSON string.
    if isinstance(value, str) and value.lstrip()[:1] in "{[":
        try:
            value = _loads_lenient(value)
        except (ValueError, TypeError):
            return _scan_json_values(value)
    return [value]


def extract_json_values(text):
    """All JSON values worth considering, think-blocks stripped first."""
    if text is None:
        return []
    if not isinstance(text, str):
        text = str(text)
    visible, hidden = split_think(text)
    values = _values_in(visible)
    if values:
        return values
    return _values_in(hidden)


def extract_json(text):
    """First JSON value in model output, or None. Think-tags are ignored."""
    values = extract_json_values(text)
    return values[0] if values else None


def _meaningful(value):
    if isinstance(value, str):
        return bool(value.strip())
    if value is None:
        return False
    if isinstance(value, (list, tuple)):
        return any(_meaningful(v) for v in value)
    if isinstance(value, dict):
        return any(_meaningful(v) for v in value.values())
    return True


def _flatten_function(item):
    """Lift OpenAI-style `{function: {name, arguments}}` up to the call."""
    if not isinstance(item, dict):
        return item
    fn = item.get("function")
    if isinstance(fn, str):
        flat = dict(item)
        flat.setdefault("name", fn)
        return flat
    if not isinstance(fn, dict):
        return item
    merged = {k: v for k, v in item.items() if k != "function"}
    for key, value in fn.items():
        if key not in merged or merged[key] in (None, "", {}):
            merged[key] = value
    return merged


def _extract_args(item):
    args = None
    for key in ("args", "arguments", "parameters"):
        if key in item and item[key] not in (None, ""):
            args = item[key]
            break
    if isinstance(args, str):
        parsed = extract_json(args)
        args = dict(parsed) if isinstance(parsed, dict) else {}
    elif isinstance(args, dict):
        args = dict(args)
    else:
        args = {}
    # `name` is the tool only when the call didn't already say `tool`.
    # Flat calls like {"tool": "give_item", "name": "iron key"} keep the item.
    meta = {"tool", "args", "arguments", "parameters", "function", "type", "id", "index"}
    if not item.get("tool"):
        meta.add("name")
    for key, value in item.items():
        if key in meta:
            continue
        if key not in args or not _meaningful(args.get(key)):
            args[key] = value
    return args


def _coerce_options(value):
    if isinstance(value, str):
        return value
    if not isinstance(value, list):
        return value
    options = []
    for item in value:
        if isinstance(item, str) and item.strip():
            options.append(item.strip())
        elif isinstance(item, dict):
            for key in ("text", "label", "option", "value"):
                if _meaningful(item.get(key)):
                    options.append(str(item[key]).strip())
                    break
    return options


def _payload_ok(name, args):
    """Reject calls that validate and then draw nothing."""
    if name in ("say", "narrate"):
        return _meaningful(args.get("text"))
    if name == "offer_choices":
        return _meaningful(_coerce_options(args.get("options")))
    if name == "give_item":
        return _meaningful(args.get("name"))
    return True


def _tool_map(tools):
    if isinstance(tools, dict):
        return tools
    return {t.name: t for t in tools}


def coerce_call(item, tools):
    """One model object -> `{tool, args}` or None if it can't be acted on."""
    tools = _tool_map(tools)
    if not isinstance(item, dict):
        return None
    item = _flatten_function(item)
    name = item.get("tool") or item.get("name") or item.get("tool_name")
    if not isinstance(name, str):
        return None
    name = name.strip()
    if name not in tools and "." in name:
        name = name.split(".")[-1].strip()
    if name not in tools:
        return None
    args = _extract_args(item)
    if name == "give_item" and not _meaningful(args.get("name")):
        for alt in ("item", "title"):
            if _meaningful(args.get(alt)):
                args["name"] = args[alt]
                break
    if name == "offer_choices" and "options" in args:
        args["options"] = _coerce_options(args.get("options"))
    if not _payload_ok(name, args):
        return None
    return {"tool": name, "args": args}


def _looks_like_call(data):
    return isinstance(data, dict) and any(
        key in data for key in ("tool", "name", "tool_name", "function", "args",
                                "arguments", "parameters")
    )


def unwrap_calls(data):
    """A parsed JSON value -> a list of call objects, [] if intentionally empty, or None."""
    if isinstance(data, list):
        return data
    if not isinstance(data, dict):
        return None
    for key in WRAPPER_KEYS:
        if key not in data:
            continue
        inner = data[key]
        if isinstance(inner, str):
            inner = extract_json(inner)
        if isinstance(inner, list):
            return inner
        if isinstance(inner, dict):
            return [inner]
    if _looks_like_call(data):
        return [data]
    return None


def _select_payload(values):
    """Pick the JSON value that is most likely the tool-call payload.

    An incidental `[]` in prose must not hide a real call later in the reply.
    """
    if not values:
        return None
    lists = [v for v in values if isinstance(v, list)]
    dicts = [v for v in values if isinstance(v, dict)]
    nonempty = [v for v in lists if len(v) > 0]
    if nonempty:
        return max(nonempty, key=len)
    if len(dicts) == 1:
        return dicts[0]
    if len(dicts) > 1:
        for data in dicts:
            if any(key in data for key in WRAPPER_KEYS):
                return data
        return dicts
    if lists:
        return lists[0]
    return None


def interpret_calls(raw, tools):
    """Turn one model reply into `(calls, outcome, rejected)`.

    outcome is `ok`, `idle` (a real empty list), `parse_failed`, or `error`
    (`raw is None` — the client never got a body).
    """
    if raw is None:
        return [], "error", []
    values = extract_json_values(raw)
    items = unwrap_calls(_select_payload(values))
    if items is None:
        return [], "parse_failed", []
    if len(items) == 0:
        return [], "idle", []
    calls, rejected = [], []
    for item in items:
        call = coerce_call(item, tools)
        if call:
            calls.append(call)
        else:
            rejected.append(item)
    if not calls:
        return [], "parse_failed", rejected
    return calls, "ok", rejected


def schema_for_tools(tools):
    """Ollama structured-output schema. Object root: `{"calls": [...]}`.

    A bare array is still accepted by the parser when a server rejects the
    schema and the client falls back to `format: "json"`.
    """
    names = []
    props = {}
    for tool in tools:
        names.append(tool.name)
        for pname in tool.params:
            if pname == "options":
                props["options"] = {"type": "array", "items": {"type": "string"}}
            else:
                props.setdefault(pname, {"type": "string"})
    return {
        "type": "object",
        "properties": {
            "calls": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "tool": {"type": "string", "enum": names},
                        "args": {"type": "object", "properties": props},
                    },
                    "required": ["tool", "args"],
                },
            }
        },
        "required": ["calls"],
    }


def display_raw(diag, parsed_text):
    """What the debug overlay should show for one completion."""
    diag = diag or {}
    original = (diag.get("raw") or "").strip()
    if original:
        return original
    thinking = (diag.get("thinking") or "").strip()
    if thinking:
        return thinking
    return parsed_text or ""


class Agent:
    def __init__(self, name, persona, tools, client, memory_limit=24):
        self.name = name
        self.persona = persona
        self.tools = _tool_map(tools)
        self.schema = schema_for_tools(list(self.tools.values()))
        self.client = client
        self.memory = Memory(memory_limit)
        self.last_raw = ""
        self.last_outcome = ""
        self.last_calls = []
        self.last_diag = {}

    def system_prompt(self):
        toollist = "\n".join(t.signature() for t in self.tools.values())
        return (
            f"{self.persona}\n\n"
            f"You act ONLY by calling tools. Available tools:\n{toollist}\n\n"
            "Reply with ONLY JSON. No markdown, no commentary, no <think> tags. "
            "Prefer this object:\n"
            '{"calls": [{"tool": "say", "args": {"speaker": "knight", "text": "..."}}]}\n'
            "A bare JSON array of those objects is also accepted.\n"
            "Use 1 to 5 tool calls. {\"calls\": []} or [] if nothing should happen.\n"
            "say and narrate must include a non-empty args.text."
        )

    def _messages(self, observation, facts=""):
        chunks = [f"RECENT EVENTS:\n{self.memory.render()}\n"]
        if facts:
            chunks.append(
                "DURABLE FACTS (engine truth; these survive when the event log wraps):\n"
                f"{facts}\n"
            )
        chunks.append(f"CURRENT OBSERVATION:\n{observation}\n")
        chunks.append("Respond with your JSON tool calls now.")
        return [
            {"role": "system", "content": self.system_prompt()},
            {"role": "user", "content": "\n".join(chunks)},
        ]

    def _complete(self, messages, temperature):
        raw = self.client.chat(
            messages,
            schema=self.schema,
            temperature=temperature,
            num_predict=STEP_NUM_PREDICT,
            think=False,
            tag=self.name,
        )
        diag = self._copy_diag()
        return raw, diag

    def _copy_diag(self):
        local = getattr(self.client, "_local", None)
        if local is not None and getattr(local, "diag", None):
            return dict(local.diag)
        return dict(getattr(self.client, "last_diag", None) or {})

    def _retry_messages(self, messages, raw):
        follow = list(messages)
        if raw:
            follow.append({"role": "assistant", "content": raw[:4000]})
        follow.append({"role": "user", "content": RETRY_NUDGE})
        return follow

    def _finish_step(self, raw, diag, calls, outcome, rejected, retries):
        overflow = max(0, len(calls) - 5)
        calls = calls[:5]
        self.last_raw = display_raw(diag, raw if isinstance(raw, str) else "")
        self.last_outcome = outcome
        self.last_calls = calls
        self.last_diag = diag
        TRACE.log("agent_step", agent=self.name, outcome=outcome,
                  calls=calls, rejected=rejected[:5],
                  raw_chars=len(raw) if isinstance(raw, str) else 0,
                  retries=retries, overflow=overflow)
        return calls

    async def _acomplete(self, messages, temperature):
        achat = getattr(self.client, "achat", None)
        if achat is None:
            raw = self.client.chat(
                messages,
                schema=self.schema,
                temperature=temperature,
                num_predict=STEP_NUM_PREDICT,
                think=False,
                tag=self.name,
            )
        else:
            raw = await achat(
                messages,
                schema=self.schema,
                temperature=temperature,
                num_predict=STEP_NUM_PREDICT,
                think=False,
                tag=self.name,
            )
        return raw, self._copy_diag()

    def step(self, observation, facts=""):
        """One perceive->reason->act cycle. Returns validated tool calls.

        On a parse failure, ask once more at a low temperature. Transport
        failures (`None`) are not retried — that would double a timeout.
        `facts` is the engine's durable fact sheet, included verbatim when
        the caller has one.
        """
        messages = self._messages(observation, facts)
        raw, diag = self._complete(messages, STEP_TEMPERATURE)
        calls, outcome, rejected = interpret_calls(raw, self.tools)
        retries = 0
        if outcome == "parse_failed":
            retries = 1
            raw, diag = self._complete(self._retry_messages(messages, raw), RETRY_TEMPERATURE)
            calls, outcome, rejected = interpret_calls(raw, self.tools)
        return self._finish_step(raw, diag, calls, outcome, rejected, retries)

    async def astep(self, observation, facts=""):
        """`step` for the browser loop. Uses `client.achat` when it exists.

        The one low-temperature retry on a bad parse is the same as `step`.
        A transport failure (`None`) is not retried.
        """
        messages = self._messages(observation, facts)
        raw, diag = await self._acomplete(messages, STEP_TEMPERATURE)
        calls, outcome, rejected = interpret_calls(raw, self.tools)
        retries = 0
        if outcome == "parse_failed":
            retries = 1
            raw, diag = await self._acomplete(
                self._retry_messages(messages, raw), RETRY_TEMPERATURE)
            calls, outcome, rejected = interpret_calls(raw, self.tools)
        return self._finish_step(raw, diag, calls, outcome, rejected, retries)
