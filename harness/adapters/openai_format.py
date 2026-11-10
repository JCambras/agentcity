# AGENTCITY — OPENAI-FORMAT ADAPTER (OpenAI and Grok)
#
# Purpose:
# Let the loop talk to OpenAI's models and xAI's Grok. Both speak the same
# language (OpenAI's "Responses" API), so one adapter covers two brains.
#
# Restaurant analogy:
# The loop writes tickets in the house format. This adapter is the
# interpreter who carries each ticket to a chef who speaks another language,
# then brings the answer back in the house format.
#
# Why the Responses API and not the older Chat Completions API:
# OpenAI's newest models only do tool calling through Responses, and xAI
# labels Chat Completions "deprecated." Checked against both providers' docs
# on 2026-10-20.
#
# What the loop sends us (see loop.py):
#   messages      - the conversation so far, in the house format
#   offered_tools - {tool name: {"purpose": ..., "parameters": ...}} for the
#                   tools on this agent's badge. "purpose" is what the tool
#                   does, shown to the model. "parameters" is a JSON Schema
#                   for its arguments. The loop has already checked both
#                   are there, so nothing here guesses at a missing one.
#
# What we send back:
#   {"type": "final", "text": "...",  "cost": 0.01, "items": [...]}
#   {"type": "tool",  "calls": [...], "cost": 0.01, "items": [...]}
# "items" is the provider's raw reply. The loop stores it in the history
# untouched, and we replay it on the next call, because the provider needs
# its own earlier turns back, including its encrypted "reasoning" notes.

import json
import os

from openai import OpenAI

from harness import config

# Every model we can use: who serves it, and what it costs.
# Prices are dollars per 1 million tokens: (input, output).
#
# Sources, checked 2026-10-20: developers.openai.com/api/docs/pricing and
# docs.x.ai/developers/pricing (standard tier, no regional or priority extras).
#
# These prices lean high on purpose, so the budget stops a run early rather
# than late:
#   - OpenAI charges extra for "cache writes," and the usage report doesn't
#     say how many input tokens were cache writes. So every OpenAI input
#     token is priced at the cache-write rate, the highest input rate.
#   - Cached-input discounts are ignored.
#   - Above LONG_CONTEXT tokens of input, every token in that call is priced
#     at the long-context rate.
#
# A model that isn't listed here is refused before any money is spent, so
# the cost cap can never be quietly switched off by a missing price.
MODELS = {
    "gpt-6-astra": {"provider": "openai", "short": (12.50, 50.00), "long": (25.00, 75.00)},
    "gpt-6.1-sol": {"provider": "openai", "short": (2.50, 10.00), "long": (5.00, 15.00)},
    "gpt-6-luna":  {"provider": "openai", "short": (0.125, 0.50), "long": (0.25, 0.75)},
    "grok-4.7":    {"provider": "grok",   "short": (2.00, 6.00),  "long": (4.00, 12.00)},
}

# xAI switches to long-context rates at 200,000 input tokens. OpenAI's page
# lists long-context rates but no threshold, so we use the same, lower
# number for both: if anything, it switches to the higher rate too early.
LONG_CONTEXT = 200_000

# Where each provider lives, and which secret unlocks it.
PROVIDERS = {
    "openai": {"base_url": None, "key": "OPENAI_API_KEY"},  # None = OpenAI's default
    "grok": {"base_url": "https://api.x.ai/v1", "key": "XAI_API_KEY"},
}


