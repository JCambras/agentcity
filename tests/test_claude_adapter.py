# Tests for the Claude-format adapter, run through the real loop.
#
# Nothing here touches the internet or costs money. A fake server stands in
# for Anthropic: it answers with replies shaped like the real API's, and
# records every request so we can check what the adapter sent.
# Twin of test_openai_adapter.py, plus the rules only Claude has.

import json

import httpx2
import pytest
from anthropic import Anthropic

from harness.adapters.claude_format import ClaudeFormat
from harness.loop import LAST_CALL, run_agent


TIMED_OUT = "the provider never answers"  # put this in a script to make a call time out


def fake_server(*replies):
    # Returns (client, requests): a real Anthropic client wired to a fake
    # server that hands out `replies` in order, and the list of requests it received.
    requests, queue = [], list(replies)

    def handle(request):
        requests.append(json.loads(request.content))
        requests[-1]["_timeout"] = request.extensions["timeout"]["read"]
        reply = queue.pop(0)
        if reply is TIMED_OUT:
            raise httpx2.ReadTimeout("timed out", request=request)
        if isinstance(reply, httpx2.Response):
            return reply  # a scripted failure, such as "overloaded"
        return httpx2.Response(200, json=reply)

    client = Anthropic(api_key="fake", http_client=httpx2.Client(transport=httpx2.MockTransport(handle)))
    return client, requests


def api_reply(content, stop_reason="end_turn", input_tokens=1000, output_tokens=200, **usage_extra):
    # The outer shape of a Messages API reply.
    usage = {"input_tokens": input_tokens, "output_tokens": output_tokens, **usage_extra}
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": "claude-sonnet-5-5",
            "content": content, "stop_reason": stop_reason, "stop_sequence": None, "usage": usage}


def text(words):
    return {"type": "text", "text": words}


def tool_use(name, arguments, call_id="toolu_1"):
    return {"type": "tool_use", "id": call_id, "name": name, "input": arguments}


def thinking(notes, signature):
    return {"type": "thinking", "thinking": notes, "signature": signature}


AGENT = {"instructions": "You are a researcher.", "tools": {"search": {"ask_first": False}}}


def search_tool(run):
    # The search tool as the kitchen stocks it. Tests swap in different
    # functions; the description and arguments stay the same.
    return {"search": {"run": run, "purpose": "Search the web.",
                       "parameters": {"type": "object",
                                      "properties": {"query": {"type": "string"}},
                                      "required": ["query"]}}}


TOOLS = search_tool(lambda query: [{"title": "Acme", "url": f"https://acme.example/{query}"}])


def run(client, tools=TOOLS, model="claude-sonnet-5-5", **limits):
    brain = ClaudeFormat(model, client=client)
    return run_agent("Who runs Acme?", AGENT, brain, tools,
                     request_approval=lambda *a: True, **limits)


# --- Talking to the model ---

# What a cached round looks like in a usage report: 10,000 tokens read from
# the cache, 1,000 new tokens written to it for 5 minutes, 100 tokens out.
CACHED = {"input_tokens": 0, "output_tokens": 100, "cache_read_input_tokens": 10_000,
          "cache_creation_input_tokens": 1_000,
          "cache_creation": {"ephemeral_5m_input_tokens": 1_000, "ephemeral_1h_input_tokens": 0}}


