"""The curated catalogue must be internally consistent and fully quote-verified."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from app.catalogue.ingest import CATALOGUE_DIR  # noqa: E402
from app.catalogue.schemas import Condition, Programme  # noqa: E402

import build_catalogue  # noqa: E402

PROG_DIR = CATALOGUE_DIR / "programmes"
SOURCES = json.loads((CATALOGUE_DIR / "sources.json").read_text(encoding="utf-8"))["sources"]


def programmes() -> list[Programme]:
    return [Programme.model_validate_json(p.read_text(encoding="utf-8")) for p in sorted(PROG_DIR.glob("*.json"))]


def test_every_curated_requirement_is_quote_verified_and_typed():
    progs = programmes()
    assert progs, "catalogue not built"
    for p in progs:
        for r in p.requirements:
            assert r.quote_verified, r.id
            assert r.review_status in ("curated", "validated", "rejected")
            if r.evaluation == "deterministic":
                assert r.conditions or r.depends_on_programme, r.id


def test_unverified_sources_assert_no_rules():
    for p in programmes():
        if p.verification_state == "source_unverified":
            assert p.requirements == [], p.id


def test_any_groups_have_alternatives_and_dependencies_exist():
    ids = {p.id for p in programmes()}
    for p in programmes():
        groups: dict[str, int] = {}
        for r in p.requirements:
            if r.group_logic == "any":
                groups[r.group_id] = groups.get(r.group_id, 0) + 1
            if r.depends_on_programme:
                assert r.depends_on_programme in ids
        assert all(n >= 2 for n in groups.values()), (p.id, groups)


def _spec_with(quote: str) -> dict:
    return {"programme_id": "jei", "name": "x", "funding_type": "tax_status", "availability": "rolling",
            "default_source_id": "jei_service_public", "groups": {},
            "requirements": [{"key": "k", "category": "size", "evaluation": "llm_assessed",
                              "description_en": "d", "quote_fr": quote}]}


def test_build_refuses_a_quote_not_in_the_source():
    srcs = [s for s in SOURCES if s["programme_id"] == "jei"]
    with pytest.raises(build_catalogue.BuildError):
        build_catalogue.build_programme(_spec_with("elle doit employer moins de 999 personnes"), srcs)
    ok = build_catalogue.build_programme(_spec_with("elle doit employer moins de 250 personnes"), srcs)
    assert ok.requirements[0].review_status == "curated"


def test_condition_typing():
    with pytest.raises(ValueError):
        Condition(field="company_registration_date", operator="lt", value_number=2023)
    with pytest.raises(ValueError):
        Condition(field="rd_expense_ratio", operator="gte", value_number=20)
    with pytest.raises(ValueError):
        Condition(field="founder_receives_are", operator="lt", value_number=1)
    assert Condition(field="company_registration_date", operator="gte", value_date="2023-01-01")


# --- sources whose text is not redistributed: only hash metadata + verified-quote hashes are committed ---

def _hash_only_copy(tmp_path: Path, source_id: str) -> Path:
    """Copy a source's snapshot metadata (index.json + quote manifest) without the extracted text."""
    import shutil
    snap_dir = tmp_path / "snapshots"
    (snap_dir / source_id).mkdir(parents=True)
    for name in ("index.json", build_catalogue.MANIFEST_NAME):
        shutil.copy(CATALOGUE_DIR / "snapshots" / source_id / name, snap_dir / source_id / name)
    return snap_dir


def _spec(pid: str) -> dict:
    return json.loads((CATALOGUE_DIR / "curation" / f"{pid}.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("source", [s for s in SOURCES if s.get("redistribute_text") is False],
                         ids=lambda s: s["id"])
def test_restricted_source_builds_from_quote_hashes_without_text(tmp_path, monkeypatch, source):
    monkeypatch.setattr(build_catalogue, "SNAPSHOT_DIR", _hash_only_copy(tmp_path, source["id"]))
    srcs = [s for s in SOURCES if s["programme_id"] == source["programme_id"]]
    prog = build_catalogue.build_programme(_spec(source["programme_id"]), srcs)
    committed = Programme.model_validate_json(
        (PROG_DIR / f"{source['programme_id']}.json").read_text(encoding="utf-8"))
    assert prog.requirements and all(r.quote_verified for r in prog.requirements)
    assert [r.model_dump() for r in prog.requirements] == [r.model_dump() for r in committed.requirements]


def test_without_text_a_new_quote_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(build_catalogue, "SNAPSHOT_DIR", _hash_only_copy(tmp_path, "jei_service_public"))
    srcs = [s for s in SOURCES if s["programme_id"] == "jei"]
    # This quote IS in the real text (asserted below), but was never verified before, so it cannot be accepted blind.
    quote = "Association ou fondation reconnue d'utilité publique à caractère scientifique"
    real = (CATALOGUE_DIR / "snapshots" / "jei_service_public").glob("*.txt")
    assert any(quote in p.read_text(encoding="utf-8") for p in real)
    with pytest.raises(build_catalogue.BuildError, match="ingest_sources.py"):
        build_catalogue.build_programme(_spec_with(quote), srcs)


def test_manifest_for_another_text_version_is_ignored(tmp_path, monkeypatch):
    snap_dir = _hash_only_copy(tmp_path, "jei_service_public")
    m_path = snap_dir / "jei_service_public" / build_catalogue.MANIFEST_NAME
    m = json.loads(m_path.read_text(encoding="utf-8"))
    m_path.write_text(json.dumps({**m, "text_sha256": "0" * 64}), encoding="utf-8")
    monkeypatch.setattr(build_catalogue, "SNAPSHOT_DIR", snap_dir)
    with pytest.raises(build_catalogue.BuildError):
        build_catalogue.build_programme(_spec("jei"), [s for s in SOURCES if s["programme_id"] == "jei"])


def test_restricted_texts_are_excluded_from_git_and_docker():
    root = CATALOGUE_DIR.parents[1]
    gitignore = (root / ".gitignore").read_text(encoding="utf-8")
    dockerignore = (root / ".dockerignore").read_text(encoding="utf-8")
    restricted = [s for s in SOURCES if s.get("redistribute_text") is False]
    assert {s["id"] for s in restricted} == {"pret_honneur_initiative", "ftt_reglement_2026"}
    for s in restricted:
        assert f"backend/catalogue/snapshots/{s['id']}/*.txt" in gitignore
        assert f"backend/catalogue/snapshots/{s['id']}/*.txt" in dockerignore
        assert s.get("reuse_note")
