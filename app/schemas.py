from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ReviewState = Literal["review_pending", "edited", "confirmed"]
Severity = Literal["block", "warn"]


class Location(BaseModel):
    model_config = ConfigDict(extra="forbid")

    page: int = Field(ge=1, description="页码，1 起")
    bboxes: list[list[float]] = Field(default_factory=list, description="归一化 bbox：[x0,y0,x1,y1]，0-1")
    char_start: int | None = Field(default=None, ge=0)
    char_end: int | None = Field(default=None, ge=0)


class Candidate(BaseModel):
    value_normalized: str
    value_raw: str | None = None
    confidence: float = Field(ge=0, le=1)
    source: str | None = Field(default=None, description="候选来源，如 ocr / rule / cross_ref")


class FieldOut(BaseModel):
    key: str
    display_name: str
    value_type: str
    value_normalized: str | None
    value_raw: str | None
    confidence: float
    review_state: ReviewState
    flags: list[str]
    location: Location | None
    candidates: list[Candidate]
    sort_order: int
    version: int
    updated_at: datetime | None = None


class IssueOut(BaseModel):
    id: str
    field_key: str | None
    code: str
    severity: Severity
    message: str
    status: str


class SummaryOut(BaseModel):
    field_count: int = Field(description="字段总数")
    flagged_count: int = Field(description="带 flags 或 confidence 低于阈值的字段数")
    confirmed_count: int = Field(description="review_state=confirmed 的字段数")
    pending_count: int = Field(description="仍需人工核对的字段数")
    block_issue_count: int = Field(description="severity=block 的问题数")
    warn_issue_count: int = Field(description="severity=warn 的问题数")


class FieldsResponse(BaseModel):
    contract_id: str
    contract_status: str
    contract_version: int
    fields: list[FieldOut]
    validation_issues: list[IssueOut]
    summary: SummaryOut
    generated_at: datetime


class PatchFieldRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: Any = Field(description="新值；按字段 value_type 校验，类型不符返回 422")
    reason: str = Field(min_length=1, max_length=500, description="修改原因，写入 history")
    location: Location | None = Field(default=None, description="可选：人工标注的新位置")


class PickCandidateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    candidate_index: int = Field(ge=0, description="candidates 数组下标，0 起")


class FieldMutationResponse(BaseModel):
    contract_id: str
    field: FieldOut
    changed: bool
    history_appended: bool
    recount_triggered: bool
    validation_issues: list[IssueOut]
    summary: SummaryOut
    generated_at: datetime
