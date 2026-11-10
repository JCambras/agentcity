# AGENTCITY — CLAUDE-FORMAT ADAPTER (Anthropic's Claude)
#
# Purpose:
# Let the loop talk to Claude, through Anthropic's Messages API.
#
# Restaurant analogy:
# The loop writes tickets in the house format. This adapter is the
# interpreter who carries each ticket to a chef who speaks another language,
# then brings the answer back in the house format. It's the twin of
# openai_format.py: same job, same shape, different language.
#
# Why Claude needs its own adapter (and can't share OpenAI's):
# Claude's format differs in ways that matter. Standing orders go in a
# separate "system" field. Every tool result from one batch must come back
# in a single user message, right after the call. Results can be flagged as
# errors. And replies arrive as "content blocks," not "items." Checked
# against Anthropic's docs on 2026-10-21.
#
# What the loop sends us (see loop.py):
#   messages      - the conversation so far, in the house format
#   allowed_tools - {tool name: settings}. Settings may include "purpose"
#                   (what the tool does, shown to the model) and "parameters"
#                   (a JSON Schema for its arguments).
#
# What we send back:
#   {"type": "final", "text": "...",  "cost": 0.01, "blocks": [...]}
#   {"type": "tool",  "calls": [...], "cost": 0.01, "blocks": [...]}
# "blocks" is Claude's raw reply. The loop stores it in the history
# untouched, and we replay it on the next call, because Claude needs its own
# earlier turns back exactly, including any "thinking" notes and their
# signatures. The OpenAI adapter calls its copy "items." The different name
# is on purpose: if one adapter were ever handed the other's history, it
# would fail loudly on the missing key instead of sending gibberish.

import json
import os

from anthropic import Anthropic

from harness import config

# Every Claude model we can use, and what it costs.
# Prices are dollars per 1 million tokens: (input, output).
#
# Source, checked 2026-10-21: platform.claude.com/docs/en/about-claude/pricing
# (standard tier). Model IDs from platform.claude.com/docs/en/about-claude/models/overview.
#
# Prompt caching is on (see reply()), so most of each prompt is a cache
# read. Reads are priced at their real discount ("cache_read", a fraction of
# the input price). Counting them at full price would make the budget see
# about five times what we actually spend, and stop runs early for nothing.
# Everything else leans high, like the OpenAI adapter:
#   - Cache writes are priced by lifetime, from the usage report: 1.25x input
#     for 5-minute entries, 2x for 1-hour ones. Any write the report doesn't
#     label as 5-minute is priced at 2x.
#   - Haiku is the only model with a long-prompt rate. Above LONG_PROMPT
#     tokens of input (cache included), every token in that call is priced long.
#
# A model that isn't listed here is refused before any money is spent, so
# the cost cap can never be quietly switched off by a missing price.
MODELS = {
    "claude-fable-5-1":  {"short": (10.00, 50.00), "cache_read": 0.025},
    "claude-opus-5-5":   {"short": (4.00, 20.00), "cache_read": 0.05},
    "claude-sonnet-5-5": {"short": (2.00, 10.00), "cache_read": 0.05},
    "claude-haiku-5-5":  {"short": (0.10, 0.50), "long": (0.50, 2.50), "cache_read": 0.10},
}

LONG_PROMPT = 100_000

# What a cache write costs, as a multiple of the input price.
CACHE_WRITE_5_MINUTES = 1.25
CACHE_WRITE_1_HOUR = 2


class ClaudeFormat:

    # max_tokens caps how long one reply can be. Claude requires it on every
    # request. It limits cost, but it isn't a dollar ceiling; the loop's
    # budget check is what actually stops spending. 16,000 matches the
    # OpenAI adapter's first guess; real runs will tell us if it's wrong.
    def __init__(self, model, client=None, max_tokens=16_000):
        # Refuse up front, before spending a cent, if we can't price the model.
        if model not in MODELS:
            raise ValueError(f"No price on file for {model!r}. Add it to MODELS "
                             f"from Anthropic's pricing page. Known: {sorted(MODELS)}")
        self.model = model
        self.max_tokens = max_tokens

        if client is None:
            api_key = os.environ.get("ANTHROPIC_API_KEY")
            if not api_key:
                raise RuntimeError("ANTHROPIC_API_KEY isn't set, so there's no way to reach Claude.")
            # The SDK retries rate limits and outages on its own, up to the
            # limit in config.py.
            client = Anthropic(api_key=api_key, max_retries=config.MAX_RETRIES)
        self.client = client

    def reply(self, messages, allowed_tools, seconds_left):
        instructions, conversation = translate_messages(messages)
        request = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "messages": conversation,
            # Every round re-sends the whole conversation, and most of it is
            # what Claude read last round. Caching lets Claude reuse that at a
            # fraction of the price, so each round pays full-ish price only
            # for what's new: about 80% off a typical research run.
            # "Automatic" caching moves the bookmark forward on its own as the
            # conversation grows. The default 5-minute lifetime is plenty: a
            # run is capped at 350 seconds, and each use resets the clock.
            "cache_control": {"type": "ephemeral"},
        }
        # Each request carries the whole conversation; Anthropic doesn't keep
        # a copy for us to pick up later, so there's no "store" switch to turn off.
        if instructions is not None:
            request["system"] = instructions
        if allowed_tools:
            request["tools"] = translate_tools(allowed_tools)

        # The loop owns the clock. The first try and each retry get an equal
        # share of the time left, so together they can't run past the
        # run's deadline.
        per_try = seconds_left / (config.MAX_RETRIES + 1)
        response = self.client.with_options(timeout=per_try).messages.create(**request)

        # Count the money first. A reply that was cut off, refused, or came
        # back garbled was still billed, and it must count against the
        # budget either way.
        cost = cost_of(self.model, response.usage) if response.usage is not None else None
        try:
            # No usage report means no way to count the money, so stop the
            # run rather than let it continue as if the call were free.
            if cost is None:
                raise RuntimeError("The provider didn't report token usage, so the cost can't be counted.")

            blocks = [block.model_dump(mode="json", exclude_none=True) for block in response.content]

            # Claude says why it stopped. Only two reasons are usable:
            #   tool_use              - it wants tools run
            #   end_turn/stop_sequence - it finished its answer
            # Anything else (cut off at max_tokens, a refusal, a full context
            # window, a pause) isn't an answer. Stop cleanly and say why.
            reason = response.stop_reason
            if reason == "tool_use":
                calls = [{"id": block["id"], "name": block["name"],
                          "arguments": check_arguments(block)}
                         for block in blocks if block["type"] == "tool_use"]
            elif reason in ("end_turn", "stop_sequence"):
                calls = []
            else:
                raise RuntimeError(f"The model's reply didn't complete ({reason}).")
        except Exception as error:
            error.cost = cost or 0.0  # the loop adds this to the run's spending
            raise

        if calls:
            return {"type": "tool", "calls": calls, "cost": cost, "blocks": blocks}
        text = "\n".join(block["text"] for block in blocks if block["type"] == "text")
        return {"type": "final", "text": text, "cost": cost, "blocks": blocks}


