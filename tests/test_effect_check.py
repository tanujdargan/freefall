"""A task is done when the screen shows it, not when the planner says so; and
a task about the page on screen never opens something else.

The offline checker cannot see the screen, so with it the planner's own model
takes the second look (brain/effect.py). No model, network or OS input here."""

import asyncio
import json

import pytest

from freefall.brain.effect import EffectChecker, already_in_front, asked_to_open, read_verdict
from freefall.providers.base import ProviderError
from freefall.providers.fake import FakeProvider
from freefall.server.session import UNVERIFIED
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
    monkeypatch, turns, checker, text="switch to the second tab", mode="background", decider="local", approve=(True,)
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
