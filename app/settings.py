from __future__ import annotations

import os

APP_NAME = "doc-contract-fields"
APP_VERSION = "1.0.0"

# 数据库地址只从环境变量读取；本地默认 SQLite，生产走 PostgreSQL 16。
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite+pysqlite:///./doc_contracts.db")

# S2-IAM 桩：真实部署由 S2-IAM 签发的主体信息注入，这里从环境变量读取 JSON。
# 结构：{token: {subject, display_name, org_ids: [uuid...], scopes: [...]}}
IAM_STUB_JSON = os.getenv(
    "IAM_STUB_TOKENS",
    "{\"dev-reviewer-token\": {\"subject\": \"u-demo-reviewer\", \"display_name\": \"Demo Reviewer\", "
    "\"org_ids\": [\"11111111-1111-4111-8111-111111111111\"], "
    "\"scopes\": [\"doc.contract.review\"]},"
    "\"dev-readonly-token\": {\"subject\": \"u-demo-viewer\", \"display_name\": \"Demo Viewer\", "
    "\"org_ids\": [\"11111111-1111-4111-8111-111111111111\"], "
    "\"scopes\": [\"doc.contract.read\"]},"
    "\"dev-other-org-token\": {\"subject\": \"u-other-org\", \"display_name\": \"Other Org Reviewer\", "
    "\"org_ids\": [\"99999999-9999-4999-8999-999999999999\"], "
    "\"scopes\": [\"doc.contract.review\"]}}",
)

REQUIRED_SCOPE = "doc.contract.review"
MAX_CANDIDATES = 3
MAX_IF_MATCH_ATTEMPTS = 1
