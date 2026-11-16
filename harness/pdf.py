# AGENTCITY — THE PDF STEP
#
# Purpose:
# Turn a finished brief (plain Markdown, written by an agent) into a PDF that
# looks the same every time.
#
# Restaurant analogy:
# Plating. The chef cooks; the pass puts every dish on the same plate, the
# same way. The chef never touches the plate, and plating never changes the
# food.
#
# Why this is code and not an agent:
# Laying out a page needs no judgment. A second agent would cost money on
# every run and could quietly change the words on the way through.
#
# Steps:
#   1. Turn the Markdown into HTML with a maintained library (markdown-it).
#      A brief is written from web pages, so three things are switched off:
#      raw HTML (nothing may run code), pictures (nothing may be fetched) and
#      links that show one address but lead to another.
#   2. Cut the page into sections at each "## heading".
#   3. Fill the agent's own template, agents/<name>/brief.html, which says
#      where each section goes and how it looks.
#   4. Ask the Chrome already on this computer to print the page as a PDF.
#      Playwright, a maintained open-source library, does the asking. Chrome's
#      own command-line printing looked simpler but never finished when tried.
#
# What a template may contain (anything else in double braces is an error):
#   {{title}}             the brief's "# title" line
#   {{note}}              anything between the title and the first section
#   {{answers}}           your answers to the agent's questions
#   {{section: Heading}}  one named section, wherever the template wants it
#   {{rest}}              every section the template didn't place, in order
#   {{team check}}        the house-rules closing line
#   {{date}}              the day the brief was written (today, for a new run)
#   {{file: path}}        a file from the agentcity folder, such as a font,
#                         packed into the page so nothing loads from outside

import base64
import html
import os
import re
import shutil
from datetime import date, datetime
from pathlib import Path

from markdown_it import MarkdownIt

ROOT = Path(__file__).resolve().parent.parent   # the agentcity folder

# Where Chrome, or a browser built on it, usually lives. The first one found wins.
BROWSERS = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
    "google-chrome", "chromium", "chromium-browser",
]
SECONDS = 60   # longest we wait for the browser at each step of printing one brief


class PdfError(Exception):
    # A reason the PDF couldn't be made, in words you can act on. The run
    # itself is never lost: the Markdown brief is saved before this step.
    pass


def slug(heading):
    # "Questions to ask" -> "questions-to-ask": a name the template's styles can target.
    return re.sub(r"[^a-z0-9]+", "-", heading.lower()).strip("-")


def plain(fragment):
    # The words of a piece of HTML, without its tags.
    return html.unescape(re.sub(r"<[^>]+>", "", fragment)).strip()


def soften(address):
    # Let a long web address wrap after a slash or before a dot.
    return re.sub(r"(/+)(?=\w)", r"\1<wbr>", address.group(0)).replace(".", "<wbr>.")


def dress(fragment):
    # Small touches that make a brief easier to scan. Only the words between
    # tags are touched, never the tags themselves.
    #   [2]        -> a small raised source number
    #   My read:   -> a label, so judgment never looks like fact
    #   "quoted"   -> marked as the page's own words
    #   a/long/web/address -> allowed to wrap after a slash, not mid-word
    pieces = re.split(r"(<[^>]+>)", fragment)
    for i, piece in enumerate(pieces):
        if piece.startswith("<"):
            continue
        piece = re.sub(r"\s*\[(\d{1,2})\]", r"<sup>\1</sup>", piece)
        # Any capitals: a model that writes "My Read:" must not lose the label.
        piece = re.sub(r"my read:", '<span class="read">My read</span>', piece, flags=re.I)
        piece = re.sub(r"(?:&quot;|“)([^<>]{2,200}?)(?:&quot;|”)", r"<q>\1</q>", piece)
        piece = re.sub(r"https?://[^\s<]+|[\w-]+(?:\.[\w-]+)+/[^\s<]*", soften, piece)
        pieces[i] = piece
    return "".join(pieces)


def items(body):
    # Inside a section, each "### name" starts one item (a person, an
    # opportunity). Items are boxed up so a template can lay them out as cards.
    parts = re.split(r"(?=<h3>)", body)
    if len(parts) < 2:
        return body
    boxed = "".join(f'<div class="item">{part}</div>' for part in parts[1:])
    return f'{parts[0]}<div class="items">{boxed}</div>'


