"""The Scorched Tapestry. Headless, no CellGemma, no live model.

The shipped case is an illustrative tutorial. One scrap of tracing wax lifts
one of two damaged patches. Accusing a keeper brings that keeper in.
"""
import json
import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

from agent.storyforge import FALLBACK_STORIES
from game.engine import Game
from game.tapestry import CASE_PATH, WAX_ID, CaseError, TapestryChapter, load_case


class _Quiet:
    def __init__(self):
        self.calls = []
        self.last_error = None
        self.last_diag = {}
        self.preferred = "quiet"
        self._model = "quiet"

    def chat(self, messages, **kwargs):
        self.calls.append(messages)
        self.last_diag = {"model": "quiet", "raw": "[]", "latency_ms": 1, "error": None}
        return "[]"

    def available(self):
        return False

    def resolve_model(self):
        return None

    def startup_error(self):
        return None


def _boot():
    game = Game()
    quiet = _Quiet()
    game.client = quiet
    game.director.client = quiet
    game.start_story(FALLBACK_STORIES[0])
    game.mouse = (0, 170)
    return game


def _stop(game):
    game.director.stop()
    pygame.display.quit()


def _spot(game, kind):
    for spot in game.stage.room.hotspots:
        if spot.kind == kind:
            return spot
    raise AssertionError(kind)


def _arrive(game, hotspot):
    game.handle_click(("hotspot", hotspot))
    for _ in range(400):
        if game.pending is None and not game.player.moving:
            return
        game.update_play(0.05, False, False)
    raise AssertionError(f"never reached {hotspot.kind}")


def _quiet_foes(game):
    for lst in game.foes.values():
        for foe in lst:
            foe.dead = True


def _talk(game, who="princess"):
    game.handle_click(("npc", who))
    for _ in range(400):
        if game.pending is None and not game.player.moving:
            return
        game.update_play(0.05, False, False)
    raise AssertionError(who)


def _pick(game, needle):
    assert game.choices.open, game.choices.options
    idx = next(i for i, text in enumerate(game.choices.options) if needle in text)
    game.mouse = game.choices.rects()[idx].center
    game.update_play(0.05, True, False)
    assert not game.choices.open


def _lines(game):
    blob = []
    if game.dialogue.current:
        blob.append(game.dialogue.current[1])
    blob.extend(item[1] for item in game.dialogue.queue)
    return " ".join(blob)


def _director_view(game):
    game.update_snapshot([])
    memory = []
    if game.director.agent:
        memory = list(game.director.agent.memory.events)
    return "\n".join([game.snapshot_text, game.fact_text, *memory])


def _read_clear_and_casebook(game):
    game.handle_examine(("hotspot", _spot(game, "tapestry")))
    _arrive(game, _spot(game, "casebook"))
    game.tapestry.close_view()


