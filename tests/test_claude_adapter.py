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
from harness.loop import run_agent


def fake_server(*replies):
    # Returns (client, requests): a real Anthropic client wired to a fake
    # server that hands out `replies` in order, and the list of requests it received.
    requests, queue = [], list(replies)

    def handle(request):
        requests.append(json.loads(request.content))
        requests[-1]["_timeout"] = request.extensions["timeout"]["read"]
        return httpx2.Response(200, json=queue.pop(0))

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


AGENT = {"instructions": "You are a researcher.",
         "tools": {"search": {"purpose": "Search the web.", "ask_first": False,
                              "parameters": {"type": "object",
                                             "properties": {"query": {"type": "string"}},
                                             "required": ["query"]}}}}
TOOLS = {"search": lambda query: [{"title": "Acme", "url": f"https://acme.example/{query}"}]}


def run(client, tools=TOOLS, model="claude-sonnet-5-5", agent=AGENT, approve=True):
    brain = ClaudeFormat(model, client=client)
    return run_agent("Who runs Acme?", agent, brain, tools, request_approval=lambda *a: approve)


def roles(request):
    return [message["role"] for message in request["messages"]]


# --- Talking to the model ---

def test_plain_answer():
    client, requests = fake_server(api_reply([text("Jane Doe runs Acme.")]))
    ticket = run(client)
    assert ticket["status"] == "done" and ticket["text"] == "Jane Doe runs Acme."
    # Standing orders go in Claude's "system" field, not the conversation.
    assert requests[0]["system"] == "You are a researcher."
    assert requests[0]["messages"] == [{"role": "user", "content": "Who runs Acme?"}]


def test_every_request_is_capped_and_cached():
    client, requests = fake_server(api_reply([text("ok")]))
    run(client)
    assert requests[0]["max_tokens"] == 16_000
    # Automatic caching: one switch on the request, 5-minute lifetime.
    assert requests[0]["cache_control"] == {"type": "ephemeral"}


def test_every_try_fits_inside_the_time_left():
    # The run has 350 seconds. The first try and two retries share them.
    client, requests = fake_server(api_reply([text("ok")]))
    run(client)
    assert 115 < requests[0]["_timeout"] <= 350 / 3


def test_tool_call_round_trip():
    client, requests = fake_server(
        api_reply([tool_use("search", {"query": "ceo"})], stop_reason="tool_use"),
        api_reply([text("Jane Doe runs Acme.")]))
    ticket = run(client)
    assert ticket["status"] == "done"
    assert requests[0]["tools"] == [{"name": "search", "description": "Search the web.",
                                     "input_schema": AGENT["tools"]["search"]["parameters"]}]
    # The second request replays Claude's call, then our result, linked by id.
    replayed, result = requests[1]["messages"][1], requests[1]["messages"][2]
    assert replayed == {"role": "assistant", "content": [tool_use("search", {"query": "ceo"})]}
    assert result == {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "toolu_1", "is_error": False,
         "content": '[{"title": "Acme", "url": "https://acme.example/ceo"}]'}]}


def test_a_batch_of_results_goes_back_in_one_message():
    # Claude rejects results split across messages. Two calls, one reply.
    client, requests = fake_server(
        api_reply([tool_use("search", {"query": "ceo"}, call_id="a"),
                   tool_use("search", {"query": "revenue"}, call_id="b")], stop_reason="tool_use"),
        api_reply([text("done")]))
    assert run(client)["status"] == "done"
    assert roles(requests[1]) == ["user", "assistant", "user"]
    results = requests[1]["messages"][2]["content"]
    assert [r["tool_use_id"] for r in results] == ["a", "b"]
    assert "ceo" in results[0]["content"] and "revenue" in results[1]["content"]


def test_turns_always_alternate_over_a_long_run():
    # Three rounds of tools, then an answer: user and assistant must take turns.
    client, requests = fake_server(
        *[api_reply([tool_use("search", {"query": str(i)}, call_id=f"c{i}")], stop_reason="tool_use")
          for i in range(3)],
        api_reply([text("done")]))
    run(client)
    assert roles(requests[-1]) == ["user", "assistant"] * 3 + ["user"]


