# Ash & Oath — knight / princess / dragon

![Ash & Oath — a dialogue choice in the Castle Gates, the game master narrating a dragon-marked locket](docs/screenshot.png)

A 90s-style **pixel point-and-click adventure** where a **local LLM is the
game master**. Darkside Detective looks, Quest for Glory play (adventure +
stats + fights), Gabriel Knight mood. Stories are generated in the background
on Brandon Sanderson's promise → progress → payoff structure. The engine
owns the beats: flags, inventory, and dialogue nodes decide when the story
moves, and Maren answers on the same frame you speak. The Director narrates
and offers choices when a deed wakes it — not on a polling clock, and not
by skipping a gate that is still shut. Dialogue is voiced with offline TTS.
Adults only. See [PRD.md](PRD.md).

## Play in the browser

This branch runs in the browser via [pygbag](https://pygame-web.github.io/) (pygame compiled to WebAssembly). Every live model call — the Director, StoryForge, and the console — goes to OpenRouter. There is no Ollama and no local server in the browser build.

The game still plays with **no API key**. You get the three hand-written scribe's-reserve stories and no live director. The title screen says so, in red, until a key is stored.

### Your key stays in this browser

Press `K` on the title screen and paste a key. It is written to this browser's `localStorage` under `ashoath.openrouter_api_key` and nowhere else: not `config.json`, not the quicksave, not the git repo, and not the Pages bundle. `DELETE` on that screen (or the CLEAR button) removes it. The browser build **ignores** `OPENROUTER_API_KEY` from the environment, so a key cannot be baked in at build time.

A page you open can read `localStorage`. Use a **spending-limited** OpenRouter key. Anything that runs as script on that origin can see the key you pasted. The desktop build is different: it still reads `OPENROUTER_API_KEY` from the environment or a gitignored `.env`, and the in-game field only keeps a key for that process.

### Build and play locally

```
pip install -r requirements-web.txt
python -m pygbag --build --template web/pygbag.tmpl .
python scripts/prepare_pages.py
python -m http.server -d build/web 8000
```

Open <http://localhost:8000>. The first load downloads the Python runtime from the pygame-web CDN; that is separate from the game archive (about 1.2 MB). Click or press a key once if the page asks — that satisfies the browser's media gesture. `python main.py` still runs the desktop game from this same tree.

`web/pygbag.tmpl` is the stock pygbag page with two fixes the 0.9.3 CDN needs: BrowserFS is loaded from `static/browserfs.min.js` (the CDN copy 404s), and a click or a key clears the media gate on every browser, not only Safari. The asset preload wait is also capped so a stuck counter cannot leave the page gray. `scripts/prepare_pages.py` copies BrowserFS into `build/web` and applies those same edits if a plain `pygbag --build` regenerated the page.

### GitHub Pages

Pushes to `browser-openrouter` run `.github/workflows/pages.yml`, which builds with pygbag and deploys `build/web`. The site stays dark until Pages is switched to GitHub Actions: **Settings → Pages → Build and deployment → Source: GitHub Actions**.

### What the browser build changes

| | Browser | Desktop (`python main.py`) |
|---|---|---|
| LLM | OpenRouter only | OpenRouter (the default on this branch) or Ollama |
| Key | `localStorage`, entered in game | `OPENROUTER_API_KEY` / `.env`, or `K` for this session |
| Director and forge | asyncio tasks, `fetch` | background threads, `requests` |
| Saves | `localStorage` (`ashoath.quicksave`) | `saves/quicksave.json` |
| Voices | Web Speech API, or silence if the browser blocks it | pyttsx3 |
| Session trace | off (it would hold full prompts in the tab) | `logs/session_*.jsonl` |
| Pixel art | the files shipped in `assets/` | generated on first launch if those files are missing |
| Sound | short `.ogg` files | the same `.ogg` files, or synthesized buffers if an ogg will not load |

F3 (director debug) and the backtick console still work. Without a key the lamp is red and F3 shows `OPENROUTER_API_KEY is not set`; the console says there is no live director.

Model choice (`L`) is remembered in `localStorage` in the browser. It is a model id, not a secret.

The WASM runtime is single-threaded. Director and forge calls yield, so the picture keeps moving while a request is in flight, but a long reply still feels slow and there is no second core to hide it. The game archive is the pixel art plus the Python sources (on the order of a couple of megabytes); the CPython/pygame runtime is downloaded from the pygame-web CDN the first time you open the page. Voices depend on the browser allowing `speechSynthesis` after a click. If it refuses, the lines still appear as text.

## Requirements

- Python 3.12+ (tested on 3.14), Windows
- [Ollama](https://ollama.com) running locally, **or** an OpenRouter API key
  (optional — the game falls back to built-in stories without either)

```
pip install -r requirements.txt
ollama pull qwen2.5:7b-instruct
python main.py
```

Point `ollama.model` in [`config.json`](config.json) at the model you pulled
(or press `L` on the title screen). A non-thinking instruct model is the
one to use; see below.

Pixel art is generated on first launch (`assets/generate_assets.py`).

> ### 📖 Read before setup — about the LLM
>
> **The game runs with or without a model.** Ollama is the star of the show, but
> it is not a hard dependency — here is exactly what happens:
>
> | Situation | What you get |
> |---|---|
> | Preferred model installed | Full experience: LLM-forged stories + live game master |
> | A *different* chat model installed | Automatic fallback to it (`fallback_to_any_model` in `config.json`); quality varies by model |
> | Ollama down / no model | Three hand-written "Scribe's Reserve" stories, no live direction — the game still plays end to end |
>
> **You do not need any one specific model.** Point `ollama.model` in
> [`config.json`](config.json) at any chat model you already have, or pick one
> with `L` on the title screen. The game never hardcodes a model.
>
> **Prefer a non-thinking instruct model.** The shipped config may name a
> thinking model such as `huihui_ai/qwen3-abliterated:14b`. Those models spend
> the reply budget on a hidden chain of thought and used to come back empty,
> so the director's events never appeared and the lamp stayed green. The
> client now sends `think: false`, asks Ollama for JSON tool calls, strips
> leftover `<think>` blocks, and retries a bad parse once. Thinking models
> can direct the game, but they are slower and still the less reliable choice.
>
> Recommended (pull any one and set `ollama.model` to that name):
>
> | Model | Why |
> |---|---|
> | `qwen2.5:7b-instruct` | small, fast, follows JSON tool calls |
> | `qwen2.5:14b-instruct` | same family, stronger prose |
> | `llama3.1:8b` | reliable instruct JSON |
> | `mistral:7b` | reliable instruct JSON |
> | `gemma2:9b` | reliable instruct JSON |
>
> **This is an 18+ game.** The shipped `content_directive` in `config.json`
> instructs the model toward gritty, violent, sexually mature dark fantasy. The
> engine does **not** filter model output — tone and explicitness are governed
> entirely by that (user-editable) directive and by *which local model you
> choose*. Uncensored models will produce uncensored content; swap the model or
> soften the directive if that is not what you want.
>
> **Performance note:** story generation and each director call are real
> LLM calls off the render loop (a background thread on desktop, an asyncio
> task in the browser). They never block rendering. The
> director wakes when you act, not on a clock. Ordinary deeds in the same
> moment share one call (`director_debounce_seconds`, default 0.6). Set
> `director_idle_ambient_seconds` above 0 only if you want a line while
> nothing is happening. On modest hardware expect ~30–60s per response.
> Tune `story_timeout_seconds` in `config.json` to taste. With
> `llm.provider` set to `ollama`, nothing calls the cloud.

## Controls

| Input | Action |
|---|---|
| Left-click | walk / search prop / talk / attack foe / take exit / pick choice |
| Right-click | examine what's under the cursor |
| Click inventory slot | arm an item, then click a target to use it on |
| E | skip dialogue page (long text flows across pages — `»` means more) |
| Tab (hold) | show the story beats achieved so far |
| ` / ~ | drop-down console — talk to the director LLM out of character |
| F3 | director debug overlay — model, raw reply, parse, tools, latency, error |
| F5 | force a director tick now |
| F6 / F7 | quicksave / load (C on the title screen continues a save) |
| M | mute/unmute TTS |
| Esc | pause — shows the full key reference (Q abandons the story) |
| R (story select) | re-forge all three stories |

Saves land in `saves/quicksave.json` and include the Director's memory of
your deeds, so the game master picks up the thread instead of restarting the
tale. One slot, Sierra-style — save before doing something brave.

Every run also writes a session trace to `logs/session_<stamp>.jsonl` — one
JSON object per line covering every LLM exchange (prompt, response, latency),
every parsed/rejected tool call, every gameplay deed and director action.
Feed a session file to an LLM or a notebook to study pacing and failure
rates. Disable with `"trace_log": false` in `config.json`. The trace contains
full prompts and model output, so it inherits your content settings — it
stays local and out of git.

## The director console

Press <code>`</code> (tilde) for a Quake-style drop-down console. The world
pauses; whatever you type goes to the director LLM **out of character** — it
answers in the console and folds instructions into the story on its next
tick ("bring Maren to my room", "make the next fight harder"). Every tool
call the director makes is echoed there live. Built-in commands:

| Command | Shows |
|---|---|
| `/events` | the director's rolling memory of your deeds |
| `/state` | the game-state snapshot the LLM sees every tick |
| `/beats` | story beats achieved (same as holding Tab) |
| `/help` | this list |

## How a run works

1. **Story select** — three outlines forge in the background; pick one
   (its *promise* shows on the selected card). `[SCRIBE'S RESERVE]` marks a
   built-in fallback used when the LLM was unavailable or too slow.
2. **Five beats across six rooms** — each beat is a gate, not a timer.
   Talking to someone, reaching a dialogue node, taking or using an item,
   searching a prop, winning a fight, or walking into a room can open the
   next door. The HUD shows the beat's real objective and what is still
   missing. Maren and Vexuragh answer locally the instant you speak, use
   an item, enter, or kill; the Director follows when the model is ready,
   with the durable facts of the run in front of it (the rolling event log
   is allowed to forget). A burst of deeds is one call. A choice, an item
   use, or a beat change is not left waiting on a debounce, and a reply
   from the room you already left is not played there.
3. **Payoff** — the lair opens; the dragon is a boss, an ally, or a tragedy,
   per the story's `dragon_role`. The promise gets paid. Epilogue card.

When the story earns it, the game master can stage an **intimate scene**
in two acts. Act 1 plays the `kiss` sheet once, planted on the pivot
between Kael and Maren. Act 2 centers `bed_scene` in the 320×180 view;
its last frames fade to black, and the last frame is a black hold. The
scene then heals them, deepens the bond, and hands the morning after
back to the director. `kiss()` is the shorter beat: act 1 only, no fade.
Neither plays while blades are out. The narration is still the model's.

Kael's own swings use `knight_combat`: an 8-frame slash and an 8-frame
stab, alternating, flipped with his facing. The blow lands on the
impact frame, with the existing blood spray plus a one-shot `blood_hit`
overlay on the foe's chest.

### Modding the intimate scene

`assets/sprites/overrides/kiss.png` and `bed_scene.png` (with their JSON)
are what the game plays. The old square `embrace.png` strip is only the
fallback when those sheets are missing. `embrace_custom.png` is still
gitignored and is not the committed path.

The lamp in the bottom-right corner is the Director: green when idle or after
a turn that parsed, yellow while the model is thinking, orange when a turn is
waiting (the story just opened, F5, or an urgent deed), magenta when the reply
could not be parsed, red when the request failed. While a turn is outstanding
a `GM...` mark sits above the bar; `GM ??` and `GM !` stay up after a bad turn
and mean "press F3". F3 opens an overlay with the provider, the model name, the raw reply,
the parse outcome, the tools dispatched, the latency and the last error.

Using an item asks the director what happens. If that reply has not arrived
after about five seconds, a fallback line plays so the attempt does not die
on "you try the...". The model's own narration still queues if it shows up
later. Blood stays where it was spilled.

## Pixel sheets (Pixelorama)

Characters are a uniform grid plus a JSON layout next to the PNG. The
generator writes both. To replace one with art from Pixelorama, export a
PNG of the same grid and drop it in `assets/sprites/overrides/` — that
folder wins over the generated file. Include a matching `.json` when the
frame size or the row order changes; if you only replace the pixels and
keep the generated layout, the JSON can be omitted.

| Sheet | Frame | Columns | What each row is |
|---|---|---|---|
| knight, princess, raider, cultist | 32×48 | 8 | idle, walk, talk, attack, hurt — and for each of those, side then front then back |
| wolf | 48×32 | 8 | idle, walk, talk, attack, hurt (side only; the game flips it). Override pivot is `[22, 31]` |
| dragon | 72×48 | 8 | idle, walk, talk, attack, hurt (side only). Fire stays inside the frame |
| knight_combat | 64×48 | 8 | `slash` then `stab`, pivot `[32, 47]`, `impact_frame` 4 |
| blood_hit | 32×32 | 6 | `slash` then `stab`, pivot `[14, 18]`, drawn on the foe's chest |
| kiss | 64×64 | 8 | one `play` clip, pivot `[32, 63]`, not looped |
| bed_scene | 192×120 | 10 | one `play` clip, centered; frames 7–9 fade to black |

The six character sheets in `assets/sprites/overrides/` are AI-assisted
art the loader prefers. The raider's attack is a repaint with the axe in
hand. Removing an override falls back to the procedural sheet from
`assets/generate_assets.py`.

Room backgrounds in `assets/backgrounds/overrides/rooms/` (18 files,
`forest`, `castle`, and `volcano`, six rooms each) replace the procedural
rooms when present. Props in `assets/sprites/overrides/props/` are the
larger set dressing; the room lays them left to right by real width, with
at least 8px between them, inside x 40–280. Tall props (`bookshelf`,
`door`, `statue`, `well`) stand at the wall. Kael walks to a prop's right
edge plus 6px so he does not step into a wide chest or bed.

Shorter clips leave the unused cells in the row empty. The foot pivot is
the point the game plants on the floor (`pivot` in the JSON, usually the
bottom center). Side views are drawn facing right.

```json
{
  "name": "knight",
  "frame_w": 32,
  "frame_h": 48,
  "pivot": [16, 47],
  "directions": ["side", "front", "back"],
  "flip_side": true,
  "animations": {
    "walk": {
      "frames": 8,
      "fps": 12,
      "stride": 40,
      "loop": true,
      "rows": {"side": 3, "front": 4, "back": 5}
    }
  }
}
```

`fps` is the playback rate for idle, talk, attack and hurt. Optional
`durations` is a list of seconds, one per frame, and replaces `fps` when
you need a held contact pose. `stride` is how many pixels one full walk
cycle covers. The game picks the walk frame from distance traveled, so
the feet stay planted when a character speeds up. Attack and hurt play
once (`loop: false`).

Regenerate the fallback art (and the previews under `docs/`) with:

```
python assets/generate_assets.py
```

`docs/sprites_preview.png` is every animation. `docs/walk_cycles.gif` is
the side-view walk.

## Configuration — `config.json`

| Key | Meaning |
|---|---|
| `llm.provider` | `openrouter` (default on this branch) or `ollama` (desktop only; the browser build forces OpenRouter) |
| `ollama.model` | preferred local model; falls back to any installed chat model |
| `openrouter.model` | OpenRouter model id (default `openai/gpt-4o-mini`, cheap and reliable at structured JSON) |
| `openrouter.base_url` | API root (default `https://openrouter.ai/api/v1`) |
| `director_interval_seconds` | kept for compatibility; the director no longer polls on it |
| `director_debounce_seconds` | how long a burst of ordinary deeds waits so one call sees all of them (default 0.6) |
| `director_idle_ambient_seconds` | optional idle director call. Default 0, so a quiet room does not spend a call |
| `director_memory_limit` | events the director remembers between calls (default 48). Flags, items, and dialogue nodes also live in the durable fact sheet |
| `trace_log` | write `logs/session_*.jsonl` session traces (default true) |
| `story_count` | outlines forged at boot (min 3) |
| `content_directive` | narrative tone instructions sent with every LLM call — edit to taste; the shipped default is gritty adult dark-fantasy |
| `tts_enabled` / `tts_rate_base` | voice output |
| `scale` | window = 320×180 × scale |

## Tests

Parser and director tests mock the LLM. They never call Ollama or
OpenRouter. They cover thinking-model output (`<think>` blocks and the
separate thinking channel), `tool_calls` / `actions` / `function`
wrappers, flat arguments, empty `say` / `narrate` lines, empty replies,
the one low-temperature retry, sheet layouts, stride timing, romance and
combat sheets, background/prop override placement, the event bus and
world-state save/load, beat gates (including a refused `advance_beat`),
same-frame NPC reactions, and the coalescing director with stale-reply
filtering.

```
pip install -r requirements.txt
pytest
```

The game modules import without opening a window:

```
SDL_VIDEODRIVER=dummy python -c "import game.engine, agent.director, agent.framework"
```

## Trying a story with Ollama

1. Start the server: `ollama serve`
2. Pull a non-thinking model, for example `ollama pull qwen2.5:7b-instruct`
3. Set `ollama.model` in `config.json` to that name, or press `L` on the title screen and choose it
4. `python main.py`
5. Start a story. Within about a second the corner lamp turns orange, then yellow while the model thinks. A line, a choice or some other event should follow. Green means the last turn parsed.
6. Press F3. The overlay shows the provider, the model, the raw reply, `ok` / `idle` / `parse_failed` / `error`, the tools dispatched, latency and the last error.
7. A magenta lamp and `GM ??` mean the reply was not usable tool calls. The director already retried once at a low temperature. F3 shows what came back.
8. A red lamp means Ollama did not answer (down, timeout, no model).
9. Arm an inventory item and use it on a prop. If the model is silent for about five seconds, a narrator fallback line plays.

Session traces in `logs/session_*.jsonl` still record every exchange. `trace_log` in `config.json` turns that off.

## Trying a story with OpenRouter

OpenRouter is the other provider. The director, the story forge, and the
console all use it through the same client. The API key is never written
to `config.json` or the repo.

1. Create a key at [openrouter.ai/keys](https://openrouter.ai/keys).
2. Put the key in the environment. Export it in the shell (`export OPENROUTER_API_KEY=sk-or-...`), or copy [`.env.example`](.env.example) to `.env` and set the same name there. `.env` is gitignored, loaded at startup, and does not override a variable you already exported.
3. In `config.json` set `"llm": {"provider": "openrouter"}`. `openrouter.model` defaults to `openai/gpt-4o-mini` (inexpensive, and it honors structured JSON). Change `openrouter.model` or press `L` on the title screen to pick another. The picker lists a few cheap JSON-capable models plus whatever you configured. It does not upload the key.
4. `python main.py`
5. The title bar should read `OpenRouter: openai/gpt-4o-mini`. If the key is missing it reads `OpenRouter: no API key` in red, the in-game lamp goes red, and F3 shows `OPENROUTER_API_KEY is not set`. Stories still play from the scribe's reserve. In the browser, press `K` and paste the key instead of using the environment; the title screen explains that the live director stays off until you do.
6. Press F3 during play. The overlay starts with `openrouter` and the model id.

To go back to a local model on the desktop, set `llm.provider` to `ollama` and restart. The browser build cannot reach Ollama.

OpenRouter is called from the page with `fetch`. The request sends `HTTP-Referer` and `X-Title`, which OpenRouter asks for. If the browser blocks the call (CORS, an extension, or a downed network), the lamp goes red, F3 shows the error, and play continues on the lines the engine already has. A spending-limited key is still the right kind of key for a page.

## Content note

This is a game for adults: the default directive asks the model for violence,
harsh language and mature themes. What your chosen local model produces with
that directive is your prerogative — tune `content_directive` and the model in
`config.json`.
