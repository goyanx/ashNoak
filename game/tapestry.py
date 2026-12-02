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
    keeper_id: str
    keeper_name: str
    keeper_title: str
    predicted: dict


@dataclass
class Patch:
    id: str
    name: str
    label: str
    threads: list
    role: str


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
        if not isinstance(fragments, dict):
            raise CaseError("observation.fragments must be its own object")
        clear_ids = fragments.get("clear") or fragments.get("opening")
        if not clear_ids:
            raise CaseError("observation.fragments.clear (or opening) is required")
        self.fragments = {}
        for name, ids in fragments.items():
            if not isinstance(ids, list) or not ids:
                raise CaseError(f"fragment {name} must list thread ids")
            cleaned = [str(i) for i in ids]
            unknown = [i for i in cleaned if i not in self.thread_ids]
            if unknown:
                raise CaseError(f"fragment {name} names unknown threads: {unknown}")
            self.fragments[str(name)] = cleaned
        self.opening_ids = [str(i) for i in clear_ids]
        self.clear_id = "clear" if "clear" in self.fragments else "opening"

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
            keeper = entry.get("keeper") or {}
            if keeper and not isinstance(keeper, dict):
                raise CaseError(f"{entry.get('id')} keeper must be an object")
            candidates.append(Candidate(
                id=str(entry["id"]),
                seal_name=str(entry.get("seal_name") or entry["id"]),
                item_name=str(entry.get("item_name") or entry.get("seal_name") or entry["id"]),
                treatment_label=str(entry.get("treatment_label") or entry["id"]),
                wax=str(entry.get("wax") or ""),
                keeper_id=str(keeper.get("id") or ""),
                keeper_name=str(keeper.get("name") or ""),
                keeper_title=str(keeper.get("title") or ""),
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

        self.patches = self._read_patches(observation, candidates)
        plausible = [c for c in candidates if self.matches(c.id, self.opening_ids)]
        if len(plausible) < 2:
            raise CaseError("the clear impression must leave at least two seals plausible")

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

    def _read_patches(self, observation, candidates):
        raw_patches = observation.get("patches")
        if not isinstance(raw_patches, list) or len(raw_patches) != 2:
            raise CaseError("observation.patches must list the two damaged impressions")
        patches = []
        for entry in raw_patches:
            if not isinstance(entry, dict) or not entry.get("id"):
                raise CaseError("each patch needs an id")
            threads = [str(i) for i in (entry.get("threads") or [])]
            if not threads:
                raise CaseError(f"patch {entry.get('id')} needs threads")
            unknown = [i for i in threads if i not in self.thread_ids]
            if unknown:
                raise CaseError(f"patch {entry.get('id')} names unknown threads: {unknown}")
            role = str(entry.get("role") or "")
            if role not in ("separates", "overlaps"):
                raise CaseError(f"patch {entry.get('id')} role must be separates or overlaps")
            splits = self._forecasts_split(threads, candidates)
            if role == "separates" and not splits:
                raise CaseError(
                    f"patch {entry.get('id')} is marked separates, but the plausible "
                    "forecasts do not split there")
            if role == "overlaps" and splits:
                raise CaseError(
                    f"patch {entry.get('id')} is marked overlaps, but the plausible "
                    "forecasts split there")
            patches.append(Patch(
                id=str(entry["id"]),
                name=str(entry.get("name") or entry["id"]),
                label=str(entry.get("label") or entry.get("name") or entry["id"]),
                threads=threads,
                role=role,
            ))
        if len({p.id for p in patches}) != 2:
            raise CaseError("the two patches need different ids")
        if self.catalog_fragment and self.catalog_fragment not in (
                self.clear_id, *[p.id for p in patches]):
            raise CaseError("catalog_mark.fragment must be the clear impression or a patch")
        return patches

    def _forecasts_split(self, thread_ids, candidates):
        """True when seals that match the clear impression forecast different directions."""
        plausible = [c for c in candidates if self.matches(c.id, self.opening_ids)]
        signatures = set()
        for cand in plausible:
            signatures.add(tuple(self.translate(cand.predicted[tid]) for tid in thread_ids))
        return len(signatures) > 1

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

    def forecast_split_line(self):
        """What the casebook itself shows: which scars the forecasts split."""
        parts = []
        for patch in self.patches:
            gene = self.thread(patch.threads[0]).gene
            if patch.role == "separates":
                parts.append(f"{gene} forecasts split")
            else:
                parts.append(f"{gene} forecasts agree")
        return ". ".join(parts) + "."

    def patch(self, patch_id):
        for patch in self.patches:
            if patch.id == patch_id:
                return patch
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
        self.casebook_read = False
        self.wax_taken = False
        self.chosen_patch = None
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
            "casebook_read": bool(self.casebook_read),
            "wax_taken": bool(self.wax_taken),
            "chosen_patch": self.chosen_patch,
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
        self.casebook_read = bool(data.get("casebook_read"))
        self.wax_taken = bool(data.get("wax_taken"))
        chosen = data.get("chosen_patch")
        self.chosen_patch = str(chosen) if chosen else None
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


WAX_ID = "tracing_wax"
WAX_NAME = "Tracing Wax"


def _cloth_image():
    surf = pygame.Surface((22, 44), pygame.SRCALPHA)
    surf.fill((96, 30, 26))
    pygame.draw.rect(surf, (128, 100, 64), (0, 0, 22, 3))
    pygame.draw.rect(surf, STATE_COLOR["brighter"], (3, 8, 16, 2))
    pygame.draw.rect(surf, STATE_COLOR["dimmer"], (3, 12, 16, 2))
    pygame.draw.rect(surf, STATE_COLOR["unchanged"], (3, 16, 16, 2))
    pygame.draw.rect(surf, (24, 14, 12), (3, 26, 7, 8))
    pygame.draw.rect(surf, (40, 18, 12), (12, 28, 7, 8))
    return surf


def _patch_image(color):
    surf = pygame.Surface((14, 12), pygame.SRCALPHA)
    surf.fill((48, 22, 18))
    pygame.draw.rect(surf, color, (3, 4, 8, 3))
    pygame.draw.rect(surf, (20, 12, 10), (2, 8, 10, 2))
    return surf


def _casebook_image():
    surf = pygame.Surface((28, 18), pygame.SRCALPHA)
    pygame.draw.rect(surf, (92, 48, 36), (2, 2, 24, 14))
    pygame.draw.rect(surf, (140, 96, 58), (4, 4, 20, 10))
    pygame.draw.rect(surf, (180, 48, 40), (6, 6, 3, 3))
    pygame.draw.rect(surf, (160, 160, 154), (12, 6, 3, 3))
    pygame.draw.rect(surf, (64, 140, 72), (18, 6, 3, 3))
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
        specs = [
            ("tapestry", "scorched tapestry", _cloth_image(), 126, 200),
        ]
        colors = ((90, 70, 48), (120, 56, 32))
        feet = (146, 148)
        prefer = (236, 262)
        for patch, color, foot, x in zip(self.case.patches, colors, feet, prefer):
            specs.append((f"{patch.id}_patch", patch.label, _patch_image(color), foot, x))
        specs.append(("casebook", "keeper casebook", _casebook_image(), 150, 300))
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
                "The archive door is scored. A tapestry beside it took a seal in the night. "
                "Maren needs the keeper named. The casebook and two scorched patches are here.",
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
        return hotspot.kind if hotspot.kind in (
            "tapestry", "march_patch", "flame_patch", "casebook") else ""

    def _patch_for(self, kind):
        if not kind or not str(kind).endswith("_patch"):
            return None
        return self.case.patch(str(kind)[: -len("_patch")])

    def examine(self, game, hotspot):
        kind = self._kind(hotspot)
        patch = self._patch_for(kind)
        if kind == "tapestry":
            self._open_cloth(game)
            game.director.remember(
                "Kael examined the tapestry by the archive door. Use only the visible "
                "tapestry facts. Do not name which keeper entered.")
            return True
        if patch is not None:
            self._examine_patch(game, patch)
            return True
        if kind == "casebook":
            if self.progress.casebook_read:
                game.dialogue.push(
                    "narrator",
                    "The casebook is open on the forecasts. Arm the tracing wax and "
                    "press it into one damaged patch. There is only enough for one.",
                )
            else:
                game.dialogue.push(
                    "narrator",
                    "A keeper's casebook. Three seals, three forecasts. Search it.",
                )
            return True
        return False

    def search(self, game, hotspot):
        kind = self._kind(hotspot)
        patch = self._patch_for(kind)
        if kind == "tapestry":
            self._open_cloth(game)
            return True
        if patch is not None:
            self._examine_patch(game, patch)
            return True
        if kind == "casebook":
            self._open_casebook(game)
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
        self.progress.add_fragment(self.case.clear_id)
        bits = []
        for tid in self.case.opening_ids:
            thread = self.case.thread(tid)
            state = self.case.translate(self.case.observed[tid])
            bits.append(f"{thread.gene}, the {thread.name}: {STATE_WORD[state]}.")
        scars = " and ".join(p.label for p in self.case.patches)
        game.dialogue.push(
            "narrator",
            "One impression on the tapestry is still clear. " + " ".join(bits) +
            " Two of the three keepers' forecasts match it. The third does not. "
            f"The {scars} are scorched flat. The casebook holds the forecasts, and "
            "only enough tracing wax for one scar. Maren needs the keeper you would question.",
        )

    def _examine_patch(self, game, patch):
        if patch.id in self.progress.fragments:
            self._describe_observation(game, patch)
            return
        if self.progress.chosen_patch:
            other = self.case.patch(self.progress.chosen_patch)
            name = other.label if other else "the other scar"
            game.dialogue.push(
                "narrator",
                f"The tracing wax is spent on the {name}. This scar stays flat.",
            )
            return
        game.dialogue.push(
            "narrator",
            f"The {patch.label} is scorched flat. Arm the tracing wax and press it here "
            "if this is the scar you want. There is only enough wax for one.",
        )

    def _open_casebook(self, game):
        self._mark_casebook_read()
        if not self.progress.wax_taken:
            game._grant_item(
                WAX_ID, WAX_NAME, "One scrap. Lifts a single damaged impression.")
            self.progress.wax_taken = True
        keepers = ", ".join(
            f"{c.keeper_name} {c.keeper_title} ({c.wax} wax, {c.seal_name})"
            for c in self.case.candidates if c.keeper_name)
        game.dialogue.push(
            "narrator",
            "The casebook forecasts what each keeper's seal would do to the same threads. "
            + (keepers + ". " if keepers else "")
            + "A forecast can disagree with the cloth. "
            + ("The wax is already spent. " if self.progress.chosen_patch
               else "Read them before you spend the wax. ")
            + self.case.forecast_split_line(),
        )
        self.mode = "comparison"
        game.director.remember(
            "Kael opened the keeper casebook. Use only the visible tapestry facts. "
            "Do not name which keeper entered the archive.")

    def _mark_casebook_read(self):
        self.progress.casebook_read = True
        for cand in self.case.candidates:
            self.progress.add_seen(cand.id)

    def use_item(self, game, item, hotspot):
        kind = self._kind(hotspot)
        if item.item_id != WAX_ID and item.name != WAX_NAME:
            if kind in ("tapestry", "casebook") or self._patch_for(kind):
                game.dialogue.push(
                    "narrator",
                    "That does not lift an impression. The tracing wax does, and only once.",
                )
                return True
            return False
        game.item_grace.cancel()
        patch = self._patch_for(kind)
        if patch is None:
            where = "a damaged patch" if kind != "tapestry" else "a scorched patch, not the clear impression"
            game.dialogue.push(
                "narrator",
                f"The wax lifts {where}. The casebook is only the forecasts.",
            )
            return True
        if not self.progress.examined:
            game.dialogue.push(
                "narrator",
                "Read the clear impression before you spend the wax.",
            )
            return True
        if self.progress.chosen_patch:
            chosen = self.case.patch(self.progress.chosen_patch)
            game.dialogue.push(
                "narrator",
                f"The scrap is already spent on the {chosen.label if chosen else 'other scar'}.",
            )
            return True
        self._lift_patch(game, item, hotspot, patch)
        return True

    def _lift_patch(self, game, item, hotspot, patch):
        from .events import ItemTaken, ItemUsed
        if game.player.remove_item(item.item_id):
            game.bus.emit(ItemTaken(item.item_id, item.name))
        self.progress.chosen_patch = patch.id
        self.progress.add_fragment(patch.id)
        self.mode = "comparison"
        self._describe_observation(game, patch)
        game.director.remember(
            f"Kael spent the tracing wax on the {patch.label}. Use only the visible "
            "tapestry facts. Do not name which keeper entered the archive.")
        game._emit(ItemUsed(
            item.item_id, item.name, hotspot.id or hotspot.kind, hotspot.kind, game.stage.current))

    def _describe_observation(self, game, patch):
        bits = []
        for tid in patch.threads:
            thread = self.case.thread(tid)
            state = self.case.translate(self.case.observed[tid])
            bits.append(f"{thread.gene}, the {thread.name}: {STATE_WORD[state]}.")
        line = f"The {patch.label} lifts. " + " ".join(bits)
        if self.case.catalog_fragment == patch.id and self.case.catalog_wax:
            line += (
                f" A {self.case.catalog_wax} wax thumbprint sits in the scar. "
                "It is a keeper's catalog mark, not a dye."
            )
        if patch.role == "separates":
            line += " The casebook forecasts do not agree on this thread."
        else:
            line += " The two plausible forecasts already agreed here. This scar does not split them."
        game.dialogue.push("narrator", line)

    def use_on_npc(self, game, item, who):
        if who != "princess" or item.item_id != WAX_ID:
            return False
        game.dialogue.push(
            "princess",
            "The wax lifts a scar. It does not name a keeper. Tell me who we question.",
        )
        return True

    def offer(self, game):
        """Accusation choices, once the cloth has been read and the story is not mid-line."""
        if not self.progress.examined or self.progress.accusation or self.progress.revealed:
            return False
        if game.choices.open:
            return False
        game.dialogue.push(
            "princess",
            "Someone pressed a keeper's seal into the archive door last night. "
            "The tapestry beside it watched. Which keeper do we question?",
        )
        options = []
        ids = []
        for cand in self.case.candidates:
            who = cand.keeper_name or cand.seal_name
            title = f" {cand.keeper_title}" if cand.keeper_title else ""
            options.append(f"Question {who}{title}.")
            ids.append(f"tapestry_accuse_{cand.id}")
        game.choices.set("Which keeper do we question?", options, ids=ids)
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
        for speaker, line in self.encounter_lines():
            game.dialogue.push(speaker, line)
        game.director.remember(
            "Kael accused a keeper. The engine has shown that keeper and the reveal. "
            "Speak only from the visible tapestry facts, which now include the result. "
            "Do not invent a different culprit.")

    def encounter_lines(self):
        """The keeper answers, and the evidence comes out in that meeting."""
        accused = self.case.candidate(self.progress.accusation["seal_id"])
        answer = self.case.candidate(self.case.answer_id)
        who = accused.keeper_name or accused.seal_name
        title = accused.keeper_title or "keeper"
        lines = [(
            "narrator",
            f"Maren sends for {who} {title}. The {accused.seal_name} is theirs, "
            f"{accused.wax} wax, and the casebook calls their forecast the {accused.treatment_label}.",
        )]
        lines.append((accused.keeper_id or "narrator", self._keeper_voice(accused, answer)))
        for paragraph in self.reveal_paragraphs():
            lines.append(("narrator", paragraph))
        if accused.id == answer.id:
            closing = (
                f"Then we question {who}. The archive can spare the other two. "
                "The ledger is on the tapestry if you want the plain account."
            )
        else:
            real = answer.keeper_name or answer.seal_name
            closing = (
                f"{who} is not the seal on the door. The measurement names "
                f"{real} {answer.keeper_title}. The road is still open. "
                "The ledger is on the tapestry."
            )
        lines.append(("princess", closing))
        return lines

    def _keeper_voice(self, accused, answer):
        seen_split = any(
            p.role == "separates" and p.id in self.progress.fragments for p in self.case.patches)
        seen_overlap = any(
            p.role == "overlaps" and p.id in self.progress.fragments for p in self.case.patches)
        mark_seen = (
            self.case.catalog_fragment in self.progress.fragments and self.case.catalog_wax)
        if accused.keeper_id == "hest":
            line = "My red wax never touched that door. I keep the burnt ledgers, not the night watch."
            if seen_split:
                line += " " + self._split_fact() + " That is the cloth arguing with a forecast, not a confession from me."
            if seen_overlap and not seen_split:
                line += " You spent the wax on the flame scar. Cinder and ash both dim that thread. It names neither of us."
            if mark_seen:
                line += " And the thumbprint in that scar is gray. Mine is red."
            return line
        if accused.keeper_id == "illa":
            line = "I entered. The archive does not lock against its own keeper, and last night I did not ask."
            if seen_split:
                line += " " + self._split_fact() + " The slate was wrong where it disagrees. I was not."
            elif seen_overlap:
                line += (
                    " You lifted the flame scar. That thread dims for me and for Hest. "
                    "It was never going to split us."
                )
            if mark_seen:
                line += " The gray thumbprint is mine."
            return line
        line = (
            "Green wax. Gall cabinets. The clear impression is brighter where my seal is dim, "
            "and dim where mine is bright. I was in my own room."
        )
        if seen_split:
            line += " " + self._split_fact()
        return line

    def _split_fact(self):
        patch = next((p for p in self.case.patches if p.role == "separates"), None)
        if patch is None:
            return ""
        tid = patch.threads[0]
        gene = self.case.thread(tid).gene
        observed = self.case.translate(self.case.observed[tid])
        bits = []
        for cand in self.case.candidates:
            who = cand.keeper_name or cand.seal_name
            predicted = self.case.translate(cand.predicted[tid])
            bits.append(f"{who} forecast {predicted}")
        return f"The {gene} thread measured {observed}. " + ", ".join(bits) + "."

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
        missed = [p.label for p in self.case.patches if p.id not in self.progress.fragments]
        found_note = ""
        if missed:
            found_note = " You left the " + " and ".join(missed) + " unlifted."
        if self.progress.chosen_patch:
            chosen = self.case.patch(self.progress.chosen_patch)
            if chosen and chosen.role == "overlaps":
                found_note += " The wax went to a scar the plausible forecasts already shared."
            elif chosen and chosen.role == "separates":
                found_note += " The wax went to the scar where those forecasts split."

        mark_seal = self.case.wax_seal(self.case.catalog_wax) if self.case.catalog_wax else None
        if mark_seal is None:
            mark_line = "This cloth has no wax catalog mark. The treatment label is the answer."
        elif self.case.catalog_fragment in self.progress.fragments:
            who = mark_seal.keeper_name or mark_seal.seal_name
            mark_line = (
                f"The {self.case.catalog_wax} wax thumbprint matches {who}'s "
                f"{mark_seal.seal_name}. That mark supports {who} and weakens the other keepers."
            )
        else:
            who = mark_seal.keeper_name or mark_seal.seal_name
            mark_line = (
                f"You did not lift the scar that holds a {self.case.catalog_wax} wax "
                f"thumbprint. That mark matches {who}'s seal."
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

    def _found_thread_ids(self):
        found = []
        if self.case.clear_id in self.progress.fragments or "opening" in self.progress.fragments:
            found.extend(self.case.opening_ids)
        for patch in self.case.patches:
            if patch.id in self.progress.fragments:
                found.extend(patch.threads)
        return found

    def casebook_rows(self):
        """Forecasts for every seal. Cloth cells stay blank until that thread is visible."""
        found = set(self._found_thread_ids())
        rows = []
        for thread in self.case.threads:
            forecasts = {
                cand.id: self.case.translate(cand.predicted[thread.id])
                for cand in self.case.candidates
            }
            if thread.id in found:
                cloth_state = self.case.translate(self.case.observed[thread.id])
                cloth = STATE_WORD[cloth_state]
            else:
                cloth_state = None
                cloth = "?"
            rows.append({
                "gene": thread.gene,
                "thread_id": thread.id,
                "cloth": cloth,
                "cloth_state": cloth_state,
                "forecasts": forecasts,
            })
        return rows

    def comparison_rows(self, seal_id):
        """One seal beside the cloth. Kept so a single forecast can still be read."""
        rows = []
        for row in self.casebook_rows():
            predicted = row["forecasts"][seal_id]
            rows.append({
                "gene": row["gene"],
                "cloth": row["cloth"] if row["cloth_state"] else "? not found",
                "cloth_state": row["cloth_state"],
                "seal": STATE_WORD[predicted],
                "seal_state": predicted,
                "differs": row["cloth_state"] is not None and row["cloth_state"] != predicted,
            })
        return rows

    def visible_brief(self):
        """Facts the Director and the console may see. No hidden answer before the reveal."""
        lines = [
            "TAPESTRY (optional chapter; visible facts only).",
            "Maren needs a keeper questioned about the archive door. "
            "Do not name which keeper entered. The engine reveals that after Kael accuses. "
            "Narrate only what is listed here.",
        ]
        if self.case.illustrative:
            lines.append(
                "Case file: illustrative tutorial. Not CellGemma output. "
                "Not an experimental measurement.")
        else:
            lines.append("Case file: verified CellGemma predictions and matching measurements.")
        if not self.progress.examined:
            lines.append("Kael has not read the clear impression on the tapestry.")
            return self._guard(lines)
        lines.append("Clear impression: " + self._phrase(self.case.opening_ids))
        lines.append("Kael was told that two forecasts match this impression and one does not.")
        if self.progress.chosen_patch:
            chosen = self.case.patch(self.progress.chosen_patch)
            lines.append(
                f"Tracing wax spent on the {chosen.label if chosen else self.progress.chosen_patch}.")
        else:
            lines.append("Tracing wax not yet spent. Both damaged patches are still unread.")
        for patch in self.case.patches:
            if patch.id in self.progress.fragments:
                lines.append(f"Observed {patch.label}: " + self._phrase(patch.threads))
            else:
                lines.append(f"{patch.label} not yet lifted.")
        if (self.case.catalog_wax and self.case.catalog_fragment
                and self.case.catalog_fragment in self.progress.fragments):
            lines.append(
                f"Catalog mark on that scar: a {self.case.catalog_wax} wax thumbprint. "
                "Do not say which keeper it matches.")
        if self.progress.casebook_read:
            lines.append("Casebook forecasts already shown. " + self.case.forecast_split_line())
            for seal_id in self.progress.seen_seals:
                cand = self.case.candidate(seal_id)
                bits = []
                for thread in self.case.threads:
                    state = self.case.translate(cand.predicted[thread.id])
                    bits.append(f"{thread.gene} {state}")
                who = cand.keeper_name or cand.seal_name
                lines.append(
                    f"Forecast for {who} ({cand.seal_name}, {cand.treatment_label}): "
                    + ", ".join(bits) + ".")
                for diff in self.case.disagreements(seal_id):
                    if diff.thread_id in self._found_thread_ids():
                        lines.append(
                            f"On a thread Kael has seen, {cand.seal_name} disagrees with "
                            f"the cloth at {diff.gene}: forecast {diff.predicted}, "
                            f"cloth {diff.observed}.")
        else:
            lines.append("The casebook has not been opened.")
        if self.progress.revealed and self.progress.accusation:
            answer = self.case.candidate(self.case.answer_id)
            accused = self.case.candidate(self.progress.accusation["seal_id"])
            lines.append(
                "Reveal already shown. "
                f"First accusation: {accused.keeper_name or accused.seal_name}. "
                f"Measured treatment label: {answer.treatment_label} ({answer.seal_name}).")
        elif self.progress.accusation:
            accused = self.case.candidate(self.progress.accusation["seal_id"])
            lines.append(f"Kael accused {accused.keeper_name or accused.seal_name}. The reveal has not been shown.")
        else:
            lines.append("No accusation yet.")
        if self.mode == "ledger" and self.progress.revealed:
            lines.append("Kael is reading the tapestry ledger.")
        return self._guard(lines)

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
        if self.mode == "comparison":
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

    def _mark(self, panel, fonts, x, y, state):
        """A color swatch and a one-character symbol. The legend carries the word."""
        color = STATE_COLOR[state]
        mark = {"brighter": "^", "dimmer": "v", "unchanged": "="}[state]
        pygame.draw.rect(panel, color, (x, y + 1, 7, 7))
        panel.blit(fonts.text(mark, STATE_TEXT[state]), (x + 9, y))

    def _draw_comparison(self, surf, fonts):
        panel = self._panel(surf, 148)
        panel.blit(fonts.text("CASEBOOK — keeper forecasts", (216, 168, 50)), (6, 2))
        self._chip(panel, fonts, 6, 13, "brighter")
        self._chip(panel, fonts, 108, 13, "dimmer")
        self._chip(panel, fonts, 200, 13, "unchanged")
        banner = "ILLUSTRATIVE — not CellGemma, not a lab sheet" if self.case.illustrative \
            else "VERIFIED — CellGemma prediction and the measurement"
        panel.blit(fonts.text(banner, (180, 150, 120)), (6, 26))
        headers = [("CLOTH", 64), ("CINDER", 118), ("ASH", 176), ("GALL", 228)]
        panel.blit(fonts.text("THREAD", (140, 148, 170)), (6, 38))
        for label, x in headers:
            panel.blit(fonts.text(label, (140, 148, 170)), (x, 38))
        columns = [cand.id for cand in self.case.candidates]
        col_x = {"cloth": 64}
        for cand, (_, x) in zip(self.case.candidates, headers[1:]):
            col_x[cand.id] = x
        y = 50
        for row in self.casebook_rows():
            panel.blit(fonts.text(row["gene"], (230, 226, 210)), (6, y))
            if row["cloth_state"]:
                self._mark(panel, fonts, col_x["cloth"], y, row["cloth_state"])
            else:
                panel.blit(fonts.text("?", UNKNOWN_TEXT), (col_x["cloth"], y))
            for seal_id in columns:
                self._mark(panel, fonts, col_x[seal_id], y, row["forecasts"][seal_id])
            y += 12
        panel.blit(fonts.text(self.case.forecast_split_line(), (200, 186, 160)), (6, 114))
        foot = "cloth is measured. columns are forecasts. E closes"
        if (self.case.catalog_wax and self.case.catalog_fragment
                and self.case.catalog_fragment in self.progress.fragments):
            foot = f"{self.case.catalog_wax} wax mark on the lifted scar. E closes"
        panel.blit(fonts.text(foot, (160, 156, 140)), (6, 128))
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
            "Threads are genes. Seals are keepers' forecasts.",
        )]
        genes = ", ".join(thread.gene for thread in self.case.threads)
        lines.append(((220, 216, 200), "Genes: " + genes))
        for cand in self.case.candidates:
            who = cand.keeper_name or cand.seal_name
            tag = "  — measured label" if cand.id == self.case.answer_id else ""
            color = (236, 196, 120) if tag else (210, 210, 200)
            lines.append((color, f"{who} {cand.seal_name} = {cand.treatment_label}{tag}"))
        if self.progress.chosen_patch:
            chosen = self.case.patch(self.progress.chosen_patch)
            lines.append((
                (200, 210, 180),
                f"Wax spent on {chosen.label if chosen else self.progress.chosen_patch}.",
            ))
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
