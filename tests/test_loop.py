# Tests for the loop's permissions, limits, and failure boundaries.
# Successful conversations, tool errors, and billed adapter failures are
# checked through this same loop in test_openai_adapter.py, without repeating
# them here. These scripted models make no real API calls.

import time

from harness.loop import LAST_CALL, run_agent


class FakeModel:
    # Hands out scripted replies in order. An exception in the script is
    # raised, as if the provider had an outage.
    def __init__(self, *replies):
        self.replies = list(replies)

    def reply(self, messages, allowed_tools, seconds_left):
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def final(text, cost=0.01):
    return {"type": "final", "text": text, "cost": cost}


def call(name, cost=0.01, **arguments):
    return {"type": "tool", "cost": cost,
            "calls": [{"id": "c1", "name": name, "arguments": arguments}]}


def tool(run, *argument_names):
    # A tool as the kitchen stocks it: the function, what it's for, and the
    # arguments it takes. Agents never repeat this; they only list names.
    return {"run": run, "purpose": "A test tool.",
            "parameters": {"type": "object",
                           "properties": {name: {"type": "string"} for name in argument_names}}}


AGENT = {"instructions": "You research.",
         "tools": {"search": {"ask_first": False}, "send_email": {"ask_first": True}}}
SENT = []
TOOLS = {"search": tool(lambda query: f"results for {query}", "query"),
         "send_email": tool(lambda to: SENT.append(to) or f"sent to {to}", "to"),
         "delete_everything": tool(lambda: "deleted")}


def run(model, approve=True, tools=TOOLS, agent=AGENT, **limits):
    return run_agent("Research Acme", agent, model, tools,
                     request_approval=lambda name, arguments: approve, **limits)


def last_tool_message(ticket):
    return [m for m in ticket["messages"] if m["role"] == "tool"][-1]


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
    # Three rounds allowed; the model asks for tools every time. On round 3
    # it's told it's the last call and ignores that: those tools aren't run
    # (nothing could use the results), and the run stops at the limit with
    # every call still answered in the transcript.
    ticket = run(FakeModel(*[call("search", query="x")] * 3), max_steps=3)
    assert ticket["status"] == "stopped" and ticket["text"] == "Maximum steps reached."
    notes = [m for m in ticket["messages"] if m == {"role": "user", "content": LAST_CALL}]
    assert len(notes) == 1 and ticket["messages"][-3] == notes[0]   # right before round 3's reply
    assert last_tool_message(ticket)["outcome"] == "skipped"


class ObedientModel(FakeModel):
    # Keeps asking for tools until told it's the last call, then answers.
    def reply(self, messages, allowed_tools, seconds_left):
        if messages[-1] == {"role": "user", "content": LAST_CALL}:
            return final("Here's what I have so far.", cost=0.90)
        return call("search", cost=0.90, query="x")


def test_last_call_lets_the_model_answer_before_the_budget_closes():
    # $0.90 a call on a $2 budget: round 2 is the last that fits, so the
    # model is warned then, and only then. Without the warning it would be
    # cut off with no final answer at all.
    ticket = run(ObedientModel())
    assert ticket["status"] == "done" and ticket["steps"] == 2
    assert ticket["cost"] == 1.80
    notes = [i for i, m in enumerate(ticket["messages"]) if m == {"role": "user", "content": LAST_CALL}]
    assert len(notes) == 1 and ticket["messages"][notes[0] + 1]["content"]["type"] == "final"


def test_time_limit():
    ticket = run(FakeModel(call("search", query="x"), final("late")), max_seconds=-1)
    assert ticket["status"] == "stopped" and ticket["text"] == "Time budget exhausted."


def test_waiting_for_the_owner_does_not_use_up_the_run_time():
    # The owner takes twice the whole time limit to say yes. If that wait
    # counted, the approved email would go out and the run would then die as
    # "out of time" before the agent could report on it.
    def slow_owner(name, arguments):
        time.sleep(0.3)
        return True
    ticket = run_agent("Research Acme", AGENT, FakeModel(call("send_email", to="jon"), final("sent")),
                       TOOLS, request_approval=slow_owner, max_seconds=0.15)
    assert ticket["status"] == "done" and ticket["seconds"] < 0.15


