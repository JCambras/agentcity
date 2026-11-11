# Tests for the run command: loading an agent's folder, asking you before
# ask-first actions, and saving the receipt. A fake model plays the AI, so
# these are free and need no keys.

import json
from datetime import date

import harness.__main__ as front_of_house
from harness.__main__ import ask_owner, load_agent, main, run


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
    # the agent's own job, the badge reaches the model with each tool's
    # instruction card attached, an ask-first tool waits for you, and both
    # the answer and the full record are saved.
    make_agent(tmp_path, "tools:\n  - name: fetch_page\n    purpose: Read company websites.\n    ask_first: true\n")
    asked, model = [], FakeModel()

    ticket, record, brief = run("scout", load_agent("scout", tmp_path), "Research Acme", model,
                                ask=lambda tool, arguments: asked.append(tool) or False, root=tmp_path)

    instructions, badge = model.seen[0]
    assert instructions.index("HOUSE RULES") < instructions.index("SCOUT'S JOB")
    today = date.today()   # the model can't judge how current a source is without this
    assert f"Today is {today:%A}, {today:%B} {today.day}, {today.year}." in instructions
    assert badge["fetch_page"]["purpose"] == "Read company websites."
    assert badge["fetch_page"]["ask_first"] is True
    assert badge["fetch_page"]["parameters"]["required"] == ["url"]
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


def test_your_answers_to_an_agents_questions_reach_it(tmp_path, monkeypatch):
    # An agent's questions.md is asked before the run. The answers are only
    # useful if they travel with the task, a skipped one is marked as skipped,
    # and a run with nobody at the keyboard still goes ahead on the task alone.
    make_agent(tmp_path, "tools:\n  - name: fetch_page\n    purpose: Read company websites.\n    ask_first: true\n")
    (tmp_path / "agents" / "scout" / "questions.md").write_text(
        "# Asked before a run\n\n1. What would make this a win?\n- Any leads?\n")
    monkeypatch.setattr(front_of_house, "pick_model", lambda model_id: FakeModel())
    replies = {"1. What would make this a win?": "A second meeting", "2. Any leads?": ""}
    monkeypatch.setattr("builtins.input", lambda prompt: replies.get(prompt.split("\n")[0], "n"))

    assert main(["run", "scout", "Research Acme"], root=tmp_path) == 0
    [record] = (tmp_path / "runs").glob("*/ticket.json")
    task = json.loads(record.read_text())["task"]
    assert task.startswith("Research Acme")
    assert "What would make this a win?\n   Jon: A second meeting" in task
    assert "Any leads?\n   Jon: (skipped)" in task

    def nobody_there(prompt):
        raise EOFError
    monkeypatch.setattr("builtins.input", nobody_there)
    assert front_of_house.ask_questions("scout", tmp_path) == []


def test_a_run_survives_a_pdf_that_cant_be_made(tmp_path, monkeypatch, capsys):
    # The PDF is the last step of a run you have already paid for. On a
    # computer with no browser, the brief must still be saved and the receipt
    # must say there is no PDF, instead of the run crashing at the finish line.
    make_agent(tmp_path, "tools:\n  - name: fetch_page\n    purpose: Read company websites.\n    ask_first: true\n")
    (tmp_path / "agents" / "scout" / "brief.html").write_text("<h1>{{title}}</h1>{{rest}}")
    monkeypatch.setattr(front_of_house, "pick_model", lambda model_id: FakeModel())
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    monkeypatch.setattr("harness.pdf.BROWSERS", [])   # this computer has no browser

    assert main(["run", "scout", "Research Acme"], root=tmp_path) == 0
    [brief] = (tmp_path / "briefs").glob("*")   # the Markdown brief, and no half-made PDF
    assert brief.suffix == ".md" and brief.read_text().startswith("Acme makes anvils.")
    assert "No PDF" in capsys.readouterr().out


def test_the_last_brief_on_a_company_rides_along_next_time(tmp_path, monkeypatch):
    # Memory is one file per website. The next run on the same company must be
    # handed the last finished brief, however the address is typed. A run that
    # stops early must not wipe it. And a run on a different company must never
    # see it: one client's notes inside another's brief would be a real leak.
    make_agent(tmp_path, "tools: []\n")

    class Notetaker:
        # Writes down the task it was given, then answers (or has an outage).
        model = "fake-model"

        def __init__(self, answer):
            self.answer = answer

        def reply(self, messages, allowed_tools, seconds_left):
            self.task = messages[1]["content"]
            if self.answer is None:
                raise RuntimeError("outage")
            return {"type": "final", "text": self.answer, "cost": 0.01}

    def task_given(task, answer):
        model = Notetaker(answer)
        monkeypatch.setattr(front_of_house, "pick_model", lambda model_id: model)
        main(["run", "scout", task], root=tmp_path)
        return model.task

    assert "anvils" not in task_given("Read https://www.acme.example/about for my call.", "Acme makes anvils.")
    assert "Acme makes anvils." in task_given("Read https://acme.example for my call.", None)          # an outage
    assert "Acme makes anvils." in task_given("Read https://ACME.example/ again.", "Acme makes rockets.")
    after = task_given("Read https://acme.example/team", "Acme makes rockets.")
    assert "Acme makes rockets." in after and "anvils" not in after   # only the latest brief is kept
    other = task_given("Read https://bolt.example for my call.", "Bolt makes bolts.")
    assert "Acme" not in other