def test_thinking_is_sent_back_unchanged():
    client, requests = fake_server(
        api_reply([thinking("Check the CEO first.", "SIGNED-123"), tool_use("search", {"query": "ceo"})],
                  stop_reason="tool_use"),
        api_reply([text("done")]))
    run(client)
    replayed = requests[1]["messages"][1]["content"][0]
    assert replayed == thinking("Check the CEO first.", "SIGNED-123")


def test_failing_tool_goes_back_flagged_as_an_error():
    def broken_search(query):
        raise TimeoutError("search service down")
    client, requests = fake_server(api_reply([tool_use("search", {"query": "x"})], stop_reason="tool_use"),
                                   api_reply([text("Search is down; I couldn't check.")]))
    ticket = run(client, tools={"search": broken_search})
    assert ticket["status"] == "done"
    result = requests[1]["messages"][2]["content"][0]
    assert result["is_error"] is True and "search service down" in result["content"]


def test_declined_tool_goes_back_flagged_as_an_error():
    agent = {**AGENT, "tools": {"search": {**AGENT["tools"]["search"], "ask_first": True}}}
    client, requests = fake_server(api_reply([tool_use("search", {"query": "x"})], stop_reason="tool_use"),
                                   api_reply([text("I wasn't allowed to search.")]))
    run(client, agent=agent, approve=False)
    result = requests[1]["messages"][2]["content"][0]
    assert result["is_error"] is True and "declined" in result["content"]


def test_no_tools_means_no_tools_field():
    client, requests = fake_server(api_reply([text("ok")]))
    run(client, agent={"instructions": "Just answer.", "tools": {}}, tools={})
    assert "tools" not in requests[0]


# --- Stopping cleanly when something's wrong ---

@pytest.mark.parametrize("reason", ["max_tokens", "refusal", "model_context_window_exceeded", "pause_turn"])
def test_any_unfinished_reply_stops_cleanly(reason):
    client, _ = fake_server(api_reply([text("Jane D")], stop_reason=reason))
    ticket = run(client)
    assert ticket["status"] == "stopped"
    assert f"didn't complete ({reason})" in ticket["text"]


def test_cut_off_tool_call_never_runs():
    # Cut off mid-call: the arguments may be incomplete, so nothing runs.
    ran = []
    client, _ = fake_server(api_reply([tool_use("search", {"query": "ce"})], stop_reason="max_tokens"))
    ticket = run(client, tools={"search": lambda query: ran.append(query)})
    assert ticket["status"] == "stopped" and ran == []


def test_cut_off_reply_still_counts_what_it_cost():
    # claude-sonnet-5-5: 1,000 in at $2/M + 200 out at $10/M = $0.004,
    # billed even though the reply was unusable.
    client, _ = fake_server(api_reply([text("Jane D")], stop_reason="max_tokens"))
    ticket = run(client)
    assert ticket["status"] == "stopped" and ticket["cost"] == pytest.approx(0.004)


# The SDK warns about the malformed arguments; that's the point of the test.
@pytest.mark.filterwarnings("ignore::UserWarning")
def test_arguments_that_arent_named_values_stop_before_any_tool_runs():
    ran = []
    client, _ = fake_server(api_reply([tool_use("search", ["ceo"])], stop_reason="tool_use"))
    ticket = run(client, tools={"search": lambda query: ran.append(query)})
    assert ticket["status"] == "stopped" and "named values" in ticket["text"]
    assert ran == [] and ticket["cost"] == pytest.approx(0.004)


def test_missing_usage_stops_instead_of_counting_zero():
    reply = api_reply([text("free lunch")])
    reply["usage"] = None
    client, _ = fake_server(reply)
    ticket = run(client)
    assert ticket["status"] == "stopped" and "usage" in ticket["text"]


# --- Money ---

def test_cost_is_always_counted():
    # $0.004 per call, two calls.
    client, _ = fake_server(api_reply([tool_use("search", {"query": "x"})], stop_reason="tool_use"),
                            api_reply([text("done")]))
    assert run(client)["cost"] == pytest.approx(0.008)


@pytest.mark.parametrize("model, expected", [
    # 100,000 cache reads, nothing else, at each model's discount:
    ("claude-fable-5-1", 0.025),   # $10/M x 0.025
    ("claude-opus-5-5", 0.02),     # $4/M x 0.05
    ("claude-sonnet-5-5", 0.01),   # $2/M x 0.05
    ("claude-haiku-5-5", 0.001),   # $0.10/M x 0.1
])
def test_cache_reads_get_each_models_discount(model, expected):
    client, _ = fake_server(api_reply([text("done")], input_tokens=0, output_tokens=0,
                                      cache_read_input_tokens=100_000))
    assert run(client, model=model)["cost"] == pytest.approx(expected)


