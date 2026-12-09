"""탐지 후보를 검증하는 함수들. (유효 여부, 확실성)을 돌려준다."""
from __future__ import annotations

import ipaddress
import re
from datetime import date

CERTAIN = "확정"
CHECK = "확인필요"


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _valid_birth(yy: str, mm: str, dd: str, gender: str) -> bool:
    century = {"1": 1900, "2": 1900, "5": 1900, "6": 1900,
               "3": 2000, "4": 2000, "7": 2000, "8": 2000,
               "9": 1800, "0": 1800}.get(gender)
    if century is None:
        return False
    try:
        date(century + int(yy), int(mm), int(dd))
    except ValueError:
        return False
    return True


def rrn_checksum_ok(d: str) -> bool:
    weights = [2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5]
    total = sum(int(c) * w for c, w in zip(d[:12], weights))
    return (11 - total % 11) % 10 == int(d[12])


def rrn(text: str) -> tuple[bool, str]:
    """주민등록번호·외국인등록번호.

    2020년 10월 이후 부여된 번호는 뒷자리가 임의번호라 검증식이 맞지 않을 수 있다.
    그래서 검증식 불일치는 탈락이 아니라 '확인필요'로 남긴다.
    """
    d = _digits(text)
    if len(d) != 13 or not _valid_birth(d[0:2], d[2:4], d[4:6], d[6]):
        return False, CHECK
    return True, CERTAIN if rrn_checksum_ok(d) else CHECK


def rrn_strict(text: str) -> tuple[bool, str]:
    """붙임표 없는 13자리 숫자는 오탐이 많아 검증식이 맞을 때만 인정한다."""
    ok, certainty = rrn(text)
    return ok and certainty == CERTAIN, CERTAIN


def luhn(text: str) -> tuple[bool, str]:
    d = _digits(text)
    if not 13 <= len(d) <= 16 or len(set(d)) == 1:
        return False, CHECK
    total = 0
    for i, c in enumerate(reversed(d)):
        n = int(c)
        if i % 2 == 1:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0, CERTAIN


def ipv4(text: str) -> tuple[bool, str]:
    try:
        ip = ipaddress.IPv4Address(text.strip())
    except ValueError:
        return False, CHECK
    if ip.is_loopback or ip.is_unspecified or ip.is_multicast or int(ip) >> 24 == 255:
        return False, CHECK
    # 사설 대역(RFC 1918)은 내부 정보시스템 주소일 가능성이 높다. 공인 주소 꼴은
    # 버전 번호·문서 번호와 구별되지 않으므로 사람이 확인하게 한다.
    return True, CERTAIN if any(ip in net for net in _PRIVATE_NETS) else CHECK


def always(text: str) -> tuple[bool, str]:
    return True, CERTAIN


def needs_check(text: str) -> tuple[bool, str]:
    return True, CHECK


_PRIVATE_NETS = [ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]


VALIDATORS = {"rrn": rrn, "rrn_strict": rrn_strict, "luhn": luhn, "ipv4": ipv4, "always": always, "check": needs_check}
