# AGENTCITY — SHARED AGENT LOOP
#
# Purpose:
# Run any AgentCity agent using the same process.
#
# Restaurant analogy:
# This is the kitchen's standard operating procedure.
# Every chef follows it, regardless of their specialty.
#
# Who says what about a tool. There are two lists, and they answer
# different questions:
#   tools          - THE EQUIPMENT. What each tool is, written once, next to
#                    its code:
#                      {"search": {"run": <function>,
#                                  "purpose": "Search the web.",
#                                  "parameters": <JSON Schema of its arguments>}}
#                    A tool that takes no arguments still says so:
#                      "parameters": {"type": "object", "properties": {}}
#   agent["tools"] - THE BADGE. Which tools this agent may use, and whether
#                    to ask the owner first:
#                      {"search": {"ask_first": False}}
# An agent never re-describes a tool. So the hundredth agent's badge is a
# short list of names, and a tool's description can't drift between agents.
#
# Contract with the model adapter. model.reply(messages, offered_tools, seconds_left)
# gets the purpose and parameters of the tools on this agent's badge,
# must finish within seconds_left, retries included, and returns:
#   {"type": "final", "text": "...", "cost": 0.01}
#   {"type": "tool", "calls": [{"id": .., "name": .., "arguments": {..}}, ..], "cost": 0.01}
# "cost" is required (dollars for that call). If a call fails after the provider
# billed it, the adapter puts that amount on the error as `cost` so it still
# counts against the budget. The adapter validates the provider's
# output into this shape, and translates `messages` back into the provider's
# format. Tool `content` is already text, cut to size (see STEP 11), so
# every model is handed exactly the same thing.
# Tool messages carry two extra keys for the receipt (outcome, decision);
# the adapter ignores them.
#
# Returns a TICKET:
#   status   - "done" if the meal was served, "stopped" if the kitchen halted
#   text     - the finished meal, or the reason the kitchen stopped
#   steps    - how many rounds the chef took
#   seconds  - how long the agent worked. Time spent waiting for the owner
#              to answer an approval isn't counted (see the clock, below)
#   cost     - dollars spent, as reported by the adapter
#   messages - the full conversation, which doubles as the receipt

import json
import threading
import time

from harness import config

# What the chef is told on the last round a budget allows.
LAST_CALL = ("Last call: this is your final round, and there is no budget for another. "
             "Write your complete answer now, from what you have already learned. "
             "Do not ask for any tools; nothing could run them. "
             "Say what is unfinished and what you would need to continue.")


def default_policy(agent, task, name, arguments):
    # THE PERMISSION DESK
    # One place decides "allow", "ask" or "block" for a specific call.
    # A chef may be cleared for the knife; this is where you say which cuts.
    # Grow this (paths, amounts, task scope) without touching the loop.
    settings = agent["tools"].get(name)
    if settings is None:
        return "block"
    return "ask" if settings.get("ask_first", True) else "allow"


class OutOfTime(Exception):
    # A tool was still running when the run's time ran out.
    pass


def run_with_deadline(function, arguments, seconds):
    # THE KITCHEN TIMER
    # Run one tool, but stop waiting for it after `seconds`.
    #
    # The tool runs on a helper thread (a second pair of hands) while the
    # loop watches the clock. Python has no safe way to yank a running
    # function to a halt, so when time is up the loop walks away rather than
    # wait forever on, say, a web page that never loads. The abandoned tool
    # is cleaned up when the program exits. Until then it may still finish
    # what it was doing, which is why the loop says so in the transcript.
    box = {}

    def work():
        try:
            box["result"] = function(**arguments)
        except Exception as error:
            box["error"] = error

    helper = threading.Thread(target=work, daemon=True)
    helper.start()
    helper.join(max(seconds, 0))
    if helper.is_alive():
        raise OutOfTime()
    if "error" in box:
        raise box["error"]
    return box["result"]


def as_text(result):
    # Tools return Python values. Models read text.
    if isinstance(result, str):
        return result
    return json.dumps(result, default=str)


