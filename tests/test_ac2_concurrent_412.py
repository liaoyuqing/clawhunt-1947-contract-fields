"""AC2：并发修改同一字段时，后到的请求返回 412。

做法：两个请求都拿着同一个 If-Match version。
  - A 先落库，version 1 -> 2；
  - B 仍然带 If-Match: 1，命中 UPDATE ... WHERE version=1 的 rowcount=0，返回 412。
并发用例用线程真并发跑一遍，再用显式的「同版本两次调用」做确定性断言。
"""
from __future__ import annotations

import threading

import pytest

from tests.conftest import field_url, fields_url, find_field


def test_stale_if_match_returns_412(client, auth, contract_id):
    before = find_field(client.get(fields_url(contract_id), headers=auth).json(), "deposit_fen")
    stale_version = before["version"]

    first = client.patch(
        field_url(contract_id, "deposit_fen"),
        json={"value": 7300000, "reason": "first writer wins"},
        headers={**auth, "If-Match": str(stale_version)},
    )
    assert first.status_code == 200, first.text
    assert first.json()["field"]["version"] == stale_version + 1

    second = client.patch(
        field_url(contract_id, "deposit_fen"),
        json={"value": 7400000, "reason": "stale writer must lose"},
        headers={**auth, "If-Match": str(stale_version)},
    )
    assert second.status_code == 412, second.text
    detail = second.json()["detail"]
    assert detail["code"] == "version_conflict"
    assert detail["expected_version"] == stale_version
    assert detail["current_version"] == stale_version + 1
    # 412 附带当前值，前端可以直接刷新而不用再发一次 GET
    assert detail["current_value"] == "7300000"

    after = find_field(client.get(fields_url(contract_id), headers=auth).json(), "deposit_fen")
    assert after["value_normalized"] == "7300000"
    assert after["version"] == stale_version + 1


def test_if_match_missing_returns_428(client, auth, contract_id):
    resp = client.patch(
        field_url(contract_id, "deposit_fen"),
        json={"value": 7300000, "reason": "no header"},
        headers=auth,
    )
    assert resp.status_code == 428
    assert resp.json()["detail"]["code"] == "if_match_required"


def test_if_match_etag_quoted_form_is_accepted(client, auth, contract_id):
    before = find_field(client.get(fields_url(contract_id), headers=auth).json(), "deposit_fen")
    resp = client.patch(
        field_url(contract_id, "deposit_fen"),
        json={"value": 7300000, "reason": "quoted etag"},
        headers={**auth, "If-Match": f'"{before["version"]}"'},
    )
    assert resp.status_code == 200, resp.text


def test_two_writers_same_version_exactly_one_wins(client, auth, contract_id):
    """真并发：两个线程带同一 version 同时 PATCH，结果必须是 200 + 412 各一个。

    断言的是「恰好一个成功」，而不是哪个线程赢 —— 调度顺序不影响结论。
    """
    version = find_field(client.get(fields_url(contract_id), headers=auth).json(), "deposit_fen")["version"]
    url = field_url(contract_id, "deposit_fen")
    barrier = threading.Barrier(2)
    results: dict[str, object] = {}

    def writer(name: str, amount: int) -> None:
        barrier.wait()
        results[name] = client.patch(
            url,
            json={"value": amount, "reason": f"concurrent writer {name}"},
            headers={**auth, "If-Match": str(version)},
        )

    threads = [
        threading.Thread(target=writer, args=("A", 7500000)),
        threading.Thread(target=writer, args=("B", 7600000)),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    codes = sorted(resp.status_code for resp in results.values())
    assert codes == [200, 412], {name: (r.status_code, r.text) for name, r in results.items()}

    winner = next(name for name, resp in results.items() if resp.status_code == 200)
    loser = next(name for name, resp in results.items() if resp.status_code == 412)
    assert results[loser].json()["detail"]["code"] == "version_conflict"
    assert results[loser].json()["detail"]["current_version"] == version + 1

    final = find_field(client.get(fields_url(contract_id), headers=auth).json(), "deposit_fen")
    assert final["version"] == version + 1
    expected_value = "7500000" if winner == "A" else "7600000"
    assert final["value_normalized"] == expected_value


def test_concurrent_accept_and_patch_conflict(client, auth, contract_id):
    """accept 与 patch 抢同一 version：Patch 落库后 accept 带旧 version 必须 412。"""
    version = find_field(client.get(fields_url(contract_id), headers=auth).json(), "commission_rate_bp")["version"]
    patch = client.patch(
        field_url(contract_id, "commission_rate_bp"),
        json={"value": 360, "reason": "raise rate"},
        headers={**auth, "If-Match": str(version)},
    )
    assert patch.status_code == 200, patch.text

    accept = client.post(
        field_url(contract_id, "commission_rate_bp") + "/accept",
        headers={**auth, "If-Match": str(version)},
    )
    assert accept.status_code == 412, accept.text
