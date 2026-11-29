from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation

VALUE_TYPES = ("text", "date", "money_fen", "rate_bp", "uscc")

# USCC 字符集：数字 + 大写字母，剔除 I、O、S、V、Z。
USCC_ALPHABET = "0123456789ABCDEFGHJKLMNPQRTUWXY"
USCC_WEIGHTS = (1, 3, 9, 27, 19, 26, 16, 17, 20, 29, 25, 13, 8, 24, 10, 30, 28)
USCC_LENGTH = 18

_DATE_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_MONEY_RE = re.compile(r"^\d+$")
_RATE_RE = re.compile(r"^\d+$")


class FieldValueError(ValueError):
    """值不符合字段 value_type 的约束；接口层把它翻译成 422。"""

    def __init__(self, code: str, message: str, value_type: str, submitted: object) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.value_type = value_type
        self.submitted = submitted


def uscc_check_digit(body17: str) -> str:
    """按 GB 32100-2015 计算第 18 位校验码。body17 必须是 17 位合法字符。"""
    if len(body17) != USCC_LENGTH - 1:
        raise ValueError("uscc body must be 17 chars")
    total = 0
    for ch, weight in zip(body17, USCC_WEIGHTS):
        idx = USCC_ALPHABET.find(ch)
        if idx < 0:
            raise ValueError(f"uscc illegal char: {ch}")
        total += idx * weight
    remainder = 31 - (total % 31)
    if remainder == 31:
        remainder = 0
    return USCC_ALPHABET[remainder]


def is_valid_uscc(value: str) -> bool:
    if len(value) != USCC_LENGTH:
        return False
    body, check = value[:-1], value[-1]
    if any(ch not in USCC_ALPHABET for ch in body):
        return False
    if check not in USCC_ALPHABET:
        return False
    try:
        return uscc_check_digit(body) == check
    except ValueError:
        return False


def _reject_decimal(value: object, value_type: str) -> None:
    if isinstance(value, bool):
        raise FieldValueError("not_integer", "布尔值不能作为整数金额提交", value_type, value)
    if isinstance(value, float):
        raise FieldValueError(
            "not_integer",
            f"金额以分为单位的整数保存，不接受小数：{value!r}",
            value_type,
            value,
        )
    if isinstance(value, Decimal) and value != value.to_integral_value():
        raise FieldValueError(
            "not_integer",
            f"金额以分为单位的整数保存，不接受小数：{value}",
            value_type,
            str(value),
        )


def _as_int_text(value: object, value_type: str) -> int:
    """接受 int 或纯整数字符串；其余一律 422。返回整数值。"""
    _reject_decimal(value, value_type)
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            raise FieldValueError("empty_value", "值不能为空字符串", value_type, value)
        if not _MONEY_RE.match(raw):
            raise FieldValueError(
                "not_integer",
                f"该字段只接受整数（字符串形式也不允许小数或符号）：{value}",
                value_type,
                value,
            )
        return int(raw)
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise FieldValueError("not_integer", f"无法解析为整数：{value!r}", value_type, value)
    if dec != dec.to_integral_value():
        raise FieldValueError("not_integer", f"只接受整数：{value!r}", value_type, value)
    return int(dec)


def normalize_value(value_type: str, value: object) -> str:
    """按 value_type 校验并归一化成入库字符串；不合法抛 FieldValueError。"""
    if value_type not in VALUE_TYPES:
        raise FieldValueError("unknown_value_type", f"未知 value_type：{value_type}", value_type, value)

    if value is None:
        raise FieldValueError("null_value", "值不能为 null", value_type, value)

    if value_type == "text":
        if not isinstance(value, str):
            raise FieldValueError("not_text", "文本字段只接受字符串", value_type, value)
        text = value.strip()
        if not text:
            raise FieldValueError("empty_value", "文本字段不能为空", value_type, value)
        if len(text) > 2000:
            raise FieldValueError("too_long", "文本字段超过 2000 字符", value_type, value)
        return text

    if value_type == "date":
        if not isinstance(value, str):
            raise FieldValueError("not_iso_date", "日期字段只接受 ISO 日期字符串（YYYY-MM-DD）", value_type, value)
        text = value.strip()
        if not _DATE_ISO_RE.match(text):
            raise FieldValueError(
                "not_iso_date",
                f"日期必须是 ISO 8601 日期（YYYY-MM-DD）：{value}",
                value_type,
                value,
            )
        try:
            parsed = date.fromisoformat(text)
        except ValueError:
            raise FieldValueError("not_iso_date", f"不是合法日历日期：{value}", value_type, value)
        return parsed.isoformat()

    if value_type == "money_fen":
        amount = _as_int_text(value, value_type)
        if amount <= 0:
            raise FieldValueError(
                "not_positive",
                f"money_fen 必须是正整数（单位：分）：{value!r}",
                value_type,
                value,
            )
        return str(amount)

    if value_type == "rate_bp":
        rate = _as_int_text(value, value_type)
        if rate < 0 or rate > 10000:
            raise FieldValueError(
                "rate_out_of_range",
                f"rate_bp 必须在 0-10000（万分比）区间内：{value!r}",
                value_type,
                value,
            )
        return str(rate)

    # uscc
    if not isinstance(value, str):
        raise FieldValueError("not_uscc", "统一社会信用代码必须是字符串", value_type, value)
    code = value.strip().upper()
    if len(code) != USCC_LENGTH:
        raise FieldValueError(
            "uscc_bad_length",
            f"统一社会信用代码必须是 18 位，实际 {len(code)} 位",
            value_type,
            value,
        )
    if any(ch not in USCC_ALPHABET for ch in code):
        raise FieldValueError(
            "uscc_illegal_char",
            "统一社会信用代码含非法字符（不允许 I/O/S/V/Z 与小写字母）",
            value_type,
            value,
        )
    if not is_valid_uscc(code):
        raise FieldValueError(
            "uscc_bad_check_digit",
            "统一社会信用代码校验位不通过",
            value_type,
            value,
        )
    return code


@dataclass(frozen=True)
class ValidationProblem:
    field_key: str
    value_type: str
    code: str
    message: str


def check_stored_value(field_key: str, value_type: str, value_normalized: str | None) -> ValidationProblem | None:
    """对已入库值做同一套规则复核，产出 warn 级 problem（不阻断保存）。"""
    try:
        normalize_value(value_type, value_normalized)
        return None
    except FieldValueError as exc:
        if exc.code == "null_value":
            return ValidationProblem(field_key, value_type, "missing_value", "字段尚无抽取值")
        return ValidationProblem(field_key, value_type, exc.code, exc.message)
