from __future__ import annotations

import re
from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from .models import Contract, ContractField, FieldHistory, ValidationIssue
from .strategy import run_recount
from .settings import CONTRACT_ID_PATTERN, FIELD_KEY_PATTERN
from .validators import FieldValueError, normalize_value

FLAG_LOW_CONFIDENCE = 0.60
MAX_CANDIDATES = 3

_CONTRACT_ID_RE = re.compile(CONTRACT_ID_PATTERN)
_FIELD_KEY_RE = re.compile(FIELD_KEY_PATTERN)


def validate_contract_id(raw: str) -> str:
    """路径参数在进入任何查询前先做 UUID 格式白名单校验，拒绝异常输入。"""
    if not _CONTRACT_ID_RE.match(raw or ""):
        raise _error("invalid_contract_id", "contract_id 必须是标准 UUID", status.HTTP_422_UNPROCESSABLE_ENTITY)
    return raw.lower()


def validate_field_key(raw: str) -> str:
    """field_key 只允许小写字母开头的 [a-z0-9_]，长度 ≤ 64，避免任意串直达 SQL 与日志。"""
    if not _FIELD_KEY_RE.match(raw or ""):
        raise _error(
            "invalid_field_key",
            "field_key 只允许小写字母或数字组成的标识符（≤64 字符）",
            status.HTTP_422_UNPROCESSABLE_ENTITY,
        )
    return raw


def _error(code: str, message: str, http_status: int, **extra) -> HTTPException:
    detail = {"code": code, "message": message}
    detail.update(extra)
    return HTTPException(status_code=http_status, detail=detail)


def load_contract(session: Session, contract_id: str, org_ids: tuple[str, ...]) -> Contract:
    contract = session.get(Contract, contract_id)
    if contract is None or contract.deleted_at is not None:
        raise _error("contract_not_found", "合同不存在", status.HTTP_404_NOT_FOUND)
    # 数据范围：S2-IAM 下发的 org 集合之外一律按不存在处理，避免泄露他方合同是否存在。
    if contract.org_id not in org_ids:
        raise _error("contract_not_found", "合同不存在", status.HTTP_404_NOT_FOUND)
    return contract


def load_field(session: Session, contract: Contract, key: str) -> ContractField:
    field = session.scalar(
        select(ContractField).where(
            ContractField.contract_id == contract.id,
            ContractField.field_key == key,
            ContractField.deleted_at.is_(None),
        )
    )
    if field is None:
        raise _error("field_not_found", f"字段 {key} 不存在", status.HTTP_404_NOT_FOUND)
    return field


def list_fields(session: Session, contract: Contract) -> list[ContractField]:
    return list(
        session.scalars(
            select(ContractField)
            .where(
                ContractField.contract_id == contract.id,
                ContractField.deleted_at.is_(None),
            )
            .order_by(ContractField.sort_order)
        )
    )


def list_issues(session: Session, contract: Contract) -> list[ValidationIssue]:
    return list(
        session.scalars(
            select(ValidationIssue)
            .where(
                ValidationIssue.contract_id == contract.id,
                ValidationIssue.status == "open",
                ValidationIssue.deleted_at.is_(None),
            )
            .order_by(ValidationIssue.severity, ValidationIssue.code)
        )
    )


def parse_if_match(raw: str | None) -> int:
    """If-Match 只接受单个强校验值（字段当前 version）。缺失或格式不对返回 428。"""
    if raw is None or not raw.strip():
        raise _error(
            "if_match_required",
            "缺少 If-Match 请求头，需携带字段当前 version",
            status.HTTP_428_PRECONDITION_REQUIRED,
        )
    value = raw.strip()
    if len(value) >= 2 and value.startswith('"') and value.endswith('"'):
        value = value[1:-1]
    if value == "*":
        raise _error(
            "if_match_star_unsupported",
            "不支持 If-Match: *，需携带具体 version",
            status.HTTP_428_PRECONDITION_REQUIRED,
        )
    try:
        parsed = int(value)
    except ValueError:
        raise _error(
            "if_match_malformed",
            f"If-Match 必须是整型 version，实际为 {raw}",
            status.HTTP_428_PRECONDITION_REQUIRED,
        )
    if parsed < 1:
        raise _error(
            "if_match_malformed",
            f"If-Match 必须是正整数 version，实际为 {raw}",
            status.HTTP_428_PRECONDITION_REQUIRED,
        )
    return parsed


def assert_editable(contract: Contract) -> None:
    """合同定稿后所有字段写入都返回 409（AC3）。"""
    if contract.status != "review_pending":
        raise _error(
            "contract_not_editable",
            f"合同状态为 {contract.status}，只有核对中的合同可以修改字段",
            status.HTTP_409_CONFLICT,
            contract_status=contract.status,
        )


