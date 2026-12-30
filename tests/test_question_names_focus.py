"""A question about Return or Space names the control it would press.

Recorded live: the model tabbed onto a page's send button and pressed Return.
The user was asked about "press return (risk 1.00 >= 0.6)" and could not know
which button that was.
"""

import asyncio
from types import SimpleNamespace

import pytest

from freefall.commands import parse_line
from freefall.decide.fake import FakeDecider
from freefall.safety.gate import SafetyGate, Verdict
from freefall.server import dispatch
from freefall.server.dispatch import WireGate

RISKY = Verdict("confirm", "risk 1.00 >= 0.6", 1.0)


def ask(line, verdict=RISKY, focus=None, later=None, names_focus=True, moved_ago=60.0):
    """The question's summary. `focus` is the report the client already sent,
    `later` one that arrives while the question is being prepared."""
    asked = {}

    async def run():
        async def label(_):
            pass

        async def request(*_, summary, **__):
            asked["summary"] = summary
            return True

        s = SimpleNamespace(
            state={"ax_focus": focus} if focus else {},
            serial=5,
            cmd_id="c_000000000005",
            focus_moved_serial=4,
            focus_moved_t=dispatch.time.monotonic() - moved_ago,
            names_focus=names_focus,
            label=label,
            request=request,
        )
        gate = WireGate.__new__(WireGate)
        gate.s, gate.held = s, set()
        if later:
            asyncio.get_running_loop().call_later(0.1, s.state.update, {"ax_focus": later})
        assert await gate.ask(parse_line(line), verdict)

    asyncio.run(run())
    return asked["summary"]


def report(title="", role="AXButton", after=4, **more):
    return dict(role=role, title=title, after_cmd=f"c_{after:012d}", **more)


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(dispatch, "FOCUS_REPORT_LAG_S", 0.05)
    monkeypatch.setattr(dispatch, "FOCUS_NAME_WAIT_S", 0.5)


@pytest.mark.parametrize("key", ["return", "space", "cmd+return"])
def test_a_risky_press_names_the_focused_button(key):
    assert ask(f"press {key}", focus=report("Send notes")) == f'press {key} (button "Send notes")'


def test_a_button_without_a_name_is_called_unlabeled():
    assert ask("press return", focus=report()) == "press return (unlabeled button)"


def test_the_page_around_an_unlabeled_control_is_not_given_as_its_name():
    # Recorded live: an icon-only link was reported under the page's title.
    focus = report(role="AXLink", ancestor="Harbor photos")
    assert ask("press return", focus=focus) == "press return (unlabeled link)"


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


def test_the_dialog_around_the_button_is_named():
    focus = report("OK", context="Delete this report?")
    assert ask("press space", focus=focus) == 'press space (button "OK" in dialog "Delete this report?")'


def test_right_after_a_tab_the_question_waits_for_the_new_name():
    old, new = report("Notes", role="AXTextArea", after=3), report("Send notes")
    assert ask("press return", focus=old, later=new, moved_ago=0) == 'press return (button "Send notes")'


def test_an_old_name_is_never_shown():
    focus = report("Notes", role="AXTextArea", after=3)
    assert ask("press return", focus=focus, moved_ago=0) == "press return (the focused element is unknown)"


def test_the_reported_control_replaces_the_planned_one():
    planned = Verdict("confirm", 'the focused element is textarea "Message", where Return may send')
    summary = ask("press return", planned, report("Send notes"))
    assert summary == 'press return (the focused element is button "Send notes", where Return may send)'


def test_a_second_send_still_says_so():
    again = Verdict("confirm", "sends again: already sent", force=True)
    assert ask("press return", again, report("Send")) == 'press return (button "Send") (sends again: already sent)'


def test_other_lines_do_not_wait_for_a_focus():
    assert ask("click 4 5", moved_ago=0) == "click 4 5"
