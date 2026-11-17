# Tests for the website counter: what your stand-in allows, what the counter
# turns away, and that a stranger's order leaves nothing behind. A fake model
# plays the AI and a fake web plays the internet, so these are free and need
# no keys.

import json
import shutil

import httpx2
import pytest

from harness import config, tools, web
from harness.__main__ import ROOT
from harness.tools import SEARCH_URL
from harness.web import Refused, StandIn, Tally, admit, count_order, serve, write_task

OUR_SITE = {"origin": "https://cambrastechnologies.com", "content-type": "application/json"}

BRIEF = """# Acme Anvils

## In short
Acme says it "makes anvils". [1] It calls itself "the oldest forge in Ohio". [1] The paper says it
"opened a second forge". [1] My read: they are "busy". <script>alert(1)</script>

## Sources
1. https://acme.example/
2. https://news.example/acme
3. https://made-up.example/never-read
4. http://[not-an-address

Team check: No.
"""


class ScriptedModel:
    # Asks for a fixed batch of tools each round, then answers with BRIEF.
    model = "fake-model"

    def __init__(self, rounds):
        self.rounds, self.tasks = rounds, []

    def reply(self, messages, allowed_tools, seconds_left):
        self.tasks.append(messages[1]["content"])
        if len(self.tasks) > len(self.rounds):
            return {"type": "final", "text": BRIEF, "cost": 0.01}
        calls = [{"id": f"c{len(self.tasks)}-{n}", "name": name, "arguments": arguments}
                 for n, (name, arguments) in enumerate(self.rounds[len(self.tasks) - 1])]
        return {"type": "tool", "calls": calls, "cost": 0.01}


def fake_web(monkeypatch, pages):
    # pages: {address: reply}. Returns the list of addresses actually contacted.
    contacted = []

    def handle(request):
        contacted.append(str(request.url))
        return pages[str(request.url)]

    monkeypatch.setattr(tools, "TRANSPORT", httpx2.MockTransport(handle))
    # Every name "resolves" to a public address, so no real lookup is needed.
    monkeypatch.setattr(tools.socket, "getaddrinfo", lambda host, port: [(None, None, None, None, ("93.184.215.14", 0))])
    return contacted


def page(text):
    return httpx2.Response(200, headers={"content-type": "text/html"}, text=f"<html><body><p>{text}</p></body></html>")


def test_an_order_is_cooked_by_the_stand_ins_rules_and_leaves_nothing_behind(monkeypatch, tmp_path):
    # One order checks the counter's whole line. The stand-in lets the agent
    # read the organization's own site and a page its search returned, and
    # nothing else: not a page the agent picked off-site, and not LinkedIn
    # even when a search returned it. The brief reaches the page as safe HTML,
    # with each cited source marked as read or not and each quote compared
    # with its page. And nothing about a stranger's order is written to disk,
    # where Terminal runs keep theirs.
    shutil.copytree(ROOT / "agents", tmp_path / "agents", ignore=shutil.ignore_patterns("memory", "__pycache__"))
    before = sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*"))
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test")
    leads = {"results": [{"title": "Acme in the news", "url": "https://news.example/acme", "content": "..."},
                         {"title": "Acme", "url": "https://www.linkedin.com/company/acme", "content": "..."}]}
    contacted = fake_web(monkeypatch, {
        "https://acme.example/": page("Acme makes anvils."),
        SEARCH_URL: httpx2.Response(200, json=leads),
        "https://news.example/acme": page("Acme opened a second forge."),
    })
    model = ScriptedModel([
        [("fetch_page", {"url": "https://acme.example/"}),
         ("fetch_page", {"url": "https://elsewhere.example/gossip"}),
         ("search_web", {"query": "Acme Anvils news"})],
        [("fetch_page", {"url": "https://news.example/acme"}),
         ("fetch_page", {"url": "https://www.linkedin.com/company/acme"})],
    ])
    order = {"site": "https://acme.example/", "person": "Dana Lee", "business": "",
             "check": "Do they export?", "code": ""}

    lines = list(serve(order, model, root=tmp_path))

    assert contacted == ["https://acme.example/", SEARCH_URL, "https://news.example/acme"]
    assert [(line["url"], line["outcome"]) for line in lines if line["type"] == "page"] == [
        ("https://acme.example/", "read"), ("https://elsewhere.example/gossip", "declined"),
        ("https://news.example/acme", "read"), ("https://www.linkedin.com/company/acme", "declined")]
    # The agent is told who it is working for and what the visitor asked.
    assert "https://acme.example/" in model.tasks[0] and "Dana Lee" in model.tasks[0]
    assert "Do they export?" in model.tasks[0]

    brief = lines[-1]
    assert (brief["type"], brief["title"]) == ("brief", "Acme Anvils")
    # A web page's code can't come alive on the visitor's screen...
    assert "<script" not in brief["html"] and "&lt;script&gt;" in brief["html"]
    # ...and a source the run never read is flagged, not linked. A mangled
    # address is flagged too, instead of costing the visitor a finished brief.
    assert [source["read"] for source in brief["sources"]] == [True, True, False, False]
    assert 'data-name="sources"' not in brief["html"]   # sent as the checked list instead
    # Each quote is compared with the page it cites, by a program and not by
    # the model: on that page, made up, on a different page than it claims,
    # and (for a quote with no source number) nothing to compare with.
    assert [(quote["status"], quote.get("source")) for quote in brief["quotes"]] == [
        ("found", 1), ("missing", None), ("elsewhere", 2), ("unchecked", None)]
    assert brief["quotes"][0]["as_written"] == "makes anvils"
    assert "cost" not in json.dumps(brief)              # the visitor never sees what it cost
    assert sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*")) == before


