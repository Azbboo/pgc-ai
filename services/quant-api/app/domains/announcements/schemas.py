"""Pydantic v2 schemas for Announcements & In-App Notifications (Feature #25)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator


class AnnouncementPublicItem(BaseModel):
    announcement_id: str
    title: str
    content: str
    kind: str = "INBOX"
    severity: str = "INFO"
    target_plans: list[str] = Field(default_factory=list)
    status: str = "PUBLISHED"
    starts_at: str | None = None
    ends_at: str | None = None
    is_read: bool = False
    read_at: str | None = None
    created_at: str | None = None
    updated_at: str | None = None


class ActiveAnnouncementsResponse(BaseModel):
    items: list[AnnouncementPublicItem] = Field(default_factory=list)
    announcements: list[AnnouncementPublicItem] = Field(default_factory=list)
    unread_count: int = 0


class AnnouncementReadResponse(BaseModel):
    status: str = "ok"
    announcement_id: str
    is_read: bool = True
    read_at: str


class AdminAnnouncementItem(BaseModel):
    announcement_id: str
    title: str
    content: str
    kind: str = "INBOX"
    severity: str = "INFO"
    target_plans: list[str] = Field(default_factory=list)
    status: str = "DRAFT"
    starts_at: str | None = None
    ends_at: str | None = None
    created_by: str | None = None
    read_count: int = 0
    created_at: str | None = None
    updated_at: str | None = None


class AdminAnnouncementsListResponse(BaseModel):
    items: list[AdminAnnouncementItem] = Field(default_factory=list)
    announcements: list[AdminAnnouncementItem] = Field(default_factory=list)
    total: int = 0
    limit: int = 50
    offset: int = 0


class AnnouncementCreateRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    content: str = Field(..., min_length=1, max_length=8000)
    kind: Literal["BANNER", "INBOX"] = "INBOX"
    severity: Literal["INFO", "WARN", "IMPORTANT"] = "INFO"
    target_plans: list[str] = Field(default_factory=list)
    status: Literal["DRAFT", "PUBLISHED", "ARCHIVED"] = "DRAFT"
    starts_at: str | None = None
    ends_at: str | None = None

    @field_validator("kind", "severity", "status", mode="before")
    @classmethod
    def _upper_enum(cls, val: object) -> object:
        return val.strip().upper() if isinstance(val, str) else val


class AnnouncementUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=160)
    content: str | None = Field(default=None, min_length=1, max_length=8000)
    kind: Literal["BANNER", "INBOX"] | None = None
    severity: Literal["INFO", "WARN", "IMPORTANT"] | None = None
    target_plans: list[str] | None = None
    status: Literal["DRAFT", "PUBLISHED", "ARCHIVED"] | None = None
    starts_at: str | None = None
    ends_at: str | None = None

    @field_validator("kind", "severity", "status", mode="before")
    @classmethod
    def _upper_enum(cls, val: object) -> object:
        return val.strip().upper() if isinstance(val, str) else val


class AnnouncementDeleteResponse(BaseModel):
    deleted: bool = True
    announcement_id: str
