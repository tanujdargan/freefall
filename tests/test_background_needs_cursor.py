"""Background on a page that takes none of its clicks (a plain clickable div).

Recorded live: the model clicked the same card again and again, between
presses that did nothing either, until the time limit. A target that did
nothing twice is not sent a third time, and when the model has no other way
the task ends by saying the page needs Cursor mode, never as done. How many
turns or how long a task takes does not matter, only repeats of what did
nothing.
"""

import asyncio

import pytest

from freefall.brain.loop import NEEDS_CURSOR
from freefall.decide.fake import FakeDecider
from freefall.server.session import failure_message
from freefall.types import Frame
from brain_host import as_brain_host
from test_background_recovery import planner
from test_server import client

REFUSED = {"ok": False, "error": "background_click"}
DECLINED = {"ok": False, "error": "denied: declined"}
UNSURE = {"ok": True, "observed": {"unverified": "true"}}
CARD, NEAR, TEXT = "click 40 40", "click 46 43", "click 90 80"


def play(monkeypatch, turns, answers, moves=(), mode="background"):
    """Run `turns`; a line answers as in `answers` (else ok) and one in `moves` changes the screen."""
    as_brain_host(monkeypatch, "macos")
    seen, lines = [], []
    planner(monkeypatch, turns, seen)
    monkeypatch.setattr("freefall.server.session.get_decider", lambda *_: FakeDecider({"risk": 0, "step_done": 0.95}))

    async def run():
        async with client(mode, platform="macos", drive_consent=True) as (_, s):

            async def request(key, kind, timeout, *, cmds):
                line = cmds[0]["line"]
                lines.append(line)
                f = s.ring.newest()
                s.ring.push(
                    Frame(f.jpeg, f.width, f.height, s.clock.now(), changed=line in moves, display=f.display, meta={})
                )
                return answers.get(line, {"ok": True})

            s.cfg.provider = "openrouter:test/planner"
            s.cfg.app_response_timeout_s = 0.01
            s.cfg.max_turns = 12
            monkeypatch.setattr(s, "request", request)
            brain = s.brain(planning=True)
            brain.cfg.early_done_threshold = None  # only the model's own done ends a run here
            return await brain.run("Open the Harbor photo")

    return asyncio.run(run()), lines, seen


def needs_cursor(result):
    return result.status == "stuck" and failure_message(result) == "Stopped: this page needs Cursor mode"


@pytest.mark.parametrize("answer", [REFUSED, UNSURE], ids=["refused", "unverified"])
def test_a_target_that_did_nothing_twice_is_not_tried_again(monkeypatch, answer):
    # Another line in between, or a few pixels to the side, does not start the count again.
    turns = [[CARD], ["press down"], [NEAR], [CARD]]
    result, lines, seen = play(monkeypatch, turns, {CARD: answer, NEAR: answer})
    assert lines == [CARD, "press down", NEAR]
    assert needs_cursor(result)
    assert "did nothing twice" in seen[3][1] and "needs Cursor mode" in seen[3][1]


def test_the_recorded_run_ends_instead_of_looping(monkeypatch):
    turns = [[CARD], [TEXT], [CARD], [TEXT, "press up", "press down"]] * 5
    result, lines, _ = play(monkeypatch, turns, {CARD: REFUSED, TEXT: UNSURE})
    assert needs_cursor(result)
    assert lines.count(CARD) == 2 and lines.count(TEXT) <= 2


@pytest.mark.parametrize("last", ['done "Opened the Harbor photo"', 'say "I could not open it"'])
def test_giving_up_is_never_reported_as_done(monkeypatch, last):
    # The verifier would pass it (step_done 0.95): the known refusal wins.
    result, _, _ = play(monkeypatch, [[CARD], [CARD], [last]], {CARD: REFUSED})
    assert needs_cursor(result)


def test_another_way_that_works_finishes_the_task(monkeypatch):
    turns = [[CARD], [CARD], ["press tab"], [TEXT], ['done "Opened it"']]
    result, lines, _ = play(monkeypatch, turns, {CARD: REFUSED}, moves=(TEXT,))
    assert result.status == "done" and lines[:4] == [CARD, CARD, "press tab", TEXT]


def test_a_long_task_that_keeps_moving_is_never_stopped(monkeypatch):
    # The same button pressed over and over (a wizard's Next), unconfirmed but visibly working.
    turns = [[TEXT], ["press down"]] * 5 + [['done "Reached the end"']]
    result, lines, _ = play(monkeypatch, turns, {TEXT: UNSURE}, moves=(TEXT, "press down"))
    assert result.status == "done" and lines.count(TEXT) == 5


def test_cursor_mode_is_unchanged(monkeypatch):
    result, lines, _ = play(monkeypatch, [[CARD]], {CARD: REFUSED}, mode="drive")
    assert result.status == "stopped" and lines == [CARD]
    assert NEEDS_CURSOR not in failure_message(result)


def test_a_declined_approval_is_not_blamed_on_the_page(monkeypatch):
    result, lines, _ = play(monkeypatch, [[CARD], [CARD], ["press down"]], {CARD: REFUSED, "press down": DECLINED})
    assert result.status == "stopped" and NEEDS_CURSOR not in failure_message(result)


def test_a_page_that_refuses_every_click_ends_even_when_keys_move_the_focus(monkeypatch):
    # Recorded live: cards that take no click, then keys on unrelated controls.
    # Each key changed the screen, which used to count as another way that worked.
    cards = ["click 20 20", "click 100 20", "click 20 90"]
    turns = [[cards[0]], ["press shift+tab", "press down"], [cards[1]], ["press shift+tab"], [cards[2]], [TEXT]]
    keys = ("press shift+tab", "press down")
    result, lines, _ = play(monkeypatch, turns, dict.fromkeys(cards, REFUSED), moves=keys)
    assert needs_cursor(result) and TEXT not in lines


def test_refused_clicks_between_ones_that_work_do_not_add_up(monkeypatch):
    cards = ["click 20 20", "click 100 20", "click 20 90"]
    turns = [[cards[0]], [TEXT], [cards[1]], [TEXT, "press down"], [cards[2]], [TEXT], ['done "Opened it"']]
    result, _, _ = play(monkeypatch, turns, dict.fromkeys(cards, REFUSED), moves=(TEXT,))
    assert result.status == "done"


def test_moving_the_focus_is_not_another_way_that_works(monkeypatch):
    turns = [[CARD], [CARD], ["press tab"], ['done "Opened it"']]
    result, _, _ = play(monkeypatch, turns, {CARD: REFUSED}, moves=("press tab",))
    assert needs_cursor(result)


def test_return_never_follows_an_unseen_tab_on_a_page_that_refused_a_click(monkeypatch):
    # The recorded order: two refusals, then Tab and Return in one turn, onto the page's send button.
    turns = [[CARD], [TEXT], ["press shift+tab", "press return", 'done "Opened it"'], ["press down"], [NEAR]]
    result, lines, seen = play(
        monkeypatch, turns, dict.fromkeys((CARD, TEXT, NEAR), REFUSED), moves=("press shift+tab", "press down")
    )
    assert "press return" not in lines and needs_cursor(result)
    assert "you have not seen where" in seen[3][1]


def test_tab_and_space_in_one_turn_still_run_where_clicks_work(monkeypatch):
    turns = [[TEXT], ["press tab", "press space"], ['done "Ticked it"']]
    asked = play(monkeypatch, turns, {"press space": DECLINED}, moves=(TEXT, "press tab"))
    assert "you have not seen where" not in str(asked[2])
