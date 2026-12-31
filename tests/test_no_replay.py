"""After a submission nobody can confirm, nothing is sent again without the
user; and a planner that keeps reaching for another app gets nowhere.

Everything is a stand-in: no model, network, app or real input."""

import pytest

from freefall.brain.loop import MAX_OPEN_CHECKS, REFUSED_TURNS_LIMIT
from freefall.providers.base import ProviderError
from test_effect_check import Checker, run_task, told

SEND = 'type "On my way\\n"'
TASK = "tell Sam I am on my way"
AGAIN = [[SEND, 'done "Sent"'], [SEND, 'done "Sent"'], ["click 10 10", 'done "Sent"']]


@pytest.mark.parametrize("verdict", ["not_shown", "unclear", ProviderError("down"), "nonsense"])
def test_an_approved_send_with_an_uncertain_effect_runs_once(monkeypatch, verdict):
    lines, events, prompts, end = run_task(monkeypatch, AGAIN, Checker(verdict), text=TASK)
    assert len(told(events, "confirm.request")) == 1
    assert [line for line in lines if not line.startswith("done")] == [SEND]
    assert len(prompts) == 1 and end["state"] == "stopped"
    assert [e["code"] for e in told(events, "error")] == ["unverified"] and told(events, "say") == []


def test_a_denied_send_reaches_no_app_and_is_not_tried_another_way(monkeypatch):
    checker = Checker("shown")  # even one that would have believed it
    lines, events, prompts, end = run_task(monkeypatch, AGAIN, checker, text=TASK, approve=(False,))
    assert len(told(events, "confirm.request")) == 1
    assert lines == [] and len(prompts) == 1
    assert all("typed_before" in facts for facts, _ in checker.asked)  # the line break was judged, no ending was
    assert end["state"] == "stopped" and [e["code"] for e in told(events, "error")] == ["stopped"]


def test_a_second_send_in_a_later_turn_asks_again_and_a_no_keeps_it_from_running(monkeypatch):
    turns = [[SEND], ["wait 10", SEND, 'done "Sent"']]  # it did not see its message go through
    lines, events, _, end = run_task(monkeypatch, turns, Checker("shown"), text=TASK, approve=(True, False))
    assert len(told(events, "confirm.request")) == 2
    assert lines.count(SEND) == 1 and end["state"] == "stopped"


def test_a_missing_tab_ends_the_task_without_opening_anything(monkeypatch):
    checker = Checker("not_needed")
    task = "switch to the zebra tab"
    lines, events, prompts, end = run_task(monkeypatch, [['open "Zebra"', "press return"]], checker, text=task)
    assert lines == [] and end["state"] == "stopped"
    assert len(prompts) == REFUSED_TURNS_LIMIT and len(checker.asked) == 1  # judged once, refused each time
    assert [e["code"] for e in told(events, "error")] == ["stuck"]


def test_trying_other_apps_for_a_missing_tab_is_bounded(monkeypatch):
    # An action between the tries, so refusals alone do not end the task.
    monkeypatch.setattr("freefall.config.DEFAULT_MAX_TURNS", 50)  # nor does the turn limit
    turns = [t for n in range(MAX_OPEN_CHECKS + 2) for t in ([f"scroll 10 10 0 {n + 1}0"], [f'open "App {n}"'])]
    checker = Checker("not_needed")
    lines, *_ = run_task(
        monkeypatch, [*turns, ['say "There is no zebra tab."']], checker, text="switch to the zebra tab"
    )
    assert not [line for line in lines if line.startswith("open")]
    assert len([facts for facts, _ in checker.asked if "about_to_open" in facts]) == MAX_OPEN_CHECKS


def test_saying_the_tab_is_missing_is_an_honest_ending(monkeypatch):
    words = "I cannot find a zebra tab."
    turns = [['open "Zebra"'], [f'say "{words}"']]
    lines, events, _, end = run_task(
        monkeypatch, turns, Checker("not_needed", "no_claim"), text="switch to the zebra tab"
    )
    assert end["state"] != "stopped" and told(events, "error") == []
    assert [e["text"] for e in told(events, "say")] == [words]
    assert not [line for line in lines if line.startswith("open")]
