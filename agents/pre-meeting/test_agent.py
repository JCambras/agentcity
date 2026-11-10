# The one safety check for the pre-meeting agent. It is free and runs with
# `uv run pytest`. It does not run the agent: Jon's own run on a real company
# is the test of its work.

from harness.__main__ import load_agent


def test_pre_meeting_agent_may_only_ask_to_read_a_page():
    # The badge is the agent's whole authority. Adding a tool, or letting it
    # read without asking, should be a decision, not a slip.
    badge = load_agent("pre-meeting")["tools"]
    assert set(badge) == {"fetch_page"}
    assert badge["fetch_page"].get("ask_first", True) is True
