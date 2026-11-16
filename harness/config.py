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


# THE WEBSITE COUNTER (harness/web.py)
#
# A visitor to the Cambras website can order a pre-meeting brief with nobody
# at the keyboard, so every limit here is tighter than a Terminal run's.
#
# Restaurant analogy: the walk-up counter's menu is shorter and its portions
# smaller than the dining room's, because you aren't there to watch the bill.

COUNTER_MAX_STEPS = 8       # rounds for one visitor's brief
COUNTER_MAX_SECONDS = 200   # must stay under the host's 300-second limit
COUNTER_MAX_COST = 0.75     # dollars for one visitor's brief
COUNTER_MAX_PAGES = 8       # pages the stand-in owner will allow
COUNTER_MAX_SEARCHES = 2    # searches the stand-in owner will allow

# Orders a day (the day turns over at midnight UTC). Worst case in a day:
# COUNTER_PER_DAY x COUNTER_MAX_COST, which is $15 at these numbers.
COUNTER_PER_VISITOR = 5
COUNTER_PER_DAY = 20

# Only pages on these websites may place an order. The second line is a
# pattern for the Cambras website's private preview addresses on Vercel.
COUNTER_ORIGINS = ["https://cambrastechnologies.com", "https://www.cambrastechnologies.com"]
COUNTER_PREVIEW_ORIGINS = r"https://cambras-website-[a-z0-9-]+-jonathan-cambras-projects\.vercel\.app"
