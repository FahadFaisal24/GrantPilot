"""Fetch official sources, extract text, and store hashed, versioned snapshots.

Layout:  backend/catalogue/snapshots/<source_id>/<sha12>.txt   (extracted text)
         backend/catalogue/snapshots/<source_id>/index.json     (version history)

Rules: respect robots.txt, identify honestly, one request per source, no
crawling. A change in the content hash creates a new version; previous
versions are kept for the audit trail.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from urllib import robotparser
from urllib.parse import urlsplit

import httpx
from bs4 import BeautifulSoup
from pypdf import PdfReader

USER_AGENT = "GrantPilotResearchBot/0.1 (student project; respects robots.txt)"
CATALOGUE_DIR = Path(__file__).resolve().parents[2] / "catalogue"
SNAPSHOT_DIR = CATALOGUE_DIR / "snapshots"

_NOISE_TAGS = ["script", "style", "noscript", "nav", "header", "footer", "form", "svg", "iframe", "button", "aside"]


@dataclass
class SnapshotResult:
    source_id: str
    url: str
    final_url: str | None
    ok: bool
    status: str  # new_version | unchanged | robots_blocked | http_error | fetch_error | empty_text
    http_status: int | None = None
    content_type: str | None = None
    raw_sha256: str | None = None
    text_sha256: str | None = None
    text_chars: int = 0
    snapshot_file: str | None = None
    retrieved_at: str | None = None
    detail: str | None = None


def robots_allows(url: str, client: httpx.Client) -> tuple[bool, str]:
    parts = urlsplit(url)
    robots_url = f"{parts.scheme}://{parts.netloc}/robots.txt"
    try:
        resp = client.get(robots_url)
    except httpx.HTTPError as exc:
        return True, f"robots.txt unreachable ({type(exc).__name__}); proceeding"
    if resp.status_code >= 400:
        return True, f"no robots.txt (HTTP {resp.status_code})"
    rp = robotparser.RobotFileParser()
    rp.parse(resp.text.splitlines())
    allowed = rp.can_fetch(USER_AGENT, url)
    return allowed, "allowed by robots.txt" if allowed else "disallowed by robots.txt"


_BLOCK_TAGS = ["p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "div", "section", "tr", "td", "th",
               "dt", "dd", "blockquote", "pre", "table", "ul", "ol", "summary", "details", "figcaption"]
_NOISE_ATTR = re.compile(r"share|partag|social|favori|breadcrumb|fil-ariane|cookie|newsletter|skip|sr-only|visually-hidden",
                         re.IGNORECASE)


def html_to_text(html: str) -> str:
    """Block-aware extraction: newlines only between block elements, so inline
    markup (<a>, <strong>, ...) never splits a sentence. This keeps verbatim
    quotes matchable."""
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(_NOISE_TAGS):
        tag.decompose()
    for tag in soup.find_all(True):
        if tag.attrs is None:  # already removed with a parent
            continue
        attrs = " ".join([tag.get("id") or "", " ".join(tag.get("class") or [])])
        if attrs.strip() and _NOISE_ATTR.search(attrs):
            tag.decompose()
    root = soup.find("main") or soup.find(attrs={"role": "main"}) or soup.find("article") or soup.body or soup
    for br in root.find_all("br"):
        br.replace_with("\n")
    for tag in root.find_all(_BLOCK_TAGS):
        tag.insert_before("\n")
        tag.insert_after("\n")
    text = root.get_text("")
    lines = (re.sub(r"[ \t ]+", " ", ln).strip() for ln in text.splitlines())
    return "\n".join(ln for ln in lines if ln)


def ingest_local_file(source: dict, path: Path, snapshot_dir: Path | None = None) -> "SnapshotResult":
    """Ingest a page a human saved from their browser (for sites that block
    automated clients). Provenance is recorded as manual_capture."""
    raw = path.read_bytes()
    is_pdf = raw[:5] == b"%PDF-"
    text = pdf_to_text(raw) if is_pdf else html_to_text(raw.decode("utf-8", errors="replace"))
    src = {**source, "capture": "manual_capture", "local_file": path.name}
    return _store(src, raw, text, final_url=source["url"], http_status=None,
                  content_type="application/pdf" if is_pdf else "text/html",
                  snapshot_dir=snapshot_dir or SNAPSHOT_DIR)


def pdf_to_text(data: bytes) -> str:
    reader = PdfReader(io.BytesIO(data))
    pages = []
    for i, page in enumerate(reader.pages, start=1):
        pages.append(f"[[page {i}]]\n{(page.extract_text() or '').strip()}")
    return "\n\n".join(pages)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def ingest_source(source: dict, client: httpx.Client, snapshot_dir: Path = SNAPSHOT_DIR) -> SnapshotResult:
    sid, url = source["id"], source["url"]
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    res = SnapshotResult(source_id=sid, url=url, final_url=None, ok=False, status="fetch_error", retrieved_at=now)

    allowed, why = robots_allows(url, client)
    if not allowed:
        res.status, res.detail = "robots_blocked", why
        return res

    try:
        resp = client.get(url)
    except httpx.HTTPError as exc:
        res.detail = f"{type(exc).__name__}: {exc}"[:300]
        return res
    res.http_status, res.final_url = resp.status_code, str(resp.url)
    res.content_type = resp.headers.get("content-type", "").split(";")[0]
    if resp.status_code >= 400:
        res.status, res.detail = "http_error", f"HTTP {resp.status_code}"
        return res

    raw = resp.content
    is_pdf = "pdf" in (res.content_type or "") or raw[:5] == b"%PDF-"
    try:
        text = pdf_to_text(raw) if is_pdf else html_to_text(resp.text)
    except Exception as exc:  # malformed document
        res.status, res.detail = "fetch_error", f"text extraction failed: {exc}"[:300]
        return res
    return _store(source, raw, text, final_url=res.final_url, http_status=res.http_status,
                  content_type=res.content_type, snapshot_dir=snapshot_dir)


def _store(source: dict, raw: bytes, text: str, *, final_url: str | None, http_status: int | None,
           content_type: str | None, snapshot_dir: Path) -> SnapshotResult:
    sid = source["id"]
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    res = SnapshotResult(source_id=sid, url=source["url"], final_url=final_url, ok=False, status="empty_text",
                         http_status=http_status, content_type=content_type, retrieved_at=now)
    if len(text.strip()) < 200:
        res.detail = f"only {len(text.strip())} chars extracted (JS-rendered, scanned or blocked page?)"
        return res

    res.raw_sha256, res.text_sha256, res.text_chars = _sha(raw), _sha(text.encode("utf-8")), len(text)
    out_dir = snapshot_dir / sid
    out_dir.mkdir(parents=True, exist_ok=True)
    index_path = out_dir / "index.json"
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.exists() else {"source": source, "versions": []}

    latest = index["versions"][-1] if index["versions"] else None
    snap_name = f"{res.text_sha256[:12]}.txt"
    res.snapshot_file = f"snapshots/{sid}/{snap_name}"
    if latest and latest["text_sha256"] == res.text_sha256:
        res.status, res.ok = "unchanged", True
        latest["last_checked_at"] = now
        if not (out_dir / snap_name).exists():  # text not redistributed in the repo: restore the local copy
            (out_dir / snap_name).write_text(text, encoding="utf-8")
    else:
        (out_dir / snap_name).write_text(text, encoding="utf-8")
        res.status, res.ok = "new_version", True
        index["versions"].append({
            "version": len(index["versions"]) + 1,
            "retrieved_at": now,
            "last_checked_at": now,
            "capture": source.get("capture", "automated_fetch"),
            "final_url": final_url,
            "content_type": content_type,
            "raw_sha256": res.raw_sha256,
            "text_sha256": res.text_sha256,
            "text_chars": res.text_chars,
            "snapshot_file": res.snapshot_file,
            "previous_text_sha256": latest["text_sha256"] if latest else None,
        })
    index["source"] = {k: v for k, v in source.items() if k not in ("capture", "local_file")}
    index_path.write_text(json.dumps(index, ensure_ascii=False, indent=2), encoding="utf-8")
    return res


def make_client() -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": USER_AGENT, "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.5"},
        follow_redirects=True,
        timeout=httpx.Timeout(30.0, connect=10.0),
    )


def result_dict(r: SnapshotResult) -> dict:
    return asdict(r)