@pytest.mark.parametrize("breakdown, expected", [
    # 1,000 cache writes on Sonnet ($2/M), nothing else:
    ({"ephemeral_5m_input_tokens": 1_000, "ephemeral_1h_input_tokens": 0}, 0.0025),  # x 1.25
    ({"ephemeral_5m_input_tokens": 0, "ephemeral_1h_input_tokens": 1_000}, 0.004),   # x 2
    (None, 0.004),  # no breakdown: assume the dearer kind
])
def test_cache_writes_are_priced_by_lifetime(breakdown, expected):
    client, _ = fake_server(api_reply([text("done")], input_tokens=0, output_tokens=0,
                                      cache_creation_input_tokens=1_000, cache_creation=breakdown))
    assert run(client)["cost"] == pytest.approx(expected)


def test_caching_makes_a_long_conversation_cheaper():
    # The same 50,000-token prompt, first uncached, then mostly read from
    # the cache (49,000 read + 1,000 new): Sonnet, 200 tokens out each.
    # Uncached: 50,000 x $2/M + 200 x $10/M = $0.102.
    # Cached:   1,000 x $2/M + 49,000 x $0.10/M + $0.002 = $0.0089.
    client, _ = fake_server(api_reply([text("done")], input_tokens=50_000))
    uncached = run(client)["cost"]
    client, _ = fake_server(api_reply([text("done")], input_tokens=1_000,
                                      cache_read_input_tokens=49_000))
    cached = run(client)["cost"]
    assert uncached == pytest.approx(0.102) and cached == pytest.approx(0.0089)


def test_haiku_short_and_long_prompts():
    # 50,000 in at $0.10/M + 1,000 out at $0.50/M = $0.0055.
    client, _ = fake_server(api_reply([text("done")], input_tokens=50_000, output_tokens=1_000))
    assert run(client, model="claude-haiku-5-5")["cost"] == pytest.approx(0.0055)
    # Past 100,000, every token is priced long: 150,000 at $0.50/M + 1,000 at $2.50/M = $0.0775.
    client, _ = fake_server(api_reply([text("done")], input_tokens=150_000, output_tokens=1_000))
    assert run(client, model="claude-haiku-5-5")["cost"] == pytest.approx(0.0775)


def test_cached_input_counts_toward_the_long_prompt_rate():
    # 50,000 in + 60,000 cache reads = 110,000, over the line, so long rates:
    # 50,000 x $0.50/M + 60,000 x $0.05/M (the 0.1x read discount) = $0.028.
    client, _ = fake_server(api_reply([text("done")], input_tokens=50_000, output_tokens=0,
                                      cache_read_input_tokens=60_000))
    assert run(client, model="claude-haiku-5-5")["cost"] == pytest.approx(0.028)


def test_cost_cap_actually_stops_a_run():
    # One call costing $2.30 (900,000 in at $2/M + 50,000 out at $10/M)
    # must trip the $2 cap before a second call is made.
    client, requests = fake_server(
        api_reply([tool_use("search", {"query": "x"})], stop_reason="tool_use",
                  input_tokens=900_000, output_tokens=50_000),
        api_reply([text("should never get here")]))
    ticket = run(client)
    assert ticket["status"] == "stopped" and ticket["text"] == "Cost budget exhausted."
    assert len(requests) == 1


def test_unpriced_model_is_refused_before_any_call():
    with pytest.raises(ValueError, match="No price on file"):
        ClaudeFormat("claude-imaginary", client=object())


# --- Setup ---

def test_needs_its_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="ANTHROPIC_API_KEY isn't set"):
        ClaudeFormat("claude-sonnet-5-5")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake")
    assert ClaudeFormat("claude-sonnet-5-5").client.base_url.host == "api.anthropic.com"


def test_second_system_message_is_refused():
    brain = ClaudeFormat("claude-sonnet-5-5", client=object())
    with pytest.raises(ValueError, match="More than one system message"):
        brain.reply([{"role": "system", "content": "a"}, {"role": "system", "content": "b"}], {}, 100)