def test_shipped_case_is_illustrative_and_the_patches_differ():
    case = load_case()
    assert case.illustrative
    assert case.provenance["not_cellgemma_output"] is True
    assert case.provenance["not_experimental_measurement"] is True
    assert case.hidden_answer["treatment_id"] == "seal_of_ash"
    assert case.answer_id == "seal_of_ash"
    assert "hidden_answer" not in case.predicted
    assert case.predicted["seal_of_ash"]["cxcr4"] == -0.4
    assert case.observed["cxcr4"] == 0.7
    assert [d.thread_id for d in case.disagreements("seal_of_ash")] == ["cxcr4"]
    assert case.disagreements("seal_of_cinder") == []

    opening = case.opening_ids
    matching = [c.seal_name for c in case.candidates if case.matches(c.id, opening)]
    assert matching == ["Seal of Cinder", "Seal of Ash"]
    assert not case.matches("seal_of_gall", opening)

    by_role = {p.role: p for p in case.patches}
    assert by_role["separates"].threads == ["cxcr4"]
    assert by_role["overlaps"].threads == ["myc"]
    assert case.catalog_fragment == "march"
    assert case.wax_seal("gray").keeper_name == "Illa"
    keepers = [c.keeper_name for c in case.candidates]
    assert keepers == ["Hest", "Illa", "Pell"]
    assert "not CellGemma output" in case.player_status_line()
    assert "CXCR4 forecasts split" in case.forecast_split_line()
    assert "MYC forecasts agree" in case.forecast_split_line()

    chapter = TapestryChapter(case)
    chapter.progress.examined = True
    chapter.progress.add_fragment("clear")
    chapter.progress.add_fragment("march")
    chapter.progress.chosen_patch = "march"
    chapter.progress.accusation = {"seal_id": "seal_of_cinder", "text": "Question Hest"}
    spoken = " ".join(line for _, line in chapter.encounter_lines())
    assert case.hidden_note not in spoken
    assert "Hest" in spoken
    assert "ash draught" in spoken
    assert "CXCR4" in spoken
    assert "not rewritten" in spoken
    assert "illustrative" in spoken.lower()

    chapter.progress.accusation = {"seal_id": "seal_of_ash", "text": "Question Illa"}
    correct = " ".join(line for _, line in chapter.encounter_lines())
    assert "Illa" in correct
    assert "I entered" in correct
    assert "label agrees" in correct
    assert case.hidden_note not in correct


def test_the_same_loader_accepts_a_verified_file_and_rejects_a_false_claim(tmp_path):
    raw = json.loads(open(CASE_PATH, encoding="utf-8").read())
    raw["data_status"] = "verified"
    raw["provenance"]["status"] = "verified"
    raw["provenance"]["not_cellgemma_output"] = False
    raw["provenance"]["not_experimental_measurement"] = False
    raw["provenance"]["summary"] = "Schema drill only. These numbers are still not a real CellGemma run."
    path = tmp_path / "verified_shape.json"
    path.write_text(json.dumps(raw), encoding="utf-8")
    loaded = load_case(path)
    assert loaded.data_status == "verified"
    assert loaded.answer_id == "seal_of_ash"
    assert loaded.patches[0].role == "separates"
    assert "verified case" in loaded.player_status_line()

    raw["provenance"]["not_cellgemma_output"] = True
    bad = tmp_path / "false_claim.json"
    bad.write_text(json.dumps(raw), encoding="utf-8")
    try:
        load_case(bad)
    except CaseError as exc:
        assert "not_cellgemma_output" in str(exc)
    else:
        raise AssertionError("verified file with the illustrative flag should fail")

    raw = json.loads(open(CASE_PATH, encoding="utf-8").read())
    raw["candidates"][1]["predicted"]["cxcr4"] = 0.7
    erased = tmp_path / "erased.json"
    erased.write_text(json.dumps(raw), encoding="utf-8")
    try:
        load_case(erased)
    except CaseError as exc:
        assert "disagreement" in str(exc).lower() or "separates" in str(exc).lower()
    else:
        raise AssertionError("rewriting the disagreement to match should fail")


def test_visible_facts_omit_the_keeper_until_the_reveal():
    chapter = TapestryChapter()
    note = chapter.case.hidden_note
    assert note not in chapter.visible_brief()
    assert "Measured treatment label" not in chapter.visible_brief()
    chapter.progress.examined = True
    chapter.progress.add_fragment("clear")
    chapter.progress.casebook_read = True
    for cand in chapter.case.candidates:
        chapter.progress.add_seen(cand.id)
    brief = chapter.visible_brief()
    assert "GPNMB" in brief and "brighter" in brief
    assert "CXCR4 forecasts split" in brief
    assert "gray wax" not in brief
    assert "Measured treatment label" not in brief
    assert note not in brief
    assert "Do not name which keeper entered" in brief
    chapter.progress.add_fragment("march")
    chapter.progress.chosen_patch = "march"
    traced = chapter.visible_brief()
    assert "gray wax" in traced
    assert "CXCR4" in traced and "brighter" in traced
    assert "Measured treatment label" not in traced
    assert note not in traced
    chapter.progress.accusation = {"seal_id": "seal_of_cinder", "text": "Question Hest"}
    chapter.progress.revealed = True
    shown = chapter.visible_brief()
    assert "Measured treatment label: ash draught" in shown
    assert "First accusation: Hest" in shown
    assert note not in shown


