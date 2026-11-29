"""为本地演示/测试生成一次性 IAM 桩令牌，并打印设置环境变量的命令。

令牌值由 uuid4 现生成，不落盘、不进仓库；每次执行都不同。
用法：python scripts/gen_demo_tokens.py            # 打印 PowerShell 设置命令
      python scripts/gen_demo_tokens.py --json     # 只打印 JSON（供脚本消费）
"""
from __future__ import annotations

import json
import sys
import uuid

ORG_DEMO = "11111111-1111-4111-8111-111111111111"
ORG_OTHER = "99999999-9999-4999-8999-999999999999"


def build() -> dict:
    return {
        f"rt-{uuid.uuid4().hex}": {
            "subject": "u-demo-reviewer",
            "display_name": "Demo Reviewer",
            "org_ids": [ORG_DEMO],
            "scopes": ["doc.contract.review"],
        },
        f"ro-{uuid.uuid4().hex}": {
            "subject": "u-demo-viewer",
            "display_name": "Demo Viewer",
            "org_ids": [ORG_DEMO],
            "scopes": ["doc.contract.read"],
        },
        f"oo-{uuid.uuid4().hex}": {
            "subject": "u-other-org",
            "display_name": "Other Org Reviewer",
            "org_ids": [ORG_OTHER],
            "scopes": ["doc.contract.review"],
        },
    }


def main() -> int:
    payload = build()
    raw = json.dumps(payload, ensure_ascii=False)
    if "--json" in sys.argv:
        print(raw)
        return 0
    print("PowerShell:")
    print(f"$env:IAM_STUB_TOKENS = '{raw}'")
    print()
    print("bash:")
    print(f"export IAM_STUB_TOKENS='{raw}'")
    print()
    for token, info in payload.items():
        print(f"  {info['subject']:<18} {token}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
