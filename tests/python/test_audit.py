import sqlite3

import pytest

from app.audit.store import AuditStore


def review(n, name="a.hwpx", at="2026-12-09T10:00:00+09:00", grade="O"):
    return {"review_id": f"id-{n}", "reviewed_at": at, "grade": grade,
            "file": {"name": name, "sha256": f"{n:064d}"}, "verdicts": [], "findings": []}


@pytest.fixture
def store(tmp_path):
    s = AuditStore(tmp_path / "h.db")
    yield s
    s.close()


def test_append_get_and_chain(store):
    h1 = store.append(review(1))
    h2 = store.append(review(2))
    assert h1 != h2 and len(h1) == 64
    assert store.get("id-2")["file"]["sha256"].endswith("2")
    assert store.get("없음") is None
    assert store.verify() == []


def test_search_filters(store):
    store.append(review(1, "예산보고.hwpx", "2026-12-01T09:00:00+09:00"))
    store.append(review(2, "명단.xlsx", "2026-12-05T09:00:00+09:00", "S"))
    store.append(review(3, "예산집행.pdf", "2026-12-09T09:00:00+09:00"))
    assert [r["review_id"] for r in store.search(name="예산")] == ["id-3", "id-1"]   # 최신순
    assert [r["review_id"] for r in store.search(since="2026-12-04", until="2026-12-06")] == ["id-2"]
    assert [r["review_id"] for r in store.search(grade="S")] == ["id-2"]


def test_update_and_delete_are_blocked(store):
    store.append(review(1))
    with pytest.raises(sqlite3.IntegrityError):
        store.conn.execute("UPDATE reviews SET grade='O'")
    with pytest.raises(sqlite3.IntegrityError):
        store.conn.execute("DELETE FROM reviews")


def test_duplicate_review_id_rejected(store):
    store.append(review(1))
    with pytest.raises(sqlite3.IntegrityError):
        store.append(review(1))


def test_tampering_is_detected(tmp_path):
    path = tmp_path / "h.db"
    store = AuditStore(path)
    for n in (1, 2, 3):
        store.append(review(n, grade="S"))
    store.close()

    raw = sqlite3.connect(path)          # 프로그램 밖에서 DB를 직접 고치는 경우
    raw.execute("DROP TRIGGER reviews_no_update")
    raw.execute("DROP TRIGGER reviews_no_delete")
    raw.execute("UPDATE reviews SET payload = replace(payload, '\"grade\":\"S\"', '\"grade\":\"O\"') WHERE seq=2")
    raw.commit()
    problems = AuditStore(path).verify()
    assert len(problems) == 1 and "2번 기록" in problems[0] and "변경" in problems[0]

    raw.execute("DROP TRIGGER reviews_no_delete")     # 다시 열 때 보호 장치가 복구된다
    raw.execute("DELETE FROM reviews WHERE seq=2")
    raw.commit()
    raw.close()
    assert any("연결이 끊어짐" in p for p in AuditStore(path).verify())
