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
#   allowed_tools - {tool name: settings}. Settings may include "purpose"
#                   (what the tool does, shown to the model) and "parameters"
#                   (a JSON Schema for its arguments).
#
# What we send back:
#   {"type": "final", "text": "...",  "cost": 0.01, "items": [...]}
#   {"type": "tool",  "calls": [...], "cost": 0.01, "items": [...]}
# "items" is the provider's raw reply. The loop stores it in the history
# untouched, and we replay it on the next call, because the provider needs
# its own earlier turns back (including any hidden "reasoning" notes).

import json
import os

from openai import OpenAI

# Dollars per 1 million tokens: (input, output). Standard tier, short context.
# Sources: developers.openai.com/api/docs/pricing and docs.x.ai/docs/models,
# checked 2026-10-20. Prices change: re-check when a bill looks wrong.
# A model that isn't listed here is refused before any money is spent, so
# the cost cap can never be quietly switched off by a missing price.
PRICES = {
    "gpt-6-astra": (10.00, 50.00),
    "gpt-6.1-sol": (2.00, 10.00),
    "gpt-6-luna": (0.10, 0.50),
    "grok-4.7": (2.00, 6.00),
}

# Where each provider lives, and which secret in .env unlocks it.
PROVIDERS = {
    "openai": {"base_url": None, "key": "OPENAI_API_KEY"},  # None = OpenAI's default
    "grok": {"base_url": "https://api.x.ai/v1", "key": "XAI_API_KEY"},
}


class OpenAIFormat:

    def __init__(self, provider, model, client=None):
        # Refuse up front, before spending a cent, if we can't price the model.
        if model not in PRICES:
            raise ValueError(f"No price on file for {model!r}. Add it to PRICES "
                             f"from the provider's pricing page. Known: {sorted(PRICES)}")
        if provider not in PROVIDERS:
            raise ValueError(f"Unknown provider {provider!r}. Use one of: {sorted(PROVIDERS)}")
        self.model = model

        # Tests pass in a fake client. Real runs build one from the secret key.
        if client is None:
            settings = PROVIDERS[provider]
            api_key = os.environ.get(settings["key"])
            if not api_key:
                raise RuntimeError(f"{settings['key']} isn't set, so there's no way to reach {provider}.")
            # The SDK retries rate limits and outages twice on its own (our limit
            # in AGENTS.md). The timeout stops one slow call from blowing
            # through the loop's time budget, which it only checks between calls.
            client = OpenAI(api_key=api_key, base_url=settings["base_url"],
                            max_retries=2, timeout=120)
        self.client = client

    def reply(self, messages, allowed_tools):
        instructions, conversation = translate_messages(messages)
        request = {"model": self.model, "instructions": instructions, "input": conversation}
        if allowed_tools:
            request["tools"] = translate_tools(allowed_tools)

        response = self.client.responses.create(**request)

        # A reply that was cut off mid-thought isn't an answer. Stop cleanly.
        if response.status == "incomplete":
            raise RuntimeError(f"The model's reply was cut off: {response.incomplete_details}")

        cost = cost_of(self.model, response.usage)
        items = [item.model_dump(mode="json", exclude_none=True) for item in response.output]

        calls = [{"id": item["call_id"], "name": item["name"],
                  "arguments": parse_arguments(item)}
                 for item in items if item.get("type") == "function_call"]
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


def translate_tools(allowed_tools):
    # Describe each tool the way the provider expects. A tool with no
    # "parameters" takes no arguments.
    return [{"type": "function", "name": name,
             "description": settings.get("purpose", ""),
             "parameters": settings.get("parameters", {"type": "object", "properties": {}})}
            for name, settings in allowed_tools.items()]


def parse_arguments(item):
    # The provider sends arguments as a string of JSON. Garbled JSON means we
    # can't know what the model wanted, so stop rather than guess.
    try:
        arguments = json.loads(item.get("arguments") or "{}")
    except json.JSONDecodeError:
        raise ValueError(f"The model sent garbled arguments for {item['name']}: {item['arguments']!r}")
    if not isinstance(arguments, dict):
        raise ValueError(f"The model sent arguments for {item['name']} that aren't a set of named values.")
    return arguments


def cost_of(model, usage):
    # No usage report means no way to count the money, so stop the run
    # rather than let it continue as if every call were free.
    if usage is None:
        raise RuntimeError("The provider didn't report token usage, so the cost can't be counted.")
    # OpenAI says input_tokens/output_tokens. xAI's docs show both those and
    # the older prompt_tokens/completion_tokens, so accept either.
    used = usage.model_dump()
    tokens_in = used.get("input_tokens", used.get("prompt_tokens"))
    tokens_out = used.get("output_tokens", used.get("completion_tokens"))
    if tokens_in is None or tokens_out is None:
        raise RuntimeError(f"Couldn't read token counts from the provider's usage report: {used}")
    # Cached-input discounts are ignored on purpose: it overstates cost
    # slightly, which errs toward stopping early rather than overspending.
    price_in, price_out = PRICES[model]
    return (tokens_in * price_in + tokens_out * price_out) / 1_000_000


def as_text(result):
    # Tools return Python values. The provider wants text.
    if isinstance(result, str):
        return result
    return json.dumps(result, default=str)