def test_casebook_before_wax_and_either_patch_is_one_use():
    game = _boot()
    try:
        assert _spot(game, "march_patch").label == "march scar"
        assert _spot(game, "flame_patch").label == "flame scar"
        _read_clear_and_casebook(game)
        assert game.tapestry.progress.fragments == ["clear"]
        assert game.tapestry.progress.casebook_read
        assert game.tapestry.progress.chosen_patch is None
        assert game.player.has_item(WAX_ID)
        rows = {row["gene"]: row for row in game.tapestry.casebook_rows()}
        assert rows["GPNMB"]["cloth_state"] == "brighter"
        assert rows["CXCR4"]["cloth_state"] is None
        assert rows["MYC"]["cloth_state"] is None
        assert rows["CXCR4"]["forecasts"]["seal_of_cinder"] == "brighter"
        assert rows["CXCR4"]["forecasts"]["seal_of_ash"] == "dimmer"
        assert rows["MYC"]["forecasts"]["seal_of_cinder"] == rows["MYC"]["forecasts"]["seal_of_ash"]
        assert game.tapestry.case.hidden_note not in _director_view(game)
        assert "Measured treatment label" not in _director_view(game)

        game.save_game()
        game.tapestry.progress.fragments.clear()
        game.tapestry.progress.chosen_patch = "flame"
        assert game.load_game() is True
        assert game.tapestry.progress.fragments == ["clear"]
        assert game.tapestry.progress.chosen_patch is None
        assert game.tapestry.progress.casebook_read
        assert game.player.has_item(WAX_ID)
        assert "gray wax" not in _director_view(game)

        game.selected_item = next(
            i for i, item in enumerate(game.player.inventory) if item.item_id == WAX_ID)
        game.execute(("hotspot", _spot(game, "march_patch")))
        assert game.tapestry.progress.chosen_patch == "march"
        assert "march" in game.tapestry.progress.fragments
        assert "flame" not in game.tapestry.progress.fragments
        assert not game.player.has_item(WAX_ID)
        assert "gray wax" in _lines(game).lower()
        assert rows_after(game)["CXCR4"]["cloth_state"] == "brighter"
        assert rows_after(game)["MYC"]["cloth_state"] is None
        assert "Measured treatment label" not in _director_view(game)

        game.tapestry.close_view()
        from game.actors import Item
        game.player.inventory.append(Item("Tracing Wax", "forged", WAX_ID))
        game.selected_item = len(game.player.inventory) - 1
        game.execute(("hotspot", _spot(game, "flame_patch")))
        assert "flame" not in game.tapestry.progress.fragments
        assert game.tapestry.progress.chosen_patch == "march"
        assert "already spent" in _lines(game).lower()
    finally:
        _stop(game)


def rows_after(game):
    return {row["gene"]: row for row in game.tapestry.casebook_rows()}


def test_the_weaker_patch_does_not_split_the_keepers():
    game = _boot()
    try:
        _read_clear_and_casebook(game)
        game.dialogue.queue.clear()
        game.dialogue.current = None
        game.selected_item = 0
        game.execute(("hotspot", _spot(game, "flame_patch")))
        assert game.tapestry.progress.chosen_patch == "flame"
        assert "flame" in game.tapestry.progress.fragments
        assert "march" not in game.tapestry.progress.fragments
        assert not game.player.has_item(WAX_ID)
        assert "does not split" in _lines(game).lower()
        assert "gray wax" not in _lines(game).lower()
        assert rows_after(game)["MYC"]["cloth_state"] == "dimmer"
        assert rows_after(game)["CXCR4"]["cloth_state"] is None
        game.selected_item = None
        game.execute(("hotspot", _spot(game, "march_patch")))
        assert "march" not in game.tapestry.progress.fragments
        assert "spent" in _lines(game).lower()
    finally:
        _stop(game)


