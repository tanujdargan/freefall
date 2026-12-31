"""A task is done when the screen shows it, not when the planner says so; and
a task about the page on screen never opens something else.

The offline checker cannot see the screen, so with it the planner's own model
takes the second look (brain/effect.py). No model, network or OS input here."""

import asyncio
import json

import pytest

from freefall.brain.effect import EffectChecker, already_in_front, asked_to_open, read_verdict, switches_tab
from freefall.providers.base import ProviderError
from freefall.providers.fake import FakeProvider
from freefall.server.session import UNVERIFIED, WRONG_TARGET
from brain_host import as_brain_host
from test_server import ack, client, send

CLAIM = "Switched to the second tab"


class Checker(FakeProvider):
    """Answers `verdicts` in order (the last one again); an exception is raised."""

    def __init__(self, *verdicts):
        super().__init__()
        self.verdicts, self.asked = verdicts, []

    async def stream(self, messages, *, images=(), **kw):
        self.asked.append((json.loads(messages[-1].content), list(images)))
        verdict = self.verdicts[min(len(self.asked), len(self.verdicts)) - 1]
        if isinstance(verdict, Exception):
            raise verdict
        yield json.dumps({"seen": "the first tab", "verdict": verdict})


def run_task(
    monkeypatch,
    turns,
    checker,
    text="switch to the second tab",
    mode="background",
    decider="local",
    elements=(),
    truncated=False,
    approve=(True,),
):
    """The lines the client was sent, everything it was told, the planner's prompts and the session's last task.
    `approve`: the user's answers to approval questions, in order (the last one again)."""
    as_brain_host(monkeypatch, "macos")
    prompts = []

    class Planner(FakeProvider):
        async def stream(self, messages, *a, **kw):
            prompts.append(messages[-1].content)
            for line in turns[min(len(prompts), len(turns)) - 1]:
                yield line + "\n"

    monkeypatch.setattr("freefall.server.session.get_provider", lambda *_: Planner())
    monkeypatch.setattr("freefall.server.session.EffectChecker", lambda _: EffectChecker(checker))
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    lines, events, asked = [], [], 0

    async def run():
        nonlocal asked
        async with client(mode, platform="macos") as (ws, s):
            s.cfg.provider, s.cfg.decider = "openrouter:test/planner", decider
            s.cfg.app_response_timeout_s = 0.05
            if elements:
                table = dict(table="t1", frame_seq=1, frame=[128, 96], elements=[*elements], truncated=truncated)
                await send(ws, "ax.elements", **table)
                await until_true(lambda: s.elements.latest is not None)
            await send(ws, "input.text.append", text=text)
            async with asyncio.timeout(20):
                while True:
                    event = json.loads(await ws.recv())
                    events.append(event)
                    data = event.get("data", event)
                    for cmd in data.get("cmds", ()) if event["type"] == "computer.commands" else ():
                        lines.append(cmd["line"])
                        await ack(ws, cmd)
                    if event["type"] == "confirm.request":
                        await send(
                            ws,
                            "confirm.reply",
                            confirm_id=data["confirm_id"],
                            approved=approve[min(asked, len(approve) - 1)],
                        )
                        asked += 1
                    if event["type"] == "task.updated" and data.get("state") in ("done", "stopped", "asked"):
                        return data

    end = asyncio.run(run())
    return lines, events, prompts, end


async def until_true(ready):
    async with asyncio.timeout(5):
        while not ready():
            await asyncio.sleep(0.01)


def told(events, kind):
    return [e.get("data", e) for e in events if e["type"] == kind]


def test_a_claim_the_screen_contradicts_is_never_told_to_the_user(monkeypatch):
    checker = Checker("not_shown")
    turns = [[f"scroll 10 10 0 {n}0", f'say "{CLAIM}"', f'done "{CLAIM}"'] for n in (1, 2, 3, 4)]
    lines, events, prompts, end = run_task(monkeypatch, turns, checker)
    assert end["state"] == "stopped"
    assert told(events, "say") == []
    assert [(e["code"], e["message"]) for e in told(events, "error")] == [("unverified", UNVERIFIED)]
    assert CLAIM not in json.dumps(end.get("notes"))
    assert len(checker.asked) == 3 and len(prompts) == 3  # bounded
    assert "the screen does not show its result" in prompts[1] and "'the first tab'" in prompts[1]


