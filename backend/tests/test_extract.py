"""Offline tests for extraction post-processing (no LLM)."""
from __future__ import annotations

from app.catalogue.extract import chunk_text, postprocess
from app.catalogue.schemas import ExtractedChunk, ExtractedRequirement
from app.llm.service import strict_json_schema

TEXT = ("L'entreprise doit être une PME.\n"
        "Elle doit avoir été créée depuis moins de 8 ans.\n"
        "Le projet doit présenter un caractère innovant.")


def req(quote, evaluation="deterministic", field="company_age_years", op="lt", num=8.0):
    return ExtractedRequirement(description_en="d", category="company_age", evaluation=evaluation,
                                profile_field=field, operator=op, value_number=num, value_text=None,
                                quote_fr=quote)


def chunk(*reqs):
    return ExtractedChunk(programme_name="JEI", funding_type="tax_status", summary_en="s",
                          availability="rolling", availability_quote=None, deadline_iso=None,
                          deadline_quote=None, amount_quote=None, requirements=list(reqs))


def run(*reqs):
    return postprocess("jei", "src", "sha", TEXT, [chunk(*reqs)])


def test_verified_deterministic_rule_is_kept():
    acc, rej = run(req("Elle doit avoir été créée depuis moins de 8 ans."))
    assert len(acc) == 1 and not rej
    r = acc[0]
    c = r.conditions[0]
    assert (r.evaluation, c.field, c.operator, c.value_number) == ("deterministic", "company_age_years", "lt", 8.0)
    assert r.quote_verified and r.review_status == "draft" and r.source_text_sha256 == "sha"


def test_wrongly_typed_value_is_downgraded_not_stored():
    # LLM put the year 2023 as a number on a date field -> invalid -> downgraded
    acc, _ = run(req("Elle doit avoir été créée depuis moins de 8 ans.", field="company_registration_date", num=2023.0))
    assert acc[0].evaluation == "llm_assessed" and acc[0].conditions == []
    assert "downgraded" in acc[0].extraction_note
    # out-of-range ratio
    acc, _ = run(req("Elle doit avoir été créée depuis moins de 8 ans.", field="rd_expense_ratio", op="gte", num=20.0))
    assert acc[0].evaluation == "llm_assessed"


def test_hallucinated_or_altered_quote_is_rejected():
    acc, rej = run(req("Elle doit avoir été créée depuis moins de 10 ans."))
    assert acc == [] and rej[0]["reason"].startswith("quote not found")


def test_unknown_field_and_incomplete_rule_are_downgraded():
    acc, _ = run(req("L'entreprise doit être une PME.", field="is_sme_magic", op="is_true", num=None))
    assert acc[0].evaluation == "llm_assessed" and acc[0].conditions == []
    assert "unknown profile_field" in acc[0].extraction_note
    acc, _ = run(req("L'entreprise doit être une PME.", field="employees", op="lt", num=None))
    assert acc[0].evaluation == "llm_assessed"


def test_non_deterministic_rules_carry_no_rule_values_and_duplicates_merge():
    q = "Le projet doit présenter un caractère innovant."
    acc, _ = run(req(q, evaluation="llm_assessed", field=None, op=None, num=None),
                 req(q, evaluation="llm_assessed", field=None, op=None, num=None))
    assert len(acc) == 1 and acc[0].conditions == []


def test_out_of_list_values_are_normalised_with_note():
    bad = req("L'entreprise doit être une PME.", evaluation="maybe", field=None, op="approximately", num=None)
    bad.category = "eligibility_size"
    acc, _ = run(bad)
    r = acc[0]
    assert (r.category, r.evaluation, r.conditions) == ("other", "llm_assessed", [])
    assert "mapped to 'other'" in r.extraction_note and "operator" in r.extraction_note


def test_chunking_never_splits_lines_and_respects_limit():
    text = "\n".join(f"ligne {i} " + "x" * 50 for i in range(500))
    parts = chunk_text(text, max_chars=2000)
    assert all(len(p) <= 2000 for p in parts)
    assert "".join(parts).replace("\n", "") == text.replace("\n", "")


def test_invalid_output_splits_chunk_and_records_small_failures():
    from app.catalogue.extract import _extract_part
    from app.llm.base import LLMOutputInvalid, LLMResponse, LLMUsage

    class FakeService:
        def __init__(self):
            self.calls = 0

        def complete_structured(self, messages, model, **kw):
            self.calls += 1
            text = messages[1]["content"]
            if len(text) > 3500 or "POISON" in text:
                raise LLMOutputInvalid("bad json")
            return chunk(), LLMResponse(text="{}", provider="fake", model="m", usage=LLMUsage(1, 1, 2), latency_ms=1)

    part = "\n".join(f"ligne {i} " + "y" * 60 for i in range(80))  # ~5.7K chars
    meta = {"model_calls": 0, "cached_calls": 0, "total_tokens": 0, "models": set()}
    svc = FakeService()
    outs = _extract_part("jei", {"id": "s", "authority": "A", "url": "u"}, part, "1/1", svc, meta, lambda *_: None)
    assert len(outs) == 2 and meta["model_calls"] == 2 and "failed_chunks" not in meta

    meta = {"model_calls": 0, "cached_calls": 0, "total_tokens": 0, "models": set()}
    outs = _extract_part("jei", {"id": "s", "authority": "A", "url": "u"}, "POISON short", "1/1", svc, meta, lambda *_: None)
    assert outs == [] and meta["failed_chunks"][0]["error"] == "LLM_OUTPUT_INVALID"


def test_llm_output_schema_is_strict():
    schema = strict_json_schema(ExtractedChunk)
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"])
    item = schema["$defs"]["ExtractedRequirement"]
    assert item["additionalProperties"] is False and "quote_fr" in item["required"]