def translate_messages(messages):
    # House format -> Claude's format.
    # The system message becomes "system", Claude's slot for standing
    # orders. Everything else becomes the conversation.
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
            if conversation and conversation[-1]["role"] == "user":
                # Claude wants one user turn at a time. A note that follows a
                # batch of tool results (the loop's last call) joins that
                # message, after the results: Claude requires that order.
                previous = conversation[-1]["content"]
                if isinstance(previous, str):
                    previous = conversation[-1]["content"] = [{"type": "text", "text": previous}]
                previous.append({"type": "text", "text": message["content"]})
            else:
                conversation.append({"role": "user", "content": message["content"]})
        elif role == "assistant":
            # Replay Claude's own reply exactly as it sent it.
            conversation.append({"role": "assistant", "content": message["content"]["blocks"]})
        elif role == "tool":
            # Claude wants every result from one batch in a single user
            # message, immediately after the reply that asked for them.
            # The loop writes a batch's results one after another, so the
            # first result opens that message and the rest join it.
            if conversation[-1]["role"] == "assistant":
                conversation.append({"role": "user", "content": []})
            conversation[-1]["content"].append({
                "type": "tool_result",
                "tool_use_id": message["tool_call_id"],
                "content": as_text(message["content"]),
                # Claude lets us flag a result as an error: the tool failed,
                # or Jon said no, or it never ran. The text says which.
                "is_error": message["outcome"] != "ok",
            })
        else:
            raise ValueError(f"Unknown message role: {role!r}")
    return instructions, conversation


def translate_tools(allowed_tools):
    # Describe each tool the way Claude expects. A tool with no
    # "parameters" takes no arguments.
    return [{"name": name,
             "description": settings.get("purpose", ""),
             "input_schema": settings.get("parameters", {"type": "object", "properties": {}})}
            for name, settings in allowed_tools.items()]


def check_arguments(block):
    # Claude sends arguments already unpacked, as a set of named values,
    # so there's no JSON to garble. Still, anything else means we can't
    # know what the model wanted, so stop rather than guess.
    # As in the OpenAI adapter, value types aren't checked yet: add that
    # with the first tool that writes, spends, or sends.
    arguments = block.get("input", {})
    if not isinstance(arguments, dict):
        raise ValueError(f"The model sent arguments for {block['name']} that aren't a set of named values.")
    return arguments


def cost_of(model, usage):
    used = usage.model_dump()
    tokens_in, tokens_out = used.get("input_tokens"), used.get("output_tokens")
    if tokens_in is None or tokens_out is None:
        raise RuntimeError(f"Couldn't read token counts from the provider's usage report: {used}")
    # Claude reports the prompt in three parts that add up to the whole:
    # read from the cache, written to it, and neither (input_tokens).
    cache_read = used.get("cache_read_input_tokens") or 0
    cache_written = used.get("cache_creation_input_tokens") or 0
    # The breakdown says how many writes were 5-minute entries. Price those
    # at 1.25x and everything else written at 2x, so a missing breakdown
    # can only make the count higher, never lower.
    written_5m = (used.get("cache_creation") or {}).get("ephemeral_5m_input_tokens") or 0
    written_other = max(0, cache_written - written_5m)

    # Haiku's long-prompt rate is decided by the whole prompt, cache included.
    prompt = tokens_in + cache_read + cache_written
    prices = MODELS[model]
    price_in, price_out = prices["long" if "long" in prices and prompt > LONG_PROMPT else "short"]

    dollars = (tokens_in * price_in
               + cache_read * price_in * prices["cache_read"]
               + written_5m * price_in * CACHE_WRITE_5_MINUTES
               + written_other * price_in * CACHE_WRITE_1_HOUR
               + tokens_out * price_out)
    return dollars / 1_000_000


def as_text(result):
    # Tools return Python values. Claude wants text.
    if isinstance(result, str):
        return result
    return json.dumps(result, default=str)
