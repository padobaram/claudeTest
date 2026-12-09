"""이력과 결과서에 남길 탐지 문자열을 마스킹한다."""
from __future__ import annotations

import re


def _mask_tail(text: str, keep: int) -> str:
    out, seen = [], 0
    for ch in text:
        if ch.isalnum():
            seen += 1
            out.append(ch if seen <= keep else "*")
        else:
            out.append(ch)
    return "".join(out)


def rrn(text: str) -> str:
    return _mask_tail(text, 7)        # 900101-1******


def phone(text: str) -> str:
    parts = re.split(r"([-.\s)]+)", text)
    nums = [i for i, p in enumerate(parts) if p.isdigit()]
    if len(nums) >= 3:
        parts[nums[-2]] = "*" * len(parts[nums[-2]])   # 010-****-5678
        return "".join(parts)
    return _mask_tail(text, 3)


def email(text: str) -> str:
    local, _, domain = text.partition("@")
    return (local[:2] + "*" * max(len(local) - 2, 1)) + "@" + domain


def ipv4(text: str) -> str:
    octets = text.split(".")
    return ".".join(octets[:2] + ["***", "***"]) if len(octets) == 4 else _mask_tail(text, 2)


def partial(text: str) -> str:
    return _mask_tail(text, max(2, len(re.sub(r"\W", "", text)) // 4))


def full(text: str) -> str:
    return "*" * 8


def none(text: str) -> str:
    return text[:40]


MASKERS = {"rrn": rrn, "phone": phone, "email": email, "ipv4": ipv4,
           "partial": partial, "full": full, "none": none}
