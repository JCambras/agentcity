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
- 2026-11-10 — The first agent is the pre-meeting agent, `agents/pre-meeting/`: Jon's name for it, and one narrow job. It reads the one page Jon supplies, asking first, and neither searches nor follows links until a real call shows the need.
- 2026-11-10 — Each fact in a brief quotes the page's exact words: with one page there is only one address to cite, so a link can't show the fact is on it, and a quote can be checked by searching the page.
- 2026-11-10 — The pre-meeting agent's only check so far is its badge. Jon's first run on a real company is the test; a real-company check and a failure case get written from that run, not from a made-up one.
- 2026-11-10 — An agent can ask Jon fixed questions before a run: `agents/<name>/questions.md`, asked by the run command, answers added to the task. A list is free, identical every time and can't go off script; a model asking mid-run, or a separate agent, would spend money to do what a list does.
- 2026-11-10 — The pre-meeting brief is a full prep document, 800 to 1,100 words in a fixed shape (Jon's spec): who he is meeting, background, what sets them apart, what they have said about technology and AI, where he could help, five questions, and what would make the call a success.
- 2026-11-10 — The pre-meeting agent reads up to ten pages, all on the organization's own website, asking before each one. No LinkedIn: it sits behind a sign-in and its terms forbid automated reading. No search until a search service is chosen.
- 2026-11-10 — Every fact in a brief carries the number of the page it came from, each section quotes its key fact, and the agent's own judgment is marked "My read": a longer brief needs opinion, and Jon must be able to tell it from what the site says.
- 2026-11-10 — The agent writes plain Markdown; turning a brief into a PDF will be a step in the harness with one fixed template, so every brief looks the same and the model never does layout.
