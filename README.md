# 合同抽取字段核对接口（S5-DOC-020）

会员空间平台「文档自动化」模块的**合同字段核对接口**：按序返回抽取字段与校验问题，支持人工改值、接受当前值、选用备选值。
本仓库是独立、可直接运行的 FastAPI 服务，含 OpenAPI 描述、Alembic 迁移与 pytest 接口测试。

## 1. 这套接口解决什么

OCR/规则抽取出来的合同字段不是最终结果，必须由业务人员在核对界面逐字段确认。核对界面需要四件事：

1. 一眼看到所有字段的**当前值、原始文本、置信度、状态、页码与 bbox**，以及最多 3 个备选值；
2. 人工改错值，并且改完之后**立刻看到校验结论变化**（不能是改之前的旧快照）；
3. 两个人同时核对同一份合同时，后提交的人**不能悄悄覆盖**先提交的人；
4. 合同一旦定稿，字段变成只读。

对应四个接口 + 字段级乐观锁 + 值类型校验 + 定稿只读。

## 2. 接口一览

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/doc/contracts/{contract_id}/fields` | 按 `sort_order` 返回字段、`validation_issues`、`summary` |
| PATCH | `/api/doc/contracts/{contract_id}/fields/{field_key}` | 人工改值，按 `value_type` 校验 |
| POST | `/api/doc/contracts/{contract_id}/fields/{field_key}/accept` | 接受当前值，`review_state=confirmed` |
| POST | `/api/doc/contracts/{contract_id}/fields/{field_key}/pick` | 选用备选值，`review_state` 回 `edited` 并重算 |

完整 schema 见 [`docs/openapi.json`](docs/openapi.json)（OpenAPI 3.1，用 `python scripts/export_openapi.py` 重新生成）。

### GET 响应要点

- `fields[]`：`key`、`display_name`、`value_type`、`value_normalized`、`value_raw`、`confidence`、`review_state`、`flags`、`location{page,bboxes,char_start,char_end}`、`candidates[]`（**最多 3 个**）、`sort_order`、`version`。
- `validation_issues[]`：`id`、`field_key`、`code`、`severity`（`block`/`warn`）、`message`、`status`。
- `summary`：`field_count`、`flagged_count`、`confirmed_count`、`pending_count`、`block_issue_count`、`warn_issue_count`。
  - `flagged_count` 的口径：`flags` 非空，**或** `confidence < 0.60`。
- 响应头带 `ETag`（合同级）与 `Cache-Control: no-store`。

### PATCH 请求体

```json
{ "value": 250000, "reason": "按补充协议修订", "location": {"page": 2, "bboxes": [[0.4, 0.18, 0.62, 0.21]], "char_start": 812, "char_end": 823} }
```

`reason` 必填（1–500 字），写入 history；`location` 可选，给了就一并更新。

## 3. 值类型校验（422 的来源）

校验按字段的 `value_type` 分派，规则集中在 `app/validators.py::normalize_value`：

| `value_type` | 合法 | 非法 → 422 |
| --- | --- | --- |
| `text` | 非空字符串，≤ 2000 字 | 空串、非字符串 |
| `date` | `YYYY-MM-DD` 且是真实日历日 | `2026/03/18`、`2026-02-30`、数字 `20260318` |
| `money_fen` | 正整数（分），`int` 或纯整数字符串 | **`240000.5`、`"240000.50"`**、`0`、负数、`"abc"` |
| `rate_bp` | 整数且 **0 ≤ v ≤ 10000** | `10001`、`-1`、`3.5` |
| `uscc` | 18 位、字符集合法、**GB 32100 校验位通过** | **校验位错**、长度不足、含 `I/O/S/V/Z` |

要点：

- `money_fen` 对 `float` 一律拒绝——即使是 `240000.0` 这种「整数 float」也拒绝，因为浮点在财务口径里就是错，不能靠 `int()` 悄悄截断。字符串 `"240000"` 合法，`"240000.0"` 非法。
- USCC 校验位是**真算**的（模 31 取余 + 加权），不是比对固定串。测试里有一个反向用例：把校验位换成其余 30 个候选字符，全部必须被判非法。
- 校验失败**不落库**：字段 `version` 与 `value_normalized` 都保持不变（用例逐条断言）。

## 4. 乐观锁与 412（AC2 的核心）

每个字段有自增 `version`。写操作（PATCH / accept / pick）必须带请求头：

```
If-Match: <当前 version>
```

实现上**不是**「先 SELECT 查 version，再判断，再 UPDATE」——那样在两个事务之间有窗口。实际做法是把比对写进 SQL 的 WHERE：

```python
result = session.execute(
    update(ContractField)
    .where(
        ContractField.id == field.id,
        ContractField.version == expected_version,
        ContractField.deleted_at.is_(None),
    )
    .values(version=expected_version + 1, **values)
)
if result.rowcount != 1:   # 只有一个写事务能命中
    raise <409 或 412>
