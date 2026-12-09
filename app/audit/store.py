"""판별 이력 저장소. 추가만 가능하고, 해시 체인으로 변조를 확인한다."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

GENESIS = "0" * 64

_SCHEMA = """
CREATE TABLE IF NOT EXISTS reviews (
    seq         INTEGER PRIMARY KEY AUTOINCREMENT,
    review_id   TEXT NOT NULL UNIQUE,
    reviewed_at TEXT NOT NULL,
    file_name   TEXT NOT NULL,
    file_sha256 TEXT NOT NULL,
    grade       TEXT,
    payload     TEXT NOT NULL,
    prev_hash   TEXT NOT NULL,
    hash        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reviews_name ON reviews(file_name);
CREATE INDEX IF NOT EXISTS idx_reviews_at ON reviews(reviewed_at);
CREATE TRIGGER IF NOT EXISTS reviews_no_update BEFORE UPDATE ON reviews
BEGIN SELECT RAISE(ABORT, '판별 이력은 수정할 수 없음'); END;
CREATE TRIGGER IF NOT EXISTS reviews_no_delete BEFORE DELETE ON reviews
BEGIN SELECT RAISE(ABORT, '판별 이력은 삭제할 수 없음'); END;
"""


def canonical(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def chain_hash(prev_hash: str, payload_text: str) -> str:
    return hashlib.sha256((prev_hash + payload_text).encode("utf-8")).hexdigest()


class AuditStore:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path)
        self.conn.executescript(_SCHEMA)

    def close(self) -> None:
        self.conn.close()

    def append(self, review: dict) -> str:
        text = canonical(review)
        with self.conn:  # 한 트랜잭션 안에서 직전 해시를 읽고 덧붙인다
            row = self.conn.execute("SELECT hash FROM reviews ORDER BY seq DESC LIMIT 1").fetchone()
            prev = row[0] if row else GENESIS
            digest = chain_hash(prev, text)
            self.conn.execute(
                "INSERT INTO reviews(review_id, reviewed_at, file_name, file_sha256, grade,"
                " payload, prev_hash, hash) VALUES (?,?,?,?,?,?,?,?)",
                (review["review_id"], review["reviewed_at"], review["file"]["name"],
                 review["file"]["sha256"], review.get("grade"), text, prev, digest))
        return digest

    def get(self, review_id: str) -> dict | None:
        row = self.conn.execute("SELECT payload FROM reviews WHERE review_id=?",
                                (review_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def search(self, name: str | None = None, since: str | None = None,
               until: str | None = None, grade: str | None = None, limit: int = 100) -> list[dict]:
        sql, args = "SELECT payload FROM reviews WHERE 1=1", []
        if name:
            sql += " AND file_name LIKE ?"
            args.append(f"%{name}%")
        if since:
            sql += " AND reviewed_at >= ?"
            args.append(since)
        if until:
            sql += " AND reviewed_at <= ?"
            args.append(until)
        if grade:
            sql += " AND grade = ?"
            args.append(grade)
        sql += " ORDER BY seq DESC LIMIT ?"
        args.append(limit)
        return [json.loads(r[0]) for r in self.conn.execute(sql, args)]

    def verify(self) -> list[str]:
        """해시 체인을 처음부터 다시 계산한다. 빈 목록이면 이상 없음."""
        problems, prev = [], GENESIS
        for seq, rid, payload, prev_hash, digest in self.conn.execute(
                "SELECT seq, review_id, payload, prev_hash, hash FROM reviews ORDER BY seq"):
            if prev_hash != prev:
                problems.append(f"{seq}번 기록({rid}): 앞 기록과의 연결이 끊어짐(삭제·삽입 의심)")
            if chain_hash(prev_hash, payload) != digest:
                problems.append(f"{seq}번 기록({rid}): 내용이 변경됨")
            prev = digest
        return problems