def test_saying_it_worked_is_checked_like_done(monkeypatch):
    checker = Checker("not_shown", "shown")
    turns = [["click 10 10"], [f'say "{CLAIM}"'], ["click 20 10"], [f'say "{CLAIM}"']]
    _, events, _, end = run_task(monkeypatch, turns, checker)
    assert end["state"] != "stopped" and len(checker.asked) == 2
    assert [e["text"] for e in told(events, "say")] == [CLAIM]
    facts, images = checker.asked[0]
    assert facts["closing_message"] == CLAIM and any("click 10 10" in line for line in facts["lines_sent"])
    assert 1 <= len(images) <= 2


@pytest.mark.parametrize("verdict", ["unclear", ProviderError("down"), "nonsense"])
def test_no_evidence_is_not_success_and_nothing_is_tried_again(monkeypatch, verdict):
    lines, events, prompts, end = run_task(
        monkeypatch, [["scroll 10 10 0 50", f'say "{CLAIM}"', f'done "{CLAIM}"']], Checker(verdict)
    )
    assert end["state"] == "stopped" and len(prompts) == 1
    assert lines.count("scroll 10 10 0 50") == 1 and told(events, "say") == []
    assert [e["code"] for e in told(events, "error")] == ["unverified"]


def test_a_step_that_may_have_sent_something_is_never_followed_by_another_try(monkeypatch):
    turns = [['type "On my way\\n"', 'done "Sent"'], ["click 10 10", 'done "Sent"']]
    lines, events, prompts, end = run_task(monkeypatch, turns, Checker("not_shown"), text="tell Sam I am on my way")
    assert end["state"] == "stopped" and len(prompts) == 1 and "click 10 10" not in lines
    assert [e["code"] for e in told(events, "error")] == ["unverified"]


def test_a_question_reaches_the_user_even_when_the_check_fails(monkeypatch):
    _, events, _, end = run_task(monkeypatch, [['say "Which tab?"']], Checker(ProviderError("down")))
    assert end["state"] != "stopped" and [e["text"] for e in told(events, "say")] == ["Which tab?"]


def test_an_app_the_task_does_not_need_is_not_opened(monkeypatch):
    checker = Checker("not_needed", "shown")
    turns = [['open "Safari"', "press cmd+l"], ["click 10 10", 'done "Opened the section"']]
    lines, _, prompts, end = run_task(monkeypatch, turns, checker, text="in the list on this page, click History")
    assert end["state"] == "done"
    assert not [line for line in lines if line.startswith(("open", "press"))]
    assert 'open "Safari" was refused' in prompts[1]
    assert checker.asked[0][0]["about_to_open"] == "Safari"


def test_an_open_nobody_could_judge_is_refused_and_one_that_is_needed_runs(monkeypatch):
    turns = [['open "Mail"'], ['say "Should I open Mail?"']]
    lines, *_ = run_task(monkeypatch, turns, Checker(ProviderError("down")), text="tell Sam I am late")
    assert not [line for line in lines if line.startswith("open")]
    turns = [['open "Mail"'], ['done "Opened"']]
    lines, *_ = run_task(monkeypatch, turns, Checker("needed", "shown"), text="tell Sam I am late")
    assert [line for line in lines if line.startswith("open")] == ['open "Mail"']


def test_a_site_the_user_named_opens_without_a_question(monkeypatch):
    checker = Checker("shown")
    lines, *_ = run_task(
        monkeypatch, [['open "https://example.com"', 'done "Opened"']], checker, text="visit example.com"
    )
    assert 'open "https://example.com"' in lines and len(checker.asked) == 1  # only the ending was checked


def test_a_checker_that_sees_the_screen_keeps_judging_itself(monkeypatch):
    checker = Checker("not_shown")
    run_task(monkeypatch, [["click 10 10", 'done "ok"']], checker, decider="fake:")
    assert checker.asked == []


@pytest.mark.parametrize(
    "task, target, named",
    [
        ("Open Notes.", "Notes", True),
        ("Please open up the Notes app", "Notes", True),
        ("go to example.com", "https://www.example.com/", True),
        ("open example.com/help", "https://example.com/help", True),
        ("open example.com", "https://example.com/pay", False),
        ("Open Notes and add milk", "Notes", False),
        ("Stay in this window. Do not open Safari.", "Safari", False),
        ("Do not open Safari", "Safari", False),
        ("what does example.com on this page mean", "https://example.com", False),
        ("click Contacts on this page", "Contacts", False),
        ("write to a@example.com", "mailto:a@example.com", False),
    ],
)
def test_what_counts_as_asking_to_open(task, target, named):
    assert asked_to_open(task, target) is named


def test_the_app_in_front_is_already_open():
    assert already_in_front("Chrome", "Google Chrome") and already_in_front("notes.app", "Notes")
    assert not already_in_front("Notes", "Finder") and not already_in_front("Notes", None)


