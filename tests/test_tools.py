# Tests for the page-reading tool. A fake web stands in for the internet, so
# these are free and don't depend on any real site being up.

import httpx2
import pytest

from harness import tools
from harness.tools import fetch_page

# A public address, written as numbers so no internet lookup is needed.
PUBLIC = "http://93.184.215.14"


def fake_web(monkeypatch, pages):
    # pages: {address: reply}. Returns the list of addresses actually contacted.
    contacted = []

    def handle(request):
        contacted.append(str(request.url))
        return pages[str(request.url)]

    monkeypatch.setattr(tools, "TRANSPORT", httpx2.MockTransport(handle))
    return contacted


def test_a_page_comes_back_as_readable_text_and_links(monkeypatch):
    # One visit checks what the agent relies on: it follows a redirect and
    # reports the final address (the one to cite), keeps menu links but not
    # menu clutter, drops scripts, and cuts long pages short.
    html = ("<html><head><title>Acme</title><script>steal()</script></head><body>"
            "<nav><a href='/team'>Our team</a> <a href='https://news.example/acme#top'>Press</a></nav>"
            "<main><p>Acme makes anvils.</p><p>" + "x" * 500 + "</p></main>"
            "<footer>Copyright Acme</footer></body></html>")
    fake_web(monkeypatch, {
        f"{PUBLIC}/": httpx2.Response(301, headers={"location": f"{PUBLIC}/home"}),
        f"{PUBLIC}/home": httpx2.Response(200, headers={"content-type": "text/html"}, text=html),
    })
    monkeypatch.setattr(tools, "MAX_CHARACTERS", 200)

    page = fetch_page(f"{PUBLIC}/")

    assert page["url"] == f"{PUBLIC}/home" and page["title"] == "Acme"
    assert "Acme makes anvils." in page["text"]
    assert not any(clutter in page["text"] for clutter in ("steal()", "Our team", "Copyright"))
    assert page["links"] == [{"text": "Our team", "url": f"{PUBLIC}/team"},
                             {"text": "Press", "url": "https://news.example/acme"}]
    assert len(page["text"]) <= 200 and page["cut_short"] is True


@pytest.mark.parametrize("address", [
    "http://127.0.0.1:11434/api/tags",   # a program running on Jon's own Mac
    f"{PUBLIC}/go",                      # a public page that redirects into his home network
], ids=["local_address", "redirect_into_home_network"])
def test_private_addresses_are_refused(monkeypatch, address):
    # A web page could tell the agent to read addresses inside Jon's network.
    # Checking only the first address would miss the redirect, so both count.
    contacted = fake_web(monkeypatch, {
        f"{PUBLIC}/go": httpx2.Response(302, headers={"location": "http://192.168.1.1/admin"}),
    })
    with pytest.raises(PermissionError):
        fetch_page(address)
    # Refused before sending: the private address was never contacted.
    assert not any(private in seen for seen in contacted for private in ("127.0.0.1", "192.168.1.1"))
