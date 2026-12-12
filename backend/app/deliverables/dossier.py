"""Dossier export (Markdown and printable HTML) from a confirmed snapshot."""
from __future__ import annotations

from typing import Any

from jinja2 import Environment, select_autoescape

from ..catalogue.schemas import Programme
from .brief import Brief

STATUS = {"MET": "✓ met", "NOT_MET": "✗ not met", "MISSING_INFO": "? missing info",
          "NEEDS_EXPERT": "⚑ expert check", "ASSESSMENT_PENDING": "… to assess"}
OUTCOME = {"PRELIMINARY_MATCH": "Preliminary match", "INFO_MISSING": "Information missing",
           "NEEDS_ASSESSMENT": "Needs assessment", "AWAITING_REVIEW": "Awaiting review",
           "NOT_ELIGIBLE": "Not eligible on the facts given", "SOURCE_UNVERIFIED": "Source not verified"}
DISCLAIMER = ("GrantPilot gives preliminary indications based on verbatim quotes from official sources captured on "
              "the dates shown. It is not legal, tax or financial advice and does not guarantee eligibility or "
              "funding. Check the current official rules before applying.")


REDACTED = "Based on the founder's personal situation (omitted from this export)."


def dossier_data(case: dict[str, Any], snapshot: dict[str, Any], brief: Brief, drafts: list[dict[str, Any]],
                 programmes: list[Programme], audit: dict[str, Any], include_personal: bool = False) -> dict[str, Any]:
    """include_personal=False (default) leaves out the founder's own situation (age,
    unemployment benefits, disability...) so the dossier can be shared with an adviser."""
    by_id = {p.id: p for p in programmes}

    def personal_rule(q: dict[str, Any]) -> bool:
        return any(c["field"].startswith("founder_") for c in q.get("conditions", []))

    def scrub(text: str) -> str:
        return REDACTED if not include_personal and "founder_" in text else text
    details = []
    for r in brief.ranking:
        a = snapshot["results"][r.programme_id]
        prog = by_id.get(r.programme_id)
        sources = {s.source_id: s for s in prog.sources} if prog else {}
        reqs = []
        for q in a["requirements"]:
            s = sources.get(q["source_id"])
            qa = q.get("qualitative")
            reqs.append({
                "status": STATUS[q["status"]], "description": q["description_en"],
                "explanation": REDACTED if not include_personal and personal_rule(q) else q["explanation"],
                "quote": q["quote_fr"], "group": q.get("group_label"), "rule_review": q["review_status"],
                "source": f"{s.authority}, captured {(s.retrieved_at or '')[:10]}, sha256 {(s.text_sha256 or '')[:12]}" if s else q["source_id"],
                "ai": None if not qa else {
                    "by": "AI (" + (qa.get("model") or "model") + ")" if qa["assessed_by"] == "llm" else "founder",
                    "review": qa["review_state"], "evidence": qa["evidence"], "note": qa.get("reviewer_note"),
                    "ai_status": qa.get("ai_status")},
            })
        details.append({"name": r.programme_name, "rank": r.rank, "outcome": OUTCOME[a["outcome"]],
                        "summary": a["summary"], "reqs": reqs,
                        "limitations": prog.known_limitations if prog else [],
                        "sources": [{"authority": s.authority, "url": s.url, "available": s.available,
                                     "captured": (s.retrieved_at or "")[:10]} for s in (prog.sources if prog else [])]})
    ai_calls = ai_tokens = 0
    for e in audit["events"]:
        if e["action"] in ("ai_assessment_run", "draft_generated"):
            ai_calls += int(e["detail"].get("calls", 0))
            ai_tokens += int(e["detail"].get("total_tokens", 0))
    approved = [d for d in drafts if d["status"] == "approved" and not d["stale"]]
    b = brief.model_dump(mode="json")
    if not include_personal:
        b["facts"] = [f for f in b["facts"] if not f["personal"]]
        for p in b["discuss"] + b["not_pursued"]:
            for key in ("why", "to_do", "questions", "next_steps"):
                p[key] = [scrub(x) for x in p[key]]
    return {"case": case, "brief": b, "include_personal": include_personal, "outcome_label": OUTCOME, "details": details,
            "drafts": approved, "drafts_excluded": len(drafts) - len(approved), "disclaimer": DISCLAIMER,
            "catalogue_fingerprint": snapshot["catalogue_fingerprint"],
            "audit": {"events": len(audit["events"]), "chain_valid": audit["chain_valid"],
                      "ai_calls": ai_calls, "ai_tokens": ai_tokens}}


