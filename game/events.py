"""Synchronous in-process events. The engine emits; subscribers update truth.

The bus is deliberately tiny: one thread (the game thread) calls `emit`,
and subscribers run in subscription order before `emit` returns. That is
what lets an NPC answer on the same frame the player acts.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class EnteredRoom:
    room_idx: int
    room_name: str
    style: str
    props: tuple = ()

    def to_log_line(self):
        props = ", ".join(self.props) if self.props else "none"
        return (f"Kael entered {self.room_name} "
                f"(room {self.room_idx}, {self.style}). Props: {props}.")


@dataclass(frozen=True)
class Searched:
    hotspot_id: str
    kind: str
    room_idx: int
    room_name: str
    uses: int

    def to_log_line(self):
        return (f"Kael searched {self.hotspot_id} ({self.kind}) in {self.room_name} "
                f"(search #{self.uses}).")


@dataclass(frozen=True)
class ItemGiven:
    item_id: str
    name: str
    desc: str = ""

    def to_log_line(self):
        return f"Kael received item {self.item_id} ({self.name})."


@dataclass(frozen=True)
class ItemTaken:
    item_id: str
    name: str

    def to_log_line(self):
        return f"Item taken: {self.item_id} ({self.name})."


@dataclass(frozen=True)
class ItemUsed:
    item_id: str
    item_name: str
    target_id: str
    target_kind: str
    room_idx: int

    def to_log_line(self):
        return (f"Kael USED {self.item_id} ({self.item_name}) on "
                f"{self.target_id} ({self.target_kind}) in room {self.room_idx}.")


@dataclass(frozen=True)
class NpcTalked:
    npc_id: str
    name: str
    room_idx: int
    room_name: str

    def to_log_line(self):
        return f"Kael SPEAKS TO {self.name} ({self.npc_id}) in {self.room_name}."


@dataclass(frozen=True)
class DialogueNodeReached:
    node_id: str
    speaker: str
    npc_id: str = ""

    def to_log_line(self):
        who = self.npc_id or self.speaker
        return f"Dialogue node reached: {self.node_id} ({who})."


@dataclass(frozen=True)
class ChoicePicked:
    choice_id: str
    text: str
    node_id: str = ""

    def to_log_line(self):
        where = f" at {self.node_id}" if self.node_id else ""
        return f'Kael chose [{self.choice_id}]{where}: "{self.text}"'


@dataclass(frozen=True)
class FoeKilled:
    kind: str
    room_idx: int
    label: str

    def to_log_line(self):
        return f"Kael KILLED {self.label} ({self.kind}) in room {self.room_idx}."


@dataclass(frozen=True)
class PlayerDied:
    deaths: int
    room_idx: int

    def to_log_line(self):
        return (f"Ser Kael DIED (death #{self.deaths}) in room {self.room_idx} "
                "and dragged himself back.")


@dataclass(frozen=True)
class BeatAdvanced:
    beat_idx: int
    text: str
    via: str

    def to_log_line(self):
        return f"Beat {self.beat_idx + 1} resolved ({self.via}): {self.text}"


@dataclass(frozen=True)
class FlagSet:
    name: str

    def to_log_line(self):
        return f"Flag set: {self.name}."


class EventBus:
    """Synchronous pub/sub. Subscribers run in the order they subscribed."""

    def __init__(self):
        self._subs = []
        self.depth = 0

    def subscribe(self, fn):
        self._subs.append(fn)
        return fn

    def unsubscribe(self, fn):
        self._subs = [s for s in self._subs if s is not fn]

    def clear(self):
        self._subs.clear()

    def emit(self, event):
        self.depth += 1
        try:
            for fn in list(self._subs):
                fn(event)
        finally:
            self.depth -= 1
