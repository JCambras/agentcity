# Agentcity

**An agent factory: AI agents that run a business, one job each.**

Agentcity runs AI agents that do real work, first for Cambras Technologies and later for others. Every agent runs on the same small loop. What changes from one agent to the next is its job, instructions, tools and permissions, not the machinery. The hundredth agent should be a folder, not another codebase.

It starts with single agents that each do one job reliably. The goal is agents that hand work to each other and get better at it over time. That teamwork isn't designed yet, so for now each agent works alone.

This README is for Jon, on a Mac. Rules for coding agents live in [AGENTS.md](AGENTS.md).

## What works right now

*Last updated: 2026-11-11.* If a command fails, check this list first. The thing you tried may not be built yet.

- [x] The shared loop, [harness/loop.py](harness/loop.py) (tested with a fake model only)
- [x] OpenAI and Grok adapter, [harness/adapters/openai_format.py](harness/adapters/openai_format.py) (tested against a fake server only, no real model yet)
- [x] Claude adapter, [harness/adapters/claude_format.py](harness/adapters/claude_format.py) (tested against a fake server only, no real model yet)
- [x] Install command (`uv sync`) (worked in a coding agent's workspace, not yet on your Mac)
- [x] Adding your API keys (a `.env` file, see below) (not yet tried with real keys)
- [x] Free setup check (`uv run pytest`)
- [x] House rules every agent reads first, [agents/_shared.md](agents/_shared.md)
- [x] Page-reading tool, [harness/tools.py](harness/tools.py) (read a real page in a coding agent's workspace)
- [x] Search tool, in the same file, through Tavily (built from Tavily's documentation and tested against a fake service; never yet called for real, because the coding workspace has no key and can't reach Tavily: your first search is the test)
- [x] Memory: an agent is handed its last brief on the same website (worked with a stand-in for the AI)
- [x] Run command (`uv run python -m harness run <agent> "<task>"`) (worked end to end with a stand-in for the AI, no real model yet)
- [x] A PDF of each brief, [harness/pdf.py](harness/pdf.py), laid out by [agents/pre-meeting/brief.html](agents/pre-meeting/brief.html) (printed for real in a coding agent's workspace, from a made-up brief; not yet on your Mac, and not yet from a real model's brief)
- [ ] Pre-meeting agent, [agents/pre-meeting/](agents/pre-meeting/) (built; not yet run with a real model: your first run is the test)

**Next milestone:** you run the pre-meeting agent on a real company from this README, and it gives you a brief whose facts you can check against the page. No second agent gets built until then.

## How a run works

1. You give an agent a task.
2. The loop sends the task to the model you picked for this run: Claude, OpenAI or Grok.
3. The model either answers or asks to use a tool. The loop checks the agent's permissions, then runs the tool or asks you first, and passes the result back to the model.
4. This repeats until the model finishes or a limit hits. The limits are rounds, time and money. On the last round a limit allows, the loop tells the model it's the last call, so it answers with what it has instead of being cut off mid-task.
5. You get the result or a reason it stopped, plus a record of every step.

The loop explains itself in comments, kitchen analogy and all: [harness/loop.py](harness/loop.py).

## What agents won't do without asking

An agent works alone inside its task, the tools and folders it's allowed, and its budget. It asks you first before it:

- spends money, signs up for anything, or agrees to anything on the business's behalf
- messages a person (email, Slack, text, posting)
- deletes or overwrites anything git can't restore, or another task's work
- deploys or publishes
- pushes to `main`
- creates or changes credentials or permissions

It also asks, with a recommendation, when you'd have an opinion: a name, a price, who to contact.

Approving one action doesn't approve similar ones. The full rules are under Hard rules in [AGENTS.md](AGENTS.md).

## Before you start (one time)

1. **Open Terminal.** Press Cmd+Space, type "Terminal", then press Enter.
2. **Install uv,** which manages Python and libraries for this project. Paste this:
   ```
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```
   Close Terminal, open a new window, and check that it worked:
   ```
   uv --version
   ```
   If it worked, you'll see `uv` and a version number. If you see `command not found`, you're still in the old window. Open a new one.
3. **Get the code.** In Terminal, paste this. It puts the code in your `github` folder, next to your other projects:
   ```
   git clone https://github.com/JCambras/agentcity.git ~/github/agentcity
   ```
   If it asks for a username or password, press Ctrl+C and use GitHub Desktop instead: File → Clone Repository → `JCambras/agentcity`, with the local path set to your `github` folder.
4. **Set up an API account for at least one brain:** Anthropic Console, OpenAI Platform, or xAI. Each needs billing turned on. A Claude Pro, ChatGPT Plus or X Premium subscription is **not** an API account. With only a subscription, your key will fail.
5. **Set a monthly spend limit** on each provider's website. The loop aims to stop a run at $2. It stops before any call it expects to go over, but that's a forecast, so a run can still overshoot a little. The provider's limit is your real safety net.
6. **Install and check.** In Terminal, go to the folder and install:
   ```
   cd ~/github/agentcity
   ```
   ```
   uv sync
   ```
   The first time, uv downloads Python and a few libraries. Then run the free check, which uses no API keys and costs nothing:
   ```
   uv run pytest
   ```
   It worked if the last line says `passed` and doesn't say `failed` or `error`.
7. **Have Google Chrome installed.** The PDF step prints with the Chrome already on your Mac (Edge, Brave or Chromium work too). It opens a private, invisible copy and never touches your open windows. Without a browser you still get the brief as Markdown, and the receipt says why there's no PDF.

The suite currently has 50 checks: 13 for the loop's permissions and stopping
rules, 12 for the OpenAI and Grok adapter, 9 for the Claude adapter, 6 for
the run command, 5 for the page-reading and search tools, 3 for the PDF step,
and 2 for the pre-meeting agent: that it must ask before it reads or
searches, and that its PDF template matches its instructions and prints. They use fake model replies
and a fake web, and need no API keys. One of them prints a real PDF, so it
opens Chrome for a second; on a computer with no browser it reports
`skipped`. They do not prove a real provider will work. [tests/AGENTS.md](tests/AGENTS.md) tells coding agents to justify
additions and remove duplication whenever they change tests.

## Adding your API keys (one time)

Your keys live in a file called `.env` that stays on your Mac. Git never uploads it.

1. In Terminal, in the agentcity folder, make your own copy of the example file and open it:
   ```
   cp .env.example .env
   ```
   ```
   open -e .env
   ```
2. Replace each fake value with your real key from that company's website. Delete the lines for companies you don't use.
3. For web searches, sign up at tavily.com (free for 1,000 searches a month, no card), copy your API key from its dashboard (it starts with `tvly-`), and put it after `TAVILY_API_KEY=`. Skip this and agents still run; they just can't search, and say so.
4. Save and close.

Never paste a key into a chat, an email, or any other file.

## Running an agent

```
uv run python -m harness run pre-meeting "Read https://example.org/ for my call with Example Org."
```

- The agent's name comes first, then the task in quotes.
- It uses Claude Sonnet unless you pick another model, like `--model claude-haiku-5-5` or `--model gpt-6.1-sol`. A wrong name lists the real choices.
- When the agent wants to use a tool marked ask-first, Terminal shows exactly what it wants to do and waits. Type `y` to allow it. Anything else, even just pressing Enter, means no.
- At the end you get a receipt: done or stopped, rounds, time and cost. The answer is saved in `briefs/` as Markdown, with a PDF beside it when the agent has a PDF template, and the full record of every step in `runs/`. All of it stays on your Mac.

The pre-meeting agent starts by asking you four questions in Terminal: why you're meeting this person, what would make the call a win, what has happened since you last spoke, and anything else you want checked. Press Enter to skip one. It then reads up to twenty pages, on the organization's own website or a credible outside source, and writes a brief of 800 to 1,200 words: who you're meeting, background, what sets them apart, what they have said about technology and AI, where you could help, five questions to ask, and what would make the call a success. Every fact carries the number of the page it came from, and anything marked "My read" is the agent's judgment, not a fact from the site.

It asks before reading each page and before each search, so expect one prompt for each. A page prompt shows the address: type `n` to anything that isn't the organization's site or a source you'd trust. A search prompt shows the exact words that will be sent to Tavily, the search service: they should name the organization or the person and nothing else. It may search three times. Take your time: the 350-second limit stops counting while a prompt waits for you, and the time on the receipt is the agent's working time.

The agent remembers. After a finished run it keeps the brief in `agents/pre-meeting/memory/`, one file per website. The next time your task names the same website, that brief rides along as old notes, the new brief gains a "Since your last brief" section, and the receipt says so. To make it forget a company, delete that company's file.

The agent writes plain words; a separate step, with no AI in it, lays them out as the PDF. Think of plating: the cook cooks, and the pass puts every dish on the same plate. The plate is [agents/pre-meeting/brief.html](agents/pre-meeting/brief.html): your answers, who you're meeting and what you asked to have checked down the left, everything else on the right. To change how briefs look, change that file, then print a saved brief again without paying for a new run:

```
uv run python -m harness pdf pre-meeting briefs/<the brief's file name>.md
```

Nothing a web page says can come alive in the PDF: code and pictures are shown as plain text, and a link is always shown as the address it really leads to.

## How a run ends

Every run ends one of three ways.

- **`done`**: the agent says it finished. That's the agent's claim, not proof. Check the work.
- **`stopped`**: the loop halted early, with one of the reasons in the table.
- **A crash**: a wall of text ending in a line like `SomethingError: ...`. That's a bug. Copy the last 20 lines and give them to your coding agent.

| Message | What it means | What to do |
|---|---|---|
| `Couldn't start: ...` | A typo in the agent or model name, or a missing key, caught before anything ran | Fix what the message names |
| `Tools not available: [...]` | The agent lists a tool the harness doesn't have | It's a bug. Give it to your coding agent. |
| `Time budget exhausted.` `Cost budget exhausted.` `Cost budget nearly exhausted: ...` `Time budget nearly exhausted: ...` `Maximum steps reached.` | The run hit a limit, or the next round would have pushed it over. If the model asked for tools after its last call, they were skipped. | Narrow the task, or raise the limit in `harness/config.py` |
| `Model call failed: ...` | The AI company's API refused the call or broke | Check the key, the billing, and the model name |
| `Unexpected model response: ...` | The adapter got a reply it didn't understand | It's a bug. Give it to your coding agent. |
| `The model adapter didn't report the call's cost.` | The adapter forgot the price tag, so the run stopped before it could overspend | It's a bug. Give it to your coding agent. |
| `Blocked: <tool>.` | The agent tried something it isn't allowed to do | The rules worked. Read what it tried. |
| `No PDF: ...` | The run finished and the brief is saved as Markdown, but the PDF couldn't be printed | Usually no Chrome on this computer: install it, then print the saved brief with the `pdf` command above. Anything else is a bug for your coding agent. |

## Where things live

| Path | What it is | Can you edit it? |
|---|---|---|
| `README.md` | This file | Yes. Coding agents must update it whenever a command or folder changes. |
| `AGENTS.md` | Rules for coding agents | Yes, carefully. Every session loads it. |
| `CLAUDE.md` | Points Claude Code at AGENTS.md | Leave it alone |
| `docs/decisions.md` | What we decided and why | Yes. Add one line per decision. |
| `agents/_shared.md` | House rules every agent reads before its own job | Yes. It's plain English. |
| `agents/<name>/` | One folder per agent. The first is `agents/pre-meeting/`. A `questions.md` inside is asked before each run. A `brief.html` inside is the layout of its PDF. A `memory/` folder appears after its first finished run: its last brief on each website. | Yes, with care: its `tools.yaml` is its permissions. Delete a file in `memory/` to make it forget. |
| `harness/loop.py` | The loop that runs every agent | Read it freely. Changes go through a coding agent on a branch. |
| `harness/__main__.py` | The run command | Same as the loop |
| `harness/tools.py` | The tools agents can use | Same as the loop |
| `harness/pdf.py` | The step that prints a finished brief as a PDF | Same as the loop |
| `harness/config.py` | The run limits (rounds, seconds, dollars) and the default model | Yes. This is where you raise or lower a limit. |
| `harness/adapters/` | Translators between the loop and each AI company's API | Same as the loop |
| `tests/` | The free checks `uv run pytest` runs | Through a coding agent |
| `tests/AGENTS.md` | Rules for deciding which tests earn their place | Yes. Coding agents read it before changing tests. |
| `vendor/` | Files copied in from elsewhere, each with a note on its source, version and license. So far: the fonts the PDFs are set in. | Leave it alone |
| `.env.example` | Shows which keys go in `.env`, with fake values | Leave it alone. Never put real keys here. |
| `.env` | Your real keys. Stays on your Mac. | Yes, only you |
| `briefs/` | Agents' finished answers: Markdown, and a PDF beside it | Read them. They stay on your Mac. |
| `runs/` | The full record of every run | Read them. They stay on your Mac. |
| `pyproject.toml`, `uv.lock` | The project's library list, and the exact versions installed | Leave them to uv |

`briefs/`, `runs/` and an agent's `memory/` appear after your first run. They and `.env` are kept off GitHub by `.gitignore`.

## Getting updates

After you merge a branch on GitHub, bring it to your Mac. In Terminal:
```
cd ~/github/agentcity
```
```
git pull
```
Then run `uv run pytest` to check everything still passes.

## How we build

Simplest working thing first. One job per agent. The brain is swappable. Proof beats the model's confidence. The full version is in [AGENTS.md](AGENTS.md), under How we work and Definition of done.

---

*Build one agent that works. Then build a city.*
