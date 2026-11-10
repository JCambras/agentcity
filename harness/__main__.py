# AGENTCITY — THE RUN COMMAND
#
# Purpose:
# What happens when you type, in the agentcity folder:
#   uv run python -m harness run researcher "Research Acme"
#
# Restaurant analogy:
# The front of house. It takes your order, hands the right cook the house
# rules and their badge, opens the kitchen, asks you before anything that
# needs your OK, and gives you the receipt at the end.
#
# Steps:
#   1. Read your API keys from the .env file.
#   2. Load the agent's folder: the house rules (agents/_shared.md), its own
#      job (instructions.md) and its badge (tools.yaml). Add today's date.
#   3. Pick the translator for the model you chose.
#   4. Run the loop, asking you yes/no in Terminal whenever the agent wants a
#      tool marked ask_first.
#   5. Save the answer in briefs/ and the full record in runs/, then print
#      a short receipt.

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

import yaml
from dotenv import load_dotenv

from harness import config
from harness.adapters.claude_format import MODELS as CLAUDE_MODELS, ClaudeFormat
from harness.adapters.openai_format import MODELS as OPENAI_MODELS, OpenAIFormat
from harness.loop import run_agent
from harness.tools import TOOLS

ROOT = Path(__file__).resolve().parent.parent   # the agentcity folder


class SetupError(Exception):
    # A mistake that stops a run before it starts, like a misspelled agent
    # name. Shown to you as a plain message, not a wall of code.
    pass


def load_agent(name, root=ROOT):
    folder = root / "agents" / name
    if not (folder / "instructions.md").exists():
        raise SetupError(f"There's no agent named {name!r} (no agents/{name}/instructions.md).")
    if not (folder / "tools.yaml").exists():
        raise SetupError(f"agents/{name}/tools.yaml is missing, so {name} has no badge.")

    # The house rules go first, so every agent reads them before its own job.
    rules = (root / "agents" / "_shared.md").read_text().strip()
    job = (folder / "instructions.md").read_text().strip()

    # The badge: which tools this agent may use, and whether to ask first.
    # That's all it says. What a tool does and what it must be handed is
    # written once, in harness/tools.py, and the loop attaches it.
    # A tool missing from tools.py is kept on the badge anyway: the loop then
    # refuses to start, which is the clearest way to report it.
    badge = yaml.safe_load((folder / "tools.yaml").read_text()) or {}
    tools = {}
    for entry in badge.get("tools") or []:
        if "name" not in entry:
            raise SetupError(f"Every tool in agents/{name}/tools.yaml needs a name: {entry}")
        # This file is the agent's permissions, so a setting it doesn't
        # recognize is a mistake to report, not something to skip quietly.
        unknown = sorted(set(entry) - {"name", "ask_first"})
        if unknown:
            raise SetupError(f"agents/{name}/tools.yaml: {entry['name']} has settings that don't belong there: "
                             f"{unknown}. A tool takes only a name and ask_first; what the tool does is "
                             "written in harness/tools.py.")
        settings = {}
        if "ask_first" in entry:
            settings["ask_first"] = entry["ask_first"]   # left out = ask (the loop's safe default)
        tools[entry["name"]] = settings

    # Models don't know what day it is. Without this, an agent can't tell a
    # current source from a stale one.
    today = date.today()
    today_line = f"Today is {today:%A}, {today:%B} {today.day}, {today.year}."

    return {"instructions": rules + "\n\n" + job + "\n\n" + today_line, "tools": tools}


def pick_model(model_id):
    # The model's name decides which translator speaks to it.
    if model_id in CLAUDE_MODELS:
        return ClaudeFormat(model_id)
    if model_id in OPENAI_MODELS:
        return OpenAIFormat(model_id)
    known = ", ".join(sorted([*CLAUDE_MODELS, *OPENAI_MODELS]))
    raise SetupError(f"Unknown model {model_id!r}. Choose one of: {known}")


def ask_owner(tool, arguments):
    # Anything but a clear yes is a no, including just pressing Enter, so a
    # stray keystroke can never approve an action.
    print(f"\nThe agent wants to use {tool} with: {json.dumps(arguments)}")
    try:
        answer = input("Allow it? Type y for yes, anything else for no: ")
    except EOFError:
        return False   # nobody at the keyboard to say yes
    return answer.strip().lower() in ("y", "yes")


def run(name, agent, task, model, ask=ask_owner, root=ROOT):
    ticket = run_agent(task, agent, model, TOOLS, ask)

    # Save the full record of the run, even when it stopped early: it's the
    # receipt, and the partial work lives in it.
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    record = root / "runs" / f"{stamp}-{name}" / "ticket.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    details = {"agent": name, "task": task, "model": getattr(model, "model", None), **ticket}
    # default=str: a tool result Python can't write as JSON is saved as text
    # instead of crashing the run at the very end.
    record.write_text(json.dumps(details, indent=2, default=str))

    # A finished answer also goes in briefs/, where you'll actually read it.
    brief = None
    if ticket["status"] == "done" and ticket["text"].strip():
        brief = root / "briefs" / f"{stamp}-{name}.md"
        brief.parent.mkdir(exist_ok=True)
        brief.write_text(ticket["text"])
    return ticket, record, brief


def main(argv=None, root=ROOT):
    parser = argparse.ArgumentParser(prog="uv run python -m harness", description="Run an AgentCity agent.")
    commands = parser.add_subparsers(dest="command", required=True)
    run_command = commands.add_parser("run", help="Give an agent a task.")
    run_command.add_argument("agent", help="the agent's folder name, like researcher")
    run_command.add_argument("task", help="the task, in quotes")
    run_command.add_argument("--model", default=config.DEFAULT_MODEL,
                             help=f"which AI model to use (default: {config.DEFAULT_MODEL})")
    args = parser.parse_args(argv)

    # Your keys stay in .env on your Mac. Keys already set in Terminal win.
    load_dotenv(root / ".env")
    try:
        agent = load_agent(args.agent, root)
        model = pick_model(args.model)   # also checks that the model's key is set
    except (SetupError, RuntimeError, ValueError) as problem:
        print(f"Couldn't start: {problem}", file=sys.stderr)
        return 2

    ticket, record, brief = run(args.agent, agent, args.task, model, root=root)

    print("\n--- Receipt ---")
    print(f"Status: {ticket['status']}  ({ticket['steps']} rounds, "
          f"{ticket['seconds']} seconds, ${ticket['cost']:.4f})")
    if brief:
        print(f"Answer: {brief.relative_to(root)}")
    print(f"Record: {record.relative_to(root)}")
    print()
    print(ticket["text"])
    return 0 if ticket["status"] == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
