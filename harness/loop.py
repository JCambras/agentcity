# AGENTCITY — SHARED AGENT LOOP
#
# Purpose:
# Run any AgentCity agent using the same process.
#
# Restaurant analogy:
# This is the kitchen's standard operating procedure.
# Every chef follows it, regardless of their specialty.
#
# Contract with the model adapter. model.reply(messages, allowed_tools, seconds_left)
# must finish within seconds_left, retries included, and returns:
#   {"type": "final", "text": "...", "cost": 0.01}
#   {"type": "tool", "calls": [{"id": .., "name": .., "arguments": {..}}, ..], "cost": 0.01}
# "cost" is required (dollars for that call). If a call fails after the provider
# billed it, the adapter puts that amount on the error as `cost` so it still
# counts against the budget. The adapter validates the provider's
# output into this shape, and translates `messages` back into the provider's
# format, serializing tool `content` (raw Python) however that provider wants it.
# Tool messages carry two extra keys for the receipt (outcome, decision);
# the adapter ignores them.
#
# Returns a TICKET:
#   status   - "done" if the meal was served, "stopped" if the kitchen halted
#   text     - the finished meal, or the reason the kitchen stopped
#   steps    - how many rounds the chef took
#   seconds  - how long the agent worked. Time the owner spends answering an
#              approval prompt isn't counted (see owner_approves, below)
#   cost     - dollars spent, as reported by the adapter
#   messages - the full conversation, which doubles as the receipt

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


def run_agent(task, agent, model, tools, request_approval,
              max_steps=config.MAX_STEPS, max_seconds=config.MAX_SECONDS,
              max_cost=config.MAX_COST, policy=default_policy):

    # STEP 1: RECEIVE THE ORDER
    # First Mate has assigned a task to an agent.

    messages = [
        {"role": "system", "content": agent["instructions"]},
        {"role": "user", "content": task},
    ]
    allowed_tools = agent["tools"]
    step, started, spent, last_cost, last_round = 0, time.monotonic(), 0.0, 0.0, 0.0

    def finish(status, text):
        return {"status": status, "text": text, "steps": step,
                "seconds": round(time.monotonic() - started, 1), "cost": round(spent, 4),
                "messages": messages}

    def owner_approves(name, arguments):
        # THE CLOCK STOPS WHILE THE OWNER DECIDES
        # The time limit is for the chef's work. Minutes the owner spends
        # reading an approval prompt aren't the chef's, so they're handed back.
        nonlocal started, round_started
        asked = time.monotonic()
        try:
            return request_approval(name, arguments)
        finally:
            waited = time.monotonic() - asked
            started, round_started = started + waited, round_started + waited

    # STEP 2: INSPECT THE KITCHEN BEFORE SERVICE
    # Every tool on the chef's badge must exist. Check once, up front,
    # instead of discovering a missing tool halfway through the meal.

    missing = [name for name in allowed_tools if name not in tools]
    if missing:
        return finish("stopped", f"Tools not available: {missing}")

    # STEP 3: START SERVICE
    # Let the agent work, but cap rounds, time and money.

    for step in range(1, max_steps + 1):

        # STEP 4: CHECK THE BUDGET
        # Rounds don't tell you what the ingredients cost. Each call re-sends
        # the whole conversation, so the next call usually costs at least as
        # much as the last. Stop before a call that would likely go over,
        # not after.

        seconds_left = max_seconds - (time.monotonic() - started)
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

        round_started = time.monotonic()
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
            response = model.reply(messages, allowed_tools, seconds_left)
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

        for call in calls:
            name, arguments = call["name"], call.get("arguments") or {}
            decision = None if halt else policy(agent, task, name, arguments)

            if halt:
                outcome, result = "skipped", f"Not run: {halt}"

            # STEP 8: ASK THE OWNER, IF THE PERMISSION DESK SAYS SO
            # A refusal goes back to the chef as information, not as a shutdown.

            elif decision == "ask" and not owner_approves(name, arguments):
                outcome, result = "denied", (f"The owner declined {name}. Do not retry it; "
                                             "try another approach or explain what you need.")

            # STEP 9: USE THE EQUIPMENT
            # Bad arguments, wrong argument names and runtime errors all land
            # in the same place, and all go back to the chef so it can adjust.

            elif decision in ("allow", "ask"):
                try:
                    outcome, result = "ok", tools[name](**arguments)
                except Exception as error:
                    outcome, result = "failed", f"Error: {name} failed: {error}"

            # STEP 10: BLOCK
            # "block", or anything the desk didn't explicitly allow, fails closed.
            # This is a security boundary: finish the batch's bookkeeping, then stop.

            else:
                outcome, result = "blocked", f"{name} is outside this agent's authority."
                halt = f"Blocked: {name}."

            messages.append({"role": "tool", "tool_call_id": call["id"],
                             "content": result, "outcome": outcome, "decision": decision})

        if halt:
            return finish("stopped", halt)
        last_round = time.monotonic() - round_started

    # STEP 11: CLOSE THE KITCHEN
    # Prevent an agent from running indefinitely.

    return finish("stopped", "Maximum steps reached.")