def test_only_a_known_verdict_is_read():
    assert read_verdict("effect", '```json\n{"seen": "a  b", "verdict": "shown"}\n```').seen == "a b"
    for raw in ("", "yes", "[]", '{"verdict": ["shown"]}', '{"verdict": "needed"}'):
        with pytest.raises(ValueError):
            read_verdict("effect", raw)


def test_a_reply_that_cannot_be_read_is_asked_for_once_more():
    checker = Checker("nonsense", "needed")
    ask = EffectChecker(checker).needs_open(task="t", target="Mail", front="", earlier="", now=None)
    assert asyncio.run(ask).answer == "needed"
    checker = Checker("nonsense")
    with pytest.raises(ValueError):
        asyncio.run(EffectChecker(checker).needs_open(task="t", target="Mail", front="", earlier="", now=None))
    assert len(checker.asked) == 2


TABS = [
    dict(n=1, role="AXTab", title="Lighthouse", value="1", x=0, y=0, w=40, h=10),
    dict(n=2, role="AXTab", title="Honey bee", value="0", x=40, y=0, w=40, h=10),
    dict(n=3, role="AXButton", title="Close", x=72, y=2, w=6, h=6),
    dict(n=4, role="AXStaticText", title="Honey bee", x=44, y=2, w=20, h=6),
]
ZEBRA = "switch to the zebra tab"
GONE = "There is no zebra tab."
ROUTES = ["press #2", "focus #2", "click 60 5", "click 50 5", "press cmd+2", "press ctrl+tab"]


@pytest.mark.parametrize("line", ROUTES)
def test_a_missing_tab_is_not_replaced_by_another_and_is_no_success(monkeypatch, line):
    checker = Checker("missing", "no_claim")
    turns = [[line, 'open "Safari"', 'done "Switched"'], [f'say "{GONE}"']]
    lines, events, prompts, end = run_task(monkeypatch, turns, checker, text=ZEBRA, elements=TABS)
    assert lines == [f'say "{GONE}"'] and end["state"] == "stopped"
    assert [e["text"] for e in told(events, "say")] == [GONE] and told(events, "error") == []
    facts = checker.asked[0][0]
    assert [(i["place"], i["title"], i["selected"]) for i in facts["tabs"]] == [
        (1, "Lighthouse", True),
        (2, "Honey bee", False),
    ]
    assert facts["tab"] == ("unknown" if "+" in line else facts["tabs"][1])
    assert facts["list_is_complete"] is True
    assert "could not be confirmed as the tab" in prompts[1]


@pytest.mark.parametrize("verdict", ["missing", "unclear", ProviderError("down")])
def test_nothing_else_is_touched_once_the_target_is_not_known(monkeypatch, verdict):
    # The planner ignores the refusal and reaches for other things.
    turns = [["press #2"], ["scroll 10 50 0 50"], ["click 10 60"], ["press cmd+l"], ['open "Safari"']]
    lines, events, prompts, end = run_task(monkeypatch, turns, Checker(verdict), text=ZEBRA, elements=TABS)
    assert lines == ["scroll 10 50 0 50"] and len(prompts) <= 5
    assert end["state"] == "stopped" and [e["code"] for e in told(events, "error")] == ["not_found"]
    assert "zebra" not in told(events, "error")[0]["message"].lower()


def test_looking_around_between_refusals_does_not_go_on_forever(monkeypatch):
    monkeypatch.setattr("freefall.config.DEFAULT_MAX_TURNS", 50)
    turns = [t for n in range(1, 9) for t in (["press #2"], [f"scroll 10 50 0 {n}0"])]
    _, events, prompts, _ = run_task(monkeypatch, turns, Checker("missing"), text=ZEBRA, elements=TABS)
    assert len(prompts) == 3 and [e["code"] for e in told(events, "error")] == ["not_found"]


def test_the_right_tab_is_pressed_after_a_wrong_or_missing_one(monkeypatch):
    for first in ("other", "missing"):
        turns = [["press #1"], ["press #2", 'done "Switched"']]
        lines, _, _, end = run_task(
            monkeypatch, turns, Checker(first, "intended", "shown"), text="switch to the honeybee tab", elements=TABS
        )
        assert lines[0] == "press #2" and end["state"] == "done"


def test_a_radio_button_on_a_page_is_no_tab(monkeypatch):
    # Live, a long page's radio buttons were listed and the tabs were cut.
    page = [dict(TABS[1], role="AXRadioButton", title="Small")]
    checker = Checker("shown")
    lines, *_ = run_task(monkeypatch, [["press #2", 'done "Small"']], checker, text="small text", elements=page)
    assert lines[0] == "press #2" and all("tabs" not in facts for facts, _ in checker.asked)


