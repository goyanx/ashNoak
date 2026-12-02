"""The Scorched Tapestry — an optional chapter the engine owns.

A local case file holds three candidate treatments, one measured response,
the hidden treatment label, and provenance in separate fields. The player
never needs CellGemma installed. Predicted values are not rewritten when
they disagree with the measurement.

The Director may hear what Kael has already seen. It is not given the
hidden answer, and it is told not to name a seal before the reveal.
"""
import json
import os
from dataclasses import dataclass

import pygame

CASE_PATH = os.path.join(os.path.dirname(__file__), "data", "scorched_tapestry_case.json")

STATE_WORD = {
    "brighter": "^ brighter",
    "dimmer": "v dimmer",
    "unchanged": "= unchanged",
}
STATE_COLOR = {
    "brighter": (228, 170, 48),
    "dimmer": (72, 132, 214),
    "unchanged": (168, 168, 160),
}
STATE_TEXT = {
    "brighter": (244, 206, 110),
    "dimmer": (156, 196, 244),
    "unchanged": (220, 220, 210),
}
UNKNOWN_TEXT = (120, 120, 132)


class CaseError(ValueError):
    """The case file is missing a field the chapter knows how to read."""


@dataclass
class ThreadDef:
    id: str
    gene: str
    name: str
    mark: str


@dataclass
class Candidate:
    id: str
    seal_name: str
    item_name: str
    treatment_label: str
    wax: str
    predicted: dict


@dataclass
class ShiftDiff:
    thread_id: str
    gene: str
    name: str
    observed: str
    predicted: str


def _number(value, where):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CaseError(f"{where} must be a number")
    return float(value)