def test_wrong_keeper_is_faced_and_the_first_accusation_is_kept():
    game = _boot()
    try:
        _read_clear_and_casebook(game)
        game.selected_item = 0
        game.execute(("hotspot", _spot(game, "march_patch")))
        game.tapestry.close_view()
        _talk(game)
        _quiet_foes(game)
        assert game.choices.open
        _pick(game, game.choices.options[0][:12])
        assert "ash_hire" in game.world.reached_dialogue
        assert game.beat >= 1
        _quiet_foes(game)
        _talk(game)
        assert any("Hest" in opt for opt in game.choices.options)
        _pick(game, "Hest")
        assert game.tapestry.progress.accusation["seal_id"] == "seal_of_cinder"
        spoken = _lines(game)
        assert "Hest" in spoken
        assert "Illa" in spoken
        assert "not rewritten" in spoken.lower() or "slate was wrong" in spoken.lower() or "measured brighter" in spoken.lower() or "measured brighter" in spoken
        assert "illustrative" in spoken.lower()
        assert game.tapestry.case.hidden_note not in spoken
        assert "Measured treatment label: ash draught" in _director_view(game)
        assert game.tapestry.case.hidden_note not in _director_view(game)
        game.tapestry.commit(game, "seal_of_gall", "Question Pell")
        assert game.tapestry.progress.accusation["seal_id"] == "seal_of_cinder"
        game.save_game()
        assert game.load_game() is True
        assert game.tapestry.progress.chosen_patch == "march"
        assert game.tapestry.progress.fragments == ["clear", "march"]
        assert game.tapestry.progress.accusation["seal_id"] == "seal_of_cinder"
        assert not game.player.has_item(WAX_ID)
        assert "ash_hire" in game.world.reached_dialogue
        assert game.state == "play"
    finally:
        _stop(game)


def test_the_right_keeper_answers_and_the_story_continues():
    game = _boot()
    try:
        _read_clear_and_casebook(game)
        game.selected_item = 0
        game.execute(("hotspot", _spot(game, "march_patch")))
        game.tapestry.close_view()
        _talk(game)
        _quiet_foes(game)
        _pick(game, game.choices.options[0][:8])
        _quiet_foes(game)
        _talk(game)
        _pick(game, "Illa")
        assert game.tapestry.progress.accusation["seal_id"] == "seal_of_ash"
        spoken = _lines(game)
        assert "I entered" in spoken
        assert "label agrees" in spoken
        assert "CXCR4" in spoken
        assert "not rewritten" in spoken
        assert game.tapestry.case.hidden_note not in spoken
        assert game.beat >= 1
        assert "ash_hire" in game.world.reached_dialogue
        assert game.state == "play"
        game.tapestry.mode = "ledger"
        game.director.status = "idle"
        game.mouse = (318, 176)
        game.draw_play(game.screen)
    finally:
        _stop(game)


def test_casebook_draws_symbols_words_and_colors():
    game = _boot()
    try:
        _read_clear_and_casebook(game)
        game.selected_item = 0
        game.execute(("hotspot", _spot(game, "march_patch")))
        game.dialogue.queue.clear()
        game.dialogue.current = None
        game.director.status = "idle"
        game.selected_item = None
        game.hover_label = ""
        game.mouse = (318, 176)
        game.tapestry.mode = "comparison"
        game.draw_play(game.screen)
        colors = set()
        for x in range(4, 316):
            for y in range(4, 150):
                pixel = game.screen.get_at((x, y))
                colors.add((pixel.r, pixel.g, pixel.b))
        assert (228, 170, 48) in colors
        assert (72, 132, 214) in colors
        assert (168, 168, 160) in colors
    finally:
        _stop(game)
