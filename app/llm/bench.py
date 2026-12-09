"""대상 PC에서 언어모델의 속도와 문맥 판단 정확도를 잰다."""
from __future__ import annotations

import time
from pathlib import Path

import yaml

from app.criteria.pack import CriteriaPack
from app.llm.factory import build_context_detector
from app.models import ExtractResult, Segment
from app.settings import Settings

EVALSET = Path(__file__).with_name("evalset.yaml")


def run(pack: CriteriaPack, backend, mode: str = "선별", samples: list[dict] | None = None) -> dict:
    samples = samples or yaml.safe_load(EVALSET.read_text(encoding="utf-8"))
    detector = build_context_detector(pack, Settings(llm_mode=mode), backend)
    rows, tp, fp, fn = [], 0, 0, 0
    started = time.perf_counter()
    for no, sample in enumerate(samples, 1):
        doc = ExtractResult(f"문항{no}", "text", segments=[Segment(sample["text"], "문단 1")])
        t0 = time.perf_counter()
        got = sorted({f.rule_id for f in detector.detect(doc)})
        expect = sorted(sample["expect"])
        tp += len(set(got) & set(expect))
        fp += len(set(got) - set(expect))
        fn += len(set(expect) - set(got))
        rows.append({"no": no, "expect": expect, "got": got, "ok": got == expect,
                     "seconds": round(time.perf_counter() - t0, 1)})
    total = time.perf_counter() - started
    return {
        "model": getattr(backend, "name", "?"), "mode": mode, "samples": len(samples), "rows": rows,
        "exact": sum(r["ok"] for r in rows), "tp": tp, "fp": fp, "fn": fn,
        "precision": tp / (tp + fp) if tp + fp else None,
        "recall": tp / (tp + fn) if tp + fn else None,
        "calls": detector.stats["calls"], "discarded": detector.stats["discarded"],
        "total_seconds": round(total, 1),
        "seconds_per_call": round(total / detector.stats["calls"], 1) if detector.stats["calls"] else None,
        "load_seconds": round(getattr(backend, "load_seconds", 0.0), 1),
    }


def render(result: dict) -> str:
    def pct(x):
        return "-" if x is None else f"{x * 100:.0f}%"

    out = [f"모델: {result['model']}   모드: {result['mode']}",
           f"모델 읽기 {result['load_seconds']}초, 문항 {result['samples']}개, "
           f"언어모델 호출 {result['calls']}회, 전체 {result['total_seconds']}초 "
           f"(호출당 {result['seconds_per_call']}초)",
           f"문항 완전 일치 {result['exact']}/{result['samples']}, "
           f"놓침(미탐) {result['fn']}건, 잘못 잡음(오탐) {result['fp']}건, "
           f"재현율 {pct(result['recall'])}, 정밀도 {pct(result['precision'])}, "
           f"버린 답 {result['discarded']}건", ""]
    for r in result["rows"]:
        mark = "일치" if r["ok"] else "불일치"
        out.append(f"  {r['no']:>2}. {mark}  {r['seconds']:>5}초  기대 {r['expect'] or '없음'}  결과 {r['got'] or '없음'}")
    return "\n".join(out)