class TapestryCase:
    """One loaded case. Predicted, observed, hidden answer, and provenance stay apart."""

    def __init__(self, raw):
        if not isinstance(raw, dict):
            raise CaseError("case file must be a JSON object")
        if int(raw.get("schema_version") or 0) != 1:
            raise CaseError("schema_version must be 1")
        self.case_id = str(raw.get("case_id") or "")
        self.title = str(raw.get("title") or "The Scorched Tapestry")
        self.data_status = str(raw.get("data_status") or "")
        if self.data_status not in ("illustrative_tutorial", "verified"):
            raise CaseError("data_status must be illustrative_tutorial or verified")

        provenance = raw.get("provenance")
        if not isinstance(provenance, dict):
            raise CaseError("provenance must be its own object")
        self.provenance = {
            "status": str(provenance.get("status") or ""),
            "not_cellgemma_output": bool(provenance.get("not_cellgemma_output")),
            "not_experimental_measurement": bool(provenance.get("not_experimental_measurement")),
            "summary": str(provenance.get("summary") or ""),
            "why_illustrative": str(provenance.get("why_illustrative") or ""),
            "blog_url": str(provenance.get("blog_url") or ""),
            "blog_date": str(provenance.get("blog_date") or ""),
            "records_to_replace": [str(r) for r in (provenance.get("records_to_replace") or [])],
            "loader": str(provenance.get("loader") or ""),
        }
        self._check_provenance()

        rule = raw.get("translation_rule")
        if not isinstance(rule, dict):
            raise CaseError("translation_rule must be its own object")
        self.threshold = _number(rule.get("threshold"), "translation_rule.threshold")
        if self.threshold < 0:
            raise CaseError("translation_rule.threshold must be >= 0")
        self.rule = {
            "id": str(rule.get("id") or "signed_shift_to_thread"),
            "threshold": self.threshold,
            "units": str(rule.get("units") or ""),
            "brighter_if": str(rule.get("brighter_if") or "value > threshold"),
            "dimmer_if": str(rule.get("dimmer_if") or "value < -threshold"),
            "unchanged_if": str(rule.get("unchanged_if") or "-threshold <= value <= threshold"),
        }
        if not rule.get("same_rule_for_every_candidate_and_the_measurement", True):
            raise CaseError("the same translation rule must cover every candidate and the measurement")

        conditions = raw.get("conditions")
        if not isinstance(conditions, dict) or not conditions.get("comparable"):
            raise CaseError("conditions.comparable must be true")
        self.conditions = {
            "comparable": True,
            "baseline": str(conditions.get("baseline") or ""),
            "panel": str(conditions.get("panel") or ""),
            "context": str(conditions.get("context") or ""),
        }

        threads = []
        for entry in raw.get("threads") or []:
            if not isinstance(entry, dict) or not entry.get("id"):
                raise CaseError("each thread needs an id")
            threads.append(ThreadDef(
                id=str(entry["id"]),
                gene=str(entry.get("gene") or entry["id"]),
                name=str(entry.get("name") or entry["id"]),
                mark=str(entry.get("mark") or ""),
            ))
        if len(threads) < 3:
            raise CaseError("the case needs at least three threads")
        if len({t.id for t in threads}) != len(threads):
            raise CaseError("thread ids must be unique")
        self.threads = threads
        self.thread_ids = [t.id for t in threads]

        observation = raw.get("observation")
        if not isinstance(observation, dict):
            raise CaseError("observation must be its own object")
        measured = observation.get("measured")
        if not isinstance(measured, dict):
            raise CaseError("observation.measured must be its own object")
        self.observed = {tid: _number(measured.get(tid), f"observation.measured.{tid}")
                         for tid in self.thread_ids}
        if set(measured) != set(self.thread_ids):
            raise CaseError("observation.measured must use exactly the case threads")

        fragments = observation.get("fragments")
        if not isinstance(fragments, dict) or not fragments.get("opening"):
            raise CaseError("observation.fragments.opening is required")
        self.fragments = {}
        for name, ids in fragments.items():
            if not isinstance(ids, list) or not ids:
                raise CaseError(f"fragment {name} must list thread ids")
            cleaned = [str(i) for i in ids]
            unknown = [i for i in cleaned if i not in self.thread_ids]
            if unknown:
                raise CaseError(f"fragment {name} names unknown threads: {unknown}")
            self.fragments[str(name)] = cleaned
        self.opening_ids = list(self.fragments["opening"])
        self.hem_ids = list(self.fragments.get("hem") or [])

        mark = observation.get("catalog_mark") or {}
        if mark and not isinstance(mark, dict):
            raise CaseError("observation.catalog_mark must be an object")
        self.catalog_wax = str(mark.get("wax") or "")
        self.catalog_fragment = str(mark.get("fragment") or "")

        candidates = []
        for entry in raw.get("candidates") or []:
            if not isinstance(entry, dict) or not entry.get("id"):
                raise CaseError("each candidate needs an id")
            predicted = entry.get("predicted")
            if not isinstance(predicted, dict):
                raise CaseError(f"{entry.get('id')} predicted must be its own object")
            if set(predicted) != set(self.thread_ids):
                raise CaseError(f"{entry.get('id')} predicted must use exactly the case threads")
            values = {tid: _number(predicted[tid], f"{entry['id']}.predicted.{tid}")
                      for tid in self.thread_ids}
            candidates.append(Candidate(
                id=str(entry["id"]),
                seal_name=str(entry.get("seal_name") or entry["id"]),
                item_name=str(entry.get("item_name") or entry.get("seal_name") or entry["id"]),
                treatment_label=str(entry.get("treatment_label") or entry["id"]),
                wax=str(entry.get("wax") or ""),
                predicted=values,
            ))
        if len(candidates) != 3:
            raise CaseError("this chapter expects exactly three candidate seals")
        if len({c.id for c in candidates}) != 3:
            raise CaseError("candidate ids must be unique")
        self.candidates = candidates
        # Copies, so a later reader cannot "fix" a disagreement in place
        # and have the chapter forget the file's values.
        self.predicted = {c.id: dict(c.predicted) for c in candidates}

        hidden = raw.get("hidden_answer")
        if not isinstance(hidden, dict) or not hidden.get("treatment_id"):
            raise CaseError("hidden_answer.treatment_id is required")
        self.hidden_answer = {"treatment_id": str(hidden["treatment_id"])}
        self.hidden_note = str(hidden.get("note") or "")
        if self.hidden_answer["treatment_id"] not in self.predicted:
            raise CaseError("hidden_answer.treatment_id must be one of the candidates")
        self.answer_id = self.hidden_answer["treatment_id"]

        declared = raw.get("declared_disagreement") or None
        self.declared_disagreement = None
        if declared:
            if not isinstance(declared, dict):
                raise CaseError("declared_disagreement must be an object")
            cid = str(declared.get("candidate_id") or "")
            tid = str(declared.get("thread_id") or "")
            if cid not in self.predicted or tid not in self.thread_ids:
                raise CaseError("declared_disagreement names an unknown candidate or thread")
            observed_state = self.translate(self.observed[tid])
            predicted_state = self.translate(self.predicted[cid][tid])
            if observed_state == predicted_state:
                raise CaseError(
                    "declared_disagreement does not survive the translation rule; "
                    "do not rewrite the values so the prediction matches the cloth")
            self.declared_disagreement = {"candidate_id": cid, "thread_id": tid}

        if self.catalog_wax:
            matched = [c for c in candidates if c.wax == self.catalog_wax]
            if len(matched) > 1:
                raise CaseError("catalog wax must match at most one seal")

    def _check_provenance(self):
        illustrative = self.data_status == "illustrative_tutorial"
        if illustrative:
            if not self.provenance["not_cellgemma_output"]:
                raise CaseError("an illustrative case must set provenance.not_cellgemma_output")
            if not self.provenance["not_experimental_measurement"]:
                raise CaseError("an illustrative case must set provenance.not_experimental_measurement")
            if not self.provenance["records_to_replace"]:
                raise CaseError("an illustrative case must list provenance.records_to_replace")
            return
        if self.provenance["not_cellgemma_output"] or self.provenance["not_experimental_measurement"]:
            raise CaseError(
                "a verified case must set not_cellgemma_output and "
                "not_experimental_measurement to false")
        if self.provenance["status"] != "verified":
            raise CaseError("a verified case must set provenance.status to verified")

    @property
    def illustrative(self):
        return self.data_status == "illustrative_tutorial"

    def translate(self, value):
        """The one rule for every predicted value and every measured value."""
        value = float(value)
        if value > self.threshold:
            return "brighter"
        if value < -self.threshold:
            return "dimmer"
        return "unchanged"

    def thread(self, thread_id):
        for thread in self.threads:
            if thread.id == thread_id:
                return thread
        raise CaseError(thread_id)

    def candidate(self, candidate_id):
        for cand in self.candidates:
            if cand.id == candidate_id:
                return cand
        raise CaseError(candidate_id)

    def by_item(self, item_id):
        key = str(item_id or "")
        for cand in self.candidates:
            if key in (cand.id, cand.item_name):
                return cand
        return None

    def wax_seal(self, wax):
        for cand in self.candidates:
            if cand.wax and cand.wax == wax:
                return cand
        return None

    def matches(self, candidate_id, thread_ids):
        cand = self.candidate(candidate_id)
        for tid in thread_ids:
            if self.translate(cand.predicted[tid]) != self.translate(self.observed[tid]):
                return False
        return True

    def disagreements(self, candidate_id):
        cand = self.candidate(candidate_id)
        found = []
        for thread in self.threads:
            observed = self.translate(self.observed[thread.id])
            predicted = self.translate(cand.predicted[thread.id])
            if observed != predicted:
                found.append(ShiftDiff(thread.id, thread.gene, thread.name, observed, predicted))
        return found

    def player_status_line(self):
        if self.illustrative:
            records = ", ".join(self.provenance["records_to_replace"])
            return (
                "This chapter is an illustrative tutorial. The numbers are not "
                "CellGemma output and not experimental measurements. Records still "
                f"to replace when a verified case is dropped into the same loader: {records}."
            )
        return (
            "This chapter uses a verified case: documented CellGemma predictions "
            "and the matching experimental measurements, under the same translation rule."
        )


