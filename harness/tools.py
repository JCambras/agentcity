# AGENTCITY — KITCHEN EQUIPMENT
#
# Purpose:
# The tools agents can use. The loop runs every tool itself, so every model
# gets the same tools and the same results (see AGENTS.md).
#
# Restaurant analogy:
# The equipment on the counter, each with an instruction card ("parameters":
# what you have to hand it). Which cook may use which equipment, and whether
# they must ask the owner first, is decided per agent in its tools.yaml.
# Not here.
#
# What's here now: fetch_page, which reads one web page, and search_web,
# which asks one search service (Tavily) where to look.

import ipaddress
import os
import socket
import time
from urllib.parse import urljoin

import httpx2
from bs4 import BeautifulSoup

# Limits for one page. Everything the agent reads is re-sent to the model on
# every later round, so a long page costs money every round, not just once.
MAX_CHARACTERS = 20_000   # about 5,000 tokens of text
MAX_LINKS = 50
MAX_BYTES = 5_000_000     # stop downloading after 5 MB
SECONDS = 20              # give up on a slow page after this long

# Page parts that are almost never the content: menus, footers and the like.
# (Scripts and styles needn't be listed: BeautifulSoup never counts them as text.)
CLUTTER = ["noscript", "svg", "nav", "header", "footer", "aside", "form", "iframe"]

# Search. One search costs one Tavily credit; the free plan has 1,000 a month.
SEARCH_URL = "https://api.tavily.com/search"
MAX_RESULTS = 5           # leads per search: enough to choose from, cheap to re-send
MAX_EXCERPT = 500         # characters kept of each lead's excerpt

# Tests swap in a fake web here, so they never touch the internet.
TRANSPORT = None


def fetch_page(url):
    # A plain web request: download one page and return its readable text
    # plus the links on it, so the agent can find its way around a site
    # (to "About" or "Team", say) without a search engine.
    if not url.startswith(("http://", "https://")):
        raise ValueError("Only web addresses (http:// or https://) can be read.")

    deadline = time.monotonic() + SECONDS
    cut_short = False
    with new_client() as client, client.stream("GET", url) as response:
        response.raise_for_status()
        kind = response.headers.get("content-type", "text/html").lower()
        if not kind.startswith(("text/", "application/json", "application/xhtml")):
            raise ValueError(f"That address is a {kind.split(';')[0]} file, not a page this tool can read.")
        body = b""
        for chunk in response.iter_bytes():
            body += chunk
            # Keep what we have rather than wait forever or fill the memory.
            if len(body) > MAX_BYTES or time.monotonic() > deadline:
                cut_short = True
                break
        final_url = str(response.url)

    if "html" not in kind:
        text, title, links = body.decode(response.encoding or "utf-8", errors="replace"), "", []
    else:
        page = BeautifulSoup(body, "html.parser")
        title = page.title.get_text(strip=True) if page.title else ""
        # Collect links before tidying up: menus are clutter as text, but
        # they're how the agent finds the rest of the site.
        links = []
        for anchor in page.find_all("a", href=True):
            link = urljoin(final_url, anchor["href"]).split("#")[0]
            if link.startswith(("http://", "https://")) and link not in [l["url"] for l in links]:
                links.append({"text": anchor.get_text(" ", strip=True)[:80], "url": link})
        for part in page(CLUTTER):
            part.decompose()
        lines = (line.strip() for line in page.get_text("\n").splitlines())
        text = "\n".join(line for line in lines if line)

    return {
        "url": final_url,   # where the page really was, after any redirects: cite this
        "title": title,
        "text": text[:MAX_CHARACTERS],
        "cut_short": cut_short or len(text) > MAX_CHARACTERS,
        "links": links[:MAX_LINKS],
    }


def search_web(query):
    # Ask the search service which pages are about something. What comes back
    # is a short list of leads (title, address, excerpt), not facts: the agent
    # still reads a page with fetch_page before using anything from it.
    key = os.environ.get("TAVILY_API_KEY", "")
    if not key or key.endswith("replace-me"):
        raise ValueError("Search isn't set up: there is no TAVILY_API_KEY in .env. Carry on without searching.")

    # The key travels in a header, to the search service and nowhere else: no
    # redirects are followed, and it is never part of an address or a result.
    with httpx2.Client(timeout=SECONDS, transport=TRANSPORT) as client:
        response = client.post(SEARCH_URL, json={"query": query, "max_results": MAX_RESULTS},
                               headers={"Authorization": f"Bearer {key}"})
    if response.status_code != 200:
        # The service says why in {"detail": {"error": "..."}}: a bad key, or
        # the month's searches used up. Pass on its words, with the key removed.
        try:
            detail = response.json()["detail"]
            reason = detail["error"] if isinstance(detail, dict) else detail
        except Exception:
            reason = response.text
        raise ValueError(f"The search service said no ({response.status_code}): {str(reason)[:200].replace(key, '(key hidden)')}")

    return {"query": query,
            "results": [{"title": lead.get("title", ""), "url": lead.get("url", ""),
                         "excerpt": (lead.get("content") or "")[:MAX_EXCERPT]}
                        for lead in response.json().get("results", [])]}


def new_client():
    return httpx2.Client(
        follow_redirects=True, max_redirects=5, timeout=SECONDS, transport=TRANSPORT,
        headers={"User-Agent": "AgentCity/0.1 (research assistant)"},
        # Checked before every request, redirects included, so a public
        # page can't bounce the agent into Jon's own network.
        event_hooks={"request": [refuse_private_addresses]},
    )


def refuse_private_addresses(request):
    # Agents read the public web only. A web page that tells the agent to
    # "fetch http://localhost:..." would otherwise reach programs running on
    # Jon's Mac, or devices on his home network.
    host = request.url.host
    try:
        addresses = {info[4][0] for info in socket.getaddrinfo(host, None)}
    except socket.gaierror:
        raise ValueError(f"Couldn't find {host}: check the address.")
    for address in addresses:
        if not ipaddress.ip_address(address.split("%")[0]).is_global:
            raise PermissionError(f"{host} is a private or local address. Agents may only read the public web.")


# The equipment list. "parameters" describes, in JSON Schema, what each tool
# must be handed; the model reads it to know how to call the tool.
TOOLS = {
    "fetch_page": {
        "run": fetch_page,
        "parameters": {
            "type": "object",
            "properties": {"url": {"type": "string", "description": "The full web address, starting with https://"}},
            "required": ["url"],
        },
    },
    "search_web": {
        "run": search_web,
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string", "description": "What to look for, as you'd type it into a search engine"}},
            "required": ["query"],
        },
    },
}
