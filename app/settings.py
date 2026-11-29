from __future__ import annotations

import os

APP_NAME = "doc-contract-fields"
APP_VERSION = "1.0.0"

# 数据库地址只从环境变量读取；本地默认 SQLite，生产走 PostgreSQL 16。
DATABASE_URL = os.getenv("DATABASE_URL", "sqlite+pysqlite:///./doc_contracts.db")

# S2-IAM 桩令牌表：只从环境变量 IAM_STUB_TOKENS 读取，仓库内不内置任何令牌。
# 未配置时服务拒绝启动（见 app/iam.py::validate_config），避免用默认凭据跑起来。
IAM_STUB_ENV = "IAM_STUB_TOKENS"

REQUIRED_SCOPE = "doc.contract.review"
MAX_CANDIDATES = 3

# field_key / contract_id 的格式白名单：路径参数在进入查询前先过正则。
FIELD_KEY_PATTERN = r"^[a-z][a-z0-9_]{0,63}$"
CONTRACT_ID_PATTERN = r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"

