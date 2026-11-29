"""GET 列表、pagination/shape、history、鉴权与数据范围的回归用例。"""
from __future__ import annotations

from sqlalchemy import select

from app.models import FieldHistory
from tests.conftest import field_url, fields_url, find_field


def test_list_fields_sorted_and_complete_shape(client, auth, contract_id):
    resp = client.get(fields_url(contract_id), headers=auth)
    assert resp.status_code == 200
    body = resp.json()

    orders = [field["sort_order"] for field in body["fields"]]
    assert orders == sorted(orders)
    assert [f["key"] for f in body["fields"]][0] == "party_name"

    required = {
        "key", "display_name", "value_normalized", "value_raw", "confidence",
        "review_state", "flags", "location", "candidates", "version",
    }
    for field in body["fields"]:
        assert required <= set(field)
        assert len(field["candidates"]) <= 3
        if field["location"] is not None:
            assert set(field["location"]) >= {"page", "bboxes", "char_start", "char_end"}

    summary = body["summary"]
    assert summary["field_count"] == len(body["fields"])
    assert summary["flagged_count"] == sum(
        1 for field in body["fields"] if field["flags"] or field["confidence"] < 0.6
    )
    assert summary["confirmed_count"] == 0
    assert body["contract_status"] == "review_pending"


def test_candidates_capped_at_three(client, auth, contract_id, app_env):
    """即便库里存了 5 个备选，接口也只回最多 3 个（取前 3）。"""
    from app.models import ContractField

    with app_env["session_factory"]() as session:
        field = session.scalar(
            select(ContractField).where(
                ContractField.contract_id == contract_id,
                ContractField.field_key == "total_amount_fen",
            )
        )
        field.candidates = [
            {"value_normalized": str(24000000 + i), "value_raw": str(i), "confidence": 0.5, "source": "rule"}
            for i in range(5)
        ]
        session.commit()

    body = client.get(fields_url(contract_id), headers=auth).json()
    assert len(find_field(body, "total_amount_fen")["candidates"]) == 3


def test_patch_appends_history_row(client, auth, contract_id, app_env):
    version = find_field(client.get(fields_url(contract_id), headers=auth).json(), "party_name")["version"]
    resp = client.patch(
        field_url(contract_id, "party_name"),
        json={"value": "示例智造科技股份有限公司", "reason": "工商信息核对后更正"},
        headers={**auth, "If-Match": str(version)},
    )
    assert resp.status_code == 200, resp.text

    with app_env["session_factory"]() as session:
        rows = list(session.scalars(select(FieldHistory).where(FieldHistory.action == "patch")))
    assert len(rows) == 1
    row = rows[0]
    assert row.value_before == "示例智造科技有限公司"
    assert row.value_after == "示例智造科技股份有限公司"
    assert row.version_from == version and row.version_to == version + 1
    assert row.review_state_before == "review_pending"
    assert row.review_state_after == "edited"
    assert row.actor == "u-demo-reviewer"
    assert "工商信息核对后更正" in (row.reason or "")


def test_patch_location_updates_bbox(client, auth, contract_id):
    version = find_field(client.get(fields_url(contract_id), headers=auth).json(), "party_name")["version"]
    location = {"page": 2, "bboxes": [[0.11, 0.2, 0.4, 0.23]], "char_start": 300, "char_end": 310}
    resp = client.patch(
        field_url(contract_id, "party_name"),
        json={"value": "示例智造科技有限公司", "reason": "moved", "location": location},
        headers={**auth, "If-Match": str(version)},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["field"]["location"]["page"] == 2
    assert resp.json()["field"]["location"]["bboxes"][0] == [0.11, 0.2, 0.4, 0.23]


def test_pick_out_of_range_returns_422(client, auth, contract_id):
    version = find_field(client.get(fields_url(contract_id), headers=auth).json(), "deposit_fen")["version"]
    resp = client.post(
        field_url(contract_id, "deposit_fen") + "/pick",
        json={"candidate_index": 9},
        headers={**auth, "If-Match": str(version)},
    )
    assert resp.status_code == 422
    assert resp.json()["detail"]["code"] == "candidate_index_out_of_range"


def test_pick_then_further_write_is_409(client, auth, contract_id):
    """pick 之后字段变 edited；按需求原文「只有 review_pending 可修改」，后续写入必须 409。"""
    field = find_field(client.get(fields_url(contract_id), headers=auth).json(), "total_amount_fen")
    picked = client.post(
        field_url(contract_id, "total_amount_fen") + "/pick",
        json={"candidate_index": 1},
        headers={**auth, "If-Match": str(field["version"])},
    )
    assert picked.status_code == 200, picked.text
    assert picked.json()["field"]["value_normalized"] == "2400000"
    assert picked.json()["field"]["review_state"] == "edited"
    new_version = picked.json()["field"]["version"]

    accepted = client.post(
        field_url(contract_id, "total_amount_fen") + "/accept",
        headers={**auth, "If-Match": str(new_version)},
    )
    assert accepted.status_code == 409
    assert accepted.json()["detail"]["code"] == "field_state_not_modifiable"

    patched = client.patch(
        field_url(contract_id, "total_amount_fen"),
        json={"value": 2400000, "reason": "second edit"},
        headers={**auth, "If-Match": str(new_version)},
    )
    assert patched.status_code == 409
    assert patched.json()["detail"]["code"] == "field_state_not_modifiable"


def test_edited_field_is_not_modifiable(client, auth, contract_id):
    """示例数据里 payment_terms 已是 edited：按需求原文只有 review_pending 可改，写入必须 409。"""
    field = find_field(client.get(fields_url(contract_id), headers=auth).json(), "payment_terms")
    assert field["review_state"] == "edited"

    resp = client.patch(
        field_url(contract_id, "payment_terms"),
        json={"value": "按月预付", "reason": "再改一次"},
        headers={**auth, "If-Match": str(field["version"])},
    )
    assert resp.status_code == 409, resp.text
    assert resp.json()["detail"]["code"] == "field_state_not_modifiable"


def test_unknown_field_returns_404(client, auth, contract_id):
    resp = client.get(fields_url(contract_id), headers=auth)
    version = find_field(resp.json(), "party_name")["version"]
    missing = client.patch(
        field_url(contract_id, "no_such_field"),
        json={"value": "x", "reason": "test"},
        headers={**auth, "If-Match": str(version)},
    )
    assert missing.status_code == 404
    assert missing.json()["detail"]["code"] == "field_not_found"


def test_auth_required(client, contract_id):
    assert client.get(fields_url(contract_id)).status_code == 401
    assert client.get(fields_url(contract_id), headers={"Authorization": "Bearer nope"}).status_code == 401


def test_scope_required(client, viewer_auth, contract_id):
    """只有 doc.contract.read 的令牌不能读写这批接口（需要 doc.contract.review）。"""
    assert client.get(fields_url(contract_id), headers=viewer_auth).status_code == 403


def test_other_org_contract_is_404(client, other_org_auth, contract_id):
    """跨 org 访问按不存在处理，不泄露存在性。"""
    resp = client.get(fields_url(contract_id), headers=other_org_auth)
    assert resp.status_code == 404


def test_healthz(client):
    resp = client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_openapi_contains_four_endpoints(client):
    spec = client.get("/openapi.json").json()
    paths = spec["paths"]
    base = "/api/doc/contracts/{contract_id}/fields"
    assert "get" in paths[base]
    assert "patch" in paths[base + "/{field_key}"]
    assert "post" in paths[base + "/{field_key}/accept"]
    assert "post" in paths[base + "/{field_key}/pick"]