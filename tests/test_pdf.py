# Tests for the PDF step: where each part of a brief lands on the page, and
# that nothing a web page slipped into a brief can come alive in the PDF.
# They build the page only, so they need no browser. The real print is checked
# beside the one template we have, in agents/pre-meeting/test_agent.py.

from datetime import date
from pathlib import Path

from harness.pdf import build_page, plain, run_day

TEMPLATE = """<aside>{{answers}}{{section: Who you're meeting}}</aside>
<main><h1>{{title}}</h1><div class="note">{{note}}</div>{{rest}}{{section: Sources}}</main>
<footer>{{team check}} {{date}}</footer>"""

BRIEF = """# Acme Anvils

The site spells it Acme, not Acmee.

## In short
Acme makes anvils. [1] My read: they are busy.

## Who you're meeting
### Wile Coyote
Head of testing. "our most loyal customer" [2]

## Questions to ask
1. What breaks most often?

## Sources
1. https://acme.example/
2. https://acme.example/team

Team check: No.
"""


def test_every_part_of_a_brief_lands_once_where_the_template_puts_it():
    # A section the template names goes where it says and nowhere else; the
    # rest follow in the agent's order. A dropped or doubled section would be
    # a brief missing its questions, or one that says everything twice.
    answers = [("Why this call?", "Anvil trouble"), ("Any leads?", "")]
    page = build_page(BRIEF, TEMPLATE, answers, today=date(2026, 11, 10))
    aside, after = page.split("</aside>")
    main, footer = after.split("<footer>")

    assert "Wile Coyote" in aside and "Wile Coyote" not in main
    assert "Anvil trouble" in aside and "Any leads?" not in aside   # a skipped question isn't shown
    assert "<h1>Acme Anvils</h1>" in main and "The site spells it Acme" in main
    assert main.index("In short") < main.index("Questions to ask") < main.index("Sources")
    for words in ("Acme makes anvils", "What breaks most often?", "Head of testing"):
        assert page.count(words) == 1
    assert "Team check: No." in footer and "Nov 10, 2026" in footer
    assert "Team check" not in main

    # Source numbers and the agent's own judgment are marked, so a fact, a
    # quote and an opinion never look alike.
    assert "<sup>1</sup>" in main and 'class="read"' in main
    assert "<q>our most loyal customer</q>" in aside


def test_nothing_from_a_web_page_can_come_alive_in_the_pdf():
    # A brief is written from web pages, and a page can talk an agent into
    # copying anything. Raw HTML must show as plain text, no picture may be
    # fetched, and no link may hide where it leads.
    hostile = ("# Acme\n\n## In short\n"
               '<script>steal()</script> <img src="https://evil.example/a.png"> '
               "![chart](https://evil.example/b.png) [your bank](https://evil.example/login)\n\n"
               "[1]: https://evil.example/hidden\n")
    page = build_page(hostile, "{{title}}{{note}}{{rest}}{{team check}}")

    assert "<script" not in page and "<img" not in page and "<a " not in page
    words = plain(page)   # what Jon would read
    assert "(https://evil.example/login)" in words    # the real address is in plain sight
    assert "https://evil.example/hidden" in words     # and a tucked-away one doesn't vanish


def test_a_models_small_slips_never_move_or_lose_part_of_a_brief():
    # Each of these came out of printing a realistic brief: a curly apostrophe
    # sent the people to the wrong column, a heading used twice dropped the
    # first section from the PDF, and a bolded team check with a question
    # after it stayed in the brief's last section. Three brains, three sets
    # of habits: none may change where words land or whether they print.
    slips = ("# Acme\n\n## Who you’re meeting\n### Wile Coyote\nHead of testing.\n\n"
             "## Background\nFounded in 1949.\n\n## Background\nMy Read: busy.\n\n"
             "## Sources\n1. https://acme.example/\n\n**Team check:** No.\n\nShould I email Wile?\n")
    page = build_page(slips, TEMPLATE)
    aside, after = page.split("</aside>")
    main, footer = after.split("<footer>")

    assert "Wile Coyote" in aside and "Wile Coyote" not in main
    assert "Founded in 1949." in main and 'class="read"' in main
    assert "Team check: No." in footer and "Team check" not in main
    assert "Should I email Wile?" in main   # the closing question still prints

    # A brief printed again later keeps the day it was written.
    assert run_day(Path("briefs/2026-11-10_14-02-11-pre-meeting.md")) == date(2026, 11, 10)
    assert run_day(Path("notes.md")) is None