def to_markdown(d: dict[str, Any]) -> str:
    b, c = d["brief"], d["case"]
    L = [f"# GrantPilot dossier — {b['company']}", ""]
    if b["synthetic"]:
        L += ["> **Fictional demo data.**", ""]
    L += [f"- Assessed as of: {b['as_of']}", f"- Confirmed by the founder: {c['confirmed_at']}",
          f"- Snapshot SHA-256: `{b['snapshot_sha256']}`", f"- Catalogue fingerprint: `{d['catalogue_fingerprint'][:16]}`",
          "", f"> {d['disclaimer']}", "", "## Ranking", "", f"_{b['ranking_note']}_", "",
          "| # | Programme | Status | Open items |", "|---|---|---|---|"]
    L += [f"| {r['rank']} | {r['programme_name']} | {r['tier_label']} | {r['open_items']} |" for r in b["ranking"]]
    L += ["", "## Key dates", ""]
    L += [f"- **{k['date']}** — {k['label']} ({k['basis']}) « {k['quote_fr']} »" for k in b["key_dates"]] or [
        "- No dated item found in the official sources for the programmes in play."]
    L += ["", "## Meeting brief", "", "### Facts", ""]
    L += [f"- {f['label']}: **{f['value']}** ({f['provenance']})" for f in b["facts"]]
    if not d["include_personal"]:
        L += ["", "_The founder's personal situation is omitted from this export._"]
    L += ["", "### Programmes to discuss", ""]
    for p in b["discuss"]:
        L += [f"#### {p['name']} — {p['status']}", ""] + [f"- {w}" for w in p["why"]]
        for title, items in (("To do", p["to_do"]), ("Questions for the adviser", p["questions"]), ("Next steps", p["next_steps"])):
            if items:
                L += ["", f"_{title}:_"] + [f"- {x}" for x in items]
        L.append("")
    if b["not_pursued"]:
        L += ["### Not pursued for now", ""] + [f"- **{p['name']}** — {p['status']}: {'; '.join(p['why'])}" for p in b["not_pursued"]] + [""]
    if d["drafts"]:
        L += ["## Project presentation (AI-drafted, approved by the founder)", ""]
        for dr in d["drafts"]:
            L += [f"### {dr['title']}", ""] + [x + "\n" for x in dr["paragraphs"]]
            L += [f"_Drafted by {dr['model']} ({dr['provider']}); {'edited and ' if dr['edited'] else ''}approved by the founder on {dr['approved_at']}._", ""]
    if d["drafts_excluded"]:
        L += [f"_{d['drafts_excluded']} draft(s) not included because they were not approved for this snapshot._", ""]
    L += ["## Detailed assessment with official quotes", ""]
    for p in d["details"]:
        L += [f"### {p['rank']}. {p['name']} — {p['outcome']}", "", p["summary"], ""]
        for q in p["reqs"]:
            grp = f" _(one of: {q['group']})_" if q["group"] else ""
            L += [f"- **{q['status']}** — {q['description']}{grp}", f"  - {q['explanation']}",
                  f"  - « {q['quote']} » — {q['source']} — rule: {q['rule_review']}"]
            if q["ai"]:
                ev = "; ".join(f"“{e}”" for e in q["ai"]["evidence"]) or "none"
                L.append(f"  - Assessed by {q['ai']['by']}, {q['ai']['review']}; evidence: {ev}"
                         + (f"; founder note: {q['ai']['note']}" if q["ai"]["note"] else ""))
        if p["limitations"]:
            L += ["", "_Known limitations:_"] + [f"- {x}" for x in p["limitations"]]
        L += [""] + [f"- Source: [{s['authority']}]({s['url']})" + (f" (captured {s['captured']})" if s["available"] else " (not accessible)") for s in p["sources"]] + [""]
    a = d["audit"]
    L += ["## Audit and AI usage", "", f"- Audit events: {a['events']} (integrity check {'passed' if a['chain_valid'] else 'FAILED'})",
          f"- AI provider calls for this case: {a['ai_calls']}, tokens: {a['ai_tokens']} (cache hits not counted)", ""]
    return "\n".join(L)