def assert_version(field: ContractField, expected_version: int) -> None:
    """乐观锁前置判断：If-Match 与当前 version 不一致即 412。"""
    if field.version != expected_version:
        raise _error(
            "version_conflict",
            f"字段 {field.field_key} 已被其他请求修改，当前 version={field.version}",
            status.HTTP_412_PRECONDITION_FAILED,
            field_key=field.field_key,
            current_version=field.version,
            expected_version=expected_version,
            current_value=field.value_normalized,
        )


def _append_history(
    session: Session,
    field: ContractField,
    action: str,
    actor: str,
    version_from: int,
    version_to: int,
    state_from: str,
    state_to: str,
    value_before: str | None,
    value_after: str | None,
    reason: str | None,
) -> None:
    session.add(
        FieldHistory(
            org_id=field.org_id,
            site_id=field.site_id,
            field_id=field.id,
            version_from=version_from,
            version_to=version_to,
            action=action,
            value_before=value_before,
            value_after=value_after,
            review_state_before=state_from,
            review_state_after=state_to,
            reason=reason,
            actor=actor,
            created_by=actor,
            updated_by=actor,
        )
    )


def _conditional_write(
    session: Session,
    contract: Contract,
    field: ContractField,
    expected_version: int,
    values: dict,
) -> int:
    """把「version 比对 + 写入」压成一条 UPDATE ... WHERE version = :expected。

    并发下只有一个事务能命中（rowcount=1），后到的请求 rowcount=0，据此返回 412。
    比对放在 SQL 的 WHERE 里，而不是先 SELECT 再判断，避免检查与写入之间的窗口。
    """
    result = session.execute(
        update(ContractField)
        .where(
            ContractField.id == field.id,
            ContractField.contract_id == contract.id,
            ContractField.version == expected_version,
            # 需求原文：只有 review_pending 状态可修改。edited/confirmed 一律不改。
            ContractField.review_state == "review_pending",
            ContractField.deleted_at.is_(None),
        )
        .values(version=expected_version + 1, **values)
        .execution_options(synchronize_session=False)
    )
    return result.rowcount


def _conflict(session: Session, field: ContractField, expected_version: int) -> HTTPException:
    """写失败后回读当前状态，区分 412（版本冲突）与 409（字段状态不可改）。

    顺序有意为之：先判版本，保证并发场景下后到者稳定拿到 412（AC2）；
    版本一致而写失败，才说明是状态不允许（edited/confirmed）。
    """
    session.expire_all()
    current = session.get(ContractField, field.id)
    if current is not None and current.version == expected_version and current.review_state != "review_pending":
        if current.review_state == "confirmed":
            return _error(
                "field_confirmed_readonly",
                f"字段 {current.field_key} 已是 confirmed 状态，只有 review_pending 状态可修改",
                status.HTTP_409_CONFLICT,
                field_key=current.field_key,
                current_version=current.version,
                current_state=current.review_state,
            )
        return _error(
            "field_state_not_modifiable",
            f"字段 {current.field_key} 当前为 {current.review_state}，只有 review_pending 状态可修改",
            status.HTTP_409_CONFLICT,
            field_key=current.field_key,
            current_version=current.version,
            current_state=current.review_state,
        )
    current_version = current.version if current is not None else None
    current_value = current.value_normalized if current is not None else None
    return _error(
        "version_conflict",
        f"字段 {field.field_key} 已被其他请求修改，当前 version={current_version}",
        status.HTTP_412_PRECONDITION_FAILED,
        field_key=field.field_key,
        current_version=current_version,
        expected_version=expected_version,
        current_value=current_value,
    )


def _assert_field_editable(field: ContractField) -> None:
    """需求原文：只有 review_pending 状态可修改，否则 409。"""
    if field.review_state == "review_pending":
        return
    if field.review_state == "confirmed":
        raise _error(
            "field_confirmed_readonly",
            f"字段 {field.field_key} 已是 confirmed 状态，只有 review_pending 状态可修改",
            status.HTTP_409_CONFLICT,
            field_key=field.field_key,
            current_state=field.review_state,
        )
    raise _error(
        "field_state_not_modifiable",
        f"字段 {field.field_key} 当前为 {field.review_state}，只有 review_pending 状态可修改",
        status.HTTP_409_CONFLICT,
        field_key=field.field_key,
        current_state=field.review_state,
    )


def _finish(session: Session, contract: Contract, field: ContractField, trigger: str) -> ContractField:
    """提交字段修改，再触发 DOC-019 重算并提交问题行。

    条件更新走的是 Core UPDATE（synchronize_session=False），会话里的 ORM 实例仍是旧值；
    提交后先 expire_all 再重算，否则 evaluate() 会读到过期内存值，返回旧快照（AC4 的失败点）。
    """
    session.commit()
    session.expire_all()
    run_recount(session, contract, trigger=trigger, field_key=field.field_key)
    session.commit()
    session.refresh(field)
    return field