```

并发下 `rowcount` 命中数只有一个，后到者拿 0，据此返回 **412**，响应体带 `current_version` 与 `current_value`，前端可以直接就地刷新而不必再发一次 GET。

状态码分工：

| 情况 | 状态码 | `detail.code` |
| --- | --- | --- |
| 合同 `status != review_pending` | **409** | `contract_not_editable` |
| 字段已是 `confirmed` | **409** | `field_confirmed_readonly` |
| `If-Match` 与当前 `version` 不一致 | **412** | `version_conflict` |
| 缺 `If-Match` / 格式错 / `*` | **428** | `if_match_required` 等 |
| 值不符合 `value_type` | **422** | `not_integer`、`uscc_bad_check_digit`… |
| 合同或字段不存在（含跨 org） | **404** | `contract_not_found` / `field_not_found` |
| 无令牌 / 令牌无效 | **401** | `invalid_token` |
| 有令牌但缺 `doc.contract.review` | **403** | `missing_scope` |

并发用例 `tests/test_ac2_concurrent_412.py::test_two_writers_same_version_exactly_one_wins` 用两个线程 + `threading.Barrier` 真并发打同一版本，断言状态码集合恰为 `[200, 412]`。

## 5. 状态机

需求原文写的是「**只有 review_pending 状态可修改**」，代码按字面实现：

```
合同：review_pending --(由 DOC-010 定稿接口处理)--> confirmed
      confirmed 状态下所有字段写入 409；GET 仍然 200。

字段：只有 review_pending 可以 PATCH / accept / pick。
      review_pending --PATCH-->  edited
      review_pending --accept--> confirmed
      review_pending --pick-->   edited（并触发重算）
      edited 或 confirmed --任何写入--> 409