def load_case(path=None):
    """Load the shipped tutorial, or a future verified file with the same schema."""
    with open(path or CASE_PATH, encoding="utf-8") as handle:
        raw = json.load(handle)
    return TapestryCase(raw)


class Progress:
    """What the player has found. The first accusation is never overwritten."""

    def __init__(self):
        self.examined = False
        self.fragments = []
        self.seen_seals = []
        self.seals_taken = False
        self.accusation = None
        self.revealed = False

    def add_fragment(self, name):
        if name not in self.fragments:
            self.fragments.append(name)

    def add_seen(self, seal_id):
        if seal_id not in self.seen_seals:
            self.seen_seals.append(seal_id)

    def to_dict(self):
        return {
            "examined": bool(self.examined),
            "fragments": list(self.fragments),
            "seen_seals": list(self.seen_seals),
            "seals_taken": bool(self.seals_taken),
            "accusation": dict(self.accusation) if self.accusation else None,
            "revealed": bool(self.revealed),
        }

    def restore(self, data):
        self.__init__()
        if not isinstance(data, dict):
            return
        self.examined = bool(data.get("examined"))
        self.fragments = [str(n) for n in (data.get("fragments") or [])]
        self.seen_seals = [str(n) for n in (data.get("seen_seals") or [])]
        self.seals_taken = bool(data.get("seals_taken"))
        accusation = data.get("accusation")
        if isinstance(accusation, dict) and accusation.get("seal_id"):
            self.accusation = {
                "seal_id": str(accusation["seal_id"]),
                "text": str(accusation.get("text") or ""),
            }
            # A saved accusation already happened. Do not play it again.
            self.revealed = True
        else:
            self.revealed = bool(data.get("revealed"))


