# Decisions

What we decided and why, newest at the bottom.

- 2026-10-19 — We write the harness (the loop) ourselves, with no agent framework, so Jon understands it.
- 2026-10-19 — One shared loop runs every agent; an agent is a folder of plain-text files, not its own codebase.
- 2026-10-19 — The first agent is a researcher.
- 2026-10-19 — One instruction file, AGENTS.md, for every coding agent (Claude Code, Codex, Grok); CLAUDE.md just imports it.
- 2026-10-19 — The brain is swappable: Claude, OpenAI, or Grok, chosen per run, because Jon may use a different one on any given day.
- 2026-10-19 — Permissions are by authorization, not location: agents work on their own within their approved task, tools, data, and budget, and ask Jon before anything outside that or anything that needs his judgment.
- 2026-10-19 — Run logs and private memory stay out of version control by default.
- 2026-10-19 — Bring in open-source tooling instead of writing our own, except the loop. Ask Jon before anything copyleft, because Agentcity may be sold.
- 2026-10-19 — A coordinator agent picks the team for each task, like First Mate. Jon sees outcomes, not every plan and handoff. Hindsight — would a different team have done better? — feeds future choices.
- 2026-10-20 — OpenAI and Grok are reached through OpenAI's Responses API, not Chat Completions: OpenAI's newest models need it for tool calls, and xAI calls Chat Completions deprecated.
- 2026-10-20 — An adapter refuses any model with no price on file and stops a run when the provider doesn't report usage, so the cost cap can't be silently switched off.
- 2026-10-20 — Model requests are stateless (`store: false`): we keep the conversation ourselves, so OpenAI and xAI don't need to keep a copy.
- 2026-10-20 — The loop owns time and money: it stops before a call the last call's cost says would go over budget, gives the adapter a hard deadline that covers retries, and counts what failed calls were billed.
- 2026-10-21 — Trim the main-branch suite from 45 cases to 23 by consolidating shared scenarios and removing low-value edge checks; shared coding rules stay in root AGENTS.md, with Jon's test-review policy in tests/AGENTS.md so future additions must justify their value without an arbitrary quota.
- 2026-10-21 — Claude gets its own adapter (`claude_format.py`, Anthropic Messages API) rather than sharing OpenAI's: its format differs (separate system field, one message per batch of results, error flags). Its raw reply is stored as `blocks`, not `items`, so an adapter handed the other's history fails loudly.
- 2026-10-21 — Claude requests use automatic prompt caching (5-minute): every round re-sends the whole conversation, and caching cuts a typical research run about 80% (a 20-round Sonnet run: ~$1.75 to ~$0.34). Cache reads are priced at their real discount so the budget sees the saving.
- 2026-10-21 — Web pages are read with BeautifulSoup (MIT), not trafilatura: trafilatura pulls in `tld`, licensed GPL/LGPL/MPL, and copyleft needs Jon's OK. Revisit if page text proves too cluttered.
- 2026-10-21 — Agents may only read the public web: the page reader refuses local and private network addresses, redirects included, so a web page can't steer an agent into Jon's own network.
- 2026-10-21 — The run command saves the agent's final answer to `briefs/` and the full record to `runs/`, so an agent needs no write-files tool (or folder permissions) just to deliver its work.
- 2026-10-21 — At the approval prompt, anything but a clear "y" or "yes" is a no, including pressing Enter or nobody being at the keyboard.
- 2026-10-21 — Default model is Claude Sonnet 5.5 (`harness/config.py`); `--model` picks another for any run.
- 2026-10-21 — Last call: on the last round a budget allows (rounds, money or time, judged by the previous round), the loop tells the agent so it answers with what it has. Tools it asks for after that are skipped, since nothing could use the results. Agents can't see the meters, so without this a limit cut them off with no final answer.
- 2026-10-21 — The strict "cite every claim from a source you read this run" rule belongs in the researcher's own instructions, not the house rules: agents that draft or build would trip over it.
- 2026-10-21 — Every agent is told today's date in its instructions: models don't know it, and a researcher can't judge how current a source is without it.
- 2026-10-21 — An agent must report every page that tries to give it orders, naming the page, not only "if it matters": a source that tries to steer the agent can't be trusted on anything else, and reporting is the only way to see the defense working.
- 2026-10-21 — Tool retries are a house rule for now (don't repeat a failing call unchanged), not code; AGENTS.md's retry limit is for failed model calls. Enforce in code if a live run shows an agent stuck retrying.
- 2026-11-10 — A tool is defined once, with its code: function, purpose, and arguments. An agent's `tools.yaml` only grants permission (name and `ask_first`) and rejects any other setting. Before, each agent's `tools.yaml` wrote its own purpose for every tool, and a tool handed to the loop without an argument list was silently shown to the model as taking no arguments; now the loop refuses to start.
- 2026-11-10 — The run clock measures the agent's work, not Jon's attention: it pauses while an approval is pending. Tools run on a helper thread so the loop can stop waiting at the time limit; a tool cut off this way may still finish, so the transcript says so and the run stops.
- 2026-11-10 — We retry model calls ourselves (`harness/adapters/retry.py`), not through the SDKs: each try may use all the time left, and a timeout is never retried. The SDKs could only split the time in thirds and retried timed-out calls, each try possibly billed with no price reported.
- 2026-11-10 — The loop turns tool results into text and caps them: 100,000 characters per round, shared equally by the round's calls. The cost forecast can't see a huge result coming, so one big web page could have cost more than the whole budget in a single call.
