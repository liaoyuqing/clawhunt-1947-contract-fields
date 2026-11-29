"""端到端走查脚本：用 TestClient 在临时库上跑一遍四个接口，打印真实请求与响应。

不依赖任何网络地址与外部服务；输出即 docs/demo-walkthrough.log 的内容。
用法：python scripts/demo_walkthrough.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from app.db import Base, build_engine, get_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.seed import seed_demo  # noqa: E402

# 走查用的令牌现生成并通过环境变量注入，仓库内不出现任何令牌字面量。
DEMO_ORG = "11111111-1111-4111-8111-111111111111"
REVIEW_TOKEN = f"rt-{uuid.uuid4().hex}"
os.environ["IAM_STUB_TOKENS"] = json.dumps(
    {
        REVIEW_TOKEN: {
            "subject": "u-demo-reviewer",
            "display_name": "Demo Reviewer",
            "org_ids": [DEMO_ORG],
            "scopes": ["doc.contract.review"],
        }
    }
)
AUTH = {"Authorization": f"Bearer {REVIEW_TOKEN}"}


def show(title: str, response) -> dict:
    print(f"\n### {title}")
    print(f"status: {response.status_code}")
    try:
        payload = response.json()
    except Exception:
        payload = response.text
    print(json.dumps(payload, ensure_ascii=False, indent=2)[:2400])
    return payload if isinstance(payload, dict) else {}


def main() -> int:
    tmpdir = Path(tempfile.mkdtemp(prefix="doc-walkthrough-"))
    url = f"sqlite+pysqlite:///{(tmpdir / 'walk.db').as_posix()}"
    engine = build_engine(url)
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)

    app = create_app()

    def _override():
        session = Session()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = _override
    with Session() as session:
        contract = seed_demo(session)
        cid = contract.id

    client = TestClient(app)
    base = f"/api/doc/contracts/{cid}/fields"

    listing = show("1) GET 字段列表", client.get(base, headers=AUTH))
    deposit = next(f for f in listing["fields"] if f["key"] == "deposit_fen")

    show(
        "2) PATCH deposit_fen 超过合同总额 -> 422 之外的正常写入并产生 block 问题",
        client.patch(
            f"{base}/deposit_fen",
            json={"value": 25000000, "reason": "演示：押金高于总额"},
            headers={**AUTH, "If-Match": str(deposit["version"])},
        ),
    )

    show(
        "3) 同一旧版本重复 PATCH -> 412",
        client.patch(
            f"{base}/deposit_fen",
            json={"value": 7000000, "reason": "演示：过期版本"},
            headers={**AUTH, "If-Match": str(deposit["version"])},
        ),
    )

    show(
        "4) PATCH money_fen 传小数 -> 422（换一个仍是 review_pending 的字段）",
        client.patch(
            f"{base}/total_amount_fen",
            json={"value": 7000.5, "reason": "演示：小数金额"},
            headers={**AUTH, "If-Match": "1"},
        ),
    )

    show(
        "5) POST accept 接受当前值 -> review_state=confirmed",
        client.post(f"{base}/commission_rate_bp/accept", headers={**AUTH, "If-Match": "1"}),
    )

    show(
        "6) POST pick 选用第 2 个备选值 -> 回到 edited 且触发重算",
        client.post(
            f"{base}/total_amount_fen/pick",
            json={"candidate_index": 1},
            headers={**AUTH, "If-Match": "1"},
        ),
    )

    engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())