def read_brief(markdown):
    # Steps 1 and 2: turn a brief's Markdown into safe HTML and cut it into
    # its parts. Returns (title, note, sections, team_check), where sections
    # maps each simplified heading to that section's finished HTML, in order.
    # The PDF step fills a template with these; the website counter (web.py)
    # sends them to the page. Both get the same safe HTML from one place.
    #
    # The house rules end every answer with a "Team check:" line. It is about
    # the run, not the meeting, so the template decides whether to show it.
    # It is usually the last line, but a model may bold the label or add a
    # closing question for you after it, so the last line that starts with it
    # is taken, wherever it sits.
    lines = markdown.rstrip().split("\n")
    team_check = ""
    for number in range(len(lines) - 1, -1, -1):
        found = re.match(r"\s*[*_]*team check:[*_]*\s*(.*)", lines[number], re.I)
        if found:
            team_check = f"Team check: {found.group(1)}".strip()
            del lines[number]
            break

    # html=False shows any raw HTML as harmless text. No "image": the page can
    # never be made to fetch a picture, which could leak what's in it. No
    # "link" or "reference": a link can show one address and lead to another,
    # so addresses appear only as written.
    reader = MarkdownIt("commonmark", {"html": False}).disable(["image", "link", "reference"])
    chunks = re.split(r"(?=<h2>)", reader.render("\n".join(lines)))

    top = chunks[0]
    found = re.search(r"<h1>(.*?)</h1>", top, re.S)
    title = plain(found.group(1)) if found else ""
    note = dress(top.replace(found.group(0), "") if found else top).strip()

    # Sections are filed under a simplified heading ("who-you-re-meeting"),
    # so a curly apostrophe or a stray capital can't send one to the wrong
    # place. A heading used twice keeps both sections, one after the other:
    # plating must never lose food.
    sections = {}   # the simplified heading -> that section's finished HTML
    for chunk in chunks[1:]:
        heading, body = re.match(r"<h2>(.*?)</h2>(.*)", chunk, re.S).groups()
        name = plain(heading)
        sections[slug(name)] = sections.get(slug(name), "") + (
            f'<section data-name="{slug(name)}"><h2>{html.escape(name)}</h2>{items(dress(body))}</section>')
    return title, note, sections, team_check


def build_page(markdown, template, answers=(), root=ROOT, today=None):
    # Step 3: fill the agent's template with the brief's parts.
    title, note, sections, team_check = read_brief(markdown)

    answered = "".join(f'<div class="answer"><span>{html.escape(question)}</span><p>{html.escape(answer)}</p></div>'
                       for question, answer in answers if answer)

    # Sections the template asks for by name leave the general flow.
    placed = {slug(name) for name in re.findall(r"\{\{\s*section:\s*([^}]+?)\s*\}\}", template)}
    rest = "".join(page for name, page in sections.items() if name not in placed)

    day = today or date.today()

    def fill(match):
        key = match.group(1).strip()
        kind, _, value = (part.strip() for part in key.partition(":"))
        if kind == "section":
            return sections.get(slug(value), "")   # a section the agent left out leaves a gap
        if kind == "file":
            path = (root / value).resolve()
            if root.resolve() not in path.parents or not path.is_file():
                raise PdfError(f"the template asks for {value!r}, which isn't a file in the agentcity folder")
            kinds = {".woff2": "font/woff2", ".png": "image/png", ".svg": "image/svg+xml"}
            packed = base64.b64encode(path.read_bytes()).decode()
            return f"data:{kinds.get(path.suffix, 'application/octet-stream')};base64,{packed}"
        simple = {"title": html.escape(title), "note": note, "answers": answered, "rest": rest,
                  "team check": html.escape(team_check), "date": f"{day:%b} {day.day}, {day.year}"}
        if key not in simple:
            raise PdfError(f"the template uses {{{{{key}}}}}, which the PDF step doesn't know")
        return simple[key]

    return re.sub(r"\{\{(.+?)\}\}", fill, template)


def find_browser():
    for candidate in BROWSERS:
        if Path(candidate).is_file():
            return candidate
        if shutil.which(candidate):
            return shutil.which(candidate)
    return None


def print_pdf(page, target):
    browser_path = find_browser()
    if not browser_path:
        raise PdfError("Google Chrome wasn't found on this computer (Edge, Brave or Chromium also work)")
    # Chrome refuses to start as the root user without this switch. Only
    # coding-agent workspaces run as root; on your Mac it is never added.
    switches = ["--no-sandbox"] if hasattr(os, "geteuid") and os.geteuid() == 0 else []
    # Playwright is loaded here, not at the top of the file, because only
    # printing needs it. The website counter (web.py) reads briefs with this
    # file too, and it has no browser to drive.
    from playwright.sync_api import Error as BrowserError
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as playwright:
            # A fresh, private browser: it never touches the Chrome you have open.
            browser = playwright.chromium.launch(executable_path=browser_path, args=switches, timeout=SECONDS * 1000)
            try:
                tab = browser.new_page()
                tab.set_default_timeout(SECONDS * 1000)
                tab.set_content(page, wait_until="load")
                tab.evaluate("document.fonts.ready")   # wait until the brief's own fonts are in place
                # The template's own page size and margins decide the layout.
                tab.pdf(path=str(target), prefer_css_page_size=True, print_background=True)
            finally:
                browser.close()
    except BrowserError as problem:
        target.unlink(missing_ok=True)
        raise PdfError(f"the browser couldn't print the page ({str(problem).splitlines()[0]})") from None
    if not target.exists() or target.stat().st_size == 0:
        raise PdfError("the browser didn't produce a PDF")


def run_day(brief):
    # A saved brief's file name starts with the day of its run, like
    # "2026-11-10_14-02-11-pre-meeting.md". Printing it again weeks later must
    # still say when the research was done, not when the PDF was printed.
    try:
        return datetime.strptime(brief.name[:10], "%Y-%m-%d").date()
    except ValueError:
        return None   # some other file name: fall back to today


def make_pdf(brief, template, answers=(), root=ROOT):
    # brief: the saved Markdown file. The PDF lands beside it with the same name.
    target = brief.with_suffix(".pdf")
    print_pdf(build_page(brief.read_text(), template.read_text(), answers, root, run_day(brief)), target)
    return target
