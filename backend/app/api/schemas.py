"""Request bodies of the REST API. No FastAPI import: the in-browser build (app/static_api.py) validates
requests with the same models."""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field


class CreateCase(BaseModel):
    display_name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=20000)
    values: dict[str, Any] = {}


class CreateDemo(BaseModel):
    as_of: Optional[str] = None


class UpdateProfile(BaseModel):
    values: dict[str, Any] = {}
    description: Optional[str] = Field(default=None, max_length=20000)
    display_name: Optional[str] = Field(default=None, max_length=200)


class Approve(BaseModel):
    note: Optional[str] = Field(default=None, max_length=1000)


class RuleReview(BaseModel):
    status: str
    note: Optional[str] = Field(default=None, max_length=1000)


class EditDraft(BaseModel):
    title: str = Field(min_length=1, max_length=300)
    paragraphs: list[str] = Field(min_length=1, max_length=20)


class Override(BaseModel):
    status: str
    note: str = Field(min_length=1, max_length=1000)
