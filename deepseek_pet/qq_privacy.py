"""Hard privacy guard for QQ replies.

Whatever the trust score says, PII never leaves the pet: phone numbers,
ID numbers, emails, card numbers, passwords and home addresses are scrubbed
from anything addressed to a non-owner, and sensitive facts are never even
put into a stranger's prompt.
"""

from __future__ import annotations

import re

PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
IDCARD = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[A-Za-z]{2,}")
CARD = re.compile(r"(?<!\d)\d{16,19}(?!\d)")
SECRET = re.compile(r"(密码|口令|验证码|动态码|密钥|token)\s*(?:是|为|[:：])?\s*\S{2,24}", re.IGNORECASE)
ADDRESS = re.compile(
    r"(?:住在|家住|住址(?:是|为|[:：])?|地址(?:是|为|[:：])|门牌号?)\s*[^\s，。；、！？]{2,30}"
)

SENSITIVE_KEY = re.compile(
    r"(余额|账号|帐号|密码|口令|住址|地址|电话|手机|身份证|卡号|邮箱|真实姓名|公司|学校|单位|"
    r"微信|支付宝|银行卡|凭证|密钥|token)",
    re.IGNORECASE,
)

_REPLACEMENTS = (
    (PHONE, "（手机号不便说）"),
    (IDCARD, "（身份证号已隐去）"),
    (EMAIL, "（邮箱已隐去）"),
    (CARD, "（卡号已隐去）"),
    # 地址/密码要把关键词一起吃掉，否则清洗后的文本会再命中一次（has_pii 误报）。
    (SECRET, "（已隐去）"),
    (ADDRESS, "（已隐去）"),
)


def scrub(text: str) -> str:
    """Remove anything that smells like personal data."""
    result = str(text or "")
    for pattern, replacement in _REPLACEMENTS:
        result = pattern.sub(replacement, result)
    return result


def has_pii(text: str) -> bool:
    return any(pattern.search(str(text or "")) for pattern, _ in _REPLACEMENTS)


def safe_facts(facts: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Facts a non-owner may ever hear: personality-ish, never account data."""
    kept: list[tuple[str, str]] = []
    for key, value in facts:
        if SENSITIVE_KEY.search(str(key)) or SENSITIVE_KEY.search(str(value)):
            continue
        if has_pii(str(value)):
            continue
        kept.append((str(key), str(value)))
    return kept
