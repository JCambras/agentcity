# AGENTCITY — RUN LIMITS
#
# The numbers behind the Limits section of AGENTS.md. The loop reads them
# from here, so this is the one place to change them.
#
# Restaurant analogy: the owner's rules for a single service. How many
# rounds, how long, and how much the ingredients may cost.

MAX_STEPS = 25      # rounds of "ask the model, run the tools it wants"
MAX_SECONDS = 350   # the agent's working time; waiting for your yes or no doesn't count
MAX_COST = 2.00     # dollars, as counted by the model adapter
MAX_RETRIES = 2     # retries for a failed model call (rate limit, outage)

# The brain a run uses unless you pick another with --model. Sonnet is a
# middle ground: much cheaper than Opus, stronger than Haiku. Any model
# listed in harness/adapters/ works.
DEFAULT_MODEL = "claude-sonnet-5-5"
