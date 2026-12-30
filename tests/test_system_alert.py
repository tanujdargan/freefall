"""A question macOS asks (screen recording, a password) is the user's to answer.

The client refuses any line that would land on it, in both modes. The task
then ends and says so, instead of planning around the alert.
"""

import pytest

from freefall.server.session import failure_message
from test_background_needs_cursor import CARD, TEXT, play


@pytest.mark.parametrize("mode", ["background", "drive"])
def test_the_task_stops_and_asks_the_user_to_answer_macos(monkeypatch, mode):
    alert = {"ok": False, "error": "system_alert"}
    result, lines, _ = play(monkeypatch, [[CARD, TEXT], [TEXT]], {CARD: alert}, mode=mode)
    assert lines == [CARD]
    assert result.status == "stopped"
    assert failure_message(result) == "Task stopped: macOS is asking you something. Answer it, then try again."
