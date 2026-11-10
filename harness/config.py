# AGENTCITY — RUN LIMITS
#
# The numbers behind the Limits section of AGENTS.md. The loop reads them
# from here, so this is the one place to change them.
#
# Restaurant analogy: the owner's rules for a single service. How many
# rounds, how long, how much the ingredients may cost, and how big a
# delivery the kitchen accepts at once.

MAX_STEPS = 25      # rounds of "ask the model, run the tools it wants"
MAX_SECONDS = 350   # wall-clock time for the whole run
MAX_COST = 2.00     # dollars, as counted by the model adapter
MAX_RETRIES = 2     # retries for a failed model call (rate limit, outage)

# Characters of tool results the model is sent per round, shared equally by
# that round's tool calls. Anything longer is cut, with a note saying so.
# Why it exists: the model pays to read every character, on this call and
# every later one, and the loop's cost forecast can't see a huge result
# coming. Uncapped, one 2 MB web page could cost more than the whole $2
# budget in a single call. 100,000 characters is very roughly 30,000 tokens.
# It's a first guess; real runs will tell us if it's wrong.
MAX_RESULT_CHARS = 100_000

# The brain a run uses unless you pick another with --model. Sonnet is a
# middle ground: much cheaper than Opus, stronger than Haiku. Any model
# listed in harness/adapters/ works.
DEFAULT_MODEL = "claude-sonnet-5-5"
