"""AC4：修改后响应里的 validation_issues 已反映新值（不能是旧快照）。"""
from __future__ import annotations

from tests.conftest import field_url, fields_url, find_field


def _issue_codes(payload: dict, key: str) -> list[str]:
    return [issue["code"] for issue in payload["validation_issues"] if issue["field_key"] == key]


def test_patch_creates_block_issue_for_new_value(client, auth, contract_id):
    """初始押金 7,200,000 分 < 合同总额，无 block 问题；改成 25,000,000 分后必须出现 deposit_exceeds_total。"""
    before = client.get(fields_url(contract_id), headers=auth).json()
    assert "deposit_exceeds_total" not in _issue_codes(before, "deposit_fen")
    assert before["summary"]["block_issue_count"] == 0

    version = find_field(before, "deposit_fen")["version"]
    resp = client.patch(
        field_url(contract_id, "deposit_fen"),
        json={"value": 25000000, "reason": "revise deposit above total"},
        headers={**auth, "If-Match": str(version)},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # 断言一：响应里的 issues 已反映新值（不是旧快照）
    assert "deposit_exceeds_total" in _issue_codes(body, "deposit_fen")
    assert body["summary"]["block_issue_count"] == 1
    block_issue = next(
        issue for issue in body["validation_issues"] if issue["code"] == "deposit_exceeds_total"
    )
    assert block_issue["severity"] == "block"

    # 断言二：同一份响应里的 summary 与新值一致
    assert body["field"]["value_normalized"] == "25000000"

    # 断言三：紧接的 GET 与 PATCH 响应完全一致（重算结果已落库，不是只在内存里糊一下）
    after = client.get(fields_url(contract_id), headers=auth).json()
    assert [i["code"] for i in after["validation_issues"]] == [i["code"] for i in body["validation_issues"]]


def test_patch_clears_issue_when_value_fixed(client, auth, contract_id, app_env):
    """反向：字段在被修改前已有 block 问题，一次性改成合法值后该问题必须消失。

    注意：按需求原文「只有 review_pending 可修改」，同一字段改一次后就变 edited 不能再改，
    所以这里的「修正」指的是一次到位的修改，而不是改了又改。
    """
    from sqlalchemy import select

    from app.models import Contract, ContractField
    from app.strategy import run_recount

    # 先把押金预置成超过总额的值，模拟抽取阶段就抽错、已带 block 问题的场景。
    with app_env["session_factory"]() as session:
        field = session.scalar(
            select(ContractField).where(
                ContractField.contract_id == contract_id,
                ContractField.field_key == "deposit_fen",
            )
        )
        field.value_normalized = "25000000"
        field.value_raw = "25000000"
        session.commit()
        # 抽取阶段本身就会跑一次校验：这里补跑，模拟「已带 block 问题的存量合同」。
        contract = session.get(Contract, contract_id)
        run_recount(session, contract, trigger="patch", field_key="deposit_fen")
        session.commit()

    before = client.get(fields_url(contract_id), headers=auth).json()
    assert "deposit_exceeds_total" in _issue_codes(before, "deposit_fen")
    assert before["summary"]["block_issue_count"] == 1

    version = find_field(before, "deposit_fen")["version"]
    fixed = client.patch(
        field_url(contract_id, "deposit_fen"),
        json={"value": 7000000, "reason": "restore deposit"},
        headers={**auth, "If-Match": str(version)},
    )
    assert fixed.status_code == 200, fixed.text
    assert fixed.json()["summary"]["block_issue_count"] == 0
    assert "deposit_exceeds_total" not in _issue_codes(fixed.json(), "deposit_fen")


def test_patch_date_creates_order_issue(client, auth, contract_id):
    """签署日晚于生效日 -> block；把生效日一起调后 -> 问题消失。证明重算用的是最新值。"""
    version = find_field(client.get(fields_url(contract_id), headers=auth).json(), "signing_date")["version"]
    resp = client.patch(
        field_url(contract_id, "signing_date"),
        json={"value": "2026-05-01", "reason": "signing after effective"},
        headers={**auth, "If-Match": str(version)},
    )
    assert resp.status_code == 200, resp.text
    assert "date_order_invalid" in _issue_codes(resp.json(), "signing_date")

    snapshot = client.get(fields_url(contract_id), headers=auth).json()
    eff_version = find_field(snapshot, "effective_date")["version"]
    resp2 = client.patch(
        field_url(contract_id, "effective_date"),
        json={"value": "2026-06-01", "reason": "move effective later"},
        headers={**auth, "If-Match": str(eff_version)},
    )
    assert resp2.status_code == 200
    assert "date_order_invalid" not in _issue_codes(resp2.json(), "signing_date")


def test_pick_refreshes_issues_and_keeps_edited_state(client, auth, contract_id):
    field = find_field(client.get(fields_url(contract_id), headers=auth).json(), "commission_rate_bp")
    assert len(field["candidates"]) == 3
    version = field["version"]

    resp = client.post(
        field_url(contract_id, "commission_rate_bp") + "/pick",
        json={"candidate_index": 1},
        headers={**auth, "If-Match": str(version)},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["field"]["value_normalized"] == "300"
    # pick 之后不是 confirmed，而是回到 edited 并触发重算
    assert body["field"]["review_state"] == "edited"
    assert body["recount_triggered"] is True
    assert body["history_appended"] is True
    assert body["summary"]["confirmed_count"] == 0