@pytest.mark.parametrize("listed", [TABS, TABS[2:]])
def test_a_list_that_was_cut_or_has_no_tabs_is_not_called_complete(monkeypatch, listed):
    checker = Checker("unclear", "no_claim")
    turns = [["press cmd+2"], [f'say "{GONE}"']]
    lines, _, _, end = run_task(monkeypatch, turns, checker, text=ZEBRA, elements=listed, truncated=listed is TABS)
    assert checker.asked[0][0]["list_is_complete"] is False
    assert lines == [f'say "{GONE}"'] and end["state"] == "stopped"


def test_a_tabs_close_button_is_not_a_choice_of_tab(monkeypatch):
    checker = Checker("shown")
    run_task(monkeypatch, [["click 75 5", 'done "Closed"']], checker, text="close the honey bee tab", elements=TABS)
    assert all("tabs" not in facts for facts, _ in checker.asked)


def test_using_something_else_is_a_failure_even_when_the_words_admit_it(monkeypatch):
    words = "Switched to Honey bee, Zebra was not found"
    turns = [["scroll 10 10 0 50", f'say "{words}"', f'done "{words}"']]
    _, events, prompts, end = run_task(monkeypatch, turns, Checker("wrong"), text=ZEBRA)
    assert end["state"] == "stopped" and len(prompts) == 1 and told(events, "say") == []
    assert [(e["code"], e["message"]) for e in told(events, "error")] == [("wrong_target", WRONG_TARGET)]


def test_shortcuts_that_change_tabs():
    for keys in (["cmd", "1"], ["control", "tab"], ["control", "shift", "tab"], ["cmd", "shift", "]"]):
        assert switches_tab(keys), keys
    for keys in (["tab"], ["shift", "tab"], ["1"], ["cmd", "t"], ["cmd", "shift", "4"], ["cmd", "left"]):
        assert not switches_tab(keys), keys


NOTE = "at the end of this document, type the words bring a blanket"
NOTES = [
    dict(n=1, role="AXTextArea", title="Notes", value="Pack a lunch.", x=0, y=0, w=90, h=60),
    dict(n=2, role="AXSearchField", title="Search", x=0, y=70, w=90, h=10),
]


@pytest.mark.parametrize(
    "turn",
    [['type "\\nBring a blanket."'], ["press return"], ['type #1 "Bring a blanket.\\n"'], ["focus #1", "press return"]],
)
def test_a_line_break_nobody_asked_for_is_not_typed_nor_put_to_the_user(monkeypatch, turn):
    checker = Checker("not_asked", "shown")
    turns = [turn, ['type #1 "Bring a blanket."', 'done "Typed"']]
    lines, events, prompts, end = run_task(monkeypatch, turns, checker, text=NOTE, elements=NOTES)
    ran = [line for line in lines if not line.startswith("done")]
    assert ran == [*turn[:-1], 'type #1 "Bring a blanket."'] and end["state"] == "done"
    assert told(events, "confirm.request") == [] and "does not ask for a line break" in prompts[1]
    assert checker.asked[0][0]["task"] == NOTE


@pytest.mark.parametrize("verdict", ["asked", "unclear", ProviderError("down")])
def test_a_line_break_that_may_be_wanted_still_needs_the_users_yes(monkeypatch, verdict):
    for approved in (True, False):
        lines, events, _, _ = run_task(
            monkeypatch,
            [["press return"], ['done "ok"']],
            Checker(verdict),
            text="start a new line",
            approve=(approved,),
        )
        assert len(told(events, "confirm.request")) == 1 and ("press return" in lines) is approved


def test_return_in_a_search_field_is_not_judged(monkeypatch):
    checker = Checker("shown")
    run_task(monkeypatch, [['type #2 "tents\\n"', 'done "Searched"']], checker, text="search tents", elements=NOTES)
    assert all("typed_before" not in facts for facts, _ in checker.asked)


@pytest.mark.parametrize("answer, code", [(None, "no_answer"), (False, "stopped")])
def test_a_question_that_ran_out_of_time_is_told_apart_from_a_no(monkeypatch, answer, code):
    from freefall.server.session import Session

    request = Session.request

    async def quick(self, key, kind, timeout, **data):
        return answer if kind == "confirm.request" else await request(self, key, kind, timeout, **data)

    monkeypatch.setattr(Session, "request", quick)
    lines, events, _, end = run_task(monkeypatch, [["press return"]], Checker("asked"), text="start a new line")
    assert "press return" not in lines and end["state"] == "stopped"
    assert [e["code"] for e in told(events, "error")] == [code]