def cut_to_size(text, limit):
    # PORTION CONTROL
    # Keep the first `limit` characters and say plainly that the rest was
    # left out, so the model knows it's looking at part of something and can
    # ask for less instead of assuming it saw everything.
    if len(text) <= limit:
        return text
    return (text[:limit] + f"\n[Cut off here. This result was {len(text):,} characters and "
            f"only the first {limit:,} are shown. Ask for something narrower to see the rest.]")


def run_agent(task, agent, model, tools, request_approval,
              max_steps=config.MAX_STEPS, max_seconds=config.MAX_SECONDS,
              max_cost=config.MAX_COST, max_result_chars=config.MAX_RESULT_CHARS,
              policy=default_policy):

    # STEP 1: RECEIVE THE ORDER
    # First Mate has assigned a task to an agent.

    messages = [
        {"role": "system", "content": agent["instructions"]},
        {"role": "user", "content": task},
    ]
    allowed_tools = agent["tools"]
    step, started, spent, last_cost, last_round = 0, time.monotonic(), 0.0, 0.0, 0.0

    # THE CLOCK
    # The time limit is on the agent's work, not on the owner's attention.
    # While the owner is deciding on an approval, the clock is paused:
    # `waited` adds up those pauses, and they're taken back out below.
    # Otherwise a slow "yes" would end the run right after the approved
    # action went through, before the agent could report on it.
    waited = 0.0

    def worked():
        return time.monotonic() - started - waited

    def ask_owner(name, arguments):
        nonlocal waited
        asked = time.monotonic()
        try:
            return request_approval(name, arguments)
        finally:
            waited += time.monotonic() - asked

    def finish(status, text):
        return {"status": status, "text": text, "steps": step,
                "seconds": round(worked(), 1), "cost": round(spent, 4),
                "messages": messages}

    # STEP 2: INSPECT THE KITCHEN BEFORE SERVICE
    # Every tool on the chef's badge must exist, and must come with its
    # manual: what it's for and what arguments it takes. Check once, up
    # front, instead of discovering a problem halfway through the meal.
    # A tool with no manual would be shown to the model as taking no
    # arguments, and the model would call it empty-handed all night.

    missing = [name for name in allowed_tools if name not in tools]
    if missing:
        return finish("stopped", f"Tools not available: {missing}")
    incomplete = [name for name in allowed_tools
                  if not (isinstance(tools[name], dict)
                          and callable(tools[name].get("run"))
                          and tools[name].get("purpose")
                          and isinstance(tools[name].get("parameters"), dict))]
    if incomplete:
        return finish("stopped", f"Tools missing a run function, purpose or parameters: {incomplete}")

    # What the model gets to see: the manual for the tools on this badge,
    # and nothing about the tools that aren't.
    offered_tools = {name: {"purpose": tools[name]["purpose"],
                            "parameters": tools[name]["parameters"]}
                     for name in allowed_tools}

    # STEP 3: START SERVICE
    # Let the agent work, but cap rounds, time and money.

    for step in range(1, max_steps + 1):

        # STEP 4: CHECK THE BUDGET
        # Rounds don't tell you what the ingredients cost. Each call re-sends
        # the whole conversation, so the next call usually costs at least as
        # much as the last. Stop before a call that would likely go over,
        # not after.

        seconds_left = max_seconds - worked()
        if seconds_left <= 0:
            return finish("stopped", "Time budget exhausted.")
        if spent > max_cost:
            return finish("stopped", "Cost budget exhausted.")
        if spent + last_cost > max_cost:
            return finish("stopped", "Cost budget nearly exhausted: the next call would likely go over.")

        # LAST CALL
        # The chef can't see the meters. If no budget is left for another
        # round like the last one, say so now, so it plates what it has
        # instead of starting a dish it can't finish.

        # (Rounds are timed on the paused clock, like everything else: a
        # round where the owner took a while to approve wasn't a slow round.)
        round_started = worked()
        if step == max_steps:
            last_call = "Maximum steps reached."
        elif spent + 2 * last_cost > max_cost:
            last_call = "Cost budget nearly exhausted: the next call would likely go over."
        elif seconds_left < 2 * last_round:
            last_call = "Time budget nearly exhausted: the next round would likely go over."
        else:
            last_call = None
        if last_call:
            messages.append({"role": "user", "content": LAST_CALL})

        # STEP 5: ASK THE CHEF WHAT TO DO
        # If the model itself fails (outage, rate limit), stop cleanly. A
        # failed call can still be billed, so count whatever it cost.

        try:
            response = model.reply(messages, offered_tools, seconds_left)
        except Exception as error:
            spent += getattr(error, "cost", 0)
            return finish("stopped", f"Model call failed: {error}")

        # Every call must say what it cost. A missing cost would look free,
        # and the cost budget would never run out.
        if "cost" not in response:
            return finish("stopped", "The model adapter didn't report the call's cost.")
        spent += response["cost"]
        last_cost = response["cost"]

        # Every reply enters the history with its structure intact, final
        # answers included, so the receipt shows how the meal ended.
        messages.append({"role": "assistant", "content": response})

        # STEP 6: CHECK IF THE MEAL IS FINISHED

        kind = response.get("type")
        if kind == "final":
            return finish("done", response.get("text", ""))

        calls = response.get("calls")
        if kind != "tool" or not calls:
            return finish("stopped", f"Unexpected model response: {kind!r}")

        # STEP 7: WORK THROUGH THE BATCH
        # Every requested call gets a result in the history, even when the
        # kitchen is halting, so the transcript stays complete and replayable.
        # A chef that asks for tools on the last call gets none run: nothing
        # could use the results, so the kitchen closes for the budget reason.

        halt = last_call

        # One tray per round: this round's results share a fixed allowance
        # of characters, split equally. One call gets the whole tray; ten
        # calls get a tenth each. However many tools the model asks for at
        # once, a round can only add so much to the bill.
        share = max_result_chars // len(calls)

        for call in calls:
            name, arguments = call["name"], call.get("arguments") or {}

            # The time limit is checked before every tool, not just once a
            # round: don't start a tool there's no time left to wait for.
            if not halt and max_seconds - worked() <= 0:
                halt = "Time budget exhausted."
            decision = None if halt else policy(agent, task, name, arguments)

            if halt:
                outcome, result = "skipped", f"Not run: {halt}"

            # STEP 8: ASK THE OWNER, IF THE PERMISSION DESK SAYS SO
            # A refusal goes back to the chef as information, not as a shutdown.
            # The clock is paused while the owner decides (see THE CLOCK).

            elif decision == "ask" and not ask_owner(name, arguments):
                outcome, result = "denied", (f"The owner declined {name}. Do not retry it; "
                                             "try another approach or explain what you need.")

            # STEP 9: USE THE EQUIPMENT
            # Bad arguments, wrong argument names and runtime errors all land
            # in the same place, and all go back to the chef so it can adjust.
            # A tool that's still running when the run's time is up is
            # different: the run stops, and the transcript says the tool may
            # still finish, so nobody repeats it without checking.

            elif decision in ("allow", "ask"):
                try:
                    outcome, result = "ok", run_with_deadline(tools[name]["run"], arguments,
                                                              max_seconds - worked())
                except OutOfTime:
                    outcome, result = "timed_out", (f"{name} was still running when the run's time ran out. "
                                                    "It may still finish: check before doing it again.")
                    halt = f"Time budget exhausted: {name} was still running."
                except Exception as error:
                    outcome, result = "failed", f"Error: {name} failed: {error}"

            # STEP 10: BLOCK
            # "block", or anything the desk didn't explicitly allow, fails closed.
            # This is a security boundary: finish the batch's bookkeeping, then stop.

            else:
                outcome, result = "blocked", f"{name} is outside this agent's authority."
                halt = f"Blocked: {name}."

            # STEP 11: PLATE THE RESULT
            # Whatever happened goes into the history as text, cut to this
            # call's share of the tray. Error messages are cut too: a failed
            # fetch can carry a whole web page inside its error.

            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": cut_to_size(as_text(result), share),
                             "outcome": outcome, "decision": decision})

        if halt:
            return finish("stopped", halt)
        last_round = worked() - round_started

    # STEP 12: CLOSE THE KITCHEN
    # Prevent an agent from running indefinitely.

    return finish("stopped", "Maximum steps reached.")
