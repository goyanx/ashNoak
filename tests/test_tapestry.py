"""The Scorched Tapestry. Headless, no CellGemma, no live model.

The shipped case is an illustrative tutorial. Tests also prove the same
loader accepts a verified-shaped file and refuses a file that calls
invented numbers CellGemma output.
"""
import json
import os

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")

import pygame

from agent.storyforge import FALLBACK_STORIES
from game.engine import SAVE_PATH, Game
from game.tapestry import CASE_PATH, CaseError, TapestryChapter, load_case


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


def test_shipped_case_is_illustrative_and_keeps_the_disagreement():
    case = load_case()
    assert case.illustrative
    assert case.provenance["not_cellgemma_output"] is True
    assert case.provenance["not_experimental_measurement"] is True
    assert case.provenance["records_to_replace"]
    assert case.hidden_answer["treatment_id"] == "seal_of_ash"
    assert case.answer_id == "seal_of_ash"
    assert "hidden_answer" not in case.predicted
    assert "hidden_answer" not in case.observed

    opening = case.opening_ids
    matching = [c.seal_name for c in case.candidates if case.matches(c.id, opening)]
    assert matching == ["Seal of Cinder", "Seal of Ash"]
    assert not case.matches("seal_of_gall", opening)

    assert case.predicted["seal_of_ash"]["cxcr4"] == -0.4
    assert case.observed["cxcr4"] == 0.7
    assert case.translate(-0.4) == "dimmer"
    assert case.translate(0.7) == "brighter"
    assert case.translate(0.08) == "unchanged"
    diffs = case.disagreements("seal_of_ash")
    assert [d.thread_id for d in diffs] == ["cxcr4"]
    assert case.disagreements("seal_of_cinder") == []
    assert case.wax_seal("gray").id == case.answer_id
    assert "not CellGemma output" in case.player_status_line()
    assert "experimental" in case.player_status_line()

    chapter = TapestryChapter(case)
    chapter.progress.examined = True
    chapter.progress.add_fragment("opening")
    chapter.progress.add_fragment("hem")
    chapter.progress.accusation = {"seal_id": "seal_of_cinder", "text": "Seal of Cinder"}
    reveal = " ".join(chapter.reveal_paragraphs())
    assert case.hidden_note not in reveal
    assert "Seal of Cinder" in reveal
    assert "ash draught" in reveal
    assert "CXCR4" in reveal
    assert "not rewritten" in reveal
    assert "matches every measured thread" in reveal
    assert "illustrative" in reveal.lower()

    chapter.progress.accusation = {"seal_id": "seal_of_ash", "text": "Seal of Ash"}
    correct = " ".join(chapter.reveal_paragraphs())
    assert "label agrees" in correct
    assert "not rewritten" in correct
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
    assert "verified case" in loaded.player_status_line()
    assert loaded.predicted["seal_of_ash"]["cxcr4"] == -0.4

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
        assert "disagreement" in str(exc).lower()
    else:
        raise AssertionError("rewriting the disagreement to match should fail")


def test_visible_facts_omit_the_answer_until_the_reveal():
    chapter = TapestryChapter()
    note = chapter.case.hidden_note
    assert note
    assert note not in chapter.visible_brief()
    assert "Measured treatment label" not in chapter.visible_brief()
    chapter.progress.examined = True
    chapter.progress.add_fragment("opening")
    chapter.progress.add_fragment("hem")
    chapter.progress.add_seen("seal_of_ash")
    chapter.progress.add_seen("seal_of_cinder")
    brief = chapter.visible_brief()
    assert "GPNMB" in brief and "brighter" in brief
    assert "gray wax" in brief
    assert "ash draught" in brief  # the prediction's name, after it was inspected
    assert "Measured treatment label" not in brief
    assert note not in brief
    assert "Do not name the seal" in brief
    chapter.progress.accusation = {"seal_id": "seal_of_cinder", "text": "Seal of Cinder"}
    chapter.progress.revealed = True
    shown = chapter.visible_brief()
    assert "Measured treatment label: ash draught" in shown
    assert note not in shown


