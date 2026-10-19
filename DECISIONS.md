# Decisions

One line each: what we decided, and why. Newest at the bottom. To change a decision, add a new line that says so; don't delete the old one.

- 2026-10-19 — One hand-written harness, no agent framework. Jon is building it to understand the loop well enough to teach it.
- 2026-10-19 — An agent is a folder of plain-text files run by the shared harness, not its own codebase. The hundredth agent should be a folder, not new code.
- 2026-10-19 — First agent is the researcher: read-only, easy to judge, exercises the whole loop, and useful to Jon this week.
- 2026-10-19 — Python 3.12, `uv`, and Claude through the `anthropic` package. Standard and simple; one package manager.
- 2026-10-19 — Web search and fetch use Anthropic's built-in tools. No new account or key, billed on the same Anthropic account ($10 per 1,000 searches as of Oct 2026). Tradeoff: they run on Anthropic's side, so the loop receives their results instead of running them.
- 2026-10-19 — The permission boundary is authorization, not location: the task, the tools and folders in `tools.yaml`, and the budget. Reading the web is inside it; messaging a human is not.
- 2026-10-19 — Ask-first rules exist twice: as words in AGENTS.md and as a code gate in the harness. Instructions are requests; only code is a lock.
- 2026-10-19 — Handoffs are files, not services. The receiver checks completed work before reusing it.
- 2026-10-19 — Runtime output (`runs/`, `briefs/`, `agents/*/memory/`) is gitignored by default. Being inside the repo doesn't make it safe to share.
- 2026-10-19 — One instruction file for every coding agent: AGENTS.md, plus a CLAUDE.md that imports it. Codex reads AGENTS.md natively; the import makes sure every Claude Code session does too.
- 2026-10-19 — Replaces "Claude through the `anthropic` package" above: the brain is swappable (Claude, OpenAI, or Grok), chosen per run, through one adapter per API format. Jon expects to switch models day to day. Grok uses OpenAI's format, so three brains need two adapters.
- 2026-10-19 — Replaces "Anthropic's built-in tools" above: search and fetch are tools our loop runs itself, through one search service and plain web requests. Each provider's built-in search works differently and only with its own models; running our own gives every model the same tools, keeps the citation check to one piece of code, and lets Jon watch the loop do the work. Cost: one more sign-up and key.
- 2026-10-19 — Recipes live in `WORKFLOWS.md`: what Jon can ask for, which agents do it, in what order. Every agent must serve a recipe, so agents get built for real work, not to fill an org chart.
- 2026-10-19 — The owner picks the team per task: it starts from the recipe's team, writes a plan with its reasons, and records afterward whether another team would have done better. Split work when splitting improves the result (independent parts, different tools, an independent check, too much material for one agent); a tie goes to one agent, because multi-agent runs cost far more tokens (Anthropic measured about 15× a chat) and every handoff loses context. Many tasks of one kind means copies of one agent, not new agents.
