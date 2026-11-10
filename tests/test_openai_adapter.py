# Tests for the OpenAI-format adapter, run through the real loop.
#
# Nothing here touches the internet or costs money. A fake server stands in
# for OpenAI: it answers with replies shaped like the real API's, and records
# every request so we can check what the adapter sent.

import json

import httpx2
import pytest
from openai import OpenAI

from harness.adapters.openai_format import OpenAIFormat
from harness.loop import run_agent


TIMED_OUT = "the provider never answers"  # put this in a script to make a call time out


def fake_server(*replies):
    # Returns (client, requests): a real OpenAI client wired to a fake server
    # that hands out `replies` in order, and the list of requests it received.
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

    client = OpenAI(api_key="fake", http_client=httpx2.Client(transport=httpx2.MockTransport(handle)))
    return client, requests


def api_reply(output, input_tokens=1000, output_tokens=200, status="completed", error=None,
              **usage_extra):
    # The outer shape of a Responses API reply.
    usage = {"input_tokens": input_tokens, "output_tokens": output_tokens,
             "total_tokens": input_tokens + output_tokens, **usage_extra}
    return {"id": "resp_1", "object": "response", "created_at": 0, "model": "gpt-6.1-sol",
            "status": status, "error": error, "output": output, "parallel_tool_calls": True,
            "tool_choice": "auto", "tools": [], "usage": usage}


def text(words):
    return {"type": "message", "id": "msg_1", "role": "assistant", "status": "completed",
            "content": [{"type": "output_text", "text": words, "annotations": []}]}


def function_call(name, arguments, call_id="call_1"):
    return {"type": "function_call", "id": f"fc_{call_id}", "call_id": call_id,
            "name": name, "arguments": arguments, "status": "completed"}


def reasoning(sealed):
    return {"type": "reasoning", "id": "rs_1", "summary": [], "encrypted_content": sealed}


AGENT = {"instructions": "You are a researcher.", "tools": {"search": {"ask_first": False}}}


def search_tool(run):
    # The search tool as the kitchen stocks it. Tests swap in different
    # functions; the description and arguments stay the same.
    return {"search": {"run": run, "purpose": "Search the web.",
                       "parameters": {"type": "object",
                                      "properties": {"query": {"type": "string"}},
                                      "required": ["query"]}}}


TOOLS = search_tool(lambda query: [{"title": "Acme", "url": f"https://acme.example/{query}"}])


def run(client, tools=TOOLS, model="gpt-6.1-sol", **limits):
    brain = OpenAIFormat(model, client=client)
    return run_agent("Who runs Acme?", AGENT, brain, tools,
                     request_approval=lambda *a: True, **limits)


# --- Talking to the model ---

def test_tool_call_round_trip():
    # One complete conversation checks the request, two tool results, preserved
    # provider notes, final answer, and total bill. No separate rehearsal is
    # needed for each field of the same exchange.
    client, requests = fake_server(
        api_reply([reasoning("SEALED-NOTES"),
                   function_call("search", '{"query": "ceo"}', call_id="a"),
                   function_call("search", '{"query": "revenue"}', call_id="b")]),
        api_reply([text("Jane Doe runs Acme.")]))
    brain = OpenAIFormat("gpt-6.1-sol", client=client, max_output_tokens=1_000)
    ticket = run_agent("Who runs Acme?", AGENT, brain, TOOLS,
                       request_approval=lambda *a: True, max_seconds=30)

    assert ticket["status"] == "done" and ticket["text"] == "Jane Doe runs Acme."
    assert ticket["steps"] == 2 and len(requests) == 2
    # At the configured rates, each fake usage report costs $0.0045.
    assert ticket["cost"] == pytest.approx(0.009)
    assert requests[0]["instructions"] == "You are a researcher."
    assert requests[0]["input"] == [{"role": "user", "content": "Who runs Acme?"}]
    assert requests[0]["tools"][0]["name"] == "search"
    assert requests[0]["tools"][0]["parameters"]["required"] == ["query"]

    for sent in requests:
        assert sent["store"] is False
        assert sent["include"] == ["reasoning.encrypted_content"]
        assert sent["max_output_tokens"] == 1_000
        # Check a bounded request timeout, not a hard deadline for the whole run.
        assert 0 < sent["_timeout"] <= 30

    # The next request preserves the provider's items and matches each result
    # to its call. Compare decoded results, not JSON spacing.
    replayed = requests[1]["input"][1:4]
    assert replayed == ticket["messages"][2]["content"]["items"]
    assert [item["type"] for item in replayed] == [
        "reasoning", "function_call", "function_call"]
    assert replayed[0]["encrypted_content"] == "SEALED-NOTES"
    assert [item["call_id"] for item in replayed[1:]] == ["a", "b"]
    results = requests[1]["input"][4:]
    assert [item["type"] for item in results] == ["function_call_output"] * 2
    assert [item["call_id"] for item in results] == ["a", "b"]
    assert [json.loads(item["output"]) for item in results] == [
        [{"title": "Acme", "url": "https://acme.example/ceo"}],
        [{"title": "Acme", "url": "https://acme.example/revenue"}],
    ]