def test_wrong_accusation_survives_save_and_the_story_continues():
    game = _boot()
    try:
        assert _spot(game, "tapestry").label == "scorched tapestry"
        assert game.stage.current == 0
        game.handle_examine(("hotspot", _spot(game, "tapestry")))
        assert game.tapestry.progress.examined
        assert "opening" in game.tapestry.progress.fragments
        assert "GPNMB" in _lines(game)
        assert "two of the three seals" in _lines(game).lower()

        _arrive(game, _spot(game, "satchel"))
        assert "hem" in game.tapestry.progress.fragments
        assert "gray wax" in _lines(game).lower()

        _arrive(game, _spot(game, "table"))
        assert game.tapestry.progress.seals_taken
        assert [i.item_id for i in game.player.inventory] == [
            "seal_of_cinder", "seal_of_ash", "seal_of_gall"]

        game.selected_item = 1  # Ash Seal
        _arrive(game, _spot(game, "table"))
        assert game.tapestry.mode == "comparison"
        assert game.tapestry.focus_seal == "seal_of_ash"
        rows = game.tapestry.comparison_rows("seal_of_ash")
        by_gene = {row["gene"]: row for row in rows}
        assert by_gene["GPNMB"]["cloth"] == "^ brighter"
        assert by_gene["IFNG"]["cloth"] == "v dimmer"
        assert by_gene["CD274"]["cloth"] == "= unchanged"
        assert by_gene["CXCR4"]["differs"] is True
        assert by_gene["CXCR4"]["seal"] == "v dimmer"
        assert "Measured treatment label" not in _director_view(game)
        assert game.tapestry.case.hidden_note not in _director_view(game)

        game.save_game()
        game.tapestry.progress.fragments.clear()
        game.tapestry.progress.examined = False
        game.tapestry.progress.seen_seals.clear()
        assert game.load_game() is True
        assert game.tapestry.progress.examined
        assert game.tapestry.progress.fragments == ["opening", "hem"]
        assert game.tapestry.progress.seen_seals == ["seal_of_ash"]
        assert game.tapestry.progress.accusation is None
        assert game.player.has_item("Ash Seal")
        assert "Measured treatment label" not in _director_view(game)

        game.tapestry.close_view()
        _talk(game)
        _quiet_foes(game)
        assert game.choices.open
        assert any("coin" in opt.lower() or "name" in opt.lower() for opt in game.choices.options)
        _pick(game, game.choices.options[0][:12])
        assert "ash_hire" in game.world.reached_dialogue
        assert game.beat >= 1
        _quiet_foes(game)

        _talk(game)
        assert "Seal of Cinder" in game.choices.options
        _pick(game, "Cinder")
        assert game.tapestry.progress.accusation["seal_id"] == "seal_of_cinder"
        assert game.tapestry.progress.revealed
        spoken = _lines(game).lower()
        assert "seal of cinder" in spoken
        assert "ash draught" in spoken
        assert "cxcr4" in spoken
        assert "not rewritten" in spoken
        assert "illustrative" in spoken
        assert "not cellgemma output" in spoken
        assert game.tapestry.case.hidden_note not in _lines(game)
        view = _director_view(game)
        assert "Measured treatment label: ash draught" in view
        assert game.tapestry.case.hidden_note not in view

        game.tapestry.commit(game, "seal_of_gall", "Seal of Gall")
        assert game.tapestry.progress.accusation["seal_id"] == "seal_of_cinder"

        game.tapestry.mode = "ledger"
        game.mouse = (0, 170)
        game.director.status = "idle"
        game.draw_play(game.screen)
        assert game.state == "play"
        assert game.beat >= 1

        game.save_game()
        assert game.load_game() is True
        assert game.tapestry.progress.accusation["seal_id"] == "seal_of_cinder"
        assert game.tapestry.case.hidden_note not in _lines(game)
        assert "ash_hire" in game.world.reached_dialogue
    finally:
        _stop(game)


def test_correct_accusation_explains_the_disagreement_and_play_continues():
    game = _boot()
    try:
        game.handle_examine(("hotspot", _spot(game, "tapestry")))
        _arrive(game, _spot(game, "satchel"))
        _arrive(game, _spot(game, "table"))
        game.selected_item = 1
        game.execute(("npc", "princess"))
        assert game.tapestry.progress.accusation["seal_id"] == "seal_of_ash"
        spoken = _lines(game).lower()
        assert "label agrees" in spoken
        assert "cxcr4" in spoken
        assert "not rewritten" in spoken
        assert "seal of cinder" in spoken
        assert "matches every measured thread" in spoken
        assert game.tapestry.case.hidden_note not in spoken
        assert game.beat == 0
        game.execute(("npc", "princess"))
        assert "ash_hire" in game.world.reached_dialogue
        assert game.choices.open
        assert game.state == "play"
    finally:
        _stop(game)


def test_comparison_view_draws_symbols_words_and_colors():
    game = _boot()
    try:
        game.handle_examine(("hotspot", _spot(game, "tapestry")))
        game.execute(("hotspot", _spot(game, "satchel")))
        game.tapestry.progress.add_seen("seal_of_ash")
        game.tapestry.focus_seal = "seal_of_ash"
        game.tapestry.mode = "comparison"
        game.dialogue.queue.clear()
        game.dialogue.current = None
        game.director.status = "idle"
        game.mouse = (0, 170)
        game.draw_play(game.screen)
        font = game.fonts.small
        assert font.size("^ brighter")[0] > 20
        # The seal chip for a short word must leave room for "differs".
        assert 178 + font.size("v dimmer")[0] < 258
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
