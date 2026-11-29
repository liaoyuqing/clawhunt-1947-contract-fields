"""本地演示脚本：建库 + 写入两份虚构合同，打印可用的合同 id。

用法（PowerShell / bash 均适用）：python scripts/seed_demo.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import select  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
from app.iam import validate_config  # noqa: E402
from app.models import Contract  # noqa: E402
from app.seed import DEMO_ORG_ID, DEMO_USCC, seed_demo  # noqa: E402


def main() -> int:
    # 启动前先确认 IAM 桩已由环境变量注入；未配置直接报错，不用默认凭据。
    validate_config()
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as session:
        existing = session.scalar(select(Contract.id).limit(1))
        if existing is None:
            contract = seed_demo(session)
            pending_id = contract.id
        else:
            pending_id = session.scalar(
                select(Contract.id).where(Contract.status == "review_pending").limit(1)
            )
        confirmed_id = session.scalar(
            select(Contract.id).where(Contract.status == "confirmed").limit(1)
        )

    print("review_pending contract id:", pending_id)
    print("confirmed contract id     :", confirmed_id)
    print("demo uscc                 :", DEMO_USCC)
    print("demo org id               :", DEMO_ORG_ID)
    print()
    raw = os.environ["IAM_STUB_TOKENS"]
    reviewer = next(k for k, v in json.loads(raw).items() if "doc.contract.review" in v.get("scopes", []))
    print("demo reviewer token       :", reviewer)
    print()
    print("下一步：uvicorn app.main:app --reload，再访问终端打印地址的 /docs")
    print("      在 /docs 的 Authorize 里填入上面这个令牌（Bearer）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())