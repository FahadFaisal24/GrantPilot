"""Tables. Profile data stays in the local SQLite file; nothing here is sent
anywhere except the project description, and only when the founder runs the
AI assessor."""
from __future__ import annotations

from typing import Optional

from sqlmodel import Field, SQLModel


class Case(SQLModel, table=True):
    id: str = Field(primary_key=True)
    created_at: str
    updated_at: str
    profile_json: str                      # FounderProfile
    assessments_json: str = "{}"           # requirement_id -> QualitativeAssessment
    as_of: Optional[str] = None            # fixed assessment date (demo reproducibility); else today
    confirmed_at: Optional[str] = None
    confirmed_snapshot_json: Optional[str] = None
    confirmed_snapshot_sha256: Optional[str] = None


class AuditEvent(SQLModel, table=True):
    """Append-only, hash-chained: each event hashes its content and the
    previous event's hash, so any later edit or deletion is detectable."""
    id: Optional[int] = Field(default=None, primary_key=True)
    case_id: str = Field(index=True)
    seq: int
    ts: str
    actor: str          # founder | ai | system
    action: str
    detail_json: str
    prev_hash: str
    hash: str


class Draft(SQLModel, table=True):
    """AI-generated draft tied to one confirmed snapshot. Provisional until the
    founder approves it; only approved drafts are exported."""
    id: str = Field(primary_key=True)
    case_id: str = Field(index=True)
    kind: str
    snapshot_sha256: str
    status: str = "provisional"          # provisional | approved
    title: str
    paragraphs_json: str                 # current text (founder edits applied)
    ai_paragraphs_json: str              # original AI text, kept for transparency
    fact_keys_json: str
    missing_information_json: str
    checks_json: str
    edited: bool = False
    model: Optional[str] = None
    provider: Optional[str] = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached: bool = False
    created_at: str
    approved_at: Optional[str] = None
