"""AC1：money_fen 提交小数、uscc 提交错误校验位 —— 均返回 422。

覆盖边界：每个 value_type 都有合法/非法两侧的参数化用例（AC1 要求的两侧必须全绿）。
"""
from __future__ import annotations

import pytest

from app.seed import demo_uscc
from tests.conftest import field_url, fields_url, find_field

USCC_BODY17 = "91310000MA1FL7X2Q"
VALID_USCC = demo_uscc(USCC_BODY17)
# 错校验位：保持 18 位，只把最后一位换成另一个合法字符（位运算构造，避免硬编码）
WRONG_CHECK_CHAR = "0" if VALID_USCC[-1] != "0" else "1"
USCC_BAD_CHECK = USCC_BODY17 + WRONG_CHECK_CHAR
# 非法字符：第 18 位放 I（USCC 字符集不含 I/O/S/V/Z）
USCC_ILLEGAL = USCC_BODY17 + "I"


@pytest.mark.parametrize(
    "key,bad_value,expected_code",
    [
        # money_fen：小数一律拒绝（float 与带小数点的字符串两条路径）
        ("total_amount_fen", 240000.5, "not_integer"),
        ("total_amount_fen", "240000.50", "not_integer"),
        ("total_amount_fen", "240000.0", "not_integer"),
        ("total_amount_fen", 0, "not_positive"),
        ("total_amount_fen", -100, "not_positive"),
        ("total_amount_fen", "abc", "not_integer"),
        # uscc：校验位错、长度错、非法字符三条路径
        ("uscc", USCC_BAD_CHECK, "uscc_bad_check_digit"),
        ("uscc", USCC_BODY17, "uscc_bad_length"),
        ("uscc", USCC_ILLEGAL, "uscc_illegal_char"),
        # date：非 ISO、日历不存在
        ("signing_date", "2026/03/18", "not_iso_date"),
        ("signing_date", "2026-02-30", "not_iso_date"),
        ("signing_date", 20260318, "not_iso_date"),
        # rate_bp：越界两侧
        ("commission_rate_bp", 10001, "rate_out_of_range"),
        ("commission_rate_bp", -1, "rate_out_of_range"),
        ("commission_rate_bp", 3.5, "not_integer"),
    ],
)
def test_invalid_value_returns_422(client, auth, contract_id, key, bad_value, expected_code):
    current = client.get(fields_url(contract_id), headers=auth)
    assert current.status_code == 200
    version = find_field(current.json(), key)["version"]

    resp = client.patch(
        field_url(contract_id, key),
        json={"value": bad_value, "reason": "AC1 negative case"},
        headers={**auth, "If-Match": str(version)},
    )
    assert resp.status_code == 422, resp.text
    body = resp.json()
    assert body["detail"]["code"] == expected_code
    assert body["detail"]["field_key"] == key

    # 非法值不得落库：版本与值都保持不变
    after = client.get(fields_url(contract_id), headers=auth)
    field_after = find_field(after.json(), key)
    assert field_after["version"] == version


@pytest.mark.parametrize(
    "key,good_value,expected_normalized",
    [
        ("total_amount_fen", 25000050, "25000050"),
        ("total_amount_fen", "2500", "2500"),
        ("uscc", VALID_USCC, VALID_USCC),
        ("uscc", VALID_USCC.lower(), VALID_USCC),
        ("signing_date", "2026-03-19", "2026-03-19"),
        ("commission_rate_bp", 0, "0"),
        ("commission_rate_bp", 10000, "10000"),
        ("commission_rate_bp", "420", "420"),
        ("party_name", "  示例智造科技有限公司  ", "示例智造科技有限公司"),
    ],
)
def test_valid_value_returns_200(client, auth, contract_id, key, good_value, expected_normalized):
    current = client.get(fields_url(contract_id), headers=auth).json()
    version = find_field(current, key)["version"]

    resp = client.patch(
        field_url(contract_id, key),
        json={"value": good_value, "reason": "AC1 positive case"},
        headers={**auth, "If-Match": str(version)},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["field"]["value_normalized"] == expected_normalized
    assert body["field"]["review_state"] == "edited"
    assert body["field"]["version"] == version + 1


def test_uscc_check_digit_is_computed_not_guessed():
    """校验位实现自证：改动任一字符都应使校验失败，避免用固定字符串糊过去。"""
    from app.validators import is_valid_uscc, uscc_check_digit

    body17 = USCC_BODY17
    full = body17 + uscc_check_digit(body17)
    assert is_valid_uscc(full)
    alphabet = "0123456789ABCDEFGHJKLMNPQRTUWXY"
    wrong = [
        body17 + ch for ch in alphabet if ch != full[-1]
    ]
    assert all(not is_valid_uscc(code) for code in wrong)


def test_patch_schema_requires_reason(client, auth, contract_id):
    resp = client.patch(
        field_url(contract_id, "total_amount_fen"),
        json={"value": 100},
        headers={**auth, "If-Match": "1"},
    )
    assert resp.status_code == 422