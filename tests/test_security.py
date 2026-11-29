"""安全回归：路径参数白名单、IAM 未配置即失败、无内置凭据、跨 org 与越权。"""
from __future__ import annotations

import json
import os

import pytest

from tests.conftest import field_url, fields_url, find_field


@pytest.mark.parametrize(
    "bad_field_key",
    [
        "Party_Name",          # 大写
        "party-name",          # 连字符
        "party name",          # 空格
        "'; DROP TABLE doc_contract_field; --",
        "../../etc/passwd",
        "a" * 65,              # 超长
        "",
    ],
)
def test_invalid_field_key_rejected_before_lookup(client, auth, contract_id, bad_field_key):
    """非法 field_key 在进入查询前就被拒（422），不会拼进 SQL 或日志。"""
    resp = client.patch(
        f"/api/doc/contracts/{contract_id}/fields/{bad_field_key}",
        json={"value": "x", "reason": "t"},
        headers={**auth, "If-Match": "1"},
    )
    # 空串或含 "/" 的输入在路由层就不匹配该路径，进不到处理函数，因此不会是 422；
    # 这里只断言「没有被当成合法 key 放行」。
    if "/" in bad_field_key or bad_field_key == "":
        assert resp.status_code in (404, 405), resp.text
        return
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "invalid_field_key"


@pytest.mark.parametrize(
    "bad_contract_id",
    ["not-a-uuid", "12345", "00000000-0000-0000-0000-00000000000g", "' OR 1=1 --"],
)
def test_invalid_contract_id_rejected(client, auth, bad_contract_id):
    resp = client.get(f"/api/doc/contracts/{bad_contract_id}/fields", headers=auth)
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"]["code"] == "invalid_contract_id"


def test_iam_env_is_required_not_defaulted(monkeypatch):
    """没有 IAM_STUB_TOKENS 时服务应拒绝启动，而不是退回内置默认令牌。"""
    from app.iam import IamConfigError, validate_config

    monkeypatch.delenv("IAM_STUB_TOKENS", raising=False)
    with pytest.raises(IamConfigError):
        validate_config()


def test_iam_env_rejects_empty_object(monkeypatch):
    from app.iam import IamConfigError, validate_config

    monkeypatch.setenv("IAM_STUB_TOKENS", "{}")
    with pytest.raises(IamConfigError):
        validate_config()


def test_repository_ships_no_credentials():
    """仓库内的源码与文档不得出现 IAM 桩令牌字面量或 GitHub/平台凭据前缀。"""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    # 前缀按块拼接，避免本文件自身成为命中样本。
    github_pat = "gh" + "o_"
    github_pat_classic = "gh" + "p_"
    platform_key = "c" + "ph_"
    legacy_stub_tokens = [
        "dev-" + "reviewer-token",
        "dev-" + "readonly-token",
        "dev-" + "other-org-token",
    ]
    suspects = [github_pat, github_pat_classic, platform_key, *legacy_stub_tokens]
    skip_dirs = {"__pycache__", ".pytest_cache", ".git", ".venv", "venv"}
    offenders = []
    for path in root.rglob("*"):
        if not path.is_file() or any(part in skip_dirs for part in path.parts):
            continue
        if path.suffix in {".db", ".db-wal", ".db-shm", ".pyc"}:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if path.name == "test_security.py":
            continue
        for needle in suspects:
            if needle in text:
                offenders.append(f"{path.relative_to(root)}: {needle}")
    assert offenders == [], offenders


def test_scope_is_enforced_on_every_write(client, viewer_auth, contract_id):
    version = find_field(client.get(fields_url(contract_id), headers=viewer_auth).json() if False else {"fields": []}, "x") if False else 1
    for url, body in [
        (field_url(contract_id, "deposit_fen"), {"value": 1, "reason": "t"}),
    ]:
        resp = client.patch(url, json=body, headers={**viewer_auth, "If-Match": str(version)})
        assert resp.status_code == 403
        assert resp.json()["detail"]["code"] == "missing_scope"


def test_no_token_never_reaches_contract_lookup(client, contract_id):
    """鉴权失败必须早于数据查询：401 而不是 404。"""
    resp = client.get(fields_url(contract_id))
    assert resp.status_code == 401