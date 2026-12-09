from app.detectors import masking, validators
from tests.python.conftest import make_rrn


def test_rrn_valid_checksum_is_certain():
    assert validators.rrn(make_rrn()) == (True, "확정")


def test_rrn_bad_checksum_still_flagged_for_check():
    good = make_rrn()
    bad = good[:-1] + str((int(good[-1]) + 1) % 10)
    # 2020-10 이후 번호는 검증식이 맞지 않을 수 있어 탈락시키지 않는다
    assert validators.rrn(bad) == (True, "확인필요")


def test_rrn_impossible_date_rejected():
    assert validators.rrn("991340-1234567")[0] is False     # 13월
    assert validators.rrn("900230-1234567")[0] is False     # 2월 30일


def test_rrn_strict_requires_checksum():
    good = make_rrn().replace("-", "")
    bad = good[:-1] + str((int(good[-1]) + 1) % 10)
    assert validators.rrn_strict(good)[0] is True
    assert validators.rrn_strict(bad)[0] is False


def test_luhn():
    assert validators.luhn("4111-1111-1111-1111")[0] is True      # 널리 쓰이는 시험용 번호
    assert validators.luhn("4111-1111-1111-1112")[0] is False
    assert validators.luhn("0000-0000-0000-0000")[0] is False


def test_ipv4_private_certain_public_needs_check():
    assert validators.ipv4("10.20.30.40") == (True, "확정")
    assert validators.ipv4("192.168.0.1") == (True, "확정")
    assert validators.ipv4("203.0.113.7") == (True, "확인필요")
    assert validators.ipv4("127.0.0.1")[0] is False
    assert validators.ipv4("0.0.0.0")[0] is False
    assert validators.ipv4("999.1.1.1")[0] is False


def test_masking_hides_identifying_part():
    rrn = make_rrn()
    masked = masking.rrn(rrn)
    assert masked.startswith("900101-1") and masked.endswith("******")
    assert rrn[8:] not in masked
    assert masking.phone("010-1234-5678") == "010-****-5678"
    assert masking.email("gildong@example.org") == "gi*****@example.org"
    assert masking.ipv4("10.20.30.40") == "10.20.***.***"
    assert masking.full("hunter2!") == "********"
