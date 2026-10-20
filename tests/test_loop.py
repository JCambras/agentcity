# Tests for the shared loop: the approval gate, the limits, and every way a
# run can end. A fake model plays the chef, following a script, so these
# are free and give the same result every time.

from harness import config
from harness.loop import run_agent


class FakeModel:
    # Hands out scripted replies in order. An exception in the script is
    # raised, as if the provider had an outage.
    def __init__(self, *replies):
        self.replies = list(replies)

    def reply(self, messages, allowed_tools, seconds_left):
        self.seconds_left = seconds_left
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def final(text, cost=0.01):
    return {"type": "final", "text": text, "cost": cost}


def call(name, cost=0.01, **arguments):
    return {"type": "tool", "cost": cost,
            "calls": [{"id": "c1", "name": name, "arguments": arguments}]}


AGENT = {"instructions": "You research.",
         "tools": {"search": {"ask_first": False}, "send_email": {"ask_first": True}}}
SENT = []
TOOLS = {"search": lambda query: f"results for {query}",
         "send_email": lambda to: SENT.append(to) or f"sent to {to}",
         "delete_everything": lambda: "deleted"}


def run(model, approve=True, tools=TOOLS, agent=AGENT, **limits):
    return run_agent("Research Acme", agent, model, tools,
                     request_approval=lambda name, arguments: approve, **limits)


def last_tool_message(ticket):
    return [m for m in ticket["messages"] if m["role"] == "tool"][-1]


# --- Finishing ---

def test_final_answer():
    ticket = run(FakeModel(final("Jane Doe runs Acme.")))
    assert ticket["status"] == "done" and ticket["text"] == "Jane Doe runs Acme."
    assert ticket["steps"] == 1


def test_tool_result_goes_back_to_the_model():
    ticket = run(FakeModel(call("search", query="acme"), final("ok")))
    assert ticket["status"] == "done"
    assert last_tool_message(ticket)["content"] == "results for acme"


def test_failing_tool_goes_back_to_the_model():
    tools = {**TOOLS, "search": lambda query: 1 / 0}
    ticket = run(FakeModel(call("search", query="x"), final("search broke")), tools=tools)
    assert ticket["status"] == "done"
    assert last_tool_message(ticket)["outcome"] == "failed"


def test_wrong_argument_name_doesnt_run_the_tool():
    ran = []
    tools = {**TOOLS, "search": lambda query: ran.append(query)}
    ticket = run(FakeModel(call("search", q="acme"), final("ok")), tools=tools)
    assert ran == []
    assert last_tool_message(ticket)["outcome"] == "failed"
    assert "unexpected keyword argument" in last_tool_message(ticket)["content"]


# --- The approval gate ---

def test_ask_first_tool_runs_when_approved():
    SENT.clear()
    ticket = run(FakeModel(call("send_email", to="jon"), final("ok")), approve=True)
    assert SENT == ["jon"]
    assert last_tool_message(ticket)["decision"] == "ask"


def test_ask_first_tool_does_not_run_when_denied():
    SENT.clear()
    ticket = run(FakeModel(call("send_email", to="jon"), final("ok, I won't")), approve=False)
    assert SENT == []
    assert last_tool_message(ticket)["outcome"] == "denied"
    assert ticket["status"] == "done"  # a refusal is information, not a shutdown


def test_unlisted_tool_is_blocked_and_the_run_stops():
    # The tool exists in the kitchen, but it isn't on this agent's badge.
    ticket = run(FakeModel(call("delete_everything"), final("never")))
    assert ticket["status"] == "stopped" and ticket["text"] == "Blocked: delete_everything."
    assert last_tool_message(ticket)["outcome"] == "blocked"


def test_tool_with_no_ask_first_setting_asks():
    # Forgetting the setting must fail safe: ask, don't allow.
    agent = {"instructions": "", "tools": {"send_email": {}}}
    ticket = run(FakeModel(call("send_email", to="jon"), final("ok")), approve=False, agent=agent)
    assert last_tool_message(ticket)["outcome"] == "denied"


# --- Limits ---

def test_step_limit():
    ticket = run(FakeModel(*[call("search", query="x")] * 3), max_steps=3)
    assert ticket["status"] == "stopped" and ticket["text"] == "Maximum steps reached."


def test_cost_limit():
    ticket = run(FakeModel(call("search", cost=2.50, query="x"), final("late")))
    assert ticket["status"] == "stopped" and ticket["text"] == "Cost budget exhausted."


def test_time_limit():
    ticket = run(FakeModel(call("search", query="x"), final("late")), max_seconds=-1)
    assert ticket["status"] == "stopped" and ticket["text"] == "Time budget exhausted."


def test_stops_before_a_call_likely_to_go_over():
    # $1.20 spent, and the last call cost $1.20, so the next one would
    # probably bring the total to $2.40. Stop now, not after.
    model = FakeModel(call("search", cost=1.20, query="x"), final("too late"))
    ticket = run(model)
    assert ticket["status"] == "stopped" and ticket["text"].startswith("Cost budget nearly exhausted")
    assert ticket["cost"] == 1.20 and model.replies  # the second call was never made


def test_failed_call_still_counts_what_it_cost():
    billed = RuntimeError("reply was cut off")
    billed.cost = 0.50
    ticket = run(FakeModel(billed))
    assert ticket["status"] == "stopped" and ticket["cost"] == 0.50


def test_model_is_told_how_much_time_is_left():
    model = FakeModel(final("ok"))
    run(model, max_seconds=100)
    assert 99 < model.seconds_left <= 100


def test_missing_cost_stops_the_run():
    no_cost = {"type": "final", "text": "free?"}
    ticket = run(FakeModel(no_cost))
    assert ticket["status"] == "stopped" and "didn't report the call's cost" in ticket["text"]


def test_limits_come_from_config():
    # 24 tool rounds then an answer fits inside the default limit of 25.
    assert config.MAX_STEPS == 25
    replies = [call("search", cost=0, query="x")] * 24 + [final("done", cost=0)]
    assert run(FakeModel(*replies))["status"] == "done"


# --- Other ways to stop ---

def test_missing_tool_is_caught_before_the_model_is_called():
    agent = {"instructions": "", "tools": {"nonexistent": {"ask_first": False}}}
    ticket = run(FakeModel(), agent=agent)
    assert ticket["status"] == "stopped" and ticket["text"].startswith("Tools not available")


def test_model_outage_stops_cleanly():
    ticket = run(FakeModel(RuntimeError("429 rate limited")))
    assert ticket["status"] == "stopped" and ticket["text"] == "Model call failed: 429 rate limited"


def test_unexpected_reply_stops_cleanly():
    ticket = run(FakeModel({"type": "poem", "cost": 0.01}))
    assert ticket["status"] == "stopped" and ticket["text"].startswith("Unexpected model response")