def test_failing_tool_goes_back_to_the_model():
    def broken_search(query):
        raise TimeoutError("search service down")
    client, requests = fake_server(api_reply([function_call("search", '{"query": "x"}')]),
                                   api_reply([text("Search is down; I couldn't check.")]))
    ticket = run(client, tools=search_tool(broken_search))
    assert ticket["status"] == "done"
    assert ticket["messages"][3]["outcome"] == "failed"
    assert "search service down" in requests[1]["input"][2]["output"]


# --- Stopping cleanly when something's wrong ---

def test_garbled_arguments_stop_before_any_tool_runs():
    ran = []
    client, _ = fake_server(api_reply([function_call("search", "{not json")]))
    ticket = run(client, tools=search_tool(lambda query: ran.append(query)))
    assert ticket["status"] == "stopped" and "garbled arguments" in ticket["text"]
    assert ran == []
    assert ticket["cost"] == pytest.approx(0.0045)


@pytest.mark.parametrize("status", ["incomplete", "failed"])
def test_unfinished_reply_stops_and_counts_cost(status):
    # A cut-off reply and a provider failure exercise the generic rejection
    # path and its error details. Repeating every status name adds no new path.
    error = {"code": "server_error", "message": "boom"} if status == "failed" else None
    client, _ = fake_server(api_reply([text("Jane D")], status=status, error=error))
    ticket = run(client)
    assert ticket["status"] == "stopped"
    assert f"didn't complete ({status})" in ticket["text"]
    assert ticket["cost"] == pytest.approx(0.0045)
    if status == "failed":
        assert "boom" in ticket["text"]


def test_quick_failure_is_retried():
    # The retry rules are shared with the Claude adapter and tested there.
    # This checks the one thing that's separate: this adapter is wired to
    # OpenAI's own error types, so a rate limit is recognized as retryable.
    rate_limited = httpx2.Response(429, headers={"retry-after": "0"},
                                   json={"error": {"type": "rate_limit_error", "message": "Slow down"}})
    client, requests = fake_server(rate_limited, api_reply([text("Jane Doe runs Acme.")]))
    ticket = run(client, max_seconds=30)
    assert ticket["status"] == "done" and len(requests) == 2


def test_missing_usage_stops_instead_of_counting_zero():
    reply = api_reply([text("free lunch")])
    reply["usage"] = None
    client, _ = fake_server(reply)
    ticket = run(client)
    assert ticket["status"] == "stopped" and "usage" in ticket["text"]


# --- Money ---


def test_grok_billed_cost_wins_when_higher():
    # Estimate: $0.0032. xAI says it billed 100,000,000 ticks = $0.01.
    client, _ = fake_server(api_reply([text("done")], cost_in_usd_ticks=100_000_000))
    assert run(client, model="grok-4.7")["cost"] == pytest.approx(0.01)


def test_estimate_wins_when_billed_cost_is_lower():
    # xAI says 1,000,000 ticks = $0.0001, under our $0.0032 estimate.
    client, _ = fake_server(api_reply([text("done")], cost_in_usd_ticks=1_000_000))
    assert run(client, model="grok-4.7")["cost"] == pytest.approx(0.0032)


def test_output_hidden_in_the_total_is_counted():
    # The total says 5,000 but input + output only add up to 1,200. The
    # missing 3,800 (say, reasoning) is counted as output:
    # 1,000 in at $2.50/M + 4,000 out at $10/M = $0.0425.
    reply = api_reply([text("done")])
    reply["usage"]["total_tokens"] = 5_000
    client, _ = fake_server(reply)
    assert run(client)["cost"] == pytest.approx(0.0425)


def test_long_context_cost_stops_an_over_budget_run():
    # At the configured long-context boundary, 200,000 input tokens at $5/M
    # and 1,000 output tokens at $15/M cost $1.015. That must exceed this
    # test's explicit $1 budget and prevent the next request.
    client, requests = fake_server(
        api_reply([function_call("search", '{"query": "x"}')], input_tokens=200_000, output_tokens=1_000),
        api_reply([text("should never get here")]))
    ticket = run(client, max_cost=1.00)
    assert ticket["status"] == "stopped" and ticket["text"] == "Cost budget exhausted."
    assert ticket["cost"] == pytest.approx(1.015)
    assert len(requests) == 1


def test_unpriced_model_is_refused_before_any_call():
    with pytest.raises(ValueError, match="No price on file"):
        OpenAIFormat("gpt-imaginary", client=object())


# --- Setup ---

def test_model_picks_its_own_provider_and_key(monkeypatch):
    # You name a model, not a provider, so a GPT model can't be sent to xAI.
    monkeypatch.delenv("XAI_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "fake")
    assert OpenAIFormat("gpt-6.1-sol").client.base_url.host == "api.openai.com"
    with pytest.raises(RuntimeError, match="XAI_API_KEY isn't set"):
        OpenAIFormat("grok-4.7")
    monkeypatch.setenv("XAI_API_KEY", "fake")
    assert OpenAIFormat("grok-4.7").client.base_url.host == "api.x.ai"