class OpenAIFormat:

    # max_output_tokens caps how long one reply can be. That limits cost, but
    # it isn't a dollar ceiling: OpenAI counts the model's hidden reasoning
    # against the cap, while xAI doesn't, so Grok's reasoning can run past it.
    # The loop's budget check is what actually stops spending.
    # 16,000 is a first guess; real runs will tell us if it's wrong.
    def __init__(self, model, client=None, max_output_tokens=16_000):
        # Refuse up front, before spending a cent, if we can't price the model.
        if model not in MODELS:
            raise ValueError(f"No price on file for {model!r}. Add it to MODELS "
                             f"from the provider's pricing page. Known: {sorted(MODELS)}")
        self.model = model
        self.max_output_tokens = max_output_tokens

        # The model decides the provider, so you can't send a GPT model to
        # xAI's address by mistake. One adapter serves one provider for the
        # whole run: reasoning notes from one provider mean nothing to another.
        if client is None:
            provider = MODELS[model]["provider"]
            settings = PROVIDERS[provider]
            api_key = os.environ.get(settings["key"])
            if not api_key:
                raise RuntimeError(f"{settings['key']} isn't set, so there's no way to reach {provider}.")
            # The SDK retries rate limits and outages on its own, up to the
            # limit in config.py.
            client = OpenAI(api_key=api_key, base_url=settings["base_url"],
                            max_retries=config.MAX_RETRIES)
        self.client = client

    def reply(self, messages, offered_tools, seconds_left):
        instructions, conversation = translate_messages(messages)
        request = {
            "model": self.model,
            "instructions": instructions,
            "input": conversation,
            "max_output_tokens": self.max_output_tokens,
            # We keep the whole conversation ourselves, so the provider
            # doesn't need to. Without this, OpenAI keeps it for 30+ days.
            "store": False,
            # With storage off, the model's reasoning notes only survive to
            # the next call if the provider sends them to us, sealed, and we
            # send them back. This asks for them.
            "include": ["reasoning.encrypted_content"],
        }
        if offered_tools:
            request["tools"] = translate_tools(offered_tools)

        # The loop owns the clock. The first try and each retry get an equal
        # share of the time left, so together they can't run past the
        # run's deadline.
        per_try = seconds_left / (config.MAX_RETRIES + 1)
        response = self.client.with_options(timeout=per_try).responses.create(**request)

        # Count the money first. A reply that failed, was cut off, or came
        # back garbled may still have been billed, and it must count against
        # the budget either way.
        cost = cost_of(self.model, response.usage) if response.usage is not None else None
        try:
            # Anything other than "completed" (cut off, failed, cancelled,
            # still running) isn't an answer. Stop cleanly and say why.
            if response.status != "completed":
                details = response.error or response.incomplete_details
                raise RuntimeError(f"The model's reply didn't complete ({response.status}): {details}")
            # No usage report means no way to count the money, so stop the
            # run rather than let it continue as if the call were free.
            if cost is None:
                raise RuntimeError("The provider didn't report token usage, so the cost can't be counted.")

            items = [item.model_dump(mode="json", exclude_none=True) for item in response.output]
            calls = [{"id": item["call_id"], "name": item["name"],
                      "arguments": parse_arguments(item)}
                     for item in items if item.get("type") == "function_call"]
        except Exception as error:
            error.cost = cost or 0.0  # the loop adds this to the run's spending
            raise

        if calls:
            return {"type": "tool", "calls": calls, "cost": cost, "items": items}
        return {"type": "final", "text": response.output_text, "cost": cost, "items": items}


def translate_messages(messages):
    # House format -> provider format.
    # The system message becomes "instructions", the provider's slot for
    # standing orders. Everything else becomes the conversation.
    instructions, conversation = None, []
    for message in messages:
        role = message["role"]
        if role == "system":
            # The loop writes exactly one. A second would silently replace
            # the first, so refuse instead.
            if instructions is not None:
                raise ValueError("More than one system message; the house format allows one.")
            instructions = message["content"]
        elif role == "user":
            conversation.append({"role": "user", "content": message["content"]})
        elif role == "assistant":
            # Replay the provider's own reply exactly as it sent it.
            conversation.extend(message["content"]["items"])
        elif role == "tool":
            conversation.append({"type": "function_call_output",
                                 "call_id": message["tool_call_id"],
                                 "output": as_text(message["content"])})
        else:
            raise ValueError(f"Unknown message role: {role!r}")
    return instructions, conversation


def translate_tools(offered_tools):
    # Describe each tool the way the provider expects.
    return [{"type": "function", "name": name,
             "description": settings["purpose"],
             "parameters": settings["parameters"]}
            for name, settings in offered_tools.items()]


def parse_arguments(item):
    # The provider sends arguments as a string of JSON. Garbled JSON means we
    # can't know what the model wanted, so stop rather than guess.
    # This only checks the arguments are readable. When the loop runs the
    # tool, Python itself rejects argument names the tool doesn't take, and
    # that error goes back to the model. Value types aren't checked yet:
    # add that with the first tool that writes, spends, or sends.
    try:
        arguments = json.loads(item.get("arguments") or "{}")
    except json.JSONDecodeError:
        raise ValueError(f"The model sent garbled arguments for {item['name']}: {item['arguments']!r}")
    if not isinstance(arguments, dict):
        raise ValueError(f"The model sent arguments for {item['name']} that aren't a set of named values.")
    return arguments


def cost_of(model, usage):
    # OpenAI says input_tokens/output_tokens. xAI's docs also show the older
    # prompt_tokens/completion_tokens, so accept either.
    used = usage.model_dump()
    tokens_in = first_number(used, "input_tokens", "prompt_tokens")
    tokens_out = first_number(used, "output_tokens", "completion_tokens")
    if tokens_in is None or tokens_out is None:
        raise RuntimeError(f"Couldn't read token counts from the provider's usage report: {used}")
    # If the total is more than input plus output, the gap is output the
    # report didn't itemize (such as reasoning). Count it as output.
    total = used.get("total_tokens")
    if total:
        tokens_out = max(tokens_out, total - tokens_in)

    price_in, price_out = MODELS[model]["long" if tokens_in >= LONG_CONTEXT else "short"]
    estimate = (tokens_in * price_in + tokens_out * price_out) / 1_000_000

    # xAI also reports what it actually billed, in "ticks": 10 billion per
    # dollar (docs.x.ai/developers/cost-tracking). Count whichever is higher,
    # so the budget never counts less than was really spent.
    ticks = used.get("cost_in_usd_ticks")
    if ticks is not None:
        return max(estimate, ticks / 10_000_000_000)
    return estimate


def first_number(used, *names):
    # The first of these usage fields that the provider actually filled in.
    return next((used[name] for name in names if used.get(name) is not None), None)


def as_text(result):
    # Tools return Python values. The provider wants text.
    if isinstance(result, str):
        return result
    return json.dumps(result, default=str)