def test_tool_call_round_trip():
    # One complete conversation, three rounds: two searches at once, then one
    # more, then the answer. It checks the request, Claude's own rules (one
    # message per batch of results, turns that alternate, thinking sent back
    # unchanged), caching, and the total bill. No separate rehearsal is
    # needed for each field of the same exchange.
    client, requests = fake_server(
        api_reply([thinking("Check the CEO first.", "SIGNED-123"),
                   tool_use("search", {"query": "ceo"}, call_id="a"),
                   tool_use("search", {"query": "revenue"}, call_id="b")], stop_reason="tool_use", **CACHED),
        api_reply([tool_use("search", {"query": "board"}, call_id="c")], stop_reason="tool_use", **CACHED),
        api_reply([text("Jane Doe runs Acme.")], **CACHED))
    brain = ClaudeFormat("claude-sonnet-5-5", client=client, max_tokens=1_000)
    ticket = run_agent("Who runs Acme?", AGENT, brain, TOOLS,
                       request_approval=lambda *a: True, max_seconds=30, max_steps=3)

    assert ticket["status"] == "done" and ticket["text"] == "Jane Doe runs Acme."
    assert ticket["steps"] == 3 and len(requests) == 3
    # Each round: 10,000 cache reads at $2/M x 0.05 ($0.001) + 1,000 cache
    # writes at $2/M x 1.25 ($0.0025) + 100 out at $10/M ($0.001) = $0.0045.
    assert ticket["cost"] == pytest.approx(3 * 0.0045)
    # Standing orders go in Claude's "system" field, not the conversation.
    assert requests[0]["system"] == "You are a researcher."
    assert requests[0]["messages"] == [{"role": "user", "content": "Who runs Acme?"}]
    assert requests[0]["tools"] == [{"name": "search", "description": "Search the web.",
                                     "input_schema": TOOLS["search"]["parameters"]}]

    for sent in requests:
        assert sent["max_tokens"] == 1_000
        assert sent["cache_control"] == {"type": "ephemeral"}
        # Check a bounded request timeout, not a hard deadline for the whole run.
        assert 0 < sent["_timeout"] <= 30

    # The next request replays Claude's reply exactly, thinking and its
    # signature included, then both results together in ONE user message.
    replayed, results = requests[1]["messages"][1], requests[1]["messages"][2]
    assert replayed == {"role": "assistant", "content": ticket["messages"][2]["content"]["blocks"]}
    assert replayed["content"][0] == thinking("Check the CEO first.", "SIGNED-123")
    assert results["role"] == "user"
    assert [r["tool_use_id"] for r in results["content"]] == ["a", "b"]
    assert [r["is_error"] for r in results["content"]] == [False, False]
    assert [json.loads(r["content"]) for r in results["content"]] == [
        [{"title": "Acme", "url": "https://acme.example/ceo"}],
        [{"title": "Acme", "url": "https://acme.example/revenue"}],
    ]
    # By the last request, user and assistant still take turns, and the
    # second round's result got its own message instead of joining the first's.
    # Round 3 was the last the budget allowed, so the loop's last-call note
    # went along too. Claude requires it in the results' message, after them.
    assert [m["role"] for m in requests[2]["messages"]] == ["user", "assistant"] * 2 + ["user"]
    assert requests[2]["messages"][4]["content"] == [
        {"type": "tool_result", "tool_use_id": "c", "is_error": False,
         "content": '[{"title": "Acme", "url": "https://acme.example/board"}]'},
        {"type": "text", "text": LAST_CALL},
    ]


def test_failing_tool_goes_back_flagged_as_an_error():
    def broken_search(query):
        raise TimeoutError("search service down")
    client, requests = fake_server(api_reply([tool_use("search", {"query": "x"})], stop_reason="tool_use"),
                                   api_reply([text("Search is down; I couldn't check.")]))
    ticket = run(client, tools=search_tool(broken_search))
    assert ticket["status"] == "done"
    assert ticket["messages"][3]["outcome"] == "failed"
    result = requests[1]["messages"][2]["content"][0]
    assert result["is_error"] is True and "search service down" in result["content"]


# --- Stopping cleanly when something's wrong ---

@pytest.mark.parametrize("reply", [
    # Cut off mid-call: the arguments may be incomplete, so the tool must not run.
    api_reply([tool_use("search", {"query": "ce"})], stop_reason="max_tokens"),
    # A refusal arrives as a normal reply, but it isn't a finished job.
    api_reply([text("I can't help with that.")], stop_reason="refusal"),
], ids=["cut_off_mid_tool_call", "refusal"])
def test_reply_that_isnt_an_answer_stops_and_counts_cost(reply):
    # Only "end_turn" and "stop_sequence" count as answers. These two catch
    # different bugs: deciding by whether tool blocks are present (the
    # cut-off call would run) and treating a refusal as an answer. Claude's
    # other stop reasons take the same path, so repeating them adds nothing.
    ran = []
    client, _ = fake_server(reply)
    ticket = run(client, tools=search_tool(lambda query: ran.append(query)))
    assert ticket["status"] == "stopped"
    assert f"didn't complete ({reply['stop_reason']})" in ticket["text"]
    assert ran == []
    # Billed even though unusable: 1,000 in at $2/M + 200 out at $10/M.
    assert ticket["cost"] == pytest.approx(0.004)