```

也就是说：**一次核对里每个字段只走一步**。改完值（`edited`）就不是 `review_pending` 了，再改需要走「重新开启核对」的重置流程（本单范围外，属于 DOC-010/DOC-021）。这是对需求文本的严格解读，若业务上要求「编辑过的字段可以反复改」，只需把 `app/service.py::_assert_field_editable` 的判定改成 `review_state != "confirmed"`，其余代码与测试结构不变。

示例数据里有 `edited` 状态的字段用于演示 409，可在 `app/seed.py` 里构造。
## 6. 与 DOC-019 的对接点

PATCH / accept / pick 落库后都会调用 `app/strategy.py::run_recount`：

1. 写一行 `doc_contract_recount_job`（`trigger` = `patch` / `accept` / `pick`）；
2. 清掉本合同旧的 `validation_issue` 行；
3. 按**当前**字段值重算并写回问题行；
4. 接口用同一事务提交后的结果组装响应——所以响应里的 `validation_issues` 已经是新值的结果（AC4）。

`run_recount` 是本单与 DOC-019 的**唯一**对接点，替换它是纯函数级改动：真实部署把它换成「向 DOC-019 服务发一次重算请求，再回读 issues 表」。当前内置的规则（`app/strategy.py::evaluate`）是内置的三条简化规则，用于把链路跑通：

- 逐字段复核已入库值（`warn`）；
- `signing_date` 晚于 `effective_date` → `block` / `date_order_invalid`；
- `deposit_fen` 大于 `total_amount_fen` → `block` / `deposit_exceeds_total`。

问题行 id 由 `uuid5(contract_id, field_key, code)` 派生，重算后**同一条问题的 id 不变**，前端列表不会整表重排。

**踩过的坑（已修）**：条件更新用的是 Core `UPDATE`（`synchronize_session=False`），提交后会话里的 ORM 实例仍是旧值。若直接重算，`evaluate()` 会读到**旧快照**，AC4 就会假红。修法是在 `_finish()` 里 `commit()` 之后先 `session.expire_all()` 再重算，并在重算后 `refresh(field)`。

## 7. 鉴权（S2-IAM 桩）

`app/iam.py` 是 S2-IAM 的桩：Bearer 令牌 → `AuthContext{subject, org_ids, scopes}`，要求 `doc.contract.review` 权限；跨 org 访问一律按 404 处理，不泄露存在性。

真实接入时只替换 `resolve_token()`：换成向 S2-IAM 校验 access token 的调用，返回同样的 `AuthContext`，接口层代码无需改动。

### 桩令牌怎么来## 8. 运行

需要 Python 3.11+。

```
python -m pip install -r requirements.txt
python scripts/seed_demo.py          # 建表 + 写入两份虚构合同，打印合同 id
uvicorn app.main:app --reload        # 启动后终端会打印访问地址，浏览器打开该地址的 /docs
```

数据库连接只从环境变量 `DATABASE_URL` 读取，缺省是本地 SQLite 文件 `doc_contracts.db`；生产走 PostgreSQL 16：

```
$env:DATABASE_URL = "postgresql+psycopg://<user>@<host>:<port>/<db>"
```

### 迁移

```
alembic upgrade head      # 应用 0001_initial
alembic downgrade base    # 回滚
```

`app/main.py` 在启动时 `create_all()` 只是为了本地/演示能直接跑；生产以 Alembic 迁移为准。

### 端到端走查

```
python scripts/demo_walkthrough.py
```

用 `TestClient` 在临时库上按序跑：GET 列表 → PATCH 押金超总额（产生 block）→ 同一旧版本重复 PATCH（412）→ money_fen 传小数（422）→ accept（confirmed）→ pick 备选值（回 edited）。
真实输出见 [`docs/demo-walkthrough.log`](docs/demo-walkthrough.log)。

## 9. 测试

```
python -m pytest
```

预期：**51 passed**，退出码 0。完整日志见 [`docs/test-run.txt`](docs/test-run.txt)。

| 文件 | 覆盖 | 用例数 |
| --- | --- | --- |
| `tests/test_ac1_validation_422.py` | 五个 `value_type` 的合法/非法两侧参数化 + 校验位反向自证 | 26 |
| `tests/test_ac2_concurrent_412.py` | 过期 If-Match、双线程真并发、428、accept 抢版本 | 5 |
| `tests/test_ac3_confirmed_409.py` | 定稿合同 PATCH/accept/pick 全 409，GET 仍 200，字段级只读 | 4 |
| `tests/test_ac4_issues_refresh.py` | PATCH 后的 issues/summary 反映新值、修正后问题消失、pick 触发重算 | 4 |
| `tests/test_contract_api.py` | 列表排序与字段完整性、备选值上限 3、history 落库、location 更新、鉴权/权限/跨 org、OpenAPI | 12 |

AC 与用例的逐项对照见 [`docs/checks/ac-states.log`](docs/checks/ac-states.log)（固定字段：AC / 状态项 / 期望值 / 实测值 / 证据文件）。

## 10. 目录

```
app/
  main.py        FastAPI 应用工厂
  api.py         4 个路由 + 响应组装
  service.py     领域逻辑：状态机、条件写入、history
  validators.py  按 value_type 的校验与归一化（含 USCC 校验位）
  strategy.py    DOC-019 重算对接点 + 内置简化规则
  iam.py         S2-IAM 桩
  models.py      SQLAlchemy 2 模型（业务列统一 id/org_id/site_id/审计/软删除）
  schemas.py     Pydantic 请求/响应模型
  seed.py        虚构演示数据
alembic/         0001_initial 迁移
tests/           51 个 pytest 用例
docs/            openapi.json、测试日志、走查日志、AC 状态表
scripts/         seed_demo / demo_walkthrough / export_openapi
```

## 11. 已知边界（如实说明）

1. **DOC-019 校验引擎是内置的简化规则集**，不是真实引擎。本单交付的是「改完值立刻拿到最新 issues」的链路与契约；真实规则集由 DOC-019 工单提供，替换 `app/strategy.py::run_recount` 即可。
2. **S2-IAM 是桩**。令牌表来自环境变量，没有真实签发/过期/吊销流程。
3. **`location` 的 `bboxes` 坐标口径**按「归一化到 0–1 的 `[x0,y0,x1,y1]`」实现，与 DOC-003 版面分析的输出口径需要在上游对齐一次。
4. **合同级定稿接口不在本单**：`Contract.status` 目前只能由数据侧改，接口里只做读取与 409 判定。
5. **重算是同步内联执行**的：单份合同问题数量不大时没问题；真实环境合同字段上千时应改为异步任务，`RecountJob` 表就是为此预留的。
6. **并发用例基于 SQLite + WAL**跑通。换成 PostgreSQL 16 时同一份代码走 `UPDATE ... WHERE version = n`，语义一致；建议在 PG 上再跑一遍 `tests/test_ac2_concurrent_412.py` 做交叉验证。
7. 测试与演示数据**全部虚构**，不含任何真实企业名称、统一社会信用代码或个人信息。