def apply_patch(
    session: Session,
    contract: Contract,
    field: ContractField,
    expected_version: int,
    value: object,
    reason: str,
    location: dict | None,
    actor: str,
) -> ContractField:
    assert_editable(contract)
    # 先判版本再判状态：If-Match 过期属于并发冲突，必须稳定返回 412（AC2），
    # 不能被「字段已被别人改过 so 状态是 edited」盖成 409。
    assert_version(field, expected_version)
    _assert_field_editable(field)

    try:
        normalized = normalize_value(field.value_type, value)
    except FieldValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": exc.code,
                "message": exc.message,
                "field_key": field.field_key,
                "value_type": field.value_type,
                "submitted": None if exc.submitted is None else str(exc.submitted),
            },
        )

    value_before = field.value_normalized
    state_before = field.review_state
    now = datetime.now(timezone.utc)
    values: dict = {
        "value_normalized": normalized,
        "value_raw": value if isinstance(value, str) else str(value),
        "review_state": "edited",
        "updated_by": actor,
        "updated_at": now,
    }
    if location is not None:
        values["location"] = location

    if _conditional_write(session, contract, field, expected_version, values) != 1:
        session.rollback()
        raise _conflict(session, field, expected_version)

    _append_history(
        session,
        field,
        action="patch",
        actor=actor,
        version_from=expected_version,
        version_to=expected_version + 1,
        state_from=state_before,
        state_to="edited",
        value_before=value_before,
        value_after=normalized,
        reason=reason,
    )
    return _finish(session, contract, field, trigger="patch")


def apply_accept(
    session: Session,
    contract: Contract,
    field: ContractField,
    expected_version: int,
    actor: str,
) -> ContractField:
    assert_editable(contract)
    assert_version(field, expected_version)
    if field.review_state != "review_pending":
        raise _error(
            "field_state_not_modifiable",
            f"字段 {field.field_key} 当前为 {field.review_state}，只有 review_pending 状态可操作",
            status.HTTP_409_CONFLICT,
            field_key=field.field_key,
            current_state=field.review_state,
        )

    state_before = field.review_state
    values: dict = {
        "review_state": "confirmed",
        "updated_by": actor,
        "updated_at": datetime.now(timezone.utc),
    }
    if _conditional_write(session, contract, field, expected_version, values) != 1:
        session.rollback()
        raise _conflict(session, field, expected_version)

    _append_history(
        session,
        field,
        action="accept",
        actor=actor,
        version_from=expected_version,
        version_to=expected_version + 1,
        state_from=state_before,
        state_to="confirmed",
        value_before=field.value_normalized,
        value_after=field.value_normalized,
        reason="accept current value",
    )
    return _finish(session, contract, field, trigger="accept")


def apply_pick(
    session: Session,
    contract: Contract,
    field: ContractField,
    expected_version: int,
    candidate_index: int,
    actor: str,
) -> ContractField:
    assert_editable(contract)
    assert_version(field, expected_version)
    _assert_field_editable(field)

    candidates = list(field.candidates or [])[:MAX_CANDIDATES]
    if candidate_index >= len(candidates):
        raise _error(
            "candidate_index_out_of_range",
            f"candidate_index 超出范围：字段只有 {len(candidates)} 个备选值",
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            candidate_count=len(candidates),
        )

    candidate = candidates[candidate_index]
    try:
        normalized = normalize_value(field.value_type, candidate.get("value_normalized"))
    except FieldValueError as exc:
        # 备选值本身不合法：拒绝写入，提示调用方改用 PATCH 人工修正。
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "code": "candidate_invalid",
                "message": f"第 {candidate_index} 个备选值不合法：{exc.message}",
                "field_key": field.field_key,
                "value_type": field.value_type,
                "candidate_index": candidate_index,
            },
        )

    value_before = field.value_normalized
    state_before = field.review_state
    values: dict = {
        "value_normalized": normalized,
        "value_raw": candidate.get("value_raw") or normalized,
        "confidence": float(candidate.get("confidence", field.confidence)),
        "review_state": "edited",
        "flags": [flag for flag in (field.flags or []) if flag != "low_confidence"],
        "updated_by": actor,
        "updated_at": datetime.now(timezone.utc),
    }
    if _conditional_write(session, contract, field, expected_version, values) != 1:
        session.rollback()
        raise _conflict(session, field, expected_version)

    _append_history(
        session,
        field,
        action="pick",
        actor=actor,
        version_from=expected_version,
        version_to=expected_version + 1,
        state_from=state_before,
        state_to="edited",
        value_before=value_before,
        value_after=normalized,
        reason=f"pick candidate #{candidate_index}",
    )
    return _finish(session, contract, field, trigger="pick")