def test_timed_out_call_is_not_retried():
    # A call that used up the clock can't finish on a second try either, and
    # every try may be billed with no price the loop can see. One try, then stop.
    client, requests = fake_server(TIMED_OUT, api_reply([text("too late")]))
    ticket = run(client, max_seconds=30)
    assert ticket["status"] == "stopped" and ticket["text"].startswith("Model call failed")
    assert len(requests) == 1


def test_quick_failure_is_retried_with_all_the_time_left():
    # "Overloaded" fails in a moment and usually clears, so it's worth a
    # second try. Both tries may use (nearly) the whole 30 seconds: not a
    # third each, which is what cut long answers off late in a run.
    overloaded = httpx2.Response(529, headers={"retry-after": "0"},
                                 json={"type": "error", "error": {"type": "overloaded_error",
                                                                  "message": "Overloaded"}})
    client, requests = fake_server(overloaded, api_reply([text("Jane Doe runs Acme.")]))
    ticket = run(client, max_seconds=30)
    assert ticket["status"] == "done" and ticket["text"] == "Jane Doe runs Acme."
    assert len(requests) == 2 and all(20 < sent["_timeout"] <= 30 for sent in requests)


def test_missing_usage_stops_instead_of_counting_zero():
    reply = api_reply([text("free lunch")])
    reply["usage"] = None
    client, _ = fake_server(reply)
    ticket = run(client)
    assert ticket["status"] == "stopped" and "usage" in ticket["text"]


# --- Money ---

def test_cache_writes_without_a_breakdown_are_priced_at_the_higher_rate():
    # The report says 1,000 tokens were written to the cache, but not for how
    # long. Assume the dearer 1-hour kind (2x): 1,000 x $2/M x 2 = $0.004.
    # The 5-minute rate is checked in the round trip.
    client, _ = fake_server(api_reply([text("done")], input_tokens=0, output_tokens=0,
                                      cache_creation_input_tokens=1_000))
    assert run(client)["cost"] == pytest.approx(0.004)


def test_long_prompt_cost_stops_an_over_budget_run():
    # Haiku is the one model with a long-prompt rate, and the length that
    # decides it includes cached input. Here 10,000 new tokens + 140,000 read
    # from the cache = 150,000, past the 100,000 line, so long rates apply:
    # 10,000 x $0.50/M + 140,000 x $0.05/M (the 0.1x read discount)
    # + 1,000 out x $2.50/M = $0.0145. That must exceed this test's $0.01
    # budget and prevent the next request.
    client, requests = fake_server(
        api_reply([tool_use("search", {"query": "x"})], stop_reason="tool_use",
                  input_tokens=10_000, output_tokens=1_000, cache_read_input_tokens=140_000),
        api_reply([text("should never get here")]))
    ticket = run(client, model="claude-haiku-5-5", max_cost=0.01)
    assert ticket["status"] == "stopped" and ticket["text"] == "Cost budget exhausted."
    assert ticket["cost"] == pytest.approx(0.0145)
    assert len(requests) == 1


def test_unpriced_model_is_refused_before_any_call():
    with pytest.raises(ValueError, match="No price on file"):
        ClaudeFormat("claude-imaginary", client=object())


# --- Setup ---

def test_missing_key_fails_clearly_before_any_call(monkeypatch):
    # The SDK itself doesn't notice a missing key until the first call, and
    # its error doesn't name the setting to fix. This one does, up front.
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY isn't set"):
        ClaudeFormat("claude-sonnet-5-5")