def _cloth_image():
    surf = pygame.Surface((18, 42), pygame.SRCALPHA)
    surf.fill((96, 30, 26))
    pygame.draw.rect(surf, (128, 100, 64), (0, 0, 18, 3))
    pygame.draw.rect(surf, STATE_COLOR["brighter"], (3, 8, 12, 2))
    pygame.draw.rect(surf, STATE_COLOR["dimmer"], (3, 14, 12, 2))
    pygame.draw.rect(surf, STATE_COLOR["unchanged"], (3, 20, 12, 2))
    pygame.draw.rect(surf, (18, 10, 8), (6, 26, 7, 8))
    return surf


def _satchel_image():
    surf = pygame.Surface((16, 14), pygame.SRCALPHA)
    surf.fill((104, 68, 38))
    pygame.draw.rect(surf, (64, 40, 24), (6, 1, 4, 4))
    pygame.draw.rect(surf, (48, 28, 18), (2, 8, 12, 2))
    return surf


def _table_image():
    surf = pygame.Surface((34, 16), pygame.SRCALPHA)
    pygame.draw.rect(surf, (116, 80, 48), (0, 4, 34, 8))
    pygame.draw.rect(surf, (72, 48, 30), (2, 12, 3, 4))
    pygame.draw.rect(surf, (72, 48, 30), (29, 12, 3, 4))
    pygame.draw.rect(surf, (180, 48, 40), (6, 6, 4, 4))
    pygame.draw.rect(surf, (160, 160, 154), (15, 6, 4, 4))
    pygame.draw.rect(surf, (64, 140, 72), (24, 6, 4, 4))
    return surf


