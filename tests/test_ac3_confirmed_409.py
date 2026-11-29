"""AC3：confirmed 状态的合同调用 PATCH 返回 409。"""
from __future__ import annotations

from tests.conftest import field_url, fields_url, find_field


def test_confirmed_contract_patch_returns_409(client, auth, app_env):
    contract_id = app_env["confirmed_contract_id"]
    resp = client.patch(
        field_url(contract_id, "total_amount_fen"),
        json={"value": 9900000, "reason": "must be rejected"},
        headers={**auth, "If-Match": "1"},
    )
    assert resp.status_code == 409, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "contract_not_editable"
    assert detail["contract_status"] == "confirmed"

    # 409 先于版本判断与值校验：即使 If-Match 与值都合法也不放行
    after = find_field(client.get(fields_url(contract_id), headers=auth).json(), "total_amount_fen")
    assert after["value_normalized"] == "8800000"
    assert after["version"] == 1


def test_confirmed_contract_accept_and_pick_return_409(client, auth, app_env):
    contract_id = app_env["confirmed_contract_id"]
    accept = client.post(
        field_url(contract_id, "party_name") + "/accept",
        headers={**auth, "If-Match": "1"},
    )
    assert accept.status_code == 409
    assert accept.json()["detail"]["code"] == "contract_not_editable"

    pick = client.post(
        field_url(contract_id, "party_name") + "/pick",
        json={"candidate_index": 0},
        headers={**auth, "If-Match": "1"},
    )
    assert pick.status_code == 409


def test_confirmed_field_is_readonly_even_in_open_contract(client, auth, contract_id):
    """字段级状态机：accept 之后同一字段再 PATCH 必须 409。"""
    version = find_field(client.get(fields_url(contract_id), headers=auth).json(), "notice_period_days")["version"]
    ok = client.post(
        field_url(contract_id, "notice_period_days") + "/accept",
        headers={**auth, "If-Match": str(version)},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json()["field"]["review_state"] == "confirmed"
    new_version = ok.json()["field"]["version"]

    resp = client.patch(
        field_url(contract_id, "notice_period_days"),
        json={"value": "45", "reason": "already confirmed"},
        headers={**auth, "If-Match": str(new_version)},
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == "field_confirmed_readonly"


def test_confirmed_contract_get_still_readable(client, auth, app_env):
    """409 只约束写入；已定稿合同的字段查询仍然 200。"""
    contract_id = app_env["confirmed_contract_id"]
    resp = client.get(fields_url(contract_id), headers=auth)
    assert resp.status_code == 200
    body = resp.json()
    assert body["contract_status"] == "confirmed"
    assert body["summary"]["confirmed_count"] == len(body["fields"])