def test_slow_tool_is_cut_off_at_the_time_limit():
    # A web page that never loads must not hold the run hostage. The loop
    # stops waiting at the limit, and the transcript says the tool was left
    # running, so nobody repeats it without checking.
    stuck = {**TOOLS, "search": tool(lambda query: time.sleep(5), "query")}
    ticket = run(FakeModel(call("search", query="x"), final("never")), tools=stuck, max_seconds=0.2)
    assert ticket["status"] == "stopped"
    assert ticket["text"] == "Time budget exhausted: search was still running."
    assert ticket["seconds"] < 2  # nowhere near the tool's 5
    assert last_tool_message(ticket)["outcome"] == "timed_out"


def test_stops_before_a_call_likely_to_go_over():
    # $1.20 spent, and the last call cost $1.20, so the next one would
    # probably bring the total to $2.40. Stop now, not after.
    model = FakeModel(call("search", cost=1.20, query="x"), final("too late"))
    ticket = run(model)
    assert ticket["status"] == "stopped" and ticket["text"].startswith("Cost budget nearly exhausted")
    assert ticket["cost"] == 1.20 and model.replies  # the second call was never made


def test_big_results_are_cut_to_the_rounds_allowance():
    # Two searches in one round share a 100-character allowance, so each
    # result keeps its first 50 characters and says the rest was left out.
    # Uncut, a single huge page costs more than the whole budget to read,
    # and the cost forecast can't see it coming.
    pages = {**TOOLS, "search": tool(lambda query: query * 1_000, "query")}
    two_searches = {"type": "tool", "cost": 0.01,
                    "calls": [{"id": "c1", "name": "search", "arguments": {"query": "a"}},
                              {"id": "c2", "name": "search", "arguments": {"query": "b"}}]}
    ticket = run(FakeModel(two_searches, final("ok")), tools=pages, max_result_chars=100)
    results = [m["content"] for m in ticket["messages"] if m["role"] == "tool"]
    assert [r[:51] for r in results] == ["a" * 50 + "\n", "b" * 50 + "\n"]
    assert all("was 1,000 characters" in r and len(r) < 250 for r in results)


def test_missing_cost_stops_the_run():
    no_cost = {"type": "final", "text": "free?"}
    ticket = run(FakeModel(no_cost))
    assert ticket["status"] == "stopped" and "didn't report the call's cost" in ticket["text"]


# --- Other ways to stop ---

def test_missing_tool_is_caught_before_the_model_is_called():
    agent = {"instructions": "", "tools": {"nonexistent": {"ask_first": False}}}
    ticket = run(FakeModel(), agent=agent)
    assert ticket["status"] == "stopped" and ticket["text"].startswith("Tools not available")
    # Same inspection, second thing it looks for: a tool that exists but
    # doesn't say what arguments it takes. Shown to a model, it would look
    # like a tool that takes none.
    agent = {"instructions": "", "tools": {"search": {"ask_first": False}}}
    no_manual = {"search": {"run": lambda query: "results", "purpose": "Search the web."}}
    ticket = run(FakeModel(), agent=agent, tools=no_manual)
    assert ticket["status"] == "stopped" and "search" in ticket["text"]
    assert ticket["text"].startswith("Tools missing a run function, purpose or parameters")


def test_model_outage_stops_cleanly():
    ticket = run(FakeModel(RuntimeError("429 rate limited")))
    assert ticket["status"] == "stopped" and ticket["text"] == "Model call failed: 429 rate limited"


def test_unexpected_reply_stops_cleanly():
    ticket = run(FakeModel({"type": "poem", "cost": 0.01}))
    assert ticket["status"] == "stopped" and ticket["text"].startswith("Unexpected model response")
