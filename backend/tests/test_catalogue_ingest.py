"""Offline tests: quote verification, HTML extraction, snapshot versioning."""
from __future__ import annotations

import json

import httpx

from app.catalogue.ingest import html_to_text, ingest_local_file, ingest_source
from app.evidence.text import normalise, quote_in_source

SOURCE = "L’entreprise doit avoir moins de 8 ans.\nElle emploie moins de 250 personnes."


def test_quote_matching_tolerates_typography_but_not_changes():
    assert quote_in_source("L'entreprise doit avoir moins de 8 ans.", SOURCE)
    assert quote_in_source("moins de 8 ans. Elle emploie", SOURCE)  # across line break
    assert not quote_in_source("moins de 10 ans", SOURCE)             # altered number
    assert not quote_in_source("", SOURCE)
    assert normalise("« Bonjour »") == normalise('"Bonjour"')


def test_html_extraction_keeps_inline_text_together_and_drops_noise():
    html = """<html><body><nav>Menu</nav><main>
      <div class="share-buttons">Partager la page</div>
      <p>have a <strong>innovative</strong> product<a href="#">, service</a> or model</p>
      <ul><li>Condition A</li><li>Condition B</li></ul>
    </main><footer>Footer</footer></body></html>"""
    text = html_to_text(html)
    assert "have a innovative product, service or model" in text
    assert "Condition A\nCondition B" in text
    assert "Partager" not in text and "Menu" not in text and "Footer" not in text


def _client(body: str, status: int = 200, robots: str = "User-agent: *\nAllow: /") -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text=robots)
        return httpx.Response(status, text=body, headers={"content-type": "text/html"})

    return httpx.Client(transport=httpx.MockTransport(handler), base_url="https://gov.test")


PAGE = "<main><p>" + ("Condition d'eligibilite tres importante. " * 10) + "</p></main>"
SRC = {"id": "s1", "programme_id": "p1", "authority": "Test", "kind": "html", "url": "https://gov.test/page"}


def test_snapshot_versioning(tmp_path):
    r1 = ingest_source(SRC, _client(PAGE), snapshot_dir=tmp_path)
    r2 = ingest_source(SRC, _client(PAGE), snapshot_dir=tmp_path)
    r3 = ingest_source(SRC, _client(PAGE.replace("importante", "modifiee")), snapshot_dir=tmp_path)
    assert (r1.status, r2.status, r3.status) == ("new_version", "unchanged", "new_version")
    index = json.loads((tmp_path / "s1" / "index.json").read_text(encoding="utf-8"))
    assert [v["version"] for v in index["versions"]] == [1, 2]
    assert index["versions"][1]["previous_text_sha256"] == index["versions"][0]["text_sha256"]
    assert len(list((tmp_path / "s1").glob("*.txt"))) == 2  # old version kept for audit


def test_robots_block_and_http_errors_are_reported(tmp_path):
    blocked = ingest_source(SRC, _client(PAGE, robots="User-agent: *\nDisallow: /"), snapshot_dir=tmp_path)
    assert blocked.status == "robots_blocked" and not blocked.ok
    forbidden = ingest_source(SRC, _client("no", status=403), snapshot_dir=tmp_path)
    assert forbidden.status == "http_error" and forbidden.http_status == 403
    assert not (tmp_path / "s1").exists()


def test_manual_capture_records_provenance(tmp_path):
    f = tmp_path / "s1.html"
    f.write_text(PAGE, encoding="utf-8")
    r = ingest_local_file(SRC, f, snapshot_dir=tmp_path / "snaps")
    assert r.ok
    index = json.loads((tmp_path / "snaps" / "s1" / "index.json").read_text(encoding="utf-8"))
    assert index["versions"][0]["capture"] == "manual_capture"
    assert "capture" not in index["source"]
