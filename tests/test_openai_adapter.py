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


def fake_server(*replies):
    # Returns (client, requests): a real OpenAI client wired to a fake server
    # that hands out `replies` in order, and the list of requests it received.
    requests, queue = [], list(replies)

    def handle(request):
        requests.append(json.loads(request.content))
        requests[-1]["_timeout"] = request.extensions["timeout"]["read"]
        return httpx2.Response(200, json=queue.pop(0))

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


AGENT = {"instructions": "You are a researcher.",
         "tools": {"search": {"purpose": "Search the web.", "ask_first": False,
                              "parameters": {"type": "object",
                                             "properties": {"query": {"type": "string"}},
                                             "required": ["query"]}}}}
TOOLS = {"search": lambda query: [{"title": "Acme", "url": f"https://acme.example/{query}"}]}


def run(client, tools=TOOLS, model="gpt-6.1-sol"):
    brain = OpenAIFormat(model, client=client)
    return run_agent("Who runs Acme?", AGENT, brain, tools, request_approval=lambda *a: True)


# --- Talking to the model ---

def test_plain_answer():
    client, requests = fake_server(api_reply([text("Jane Doe runs Acme.")]))
    ticket = run(client)
    assert ticket["status"] == "done" and ticket["text"] == "Jane Doe runs Acme."
    # Standing orders go in the provider's "instructions" slot, not the conversation.
    assert requests[0]["instructions"] == "You are a researcher."
    assert requests[0]["input"] == [{"role": "user", "content": "Who runs Acme?"}]


def test_every_request_is_stateless_and_capped():
    client, requests = fake_server(api_reply([text("ok")]))
    run(client)
    sent = requests[0]
    assert sent["store"] is False
    assert sent["include"] == ["reasoning.encrypted_content"]
    assert sent["max_output_tokens"] == 16_000


def test_every_try_fits_inside_the_time_left():
    # The run has 350 seconds. The first try and two retries share them.
    client, requests = fake_server(api_reply([text("ok")]))
    run(client)
    assert 115 < requests[0]["_timeout"] <= 350 / 3


def test_tool_call_round_trip():
    client, requests = fake_server(
        api_reply([function_call("search", '{"query": "ceo"}')]),
        api_reply([text("Jane Doe runs Acme.")]))
    ticket = run(client)
    assert ticket["status"] == "done"
    assert requests[0]["tools"][0]["name"] == "search"
    assert requests[0]["tools"][0]["parameters"]["required"] == ["query"]
    # The second request replays the model's call, then our result, linked by call_id.
    replayed, result = requests[1]["input"][1], requests[1]["input"][2]
    assert replayed["type"] == "function_call" and replayed["call_id"] == "call_1"
    assert result == {"type": "function_call_output", "call_id": "call_1",
                      "output": '[{"title": "Acme", "url": "https://acme.example/ceo"}]'}


def test_several_tool_calls_in_one_reply():
    client, requests = fake_server(
        api_reply([function_call("search", '{"query": "ceo"}', call_id="a"),
                   function_call("search", '{"query": "revenue"}', call_id="b")]),
        api_reply([text("done")]))
    assert run(client)["status"] == "done"
    results = [i for i in requests[1]["input"] if i.get("type") == "function_call_output"]
    assert [r["call_id"] for r in results] == ["a", "b"]
    assert "ceo" in results[0]["output"] and "revenue" in results[1]["output"]


def test_sealed_reasoning_is_sent_back_unchanged():
    client, requests = fake_server(
        api_reply([reasoning("SEALED-NOTES"), function_call("search", '{"query": "ceo"}')]),
        api_reply([text("done")]))
    run(client)
    replayed = requests[1]["input"][1]
    assert replayed["type"] == "reasoning" and replayed["encrypted_content"] == "SEALED-NOTES"


