# The free checks for the pre-meeting agent, run by `uv run pytest`. They do
# not run the agent: Jon's own run on a real company is the test of its work.

import re
from pathlib import Path

import pytest

from harness.__main__ import load_agent
from harness.pdf import build_page, find_browser, make_pdf

FOLDER = Path(__file__).parent


def test_pre_meeting_agent_may_only_ask_to_read_or_search():
    # The badge is the agent's whole authority. Adding a tool, or letting it
    # read or search without asking, should be a decision, not a slip. Every
    # search sends words to an outside service, so you see each one first.
    badge = load_agent("pre-meeting")["tools"]
    assert set(badge) == {"fetch_page", "search_web"}
    assert all(tool.get("ask_first", True) is True for tool in badge.values())


def test_the_brief_template_matches_the_instructions_and_prints(tmp_path):
    # instructions.md and brief.html are two files Jon may edit, and they meet
    # at the section headings. A renamed heading would quietly land a section
    # in the wrong column; a misspelled placeholder or a moved font would cost
    # every run its PDF. So: build a brief from the headings the instructions
    # ask for, fill the real template, and print it with the real browser.
    instructions = (FOLDER / "instructions.md").read_text()
    template = (FOLDER / "brief.html").read_text()
    headings = re.findall(r"^## (.+)$", instructions, re.M)
    for placed in re.findall(r"\{\{\s*section:\s*([^}]+?)\s*\}\}", template):
        assert placed in headings, f"brief.html places a section the instructions never ask for: {placed}"

    brief = tmp_path / "brief.md"
    brief.write_text("# Acme Anvils\n\n" + "\n\n".join(f"## {heading}\nAcme makes anvils. [1]" for heading in headings)
                     + "\n\nTeam check: No.\n")
    page = build_page(brief.read_text(), template)
    assert "{{" not in page
    assert page.count("Acme makes anvils.") == len(headings)   # every section is on the page once

    if not find_browser():
        pytest.skip("the template fills, but this computer has no browser to print it")
    assert make_pdf(brief, FOLDER / "brief.html").read_bytes().startswith(b"%PDF")