def _place(room, image, feet_y, prefer_x):
    width, height = image.get_size()
    spots = [prefer_x] + list(range(300, 24, -8))
    for x in spots:
        rect = pygame.Rect(x - width // 2, feet_y - height, width, height)
        if rect.left < 16 or rect.right > 304:
            continue
        blocked = False
        for other in room.hotspots:
            if rect.colliderect(other.rect.inflate(6, 2)):
                blocked = True
                break
        if not blocked:
            return x
    return prefer_x


class TapestryChapter:
    """Hotspots, seals, comparison, accusation, reveal, and ledger."""

    def __init__(self, case=None):
        self.case = case if case is not None else load_case()
        self.progress = Progress()
        self.mode = None  # None | "comparison" | "ledger"
        self.focus_seal = None
        self._spots = {}

    def install(self, game):
        from .rooms import Hotspot

        room = game.stage.rooms[0]
        specs = (
            ("tapestry", "scorched tapestry", _cloth_image(), 128, 214),
            ("satchel", "scorched satchel", _satchel_image(), 148, 250),
            ("table", "alchemist's table", _table_image(), 150, 292),
        )
        for kind, label, image, feet, prefer in specs:
            if any(spot.kind == kind for spot in room.hotspots):
                spot = next(s for s in room.hotspots if s.kind == kind)
            else:
                x = _place(room, image, feet, prefer)
                spot = Hotspot(kind, image, x, feet)
                spot.id = f"r{room.index}_{kind}"
                spot.locked = False
                room.hotspots.append(spot)
                game.world.note_hotspot(spot.id, kind, room.index, locked=False)
            spot.label = label
            self._spots[kind] = spot
        if getattr(game, "dialogue", None) is not None:
            game.dialogue.push(
                "narrator",
                "A scorched tapestry hangs in this room, with a satchel and a folding "
                "table beside it. A small mystery, if you want one. The road does not require it.",
            )

    def to_dict(self):
        return self.progress.to_dict()

    def restore(self, data):
        self.mode = None
        self.focus_seal = None
        self.progress.restore(data)

    def _kind(self, hotspot):
        if hotspot is None:
            return ""
        if hotspot.kind in self._spots:
            return hotspot.kind
        return hotspot.kind if hotspot.kind in ("tapestry", "satchel", "table") else ""

    def examine(self, game, hotspot):
        kind = self._kind(hotspot)
        if kind == "tapestry":
            self._open_cloth(game)
            game.director.remember(
                "Kael examined the scorched tapestry. Use only the visible tapestry "
                "facts. Do not name which seal was pressed.")
            return True
        if kind == "satchel":
            game.dialogue.push(
                "narrator",
                "A traveling satchel, scorched along the seam. Search it.",
            )
            return True
        if kind == "table":
            if self.progress.seals_taken:
                game.dialogue.push(
                    "narrator",
                    "Arm one of the three seals and use it here. The slate shows that "
                    "seal's predicted pattern, not the cloth.",
                )
            else:
                game.dialogue.push(
                    "narrator",
                    "A folding table. Wax, thread, and a slate meant for predictions. Search it.",
                )
            return True
        return False

    def search(self, game, hotspot):
        kind = self._kind(hotspot)
        if kind == "tapestry":
            self._open_cloth(game)
            return True
        if kind == "satchel":
            self._find_hem(game)
            return True
        if kind == "table":
            self._search_table(game)
            return True
        return False

    def _open_cloth(self, game):
        if self.progress.revealed:
            self.mode = "ledger"
            self.focus_seal = None
            game.dialogue.push("narrator", "The ledger is written on the cloth.")
            return
        self._show_opening(game)

    def _show_opening(self, game):
        self.progress.examined = True
        self.progress.add_fragment("opening")
        bits = []
        for tid in self.case.opening_ids:
            thread = self.case.thread(tid)
            state = self.case.translate(self.case.observed[tid])
            bits.append(f"{thread.gene}, the {thread.name}, marked {thread.mark}: {STATE_WORD[state]}.")
        game.dialogue.push(
            "narrator",
            "The scorched cloth still holds three threads. " + " ".join(bits) +
            " Two of the three seals predict this same opening. The third does not. "
            "Search the satchel for whatever else survived. Use each seal on the "
            "alchemist's table to read its prediction. Then tell Maren which seal you trust.",
        )

    def _find_hem(self, game):
        if not self.progress.examined:
            game.dialogue.push(
                "narrator",
                "A scrap is sewn into the lining. It will mean more once you have read the tapestry.",
            )
            return
        if "hem" in self.progress.fragments:
            game.dialogue.push("narrator", "The satchel is empty. You already have the hem.")
            return
        self.progress.add_fragment("hem")
        bits = []
        for tid in self.case.hem_ids:
            thread = self.case.thread(tid)
            state = self.case.translate(self.case.observed[tid])
            bits.append(f"{thread.gene}, the {thread.name}, marked {thread.mark}: {STATE_WORD[state]}.")
        wax = self.case.catalog_wax or "pale"
        game.dialogue.push(
            "narrator",
            "The lining is another scrap of the same cloth. " + " ".join(bits) +
            f" A {wax} wax thumbprint is burned into the hem. It is a catalog mark, not a dye.",
        )
        game.director.remember(
            "Kael found a second tapestry scrap in the satchel. Use only the visible "
            "tapestry facts. Do not name which seal was pressed.")

    def _search_table(self, game):
        if self.progress.seals_taken:
            game.dialogue.push(
                "narrator",
                "The seals are already in your pack. Arm one and use it on the table.",
            )
            return
        game.dialogue.push(
            "narrator",
            "Three seals lie on the slate: red wax, gray wax, and green wax. "
            "Arm one and use it here. The table shows what that seal was predicted "
            "to do to the same threads. A prediction can disagree with the cloth.",
        )
        for cand in self.case.candidates:
            game._grant_item(
                cand.id, cand.item_name, f"{cand.wax.capitalize()} wax seal." if cand.wax else "Wax seal.")
        self.progress.seals_taken = True

    def use_item(self, game, item, hotspot):
        kind = self._kind(hotspot)
        cand = self.case.by_item(item.item_id)
        if kind in ("tapestry", "satchel") and cand is not None:
            game.dialogue.push(
                "narrator",
                "The seal is read on the alchemist's table. The cloth is the measurement.",
            )
            return True
        if kind != "table":
            return False
        if cand is None:
            game.dialogue.push("narrator", "The table only reads the three wax seals.")
            return True
        if not self.progress.examined:
            game.dialogue.push(
                "narrator",
                "Read the tapestry first. A prediction with no cloth is just a guess.",
            )
            return True
        self.progress.add_seen(cand.id)
        self.focus_seal = cand.id
        self.mode = "comparison"
        game.item_grace.cancel()
        game.dialogue.push(
            "narrator",
            f"The table sets the {cand.seal_name} beside the threads you have found. "
            f"Its prediction is the {cand.treatment_label}.",
        )
        from .events import ItemUsed
        game._emit(ItemUsed(
            item.item_id, item.name, hotspot.id or hotspot.kind, hotspot.kind, game.stage.current))
        return True

    def use_on_npc(self, game, item, who):
        if who != "princess":
            return False
        cand = self.case.by_item(item.item_id)
        if cand is None:
            return False
        if not self.progress.examined:
            game.dialogue.push("narrator", "Read the tapestry before you name a seal.")
            return True
        self.commit(game, cand.id, cand.seal_name)
        return True

    def offer(self, game):
        """Accusation choices, once the cloth has been read and the story is not mid-line."""
        if not self.progress.examined or self.progress.accusation or self.progress.revealed:
            return False
        if game.choices.open:
            return False
        game.dialogue.push("princess", "The cloth, then. Which seal did they press?")
        options = [c.seal_name for c in self.case.candidates]
        ids = [f"tapestry_accuse_{c.id}" for c in self.case.candidates]
        game.choices.set("Which seal was pressed into the cloth?", options, ids=ids)
        game.dialogue_node = "tapestry_accusation"
        return True

    def handle_choice(self, game, event):
        choice_id = str(getattr(event, "choice_id", "") or "")
        prefix = "tapestry_accuse_"
        if not choice_id.startswith(prefix):
            return False
        seal_id = choice_id[len(prefix):]
        self.commit(game, seal_id, str(getattr(event, "text", "") or seal_id))
        return True

    def commit(self, game, seal_id, text):
        if seal_id not in self.case.predicted:
            game.dialogue.push("narrator", "That is not one of the three seals.")
            return
        if self.progress.accusation is not None:
            first = self.case.candidate(self.progress.accusation["seal_id"])
            game.dialogue.push(
                "princess",
                f"You already named the {first.seal_name}. I kept the first answer. "
                "The ledger is on the tapestry.",
            )
            self.progress.revealed = True
            return
        self.progress.accusation = {"seal_id": seal_id, "text": str(text or "")}
        self.progress.revealed = True
        self.mode = None
        for paragraph in self.reveal_paragraphs():
            game.dialogue.push("narrator", paragraph)
        game.dialogue.push(
            "princess",
            "The road is still the road. Examine the tapestry if you want the ledger.",
        )
        game.director.remember(
            "Kael accused a seal in the tapestry chapter. The engine has shown the "
            "reveal. Speak only from the visible tapestry facts, which now include "
            "the result. Do not invent a different culprit.")

    def reveal_paragraphs(self):
        accused_id = self.progress.accusation["seal_id"]
        accused = self.case.candidate(accused_id)
        answer = self.case.candidate(self.case.answer_id)
        if accused_id == self.case.answer_id:
            verdict = (
                f"You name the {accused.seal_name}. The measurement's treatment "
                f"label agrees: {answer.treatment_label}."
            )
        else:
            verdict = (
                f"You name the {accused.seal_name}. The measurement's treatment "
                f"label is {answer.treatment_label}, the {answer.seal_name}."
            )
        supported = []
        weakened = []
        for thread in self.case.threads:
            observed = self.case.translate(self.case.observed[thread.id])
            predicted = self.case.translate(accused.predicted[thread.id])
            phrase = (
                f"{thread.gene} ({thread.name}) is {observed} on the cloth and "
                f"{predicted} under the {accused.seal_name}"
            )
            if observed == predicted:
                supported.append(phrase)
            else:
                weakened.append(phrase)
        evidence = "What supported your choice: " + (
            "; ".join(supported) if supported else "no thread direction") + "."
        if weakened:
            evidence += " What weakened it: " + "; ".join(weakened) + "."
        else:
            evidence += " No thread direction weakened it."
        found_note = ""
        missing = [name for name in ("opening", "hem") if name not in self.progress.fragments]
        if missing:
            found_note = " You had not found every scrap before you accused."

        mark_seal = self.case.wax_seal(self.case.catalog_wax) if self.case.catalog_wax else None
        if mark_seal is None:
            mark_line = "This cloth has no wax catalog mark. The treatment label is the answer."
        elif "hem" in self.progress.fragments:
            mark_line = (
                f"The hem's {self.case.catalog_wax} wax thumbprint matches the "
                f"{mark_seal.seal_name}. That mark supports the {mark_seal.seal_name} "
                "and weakens the other two."
            )
        else:
            mark_line = (
                f"You had not searched the satchel. Its hem holds a {self.case.catalog_wax} "
                f"wax thumbprint, the catalog mark that matches the {mark_seal.seal_name}."
            )

        diffs = self.case.disagreements(self.case.answer_id)
        if diffs:
            bits = [
                f"{d.gene} was measured {d.observed} while the {answer.seal_name} "
                f"predicted {d.predicted}"
                for d in diffs
            ]
            disagree = (
                "The disagreement stands and was not rewritten to match the cloth: "
                + "; ".join(bits) + "."
            )
        else:
            disagree = (
                f"On these threads, the {answer.seal_name} prediction agrees with the cloth."
            )

        traps = [
            cand.seal_name for cand in self.case.candidates
            if cand.id != self.case.answer_id and not self.case.disagreements(cand.id)
        ]
        if traps:
            trap_line = (
                f"{' and '.join(traps)} matches every measured thread and is still "
                "not the label. A closer prediction is not the treatment that was measured."
            )
        else:
            trap_line = "No other seal matches every measured thread."
        closing = (
            f"{trap_line} {self.case.player_status_line()} The story goes on either way."
        )
        return [verdict, evidence + found_note, f"{mark_line} {disagree}", closing]

    def comparison_rows(self, seal_id):
        """Rows the comparison view draws. Cloth cells stay blank until found."""
        cand = self.case.candidate(seal_id)
        found = set()
        if "opening" in self.progress.fragments:
            found.update(self.case.opening_ids)
        if "hem" in self.progress.fragments:
            found.update(self.case.hem_ids)
        rows = []
        for thread in self.case.threads:
            predicted = self.case.translate(cand.predicted[thread.id])
            if thread.id in found:
                observed = self.case.translate(self.case.observed[thread.id])
                cloth = STATE_WORD[observed]
            else:
                observed = None
                cloth = "? not found"
            rows.append({
                "gene": thread.gene,
                "name": thread.name,
                "mark": thread.mark,
                "cloth": cloth,
                "cloth_state": observed,
                "seal": STATE_WORD[predicted],
                "seal_state": predicted,
                "differs": observed is not None and observed != predicted,
            })
        return rows

    def visible_brief(self):
        """Facts the Director and the console may see. No hidden answer before the reveal."""
        lines = [
            "TAPESTRY (optional chapter; visible facts only).",
            "Do not name the seal that was pressed. The engine reveals that after "
            "Kael accuses. Narrate only what is listed here.",
        ]
        if self.case.illustrative:
            lines.append(
                "Case file: illustrative tutorial. Not CellGemma output. "
                "Not an experimental measurement.")
        else:
            lines.append("Case file: verified CellGemma predictions and matching measurements.")
        if not self.progress.examined:
            lines.append("Kael has not examined the scorched tapestry.")
            return self._guard(lines)
        lines.append("Opening threads on the cloth: " + self._phrase(self.case.opening_ids))
        lines.append("Kael was told that two seals match this opening and one does not.")
        if "hem" in self.progress.fragments:
            lines.append("Hem threads: " + self._phrase(self.case.hem_ids))
            if self.case.catalog_wax:
                lines.append(
                    f"Hem catalog mark: a {self.case.catalog_wax} wax thumbprint. "
                    "Do not say which seal that matches.")
        else:
            lines.append("The satchel's second scrap has not been found.")
        if self.progress.seen_seals:
            for seal_id in self.progress.seen_seals:
                cand = self.case.candidate(seal_id)
                bits = []
                for thread in self.case.threads:
                    state = self.case.translate(cand.predicted[thread.id])
                    bits.append(f"{thread.gene} {state}")
                lines.append(
                    f"Kael has inspected the {cand.seal_name} prediction "
                    f"(the table calls this candidate the {cand.treatment_label}): "
                    + ", ".join(bits) + ".")
                diffs = [
                    d for d in self.case.disagreements(seal_id)
                    if d.thread_id in self._found_ids()
                ]
                for diff in diffs:
                    lines.append(
                        f"On the threads Kael has found, {cand.seal_name} disagrees "
                        f"with the cloth at {diff.gene}: prediction {diff.predicted}, "
                        f"cloth {diff.observed}.")
        else:
            lines.append("No seal has been read on the table yet.")
        if self.progress.revealed and self.progress.accusation:
            answer = self.case.candidate(self.case.answer_id)
            accused = self.case.candidate(self.progress.accusation["seal_id"])
            lines.append(
                "Reveal already shown. "
                f"First accusation: {accused.seal_name}. "
                f"Measured treatment label: {answer.treatment_label} ({answer.seal_name}).")
        elif self.progress.accusation:
            accused = self.case.candidate(self.progress.accusation["seal_id"])
            lines.append(f"Kael accused the {accused.seal_name}. The reveal has not been shown.")
        else:
            lines.append("No accusation yet.")
        if self.mode == "ledger" and self.progress.revealed:
            lines.append("Kael is reading the tapestry ledger.")
        return self._guard(lines)

    def _found_ids(self):
        found = []
        if "opening" in self.progress.fragments:
            found.extend(self.case.opening_ids)
        if "hem" in self.progress.fragments:
            found.extend(self.case.hem_ids)
        return found

    def _phrase(self, thread_ids):
        bits = []
        for tid in thread_ids:
            thread = self.case.thread(tid)
            state = self.case.translate(self.case.observed[tid])
            bits.append(f"{thread.gene} {thread.name} {state}")
        return ", ".join(bits)

    def _guard(self, lines):
        text = "\n".join(lines)
        if self.case.hidden_note and self.case.hidden_note in text:
            raise RuntimeError("tapestry visible facts included the hidden answer note")
        if not self.progress.revealed and "Measured treatment label" in text:
            raise RuntimeError("tapestry visible facts named the measured label before the reveal")
        return text

    def fact_addendum(self):
        return (
            "Tapestry chapter is engine-owned. Do not name which seal was used "
            "unless the snapshot says the reveal was already shown."
        )

    def close_view(self):
        self.mode = None

    def draw(self, surf, fonts):
        if self.mode == "comparison" and self.focus_seal:
            self._draw_comparison(surf, fonts)
        elif self.mode == "ledger":
            self._draw_ledger(surf, fonts)

    def _panel(self, surf, height):
        panel = pygame.Surface((312, height))
        panel.fill((14, 12, 24))
        pygame.draw.rect(panel, (216, 168, 50), panel.get_rect(), 1)
        return panel

    def _chip(self, panel, fonts, x, y, state):
        color = STATE_COLOR[state]
        pygame.draw.rect(panel, color, (x, y + 1, 8, 8))
        panel.blit(fonts.text(STATE_WORD[state], STATE_TEXT[state]), (x + 10, y))

    def _draw_comparison(self, surf, fonts):
        cand = self.case.candidate(self.focus_seal)
        panel = self._panel(surf, 148)
        panel.blit(fonts.text("SCORCHED TAPESTRY", (216, 168, 50)), (6, 3))
        panel.blit(fonts.text(
            f"cloth vs {cand.seal_name} — {cand.treatment_label}", (220, 214, 190)), (6, 13))
        self._chip(panel, fonts, 6, 24, "brighter")
        self._chip(panel, fonts, 108, 24, "dimmer")
        self._chip(panel, fonts, 200, 24, "unchanged")
        banner = "ILLUSTRATIVE — not CellGemma, not a lab sheet" if self.case.illustrative \
            else "VERIFIED — CellGemma prediction and the measurement"
        panel.blit(fonts.text(banner, (180, 150, 120)), (6, 36))
        panel.blit(fonts.text("THREAD", (140, 148, 170)), (6, 47))
        panel.blit(fonts.text("CLOTH", (140, 148, 170)), (52, 47))
        panel.blit(fonts.text(cand.seal_name.split()[-1].upper(), (140, 148, 170)), (168, 47))
        rows = self.comparison_rows(cand.id)
        y = 60
        for row in rows:
            panel.blit(fonts.text(row["gene"], (230, 226, 210)), (6, y))
            if row["cloth_state"]:
                self._chip(panel, fonts, 52, y, row["cloth_state"])
            else:
                panel.blit(fonts.text(row["cloth"], UNKNOWN_TEXT), (52, y))
            self._chip(panel, fonts, 168, y, row["seal_state"])
            if row["differs"]:
                panel.blit(fonts.text("differs", (230, 120, 90)), (258, y))
            y += 13
        foot = "E or click closes"
        if self.case.catalog_wax and "hem" in self.progress.fragments:
            foot = f"hem: {self.case.catalog_wax} wax mark    E or click closes"
        panel.blit(fonts.text(foot, (160, 156, 140)), (6, 134))
        surf.blit(panel, (4, 4))

    def _draw_ledger(self, surf, fonts):
        panel = self._panel(surf, 148)
        title = "LEDGER — illustrative tutorial" if self.case.illustrative else "LEDGER — verified case"
        panel.blit(fonts.text(title, (216, 168, 50)), (6, 2))
        lines = [(
            (200, 196, 170),
            f"Rule: > {self.case.threshold:g} brighter, < -{self.case.threshold:g} dimmer, else unchanged",
        ), (
            (180, 186, 200),
            "Each thread is one gene. Each seal is one treatment.",
        )]
        for thread in self.case.threads:
            lines.append(((220, 216, 200), f"{thread.gene}  {thread.name}  ({thread.mark})"))
        for cand in self.case.candidates:
            tag = "  — measured label" if cand.id == self.case.answer_id else ""
            color = (236, 196, 120) if tag else (210, 210, 200)
            lines.append((color, f"{cand.seal_name} = {cand.treatment_label}{tag}"))
        diffs = self.case.disagreements(self.case.answer_id)
        if diffs:
            diff = diffs[0]
            lines.append((
                (230, 140, 110),
                f"Kept: {diff.gene} predicted {diff.predicted}, cloth {diff.observed}",
            ))
        if self.progress.accusation:
            accused = self.case.candidate(self.progress.accusation["seal_id"])
            lines.append(((200, 210, 180), f"First accusation: {accused.seal_name}"))
        if self.case.illustrative:
            lines.append((
                (180, 150, 120),
                "Replace predicted, measured, hidden label, provenance.",
            ))
        else:
            lines.append((
                (140, 180, 140),
                "Verified CellGemma output and the matching measurement.",
            ))
        y = 13
        for color, text in lines:
            panel.blit(fonts.text(text, color), (6, y))
            y += 9
        panel.blit(fonts.text("E or click closes", (160, 156, 140)), (6, 136))
        surf.blit(panel, (4, 4))
