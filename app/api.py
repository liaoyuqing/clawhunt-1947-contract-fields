from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, Request, Response
from sqlalchemy.orm import Session

from . import service
from .db import get_db
from .iam import AuthContext, require_scope
from .models import Contract, ContractField, ValidationIssue
from .schemas import (
    Candidate,
    FieldMutationResponse,
    FieldOut,
    FieldsResponse,
    IssueOut,
    Location,
    PatchFieldRequest,
    PickCandidateRequest,
    SummaryOut,
)
from .service import FLAG_LOW_CONFIDENCE, MAX_CANDIDATES, validate_contract_id, validate_field_key

router = APIRouter(prefix="/api/doc/contracts", tags=["doc-contract-fields"])


def _actor_id(actor: AuthContext) -> str:
    return actor.subject


def _field_out(field: ContractField) -> FieldOut:
    location = Location(**field.location) if field.location else None
    candidates = [Candidate(**item) for item in list(field.candidates or [])[:MAX_CANDIDATES]]
    return FieldOut(
        key=field.field_key,
        display_name=field.display_name,
        value_type=field.value_type,
        value_normalized=field.value_normalized,
        value_raw=field.value_raw,
        confidence=field.confidence,
        review_state=field.review_state,
        flags=list(field.flags or []),
        location=location,
        candidates=candidates,
        sort_order=field.sort_order,
        version=field.version,
        updated_at=field.updated_at,
    )


def _issue_out(issue: ValidationIssue) -> IssueOut:
    return IssueOut(
        id=issue.id,
        field_key=(issue.detail or {}).get("field_key"),
        code=issue.code,
        severity=issue.severity,
        message=issue.message,
        status=issue.status,
    )


def _is_flagged(field: ContractField) -> bool:
    return bool(field.flags) or field.confidence < FLAG_LOW_CONFIDENCE


def _summary(fields: list[ContractField], issues: list[ValidationIssue]) -> SummaryOut:
    return SummaryOut(
        field_count=len(fields),
        flagged_count=sum(1 for field in fields if _is_flagged(field)),
        confirmed_count=sum(1 for field in fields if field.review_state == "confirmed"),
        pending_count=sum(1 for field in fields if field.review_state != "confirmed"),
        block_issue_count=sum(1 for issue in issues if issue.severity == "block"),
        warn_issue_count=sum(1 for issue in issues if issue.severity == "warn"),
    )


def _snapshot(session: Session, contract: Contract):
    fields = service.list_fields(session, contract)
    issues = service.list_issues(session, contract)
    return fields, issues


@router.get(
    "/{contract_id}/fields",
    response_model=FieldsResponse,
    summary="按 sort_order 返回合同抽取字段、校验问题与汇总",
    responses={401: {"description": "缺少或无效令牌"}, 403: {"description": "缺少 doc.contract.review"}, 404: {"description": "合同不存在"}},
)
def get_contract_fields(
    contract_id: str,
    response: Response,
    session: Session = Depends(get_db),
    actor: AuthContext = Depends(require_scope),
) -> FieldsResponse:
    contract = service.load_contract(session, validate_contract_id(contract_id), actor.org_ids)
    fields, issues = _snapshot(session, contract)
    etag = f'"contract-{contract.id}-{sum(field.version for field in fields)}-{len(issues)}"'
    response.headers["ETag"] = etag
    response.headers["Cache-Control"] = "no-store"
    return FieldsResponse(
        contract_id=contract.id,
        contract_status=contract.status,
        contract_version=max([field.version for field in fields], default=0),
        fields=[_field_out(field) for field in fields],
        validation_issues=[_issue_out(issue) for issue in issues],
        summary=_summary(fields, issues),
        generated_at=datetime.now(timezone.utc),
    )


def _mutation_response(
    session: Session,
    contract: Contract,
    field: ContractField,
    changed: bool,
    response: Response,
) -> FieldMutationResponse:
    fields, issues = _snapshot(session, contract)
    response.headers["ETag"] = f'"field-{field.field_key}-{field.version}"'
    return FieldMutationResponse(
        contract_id=contract.id,
        field=_field_out(field),
        changed=changed,
        history_appended=True,
        recount_triggered=True,
        validation_issues=[_issue_out(issue) for issue in issues],
        summary=_summary(fields, issues),
        generated_at=datetime.now(timezone.utc),
    )


@router.patch(
    "/{contract_id}/fields/{field_key}",
    response_model=FieldMutationResponse,
    summary="人工修改字段值（按 value_type 校验，If-Match 做乐观锁）",
    responses={
        409: {"description": "合同已定稿，只读"},
        412: {"description": "If-Match 与字段当前 version 不一致"},
        422: {"description": "值不符合字段 value_type"},
        428: {"description": "缺少 If-Match"},
    },
)
def patch_contract_field(
    contract_id: str,
    field_key: str,
    payload: PatchFieldRequest,
    response: Response,
    if_match: str | None = Header(default=None, alias="If-Match"),
    session: Session = Depends(get_db),
    actor: AuthContext = Depends(require_scope),
) -> FieldMutationResponse:
    contract = service.load_contract(session, validate_contract_id(contract_id), actor.org_ids)
    field = service.load_field(session, contract, validate_field_key(field_key))
    expected = service.parse_if_match(if_match)
    location = payload.location.model_dump() if payload.location else None
    service.apply_patch(
        session,
        contract,
        field,
        expected_version=expected,
        value=payload.value,
        reason=payload.reason,
        location=location,
        actor=_actor_id(actor),
    )
    return _mutation_response(session, contract, field, changed=True, response=response)


@router.post(
    "/{contract_id}/fields/{field_key}/accept",
    response_model=FieldMutationResponse,
    summary="接受当前值为最终值（review_state=confirmed）",
)
def accept_contract_field(
    contract_id: str,
    field_key: str,
    response: Response,
    if_match: str | None = Header(default=None, alias="If-Match"),
    session: Session = Depends(get_db),
    actor: AuthContext = Depends(require_scope),
) -> FieldMutationResponse:
    contract = service.load_contract(session, validate_contract_id(contract_id), actor.org_ids)
    field = service.load_field(session, contract, validate_field_key(field_key))
    expected = service.parse_if_match(if_match)
    service.apply_accept(session, contract, field, expected_version=expected, actor=_actor_id(actor))
    return _mutation_response(session, contract, field, changed=True, response=response)


@router.post(
    "/{contract_id}/fields/{field_key}/pick",
    response_model=FieldMutationResponse,
    summary="选用某个备选值（review_state 回到 edited 并触发重算）",
)
def pick_contract_field_candidate(
    contract_id: str,
    field_key: str,
    payload: PickCandidateRequest,
    response: Response,
    if_match: str | None = Header(default=None, alias="If-Match"),
    session: Session = Depends(get_db),
    actor: AuthContext = Depends(require_scope),
) -> FieldMutationResponse:
    contract = service.load_contract(session, validate_contract_id(contract_id), actor.org_ids)
    field = service.load_field(session, contract, validate_field_key(field_key))
    expected = service.parse_if_match(if_match)
    service.apply_pick(
        session,
        contract,
        field,
        expected_version=expected,
        candidate_index=payload.candidate_index,
        actor=_actor_id(actor),
    )
    return _mutation_response(session, contract, field, changed=True, response=response)