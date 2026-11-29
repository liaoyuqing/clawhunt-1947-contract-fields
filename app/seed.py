from __future__ import annotations

from sqlalchemy.orm import Session

from .models import Contract, ContractField
from .validators import uscc_check_digit

DEMO_ORG_ID = "11111111-1111-4111-8111-111111111111"
DEMO_SITE_ID = "22222222-2222-4222-8222-222222222222"
OTHER_ORG_ID = "99999999-9999-4999-8999-999999999999"


def demo_uscc(body17: str) -> str:
    """由 17 位给出完整 18 位示例代码——示例数据全部虚构，不对应任何真实企业。"""
    return body17 + uscc_check_digit(body17)


DEMO_USCC = demo_uscc("91310000MA1FL7X2Q")


def _field(contract: Contract, key: str, display: str, value_type: str, value: str | None, raw: str | None,
           confidence: float, state: str, flags: list[str], candidates: list[dict], sort_order: int,
           location: dict | None = None) -> ContractField:
    return ContractField(
        org_id=contract.org_id,
        site_id=contract.site_id,
        contract_id=contract.id,
        field_key=key,
        display_name=display,
        value_type=value_type,
        value_normalized=value,
        value_raw=raw,
        confidence=confidence,
        review_state=state,
        flags=flags,
        candidates=candidates,
        sort_order=sort_order,
        version=1,
        location=location,
        created_by="extractor",
        updated_by="extractor",
    )


def seed_demo(session: Session) -> Contract:
    """建一份核对中、一份已定稿的虚构合同，供本地演示与手工验收。"""
    contract = Contract(
        org_id=DEMO_ORG_ID,
        site_id=DEMO_SITE_ID,
        title="示例园区工位租赁服务合同（虚构样本）",
        status="review_pending",
        created_by="extractor",
        updated_by="extractor",
    )
    session.add(contract)
    session.flush()

    contract.fields = [
        _field(contract, "party_name", "乙方名称", "text", "示例智造科技有限公司", "示例智造科技有限公司",
               0.94, "review_pending", [], [], 0,
               {"page": 1, "bboxes": [[0.12, 0.24, 0.48, 0.27]], "char_start": 118, "char_end": 128}),
        _field(contract, "uscc", "统一社会信用代码", "uscc", DEMO_USCC, DEMO_USCC,
               0.71, "review_pending", ["low_confidence"], [], 1,
               {"page": 1, "bboxes": [[0.12, 0.28, 0.42, 0.31]], "char_start": 130, "char_end": 148}),
        _field(contract, "signing_date", "签署日期", "date", "2026-03-18", "二〇二六年三月十八日",
               0.88, "review_pending", [], [], 2,
               {"page": 4, "bboxes": [[0.62, 0.81, 0.78, 0.84]], "char_start": 2044, "char_end": 2054}),
        _field(contract, "effective_date", "生效日期", "date", "2026-04-01", "2026年4月1日",
               0.83, "review_pending", [], [], 3,
               {"page": 1, "bboxes": [[0.14, 0.66, 0.34, 0.69]], "char_start": 402, "char_end": 412}),
        _field(contract, "total_amount_fen", "合同总额（分）", "money_fen", "24000000", "¥240,000.00",
               0.92, "review_pending", [], [
                   {"value_normalized": "24000000", "value_raw": "人民币贰拾肆万元整", "confidence": 0.78, "source": "ocr"},
                   {"value_normalized": "2400000", "value_raw": "¥24,000.00", "confidence": 0.41, "source": "rule"},
               ], 4,
               {"page": 2, "bboxes": [[0.40, 0.18, 0.62, 0.21]], "char_start": 812, "char_end": 823}),
        _field(contract, "deposit_fen", "押金（分）", "money_fen", "7200000", "¥72,000.00",
               0.66, "review_pending", [], [
                   {"value_normalized": "7200000", "value_raw": "¥72,000.00", "confidence": 0.66, "source": "ocr"},
                   {"value_normalized": "720000", "value_raw": "¥7,200.00", "confidence": 0.22, "source": "rule"},
               ], 5,
               {"page": 2, "bboxes": [[0.40, 0.31, 0.60, 0.34]], "char_start": 940, "char_end": 950}),
        _field(contract, "commission_rate_bp", "佣金比例（万分比）", "rate_bp", "350", "3.5%",
               0.58, "review_pending", ["low_confidence"], [
                   {"value_normalized": "350", "value_raw": "3.5%", "confidence": 0.58, "source": "ocr"},
                   {"value_normalized": "300", "value_raw": "3.0%", "confidence": 0.35, "source": "cross_ref"},
                   {"value_normalized": "500", "value_raw": "5.0%", "confidence": 0.12, "source": "rule"},
               ], 6,
               {"page": 3, "bboxes": [[0.20, 0.44, 0.36, 0.47]], "char_start": 1580, "char_end": 1584}),
        _field(contract, "notice_period_days", "提前通知天数", "text", "30", "三十日",
               0.9, "review_pending", [], [], 7,
               {"page": 3, "bboxes": [[0.21, 0.58, 0.30, 0.61]], "char_start": 1712, "char_end": 1714}),
        # 已经人工改过一次的字段：review_state=edited，用来演示「只有 review_pending 可修改」。
        _field(contract, "payment_terms", "付款方式", "text", "按季度预付", "按季预付",
               0.74, "edited", [], [
                   {"value_normalized": "按季度预付", "value_raw": "按季预付", "confidence": 0.74, "source": "ocr"},
                   {"value_normalized": "按月预付", "value_raw": "按月预付", "confidence": 0.30, "source": "rule"},
               ], 8,
               {"page": 3, "bboxes": [[0.21, 0.72, 0.52, 0.75]], "char_start": 1930, "char_end": 1935}),
    ]

    confirmed = Contract(
        org_id=DEMO_ORG_ID,
        site_id=DEMO_SITE_ID,
        title="示例会议服务框架合同（虚构样本）",
        status="confirmed",
        created_by="extractor",
        updated_by="demo-reviewer",
        confirmed_by="demo-reviewer",
    )
    session.add(confirmed)
    session.flush()
    confirmed.fields = [
        _field(confirmed, "party_name", "乙方名称", "text", "示例会展服务有限公司", "示例会展服务有限公司",
               0.97, "confirmed", [], [], 0),
        _field(confirmed, "total_amount_fen", "合同总额（分）", "money_fen", "8800000", "¥88,000.00",
               0.95, "confirmed", [], [], 1),
    ]

    session.commit()
    return contract