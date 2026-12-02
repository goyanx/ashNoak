"""Durable world truth. The LLM may narrate this; it does not own it.

`state_version` increments on every mutation so a director reply can be
stamped and later recognized as stale.
"""
import re


def slug(text):
    cleaned = re.sub(r"[^a-z0-9]+", "_", str(text or "").lower()).strip("_")
    return (cleaned[:32] or "item")


class WorldState:
    def __init__(self):
        self.flags = set()
        self.counters = {}
        self.inventory = []  # {item_id, name, desc}
        self.npcs = {}
        self.hotspots = {}
        self.visited_rooms = set()
        self.used_items = set()
        self.reached_dialogue = set()
        self.taken_items = set()
        self.state_version = 0

    def touch(self):
        self.state_version += 1

    def set_flag(self, name):
        name = str(name or "").strip()
        if not name or name in self.flags:
            return False
        self.flags.add(name)
        self.touch()
        return True

    def _npc(self, npc_id):
        npc = self.npcs.get(npc_id)
        if npc is None:
            npc = {"talked": False, "talked_nodes": [], "mood": "neutral", "bond": 0}
            self.npcs[npc_id] = npc
        return npc

    def note_hotspot(self, hotspot_id, kind, room_idx, locked=False):
        cur = self.hotspots.get(hotspot_id)
        if cur is None:
            self.hotspots[hotspot_id] = {
                "locked": bool(locked), "searched": False,
                "kind": kind, "room": int(room_idx),
            }
            self.touch()
            return
        cur["kind"] = kind
        cur["room"] = int(room_idx)

    def has_item(self, item_id):
        key = str(item_id)
        return any(i["item_id"] == key for i in self.inventory)

    def add_item(self, item_id, name, desc=""):
        item_id = slug(item_id)
        if self.has_item(item_id):
            return False
        self.inventory.append({
            "item_id": item_id,
            "name": str(name or item_id)[:24],
            "desc": str(desc or "")[:90],
        })
        self.taken_items.add(item_id)
        self.touch()
        return True

    def remove_item(self, item_id):
        item_id = str(item_id)
        before = len(self.inventory)
        self.inventory = [i for i in self.inventory if i["item_id"] != item_id]
        self.taken_items.add(item_id)
        if len(self.inventory) != before:
            self.touch()
            return True
        self.touch()
        return False

    def apply_event(self, event):
        """Fold one typed event into durable truth."""
        name = type(event).__name__
        if name == "EnteredRoom":
            self.visited_rooms.add(int(event.room_idx))
        elif name == "Searched":
            self.counters["searched"] = self.counters.get("searched", 0) + 1
            spot = self.hotspots.setdefault(event.hotspot_id, {
                "locked": False, "searched": False,
                "kind": event.kind, "room": int(event.room_idx),
            })
            spot["searched"] = True
            spot["kind"] = event.kind
            spot["room"] = int(event.room_idx)
        elif name == "ItemGiven":
            self.add_item(event.item_id, event.name, getattr(event, "desc", ""))
            return
        elif name == "ItemTaken":
            self.remove_item(event.item_id)
            return
        elif name == "ItemUsed":
            self.used_items.add(f"{event.item_id}@{event.target_id}")
            spot = self.hotspots.get(event.target_id)
            if spot is not None and event.item_id:
                spot["locked"] = False
        elif name == "NpcTalked":
            npc = self._npc(event.npc_id)
            npc["talked"] = True
        elif name == "DialogueNodeReached":
            self.reached_dialogue.add(event.node_id)
            if event.npc_id:
                npc = self._npc(event.npc_id)
                if event.node_id not in npc["talked_nodes"]:
                    npc["talked_nodes"].append(event.node_id)
        elif name == "ChoicePicked":
            self.counters["choices"] = self.counters.get("choices", 0) + 1
        elif name == "FoeKilled":
            self.counters["killed"] = self.counters.get("killed", 0) + 1
        elif name == "PlayerDied":
            self.counters["deaths"] = int(event.deaths)
        elif name == "BeatAdvanced":
            self.flags.add(f"beat_{int(event.beat_idx)}_done")
        elif name == "FlagSet":
            if event.name in self.flags:
                return
            self.flags.add(event.name)
        else:
            return
        self.touch()

    def to_dict(self):
        return {
            "flags": sorted(self.flags),
            "counters": dict(self.counters),
            "inventory": [dict(i) for i in self.inventory],
            "npcs": {k: {
                "talked": bool(v.get("talked")),
                "talked_nodes": list(v.get("talked_nodes") or []),
                "mood": v.get("mood", "neutral"),
                "bond": int(v.get("bond", 0)),
            } for k, v in self.npcs.items()},
            "hotspots": {k: {
                "locked": bool(v.get("locked")),
                "searched": bool(v.get("searched")),
                "kind": v.get("kind", ""),
                "room": int(v.get("room", 0)),
            } for k, v in self.hotspots.items()},
            "visited_rooms": sorted(int(i) for i in self.visited_rooms),
            "used_items": sorted(self.used_items),
            "reached_dialogue": sorted(self.reached_dialogue),
            "taken_items": sorted(self.taken_items),
            "state_version": int(self.state_version),
        }

    @classmethod
    def from_dict(cls, data):
        w = cls()
        if not isinstance(data, dict):
            return w
        w.flags = {str(f) for f in data.get("flags") or []}
        counters = data.get("counters") or {}
        if isinstance(counters, dict):
            for k, v in counters.items():
                try:
                    w.counters[str(k)] = int(v)
                except (TypeError, ValueError):
                    continue
        for item in data.get("inventory") or []:
            if isinstance(item, dict) and (item.get("item_id") or item.get("name")):
                w.inventory.append({
                    "item_id": slug(item.get("item_id") or item.get("name")),
                    "name": str(item.get("name") or item.get("item_id"))[:24],
                    "desc": str(item.get("desc") or "")[:90],
                })
        for npc_id, raw in (data.get("npcs") or {}).items():
            if not isinstance(raw, dict):
                continue
            w.npcs[str(npc_id)] = {
                "talked": bool(raw.get("talked")),
                "talked_nodes": [str(n) for n in raw.get("talked_nodes") or []],
                "mood": str(raw.get("mood") or "neutral"),
                "bond": int(raw.get("bond") or 0),
            }
        for hid, raw in (data.get("hotspots") or {}).items():
            if not isinstance(raw, dict):
                continue
            w.hotspots[str(hid)] = {
                "locked": bool(raw.get("locked")),
                "searched": bool(raw.get("searched")),
                "kind": str(raw.get("kind") or ""),
                "room": int(raw.get("room") or 0),
            }
        for idx in data.get("visited_rooms") or []:
            try:
                w.visited_rooms.add(int(idx))
            except (TypeError, ValueError):
                continue
        w.used_items = {str(u) for u in data.get("used_items") or []}
        w.reached_dialogue = {str(n) for n in data.get("reached_dialogue") or []}
        w.taken_items = {str(t) for t in data.get("taken_items") or []}
        try:
            w.state_version = int(data.get("state_version") or 0)
        except (TypeError, ValueError):
            w.state_version = 0
        return w

    @classmethod
    def from_legacy_save(cls, data):
        """Rebuild what an older quicksave knew. Missing keys stay empty.

        Legacy saves have no world block. Inventory entries may lack
        item ids; hotspot use counts stand in for the search counter.
        """
        w = cls()
        if not isinstance(data, dict):
            return w
        player = data.get("player") or {}
        for item in player.get("inventory") or []:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()
            if not name:
                continue
            w.add_item(item.get("item_id") or name, name, item.get("desc") or "")
        try:
            w.visited_rooms.add(int(data.get("current") or 0))
        except (TypeError, ValueError):
            w.visited_rooms.add(0)
        try:
            w.counters["killed"] = int(player.get("kills") or 0)
        except (TypeError, ValueError):
            w.counters["killed"] = 0
        searched = 0
        for uses in (data.get("hotspot_uses") or {}).values():
            if isinstance(uses, list):
                for u in uses:
                    try:
                        searched += int(u)
                    except (TypeError, ValueError):
                        continue
        w.counters["searched"] = searched
        bond = 0
        try:
            bond = int(data.get("bond") or 0)
        except (TypeError, ValueError):
            bond = 0
        for who in data.get("talked") or []:
            npc = w._npc(str(who))
            npc["talked"] = True
            npc["bond"] = bond
        try:
            w.counters["deaths"] = int(data.get("deaths") or 0)
        except (TypeError, ValueError):
            w.counters["deaths"] = 0
        # Rebuild bumped the version once per item. A loaded legacy file
        # has not moved since the player saved it.
        w.state_version = 0
        return w


def world_from_save(data):
    """Prefer a modern world block; otherwise interpret a legacy save."""
    if isinstance(data, dict) and isinstance(data.get("world"), dict):
        return WorldState.from_dict(data["world"])
    return WorldState.from_legacy_save(data if isinstance(data, dict) else {})