_ENV = Environment(autoescape=select_autoescape(default=True, default_for_string=True))
_HTML = _ENV.from_string("""<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<title>GrantPilot dossier — {{ b.company }}</title>
<style>
body{font:14px/1.5 system-ui,Segoe UI,Roboto,sans-serif;color:#1c1f23;max-width:900px;margin:30px auto;padding:0 20px}
h1{font-size:24px}h2{border-bottom:2px solid #1f4fd1;padding-bottom:4px;margin-top:32px}h3{margin-top:22px}
table{border-collapse:collapse;width:100%}td,th{border:1px solid #ddd;padding:5px 8px;text-align:left;vertical-align:top}
.meta{color:#555}.disc{background:#fff4dd;border:1px solid #f1d49a;padding:8px 12px;border-radius:6px}
.q{font-style:italic;color:#374151}.src{font-size:12px;color:#666}.ai{font-size:12px;color:#6b3fb5}
.fict{background:#eef0f2;padding:4px 10px;border-radius:6px;display:inline-block;font-weight:600}
li{margin:3px 0}.draft{border-left:4px solid #1d7a46;padding-left:12px}code{font-size:12px}
@media print{body{margin:0;max-width:none}h2{break-after:avoid}.prog{break-inside:avoid-page}a{color:inherit}}
</style></head><body>
<h1>GrantPilot dossier — {{ b.company }}</h1>
{% if b.synthetic %}<p class="fict">Fictional demo data</p>{% endif %}
<p class="meta">Assessed as of {{ b.as_of }} · confirmed by the founder {{ c.confirmed_at }}<br>
Snapshot SHA-256 <code>{{ b.snapshot_sha256 }}</code> · catalogue <code>{{ fp[:16] }}</code></p>
<p class="disc">{{ disclaimer }}</p>
<h2>Ranking</h2><p class="meta">{{ b.ranking_note }}</p>
<table><tr><th>#</th><th>Programme</th><th>Status</th><th>Open items</th></tr>
{% for r in b.ranking %}<tr><td>{{ r.rank }}</td><td>{{ r.programme_name }}</td><td>{{ r.tier_label }}</td><td>{{ r.open_items }}</td></tr>{% endfor %}</table>
<h2>Key dates</h2>{% if b.key_dates %}<ul>{% for k in b.key_dates %}<li><b>{{ k.date }}</b> — {{ k.label }}<br><span class="src">{{ k.basis }}</span> <span class="q">« {{ k.quote_fr }} »</span></li>{% endfor %}</ul>
{% else %}<p>No dated item found in the official sources for the programmes in play.</p>{% endif %}
<h2>Meeting brief</h2><h3>Facts</h3><table>{% for f in b.facts %}<tr><td>{{ f.label }}</td><td><b>{{ f.value }}</b></td><td class="src">{{ f.provenance }}</td></tr>{% endfor %}</table>
{% if not personal %}<p class="meta">The founder's personal situation is omitted from this export.</p>{% endif %}
<h3>Programmes to discuss</h3>{% for p in b.discuss %}<div class="prog"><h3>{{ p.name }} — {{ p.status }}</h3><ul>{% for w in p.why %}<li>{{ w }}</li>{% endfor %}</ul>
{% for title, items in [("To do", p.to_do), ("Questions for the adviser", p.questions), ("Next steps", p.next_steps)] %}{% if items %}<p><i>{{ title }}:</i></p><ul>{% for x in items %}<li>{{ x }}</li>{% endfor %}</ul>{% endif %}{% endfor %}</div>{% endfor %}
{% if b.not_pursued %}<h3>Not pursued for now</h3><ul>{% for p in b.not_pursued %}<li><b>{{ p.name }}</b> — {{ p.status }}: {{ p.why|join("; ") }}</li>{% endfor %}</ul>{% endif %}
{% if drafts %}<h2>Project presentation (AI-drafted, approved by the founder)</h2>{% for dr in drafts %}<div class="draft" lang="fr"><h3>{{ dr.title }}</h3>{% for x in dr.paragraphs %}<p>{{ x }}</p>{% endfor %}</div>
<p class="ai">Drafted by {{ dr.model }} ({{ dr.provider }}); {% if dr.edited %}edited and {% endif %}approved by the founder on {{ dr.approved_at }}.</p>{% endfor %}{% endif %}
{% if excluded %}<p class="meta">{{ excluded }} draft(s) not included because they were not approved for this snapshot.</p>{% endif %}
<h2>Detailed assessment with official quotes</h2>
{% for p in details %}<div class="prog"><h3>{{ p.rank }}. {{ p.name }} — {{ p.outcome }}</h3><p>{{ p.summary }}</p>
<table><tr><th>Status</th><th>Rule and official quote</th></tr>{% for q in p.reqs %}<tr><td>{{ q.status }}</td><td><b>{{ q.description }}</b>{% if q.group %} <i>(one of: {{ q.group }})</i>{% endif %}<br>{{ q.explanation }}<br>
<span class="q" lang="fr">« {{ q.quote }} »</span><br><span class="src">{{ q.source }} · rule {{ q.rule_review }}</span>
{% if q.ai %}<br><span class="ai">Assessed by {{ q.ai.by }}, {{ q.ai.review }}{% if q.ai.evidence %}; evidence: {% for e in q.ai.evidence %}“{{ e }}” {% endfor %}{% endif %}{% if q.ai.note %}; founder note: {{ q.ai.note }}{% endif %}</span>{% endif %}</td></tr>{% endfor %}</table>
{% if p.limitations %}<p><i>Known limitations:</i></p><ul>{% for x in p.limitations %}<li>{{ x }}</li>{% endfor %}</ul>{% endif %}
<p class="src">{% for s in p.sources %}<a href="{{ s.url }}">{{ s.authority }}</a> {% if s.available %}(captured {{ s.captured }}){% else %}(not accessible){% endif %}<br>{% endfor %}</p></div>{% endfor %}
<h2>Audit and AI usage</h2><ul><li>Audit events: {{ a.events }} (integrity check {{ "passed" if a.chain_valid else "FAILED" }})</li>
<li>AI provider calls for this case: {{ a.ai_calls }}, tokens: {{ a.ai_tokens }} (cache hits not counted)</li></ul>
<p class="meta">Generated by GrantPilot. Print this page or save it as PDF from your browser.</p>
</body></html>""")


def to_html(d: dict[str, Any]) -> str:
    return _HTML.render(b=d["brief"], c=d["case"], personal=d["include_personal"], fp=d["catalogue_fingerprint"], disclaimer=d["disclaimer"],
                        details=d["details"], drafts=d["drafts"], excluded=d["drafts_excluded"], a=d["audit"])
