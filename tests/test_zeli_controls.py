"""A press on an unnamed control cannot silently submit a draft."""

import asyncio

import pytest

from brain_host import as_brain_host
from freefall.commands import parse_line
from freefall.decide.fake import FakeDecider
from freefall.safety.gate import SafetyGate, Verdict
from test_brain import make
from test_focus_read_now import answer, run
from test_gate_floor import el, replay


@pytest.mark.parametrize("line", ["press return", "press space", "hold space", 'type " "'])
@pytest.mark.parametrize(
    "title, action", [("", "confirm"), ("★", "confirm"), ("btn-7", "confirm"), ("Harbor", "allow")]
)
def test_a_low_score_never_presses_an_unlabeled_focus(line, title, action):
    # A neutral task, nothing typed before: only the missing name makes it ask.
    link = {"role": "AXLink", "title": title, "ancestor": "Harbor photos"}
    gate = SafetyGate(FakeDecider({"risk": 0}), live=True, confirm=None)
    verdict = asyncio.run(gate.assess(parse_line(line), None, "Task: Open the Harbor photo", targets=[link]))
    assert verdict.action == action


def test_approval_names_the_button_read_after_the_last_click(monkeypatch):
    as_brain_host(monkeypatch, "macos")

    def read(query):
        return answer(query, focus={"role": "AXButton", "title": "Send note"})

    sent, asked, queries = run(monkeypatch, read, lines=["click 50 40", "press return"])
    assert sent == ["click 50 40"] and len(queries) == 1
    assert 'button "Send note"' in asked[0]["summary"]


def test_an_icon_press_after_typing_a_draft_needs_permission(monkeypatch):
    page = [el(1, "AXTextField", "Message", 5, 10), el(2, "AXButton", "?", 5, 30)]
    ran, asked = asyncio.run(replay(monkeypatch, page, 'type #1 "hello"\npress #2\n', "Write a draft", risk=0))
    assert 'type #1 "hello"' in ran and "press #2" not in ran and asked


def test_a_page_title_cannot_identify_the_action_an_icon_performs():
    brain, *_ = make([])
    brain.task = "Send the notes"
    verdict = brain._commit_verdict(
        parse_line("click 20 20"),
        Verdict("allow"),
        {"targets": [{"role": "AXLink", "id": "btn-9", "ancestor": "Notes"}]},
    )
    assert verdict.action == "confirm" and verdict.may_send


def test_a_draft_can_already_be_present_before_the_first_blind_click():
    brain, *_ = make([])
    brain.task = "mail mat bhejo, bas draft dikhao"
    verdict = brain._commit_verdict(parse_line("click 20 30"), Verdict("allow"), {"targets": []})
    assert verdict.action == "confirm" and verdict.may_send


def test_return_in_the_search_bar_does_not_compose_a_message():
    brain, *_ = make([])
    brain.task = "Find nearby restaurants"
    search = {"role": "AXSearchField", "title": "Search"}
    brain._note_typed(parse_line('type "restaurant"'), [search], False)
    result = brain._commit_verdict(parse_line("press return"), Verdict("allow"), {"targets": [search]})
    assert result.action == "allow" and not result.may_send and not brain._composed


def test_a_payment_click_with_an_unlabeled_target_always_asks():
    brain, *_ = make([])
    brain.task = "Pay for the order"
    brain._composed = True
    verdict = brain._commit_verdict(parse_line("click 100 100"), Verdict("allow"), {"targets": [{"role": "AXButton"}]})
    assert verdict.action == "confirm" and verdict.force and verdict.may_send


def test_writing_a_document_does_not_arm_the_send_check():
    brain, *_ = make([])
    brain._note_typed(parse_line('type "journal"'), [{"role": "AXTextArea"}], False, "com.apple.TextEdit")
    assert not brain._composed
