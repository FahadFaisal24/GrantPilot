"""Human review of the curated catalogue (the catalogue checkpoint).

  report                                   -> catalogue/review_report.html (open in a browser)
  status                                   -> counts per programme
  set <req_id> validated|rejected|curated [note...]
  set-all <programme_id> validated|rejected [note...]   (only touches 'curated' items)

Status meaning:
  curated   = AI-curated from a verbatim official quote; NOT yet confirmed by a person
  validated = confirmed by a human reviewer
  rejected  = excluded by a human reviewer (engine ignores it)
To change a rule's logic, edit catalogue/curation/<programme>.json and run
build_catalogue.py (quotes are re-verified; human decisions are preserved).
Every decision is appended to catalogue/review_log.jsonl.
"""
from __future__ import annotations

import html
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.catalogue.ingest import CATALOGUE_DIR  # noqa: E402
from app.catalogue.schemas import Programme, Requirement  # noqa: E402

PROG_DIR = CATALOGUE_DIR / "programmes"
LOG = CATALOGUE_DIR / "review_log.jsonl"
REVIEWER = os.getenv("GRANTPILOT_REVIEWER", "human_reviewer")


def load_all() -> dict[str, tuple[Path, Programme]]:
    return {p.stem: (p, Programme.model_validate_json(p.read_text(encoding="utf-8")))
            for p in sorted(PROG_DIR.glob("*.json"))}


def save(path: Path, prog: Programme) -> None:
    statuses = {r.review_status for r in prog.requirements}
    if statuses and statuses <= {"validated", "rejected"}:
        prog.review_status = "validated"
    path.write_text(prog.model_dump_json(indent=2) + "\n", encoding="utf-8")


def log(req_id: str, before: str, after: str, note: str | None) -> None:
    with LOG.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                             "reviewer": REVIEWER, "action": "set_status", "requirement_id": req_id,
                             "before": before, "after": after, "note": note}, ensure_ascii=False) + "\n")


def find(req_id: str) -> tuple[Path, Programme, Requirement]:
    for path, prog in load_all().values():
        for r in prog.requirements:
            if r.id == req_id:
                return path, prog, r
    raise SystemExit(f"requirement not found: {req_id}")


def cmd_set(req_id: str, status: str, note: str | None) -> None:
    from app.catalogue.review import ReviewError, set_status
    try:
        before, after = set_status(req_id, status, note, via="cli")
    except ReviewError as exc:
        raise SystemExit(str(exc))
    print(f"{req_id}: {before} -> {after}")


def cmd_set_all(pid: str, status: str, note: str | None) -> None:
    path, prog = load_all()[pid]
    n = 0
    for r in prog.requirements:
        if r.review_status == "curated":
            log(r.id, r.review_status, status, note)
            r.review_status, r.reviewer_note = status, note
            n += 1
    save(path, prog)
    print(f"{pid}: {n} curated requirement(s) -> {status}")


COLORS = {"deterministic": "#2563eb", "llm_assessed": "#7c3aed", "expert_review": "#b45309",
          "draft": "#6b7280", "curated": "#0e7490", "validated": "#15803d", "rejected": "#b91c1c"}


def _cond(c) -> str:
    v = c.value_number if c.value_number is not None else (c.value_date or c.value_text or "")
    return f"{c.field} {c.operator} {v}".strip()


