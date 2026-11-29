from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import ContractField, RecountJob, ValidationIssue
from .validators import check_stored_value

# 本文件是 DOC-019「合同一致性重算」的对接点。本单只消费它的输出，不实现识别/抽取引擎。
# 真实部署时把 run_recount 换成向 DOC-019 服务发一次重算请求，再回读 issues 表。

ISSUE_NAMESPACE = uuid.UUID("6f1d3a44-58a7-4a09-9d0b-5e0c6f1f2a10")


def _issue_id(contract_id: str, field_key: str | None, code: str) -> str:
    """按 (合同, 字段, 规则码) 派生稳定 id：重算后同一条问题 id 不变，前端不会整表重排。"""
    return str(uuid.uuid5(ISSUE_NAMESPACE, f"{contract_id}:{field_key or '-'}:{code}"))


def _get(fields: list[ContractField], key: str) -> ContractField | None:
    for field in fields:
        if field.field_key == key:
            return field
    return None


def _as_int(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def evaluate(fields: list[ContractField]) -> list[dict]:
    """纯函数：给一组字段，算出当前应有的问题清单。不读写数据库，便于单测。"""
    findings: list[dict] = []

    # 规则 1：逐字段按 value_type 复核已入库值（warn，不阻断保存）。
    for field in fields:
        problem = check_stored_value(field.field_key, field.value_type, field.value_normalized)
        if problem is not None:
            findings.append(
                {
                    "field_key": field.field_key,
                    "code": problem.code,
                    "severity": "warn",
                    "message": problem.message,
                }
            )

    signing = _get(fields, "signing_date")
    effective = _get(fields, "effective_date")
    # 规则 2：签署日不得晚于生效日（block）。
    if signing and effective and signing.value_normalized and effective.value_normalized:
        if signing.value_normalized > effective.value_normalized:
            findings.append(
                {
                    "field_key": "signing_date",
                    "code": "date_order_invalid",
                    "severity": "block",
                    "message": "签署日晚于生效日",
                }
            )

    total = _get(fields, "total_amount_fen")
    deposit = _get(fields, "deposit_fen")
    # 规则 3：押金不得超过合同总额（block）。
    total_fen = _as_int(total.value_normalized) if total else None
    deposit_fen = _as_int(deposit.value_normalized) if deposit else None
    if total_fen is not None and deposit_fen is not None and deposit_fen > total_fen:
        findings.append(
            {
                "field_key": "deposit_fen",
                "code": "deposit_exceeds_total",
                "severity": "block",
                "message": "押金金额大于合同总额",
            }
        )

    return findings


def run_recount(session: Session, contract, trigger: str, field_key: str) -> list[ValidationIssue]:
    """DOC-019 重算：清掉本合同旧问题行，按当前字段值重写，返回最新问题列表。"""
    job = RecountJob(
        org_id=contract.org_id,
        site_id=contract.site_id,
        contract_id=contract.id,
        field_key=field_key,
        trigger=trigger,
        status="queued",
        created_by="system",
        updated_by="system",
    )
    session.add(job)
    session.flush()

    session.query(ValidationIssue).filter(ValidationIssue.contract_id == contract.id).delete(
        synchronize_session=False
    )

    now = datetime.now(timezone.utc)
    fields = list(
        session.scalars(
            select(ContractField)
            .where(ContractField.contract_id == contract.id)
            .order_by(ContractField.sort_order)
        )
    )
    by_key = {field.field_key: field for field in fields}

    for finding in evaluate(fields):
        target = by_key.get(finding["field_key"])
        session.add(
            ValidationIssue(
                id=_issue_id(contract.id, finding["field_key"], finding["code"]),
                org_id=contract.org_id,
                site_id=contract.site_id,
                contract_id=contract.id,
                field_id=target.id if target else None,
                code=finding["code"],
                severity=finding["severity"],
                status="open",
                message=finding["message"],
                detail={"field_key": finding["field_key"]},
                evaluated_at=now,
                created_by="system",
                updated_by="system",
            )
        )

    session.flush()
    job.status = "done"
    job.finished_at = datetime.now(timezone.utc)

    return list(
        session.scalars(
            select(ValidationIssue)
            .where(ValidationIssue.contract_id == contract.id)
            .order_by(ValidationIssue.severity, ValidationIssue.code)
        )
    )
