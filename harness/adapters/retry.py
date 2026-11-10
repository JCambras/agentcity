# AGENTCITY — ONE MODEL CALL, INSIDE A DEADLINE
#
# Purpose:
# Make one model call, retrying quick failures, without ever running past
# the time the loop allows. Both adapters use it.
#
# Restaurant analogy:
# The phone line to the chef. If the line is busy, hang up and redial a
# couple of times. But if the chef picks up and is still talking when
# service ends, redialing won't help: there's no service left to talk in.
#
# Why we do this ourselves and don't use the SDKs' built-in retries:
# The SDKs give every try the same fixed time limit, and they retry a call
# that timed out. To keep three tries inside one deadline, each try could
# only have a third of the time left. So a long answer late in a run was
# cut off early, then cut off twice more, and each of those tries may have
# been billed without the loop ever seeing a price. Here instead:
#   - Each try may use ALL the time that's left.
#   - A timeout is never retried. It used up the clock, so a retry couldn't
#     finish either.
#   - Quick failures (rate limit, overloaded, server error, dropped
#     connection) are retried up to config.MAX_RETRIES times, while there's
#     still time.
# The Anthropic and OpenAI SDKs name their errors the same way, so one
# helper serves both: the adapter passes in its SDK as `sdk`.

import time

from harness import config

# No point redialing with less than this much time left to talk.
SHORTEST_USEFUL_TRY = 1.0


def call_within(seconds_left, sdk, attempt):
    # attempt(timeout) makes ONE try and gives up after `timeout` seconds.
    deadline = time.monotonic() + seconds_left
    retries = 0
    while True:
        try:
            return attempt(deadline - time.monotonic())
        except Exception as error:
            pause = pause_before_retry(error, retries, sdk)
            out_of_retries = retries >= config.MAX_RETRIES
            out_of_time = time.monotonic() + (pause or 0) + SHORTEST_USEFUL_TRY >= deadline
            if pause is None or out_of_retries or out_of_time:
                raise
        time.sleep(pause)
        retries += 1


def pause_before_retry(error, retries, sdk):
    # How long to wait before trying again, or None for "don't retry".
    # A timeout is checked first: the SDKs file it under connection
    # problems, but it's the one connection problem a retry can't fix.
    if isinstance(error, sdk.APITimeoutError):
        return None
    if isinstance(error, sdk.APIStatusError):
        # 429 = slow down, 5xx = the provider's side broke or is overloaded,
        # 408/409 = the provider asks for a retry. Everything else (a bad
        # key, a bad request) would fail the same way again.
        code = error.status_code
        if not (code in (408, 409, 429) or code >= 500):
            return None
    elif not isinstance(error, sdk.APIConnectionError):
        return None

    # If the provider says how long to wait, believe it. Otherwise wait a
    # little longer each time: 1 second, then 2, then 4.
    try:
        return max(0.0, float(error.response.headers.get("retry-after")))
    except (AttributeError, TypeError, ValueError):
        return float(2 ** retries)
