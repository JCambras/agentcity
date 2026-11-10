# Tests for the run command: loading an agent's folder, asking you before
# ask-first actions, and saving the receipt. A fake model plays the AI, so
# these are free and need no keys.

import json
from datetime import date

from harness.__main__ import ask_owner, load_agent, main, run
from harness.tools import TOOLS


class FakeModel:
    # Asks to read one page, then answers. Records what AgentCity showed it.
    model = "fake-model"

    def __init__(self):
        self.seen = []

    def reply(self, messages, allowed_tools, seconds_left):
        self.seen.append((messages[0]["content"], allowed_tools))
        if len(self.seen) == 1:
            return {"type": "tool", "cost": 0.01, "calls": [
                {"id": "c1", "name": "fetch_page", "arguments": {"url": "https://acme.example"}}]}
        return {"type": "final", "text": "Acme makes anvils.\nTeam check: no.", "cost": 0.01}


def make_agent(root, badge):
    (root / "agents" / "scout").mkdir(parents=True)
    (root / "agents" / "_shared.md").write_text("HOUSE RULES")
    (root / "agents" / "scout" / "instructions.md").write_text("SCOUT'S JOB")
    (root / "agents" / "scout" / "tools.yaml").write_text(badge)


def test_a_run_from_agent_folder_to_receipt(tmp_path):
    # One run checks the whole front of house: the house rules come before
    # the agent's own job, the badge only names the tool and the model still
    # gets the tool's own instruction card, an ask-first tool waits for you,
    # and both the answer and the full record are saved.
    make_agent(tmp_path, "tools:\n  - name: fetch_page\n    ask_first: true\n")
    asked, model = [], FakeModel()

    ticket, record, brief = run("scout", load_agent("scout", tmp_path), "Research Acme", model,
                                ask=lambda tool, arguments: asked.append(tool) or False, root=tmp_path)

    instructions, offered = model.seen[0]
    assert instructions.index("HOUSE RULES") < instructions.index("SCOUT'S JOB")
    today = date.today()   # the model can't judge how current a source is without this
    assert f"Today is {today:%A}, {today:%B} {today.day}, {today.year}." in instructions
    assert offered["fetch_page"] == {"purpose": TOOLS["fetch_page"]["purpose"],
                                     "parameters": TOOLS["fetch_page"]["parameters"]}
    assert asked == ["fetch_page"]   # you were asked, said no, so nothing was fetched
    assert ticket["status"] == "done"
    assert brief.read_text() == "Acme makes anvils.\nTeam check: no."
    saved = json.loads(record.read_text())
    assert (saved["agent"], saved["model"], saved["status"]) == ("scout", "fake-model", "done")
    assert [m["outcome"] for m in saved["messages"] if m["role"] == "tool"] == ["denied"]


def test_only_a_clear_yes_approves(monkeypatch):
    # Pressing Enter by accident, or nobody being at the keyboard, must
    # never approve an action.
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    assert ask_owner("send_email", {"to": "jon"}) is True
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    assert ask_owner("send_email", {"to": "jon"}) is False

    def nobody_there(prompt):
        raise EOFError
    monkeypatch.setattr("builtins.input", nobody_there)
    assert ask_owner("send_email", {"to": "jon"}) is False


def test_a_typo_stops_with_a_plain_message(tmp_path, capsys):
    # A misspelled agent or model name is the likeliest first mistake. It
    # must stop before anything runs, with a message naming the problem,
    # not a crash.
    make_agent(tmp_path, "tools: []\n")
    assert main(["run", "scuot", "Research Acme"], root=tmp_path) == 2
    assert "scuot" in capsys.readouterr().err
    assert main(["run", "scout", "Research Acme", "--model", "claude-sonet"], root=tmp_path) == 2
    assert "claude-sonnet-5-5" in capsys.readouterr().err   # it lists the real choices
    # tools.yaml is the agent's permissions, so a misspelled setting there is
    # reported, not skipped: skipped, "ask_frist: false" would quietly ask.
    (tmp_path / "agents" / "scout" / "tools.yaml").write_text("tools:\n  - name: fetch_page\n    ask_frist: false\n")
    assert main(["run", "scout", "Research Acme"], root=tmp_path) == 2
    assert "ask_frist" in capsys.readouterr().err