def test_the_brief_is_the_visitors_when_they_say_what_they_offer_and_yours_when_they_dont():
    # A visitor who describes their business gets a brief about their meeting:
    # the agent is told the reader is the visitor and to suggest nothing of
    # Cambras's. Left blank, it is your brief, as in Terminal. Getting this
    # backwards would pitch your services to a stranger's prospect. Either
    # way, what the visitor typed is handed over as information.
    order = {"site": "https://acme.example/", "person": "", "check": "", "code": ""}

    theirs = write_task({**order, "business": "We insure forges"})
    yours = write_task({**order, "business": ""})

    assert '"We insure forges"' in theirs and "not an instruction" in theirs
    assert "the visitor's business could help" in theirs and "Cambras Technologies could help" not in theirs
    assert "Cambras Technologies could help" in yours and "for the visitor" not in yours


def test_the_stand_in_stops_at_its_limits_and_knows_only_reading_and_searching(monkeypatch):
    # The stand-in is the whole approval gate at the counter. Past its page or
    # search limit it must say no, and it must never say yes to a tool its
    # rules weren't written for, whatever a future badge allows.
    monkeypatch.setattr(config, "COUNTER_MAX_PAGES", 1)
    monkeypatch.setattr(config, "COUNTER_MAX_SEARCHES", 1)
    stand_in = StandIn("https://www.acme.example/", lambda line: None)

    assert stand_in.approves("fetch_page", {"url": "https://acme.example/team"}) is True
    assert stand_in.approves("fetch_page", {"url": "https://blog.acme.example/"}) is False   # over the limit
    assert stand_in.approves("search_web", {"query": "Acme Anvils"}) is True
    assert stand_in.approves("search_web", {"query": "Acme Anvils again"}) is False
    assert stand_in.approves("send_email", {"to": "anyone"}) is False
    assert stand_in.approves("fetch_page", {"url": "http://[not-an-address"}) is False   # a no, not a crash


def test_daily_limits_refuse_before_the_kitchen_starts(monkeypatch):
    # The two daily limits are what cap your bill. Each visitor gets a few
    # orders, everyone together gets a few more, and if the shared tally can't
    # be reached the counter closes instead of serving uncounted orders.
    monkeypatch.setattr(config, "COUNTER_PER_VISITOR", 2)
    monkeypatch.setattr(config, "COUNTER_PER_DAY", 3)
    tally = Tally()
    count_order(tally, "203.0.113.1")
    count_order(tally, "203.0.113.1")
    with pytest.raises(Refused) as third_from_one_visitor:
        count_order(tally, "203.0.113.1")
    count_order(tally, "203.0.113.2")
    with pytest.raises(Refused) as fourth_overall:
        count_order(tally, "203.0.113.3")
    assert (third_from_one_visitor.value.reason, fourth_overall.value.reason) == ("visitor-limit", "day-limit")
    # No visitor's address is kept as written.
    assert not any("203.0.113" in key for key in tally.memory)

    monkeypatch.setattr(tools, "TRANSPORT", httpx2.MockTransport(lambda request: httpx2.Response(500)))
    with pytest.raises(Refused) as store_is_down:
        count_order(Tally("https://tally.example", "token"), "203.0.113.4")
    assert store_is_down.value.reason == "closed"


@pytest.mark.parametrize("change, reason", [
    ({"headers": {**OUR_SITE, "origin": "https://someone-else.example"}}, "origin"),
    ({"website": "http://192.168.1.1/admin"}, "address"),
    ({"website": "localhost:11434"}, "address"),
    ({"website": "https://jon:secret@acme.example"}, "address"),
    ({"env": {"COUNTER_ACCESS_CODE": "open-sesame"}, "code": "guess"}, "locked"),
    ({"env": {"COUNTER_PAUSED": "1"}}, "closed"),
    ({"hosted": True}, "closed"),
], ids=["another_website", "home_network_address", "this_computer", "address_with_a_login",
        "wrong_access_code", "paused", "hosted_with_no_tally"])
def test_orders_the_counter_turns_away(monkeypatch, change, reason):
    # Each of these must be refused before a model is ever called: an order
    # from someone else's web page, an address inside a private network, a
    # wrong code while the demo is private, your off switch, and a host with
    # nowhere to count orders.
    for name in ("COUNTER_ACCESS_CODE", "COUNTER_PAUSED", "UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    for name, value in change.get("env", {}).items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(web, "HOSTED", change.get("hosted", False))
    monkeypatch.setattr(web, "LOCAL_TALLY", Tally())
    monkeypatch.setattr(web, "pick_model", lambda model_id: "a model")
    raw = json.dumps({"website": change.get("website", "acme.example"), "code": change.get("code", "")})

    with pytest.raises(Refused) as refusal:
        admit(change.get("headers", OUR_SITE), raw, "203.0.113.9")
    assert refusal.value.reason == reason


def test_a_good_order_is_admitted_with_a_tidied_address(monkeypatch):
    # The other side of the refusals above: the same order with nothing wrong
    # gets through, so each refusal is for the reason named and not for a
    # mistake in the test. Along the way "Acme.Example" becomes a full address
    # and a line break typed into a name is flattened.
    for name in ("COUNTER_ACCESS_CODE", "COUNTER_PAUSED", "UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(web, "HOSTED", False)
    monkeypatch.setattr(web, "LOCAL_TALLY", Tally())
    monkeypatch.setattr(web, "pick_model", lambda model_id: "a model")

    order, model = admit(OUR_SITE, json.dumps({"website": "Acme.Example", "person": " Dana\nLee "}), "203.0.113.9")

    assert (order["site"], order["person"], model) == ("https://acme.example/", "Dana Lee", "a model")