def cmd_report() -> Path:
    e = html.escape
    sections = []
    for _, (_, p) in load_all().items():
        srcs = "".join(
            f'<li><a href="{e(s.url)}" target="_blank">{e(s.authority)}</a> — '
            + (f'{e(s.capture or "")}, retrieved {e((s.retrieved_at or "")[:10])}, sha {e((s.text_sha256 or "")[:12])}'
               f'{", page says: " + e(s.page_verified_date_quote) if s.page_verified_date_quote else ""}'
               if s.available else f'<b style="color:#b91c1c">UNAVAILABLE</b> {e(s.access_note or "")}')
            + "</li>" for s in p.sources)
        rows = []
        for r in p.requirements:
            logic = ""
            if r.conditions:
                logic = " <b>AND</b> ".join(f"<code>{e(_cond(c))}</code>" for c in r.conditions)
            elif r.depends_on_programme:
                logic = f"<code>outcome of {e(r.depends_on_programme)}</code>"
            group = (f'<div class="g">OR-group: {e(r.group_label or r.group_id)}</div>' if r.group_logic == "any" else "")
            rows.append(
                f'<tr><td><code>{e(r.id.split(".", 1)[1])}</code>{group}</td>'
                f'<td><span class="b" style="background:{COLORS[r.evaluation]}">{r.evaluation}</span><div>{logic}</div></td>'
                f'<td>{e(r.description_en)}<div class="q">« {e(r.quote_fr)} »</div>'
                f'{"<div class=n>Why: " + e(r.curation_rationale) + "</div>" if r.curation_rationale else ""}</td>'
                f'<td><span class="b" style="background:{COLORS[r.review_status]}">{r.review_status}</span>'
                f'{"<div class=n>" + e(r.reviewer_note) + "</div>" if r.reviewer_note else ""}</td></tr>')
        lim = "".join(f"<li>{e(x)}</li>" for x in p.known_limitations)
        sections.append(f"""
<section><h2>{e(p.name)} <small>({e(p.id)} · {p.verification_state} · {p.review_status})</small></h2>
{'<p><b>Scope:</b> ' + e(p.scheme_scope) + '</p>' if p.scheme_scope else ''}
<p><b>Type:</b> {e(p.funding_type or '-')} · <b>Availability:</b> {p.availability}
{' · <b>Deadline:</b> ' + e(p.deadline_iso) if p.deadline_iso else ''}</p>
{'<p><b>Benefit:</b> ' + e(p.benefit_en) + '</p>' if p.benefit_en else ''}
{'<p class=q>« ' + e(p.amount_quote) + ' »</p>' if p.amount_quote else ''}
<ul>{srcs}</ul>
{'<details open><summary>Known limitations</summary><ul>' + lim + '</ul></details>' if lim else ''}
<table><tr><th>Rule</th><th>Evaluation / logic</th><th>Requirement · verbatim official quote · rationale</th><th>Review</th></tr>
{''.join(rows) or '<tr><td colspan=4><i>No requirements asserted (no accessible official source).</i></td></tr>'}</table></section>""")
    doc = f"""<!DOCTYPE html><html lang=en><meta charset=utf-8><title>GrantPilot catalogue review</title>
<style>body{{font:14px system-ui;margin:24px;max-width:1250px;color:#111}}table{{border-collapse:collapse;width:100%}}
td,th{{border:1px solid #ddd;padding:6px;vertical-align:top}}th{{background:#f3f4f6;text-align:left}}
.b{{color:#fff;border-radius:4px;padding:1px 6px;font-size:12px}}.q{{color:#374151;font-style:italic;margin-top:4px}}
.n{{color:#92400e;font-size:12px;margin-top:4px}}.g{{color:#0e7490;font-size:12px}}section{{margin-bottom:44px}}code{{font-size:11px}}</style>
<h1>GrantPilot — catalogue review checkpoint</h1>
<p><b>curated</b> = AI-curated from a verbatim official quote, not yet confirmed by a person.
<b>validated</b> = confirmed by a human. Rules in an <b>OR-group</b> are alternatives: one is enough.
Generated {datetime.now().strftime('%Y-%m-%d %H:%M')}.</p>{''.join(sections)}</html>"""
    out = CATALOGUE_DIR / "review_report.html"
    out.write_text(doc, encoding="utf-8")
    print(f"wrote {out}")
    return out


def cmd_status() -> None:
    for pid, (_, p) in load_all().items():
        c = {s: sum(r.review_status == s for r in p.requirements) for s in ("curated", "validated", "rejected")}
        print(f"{pid:32s} {p.verification_state:18s} curated={c['curated']:2d} validated={c['validated']:2d} rejected={c['rejected']:2d}")


def main(argv: list[str]) -> int:
    if not argv or argv[0] == "report":
        cmd_report()
    elif argv[0] == "status":
        cmd_status()
    elif argv[0] == "set" and len(argv) >= 3:
        cmd_set(argv[1], argv[2], " ".join(argv[3:]) or None)
    elif argv[0] == "set-all" and len(argv) >= 3:
        cmd_set_all(argv[1], argv[2], " ".join(argv[3:]) or None)
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