def test_failing_tool_goes_back_to_the_model():
    def broken_search(query):
        raise TimeoutError("search service down")
    client, requests = fake_server(api_reply([function_call("search", '{"query": "x"}')]),
                                   api_reply([text("Search is down; I couldn't check.")]))
    ticket = run(client, tools={"search": broken_search})
    assert ticket["status"] == "done"
    assert "search service down" in requests[1]["input"][2]["output"]


# --- Stopping cleanly when something's wrong ---

def test_garbled_arguments_stop_before_any_tool_runs():
    ran = []
    client, _ = fake_server(api_reply([function_call("search", "{not json")]))
    ticket = run(client, tools={"search": lambda query: ran.append(query)})
    assert ticket["status"] == "stopped" and "garbled arguments" in ticket["text"]
    assert ran == []


@pytest.mark.parametrize("status", ["incomplete", "failed", "cancelled", "queued", "in_progress"])
def test_any_unfinished_reply_stops_cleanly(status):
    error = {"code": "server_error", "message": "boom"} if status == "failed" else None
    client, _ = fake_server(api_reply([text("Jane D")], status=status, error=error))
    ticket = run(client)
    assert ticket["status"] == "stopped"
    assert f"didn't complete ({status})" in ticket["text"]


def test_cut_off_reply_still_counts_what_it_cost():
    # gpt-6.1-sol: 1,000 in at $2.50/M + 200 out at $10/M = $0.0045, billed
    # even though the reply was unusable.
    client, _ = fake_server(api_reply([text("Jane D")], status="incomplete"))
    ticket = run(client)
    assert ticket["status"] == "stopped" and ticket["cost"] == pytest.approx(0.0045)


def test_garbled_reply_still_counts_what_it_cost():
    client, _ = fake_server(api_reply([function_call("search", "{not json")]))
    assert run(client)["cost"] == pytest.approx(0.0045)


def test_missing_usage_stops_instead_of_counting_zero():
    reply = api_reply([text("free lunch")])
    reply["usage"] = None
    client, _ = fake_server(reply)
    ticket = run(client)
    assert ticket["status"] == "stopped" and "usage" in ticket["text"]


# --- Money ---

def test_cost_is_always_counted():
    # gpt-6.1-sol: 1,000 in at $2.50/M (cache-write rate) + 200 out at $10/M
    # = $0.0045 per call, two calls.
    client, _ = fake_server(api_reply([function_call("search", '{"query": "x"}')]),
                            api_reply([text("done")]))
    assert run(client)["cost"] == pytest.approx(0.009)


def test_long_context_uses_the_higher_rate():
    # Past 200,000 input tokens, every token in the call is priced long:
    # 200,000 at $5/M + 1,000 out at $15/M = $1.015.
    client, _ = fake_server(api_reply([text("done")], input_tokens=200_000, output_tokens=1_000))
    assert run(client)["cost"] == pytest.approx(1.015)


def test_grok_prices():
    # grok-4.7: 1,000 in at $2/M + 200 out at $6/M = $0.0032.
    client, _ = fake_server(api_reply([text("done")]))
    assert run(client, model="grok-4.7")["cost"] == pytest.approx(0.0032)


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


def test_cost_cap_actually_stops_a_run():
    # If cost went unreported, this run would keep going. One call costing
    # $2.15 (400,000 in at $5/M + 10,000 out at $15/M) must trip the $2 cap
    # before a second call is made.
    client, requests = fake_server(
        api_reply([function_call("search", '{"query": "x"}')], input_tokens=400_000, output_tokens=10_000),
        api_reply([text("should never get here")]))
    ticket = run(client)
    assert ticket["status"] == "stopped" and ticket["text"] == "Cost budget exhausted."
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


def test_second_system_message_is_refused():
    brain = OpenAIFormat("gpt-6.1-sol", client=object())
    with pytest.raises(ValueError, match="More than one system message"):
        brain.reply([{"role": "system", "content": "a"}, {"role": "system", "content": "b"}], {}, 100)
