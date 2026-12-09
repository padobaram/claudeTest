"""기준 조문 검색(BM25). 임베딩 모델 없이 동작하도록 글자 2-gram을 낱말로 쓴다."""
from __future__ import annotations

import math
import re
from collections import Counter

_WORD = re.compile(r"[가-힣]+|[A-Za-z0-9]+")
K1, B = 1.5, 0.75


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for word in _WORD.findall(text):
        if "가" <= word[0] <= "힣":
            tokens += [word[i:i + 2] for i in range(len(word) - 1)] or [word]
        else:
            tokens.append(word.lower())
    return tokens


class ClauseIndex:
    def __init__(self, clauses: list[dict]):
        self.clauses = clauses
        self.tf = [Counter(tokenize(f"{c.get('title', '')} {c['text']}")) for c in clauses]
        self.lengths = [sum(tf.values()) for tf in self.tf]
        self.avg = (sum(self.lengths) / len(self.lengths)) if self.lengths else 0.0
        df: Counter = Counter()
        for tf in self.tf:
            df.update(tf.keys())
        n = len(clauses)
        self.idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    @classmethod
    def from_pack(cls, pack) -> "ClauseIndex":
        usable = {d.id for d in pack.documents.values() if d.usage == "판별기준"}
        return cls([c for c in pack.clauses.values() if c["doc"] in usable])

    def search(self, query: str, k: int = 3) -> list[dict]:
        q = Counter(tokenize(query))
        scored = []
        for i, tf in enumerate(self.tf):
            score = 0.0
            for term in q:
                f = tf.get(term)
                if f:
                    norm = f + K1 * (1 - B + B * self.lengths[i] / self.avg)
                    score += self.idf[term] * f * (K1 + 1) / norm
            if score > 0:
                scored.append((score, i))
        scored.sort(key=lambda x: (-x[0], x[1]))
        return [self.clauses[i] for _, i in scored[:k]]
