"""문맥 판단기 시험. 실제 언어모델 대신 정해진 답을 내는 가짜 모델을 쓴다."""
import json

import pytest

from app.criteria.search import ClauseIndex, tokenize
from app.detectors.context import ContextDetector, RESPONSE_SCHEMA
from app.llm.backend import LLMError, LlamaCppBackend
from app.llm.factory import build_context_detector
from app.models import ExtractResult, Segment
from app.pipeline import review_bytes
from app.settings import Settings
from tests.python.conftest import hwpx_bytes, make_rrn

DRAFT = "2027년도 조직개편(안)은 현재 내부 검토 중이며 확정 전까지 대외 공개를 금한다."
AUDIT = "종합감사 결과 3건의 지적사항이 확인되어 관련자 문책을 요구하였다."
PLAIN = "환경의 날 기념행사를 본사 대강당에서 개최합니다."


class FakeBackend:
    name = "fake-model"

    def __init__(self, answer=None):
        self.answer = answer            # 함수(user 프롬프트 → dict) 또는 dict 또는 문자열
        self.calls: list[str] = []
        self.last_stats = {"seconds": 0.5}

    def generate(self, system, user, schema, max_tokens=300):
        if "판단" in schema["properties"]:
            self.calls.append(user)
            out = self.answer(user)
            return out if isinstance(out, str) else json.dumps(out, ensure_ascii=False)
        numbers = schema["properties"]["해당"]["items"]["properties"]["번호"]["enum"]
        assert numbers == list(range(1, len(numbers) + 1)) and "enum" not in json.dumps(RESPONSE_SCHEMA)
        self.calls.append(user)
        out = self.answer(user) if callable(self.answer) else self.answer
        return out if isinstance(out, str) else json.dumps(out or {"해당": []}, ensure_ascii=False)


def doc(*texts, part="body"):
    return ExtractResult("t", "text", segments=[Segment(t, f"문단 {i}", part) for i, t in enumerate(texts, 1)])


def detector(pack, backend, **kw):
    return ContextDetector(pack.context, backend, **kw)


def topic_no(prompt: str, needle: str) -> int:
    """프롬프트에서 주제 문구가 몇 번으로 제시됐는지 찾는다."""
    for line in prompt.splitlines():
        if needle in line and line[0].isdigit():
            return int(line.split(".")[0])
    raise AssertionError(f"주제 '{needle}'가 제시되지 않음")


# ------------------------------------------------------------ 검색
def test_tokenize_and_bm25_ranking():
    assert tokenize("개인정보 IP주소") == ["개인", "인정", "정보", "ip", "주소"]
    index = ClauseIndex([
        {"id": "a#제1조", "doc": "a", "label": "제1조", "title": "목적", "text": "이 지침은 사이버보안 업무를 규정한다."},
        {"id": "a#제24조의2", "doc": "a", "label": "제24조의2", "title": "주민등록번호 처리의 제한",
         "text": "개인정보처리자는 주민등록번호를 처리할 수 없다."},
        {"id": "a#제71조", "doc": "a", "label": "제71조", "title": "홈페이지 등 게시자료 보안",
         "text": "기밀ㆍ민감등급 업무정보가 홈페이지에 무단 게시되지 않도록 한다."},
    ])
    assert index.search("주민등록번호 처리")[0]["id"] == "a#제24조의2"
    assert index.search("홈페이지 게시")[0]["id"] == "a#제71조"
    assert index.search("xyz 없는말") == []


def test_real_pack_search_finds_relevant_clause(pack):
    if not pack.built:
        pytest.skip("기준 원문이 빌드되지 않음")
    index = ClauseIndex.from_pack(pack)
    top = [c["id"] for c in index.search("홈페이지에 업무자료를 게시할 때 사전 검토", 5)]
    assert any(i.endswith("#제71조") or i.endswith("#제69조") for i in top), top
    assert all(pack.documents[c["doc"]].usage == "판별기준" for c in index.clauses)


# ------------------------------------------------------------ 선별과 질문
def test_selective_mode_only_asks_about_triggered_text(pack):
    backend = FakeBackend()
    d = detector(pack, backend)
    assert d.detect(doc(PLAIN)) == [] and backend.calls == []          # 주제 낱말이 없으면 묻지 않는다
    d.detect(doc(PLAIN + "\n" + DRAFT))
    assert len(backend.calls) == 1
    prompt = backend.calls[0]
    assert "확정되지 않은 의사결정 과정" in prompt and DRAFT in prompt
    assert "입찰" not in prompt.split("[글]")[0]                       # 걸리지 않은 주제는 제시하지 않는다


def test_thorough_mode_asks_everything(pack):
    backend = FakeBackend()
    d = detector(pack, backend, mode="정밀")
    d.detect(doc(PLAIN))
    assert len(backend.calls) == 1 and backend.calls[0].count("\n") > len(d.topics)


def test_metadata_is_never_sent(pack):
    backend = FakeBackend()
    detector(pack, backend, mode="정밀").detect(doc("내부 검토 중인 초안 작성자", part="metadata"))
    assert backend.calls == []


def test_long_text_is_chunked_and_capped(pack):
    backend = FakeBackend()
    d = detector(pack, backend, max_chunks=3)
    long_doc = doc(*[f"{i}번 안건은 내부 검토 중이다. " + "가" * 500 for i in range(10)])
    d.detect(long_doc)
    assert len(backend.calls) == 3
    assert d.notes == ["문맥 판단 대상 10개 구간 중 3개만 판단함"]
    assert all(len(p.split("[글]")[1]) < 900 for p in backend.calls)


def test_references_from_criteria_are_added_when_built(pack):
    if not pack.built:
        pytest.skip("기준 원문이 빌드되지 않음")
    backend = FakeBackend()
    build_context_detector(pack, Settings(), backend).detect(doc(DRAFT))
    assert "[참고 기준]" not in backend.calls[0]                       # 기본은 덧붙이지 않는다
    d = build_context_detector(pack, Settings(), backend)
    d.retrieval_k = 1
    d.detect(doc(DRAFT))
    assert "[참고 기준]" in backend.calls[1]


# ------------------------------------------------------------ 답 검증
def test_valid_answer_becomes_finding(pack):
    def answer(prompt):
        return {"해당": [{"번호": topic_no(prompt, "확정되지 않은"), "인용": "내부 검토 중",
                         "이유": "확정 전 조직개편안에 관한 내용"}]}

    d = detector(pack, FakeBackend(answer))
    (f,) = d.detect(doc(DRAFT))
    assert f.rule_id == "CTX-DECISION" and f.category == "D"
    assert f.grade == "S" and f.certainty == "확인필요"                # 언어모델 판단은 확정이 아니다
    assert f.masked.startswith("[언어모델 판단]") and "조직개편안" in f.masked
    assert f.basis[0]["ref"] == "keco-cyber#제2조" and f.location == "문단 1"
    assert d.last_counts == {"CTX-DECISION": 1} and d.stats["calls"] == 1


@pytest.mark.parametrize("bad", [
    {"해당": [{"번호": 99, "인용": "내부 검토 중", "이유": "x"}]},          # 제시하지 않은 주제
    {"해당": [{"번호": 0, "인용": "내부 검토 중", "이유": "x"}]},
    {"해당": [{"번호": 1, "인용": "글에 없는 구절입니다", "이유": "x"}]},   # 지어낸 인용
    {"해당": [{"번호": 1, "인용": "", "이유": "x"}]},
    {"해당": [{"번호": "하나", "인용": "내부 검토 중", "이유": "x"}]},
    {"해당": "전부"},
    {"결론": "공개 가능"},
    "JSON이 아닌 답",
])
def test_untrustworthy_answers_are_discarded(pack, bad):
    d = detector(pack, FakeBackend(bad))
    assert d.detect(doc(DRAFT)) == []
    assert d.stats["discarded"] >= 1


def test_quote_matching_ignores_whitespace_and_duplicates_collapse(pack):
    def answer(prompt):
        no = topic_no(prompt, "확정되지 않은")
        item = {"번호": no, "인용": "내부  검토중", "이유": "검토 단계"}
        return {"해당": [item, item]}

    assert len(detector(pack, FakeBackend(answer)).detect(doc(DRAFT))) == 1


def test_reason_is_scrubbed_before_logging(pack):
    rrn = make_rrn()

    def answer(prompt):
        return {"해당": [{"번호": topic_no(prompt, "확정되지 않은"), "인용": "내부 검토 중",
                         "이유": f"담당자 {rrn}, 010-1234-5678 에게 확인한 초안"}]}

    d = build_context_detector(pack, Settings(), FakeBackend(answer))
    (f,) = d.detect(doc(DRAFT))
    assert rrn not in f.masked and "1234-5678" not in f.masked and "******" in f.masked


# ------------------------------------------------------------ 검토 흐름
def test_llm_adds_concern_but_cannot_lower_rule_findings(pack):
    rrn = make_rrn()
    data = hwpx_bytes([f"신청인 {rrn}", DRAFT])
    # 언어모델이 "해당 없음"이라고 답해도 규칙이 잡은 주민등록번호는 그대로 남는다
    quiet = review_bytes("a.hwpx", data, pack, context=build_context_detector(pack, Settings(), FakeBackend()))
    assert quiet["grade"] == "S" and "PI-RRN" in quiet["finding_counts"]
    assert "CTX-DECISION" not in quiet["finding_counts"]
    assert quiet["mode"] == "옵션 모드(지침 기반 검토 + 언어모델 추가 검토, 선별, 모델 fake-model)"


def test_llm_only_finding_makes_document_conditional(pack):
    def answer(prompt):
        return {"해당": [{"번호": topic_no(prompt, "확정되지 않은"), "인용": "확정 전까지", "이유": "미확정 계획"}]}

    ctx = build_context_detector(pack, Settings(), FakeBackend(answer))
    rules_only = review_bytes("안.hwpx", hwpx_bytes([DRAFT]), pack)
    with_llm = review_bytes("안.hwpx", hwpx_bytes([DRAFT]), pack, context=ctx)
    assert rules_only["grade"] == "O"                                   # 규칙만으로는 놓치는 사례
    assert with_llm["grade"] == "S?" and {v["verdict"] for v in with_llm["verdicts"]} == {"조건부"}
    assert with_llm["finding_counts"] == {"CTX-DECISION": 1}


def test_llm_failure_falls_back_to_rules(pack):
    def broken(prompt):
        raise LLMError("메모리 부족")

    ctx = build_context_detector(pack, Settings(), FakeBackend(broken))
    r = review_bytes("a.hwpx", hwpx_bytes([f"번호 {make_rrn()}", DRAFT]), pack, context=ctx)
    assert r["grade"] == "S" and r["mode"].startswith("기본 모드")
    assert any("문맥 판단 중 오류" in n and "메모리 부족" in n for n in r["notes"])


def test_factory_respects_settings(pack, tmp_path):
    assert build_context_detector(pack, Settings(llm_enabled=False)) is None
    with pytest.raises(LLMError, match="지정되지 않음"):
        build_context_detector(pack, Settings(llm_enabled=True))
    with pytest.raises(LLMError, match="모델 파일이 없음"):
        build_context_detector(pack, Settings(llm_enabled=True, model_path=str(tmp_path / "없음.gguf")))
    with pytest.raises(LLMError):
        LlamaCppBackend(tmp_path / "없음.gguf")
    d = build_context_detector(pack, Settings(llm_mode="정밀", llm_max_chunks=7), FakeBackend())
    assert d.mode == "정밀" and d.max_chunks == 7


def test_settings_roundtrip(tmp_path):
    path = tmp_path / "settings.json"
    assert Settings.load(path) == Settings()
    Settings(llm_enabled=True, model_path="C:/models/m.gguf", llm_mode="정밀").save(path)
    loaded = Settings.load(path)
    assert loaded.llm_enabled and loaded.model_path == "C:/models/m.gguf" and loaded.llm_mode == "정밀"
    path.write_text("{깨진 파일", encoding="utf-8")
    assert Settings.load(path) == Settings()                            # 깨진 설정은 기본값으로


def test_pack_validates_context_topics(pack_copy):
    import yaml

    from app.criteria.pack import CriteriaPack

    path = pack_copy / "context.yaml"
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    cfg["topics"][0]["basis"] = []
    cfg["topics"][1]["keywords"] = "("
    cfg["topics"][2]["basis"] = [{"ref": "없는문서#제1조"}]
    path.write_text(yaml.safe_dump(cfg, allow_unicode=True), encoding="utf-8")
    errors = CriteriaPack(pack_copy).validate()
    assert any("근거(basis)가 없음" in e for e in errors)
    assert any("낱말 정규식 오류" in e for e in errors)
    assert any("없는문서" in e for e in errors)


def test_bench_scores_against_expected(pack):
    from app.llm import bench

    def answer(prompt):
        text = prompt.split("[글]")[1]
        if "감사 결과" in text:
            return {"해당": [{"번호": topic_no(prompt, "감사, 감독"), "인용": "지적사항", "이유": "감사 결과"}]}
        if "기념행사" in text:                                  # 일부러 틀린 답(오탐)
            return {"해당": [{"번호": 1, "인용": "기념행사", "이유": "?"}]}
        return {"해당": []}

    samples = [{"text": AUDIT, "expect": ["CTX-AUDIT"]}, {"text": DRAFT, "expect": ["CTX-DECISION"]},
               {"text": PLAIN, "expect": []}]
    result = bench.run(pack, FakeBackend(answer), "정밀", samples)
    assert (result["tp"], result["fn"], result["fp"], result["exact"]) == (1, 1, 1, 1)
    assert result["recall"] == 0.5 and result["calls"] == 3
    assert "재현율 50%" in bench.render(result)


# ------------------------------------------------------------ 기본 모델과 알림 문구
def test_default_model_is_used_when_present(tmp_path, monkeypatch):
    from app.llm import models

    assert Settings().resolved_model_path() == ""                       # 파일이 없으면 쓰지 않는다
    path = models.default_model_path()
    assert path.name == "qwen2.5-1.5b-instruct-q4_k_m.gguf" and str(tmp_path) in str(path)
    path.parent.mkdir(parents=True)
    path.write_bytes(b"GGUF")
    assert Settings().resolved_model_path() == str(path)
    assert Settings(model_path="D:/다른.gguf").resolved_model_path() == "D:/다른.gguf"   # 직접 지정이 우선


def test_model_integrity_check_and_fetch(tmp_path, monkeypatch):
    import hashlib

    from app.llm import models

    src = tmp_path / "원본.gguf"
    src.write_bytes(b"GGUF-model-bytes")
    with pytest.raises(LLMError, match="SHA-256 불일치"):
        models.verify(src)                                              # 기본 모델의 해시와 다르다
    with pytest.raises(LLMError, match="SHA-256 불일치"):
        models.fetch(tmp_path / "받음.gguf", url=src.as_uri())
    assert not (tmp_path / "받음.gguf").exists() and not (tmp_path / "받음.gguf.part").exists()
    monkeypatch.setitem(models.DEFAULT_MODEL, "sha256", hashlib.sha256(b"GGUF-model-bytes").hexdigest())
    seen = []
    got = models.fetch(url=src.as_uri(), progress=lambda done, total: seen.append(done))
    assert got == models.default_model_path() and got.read_bytes() == b"GGUF-model-bytes" and seen
    with pytest.raises(LLMError, match="내려받지 못함"):
        models.fetch(tmp_path / "x.gguf", url=(tmp_path / "없음").as_uri())


def test_cli_setup_enables_default_model(tmp_path, monkeypatch, capsys):
    import hashlib

    from app import cli
    from app.llm import models

    assert cli.main(["llm", "bench"]) == 2                              # 모델이 없으면 안내 후 종료
    src = tmp_path / "원본.gguf"
    src.write_bytes(b"GGUF!")
    monkeypatch.setitem(models.DEFAULT_MODEL, "url", src.as_uri())
    assert cli.main(["llm", "setup"]) == 2                              # 해시가 다르면 적용하지 않는다
    assert not Settings.load().llm_enabled
    monkeypatch.setitem(models.DEFAULT_MODEL, "sha256", hashlib.sha256(b"GGUF!").hexdigest())
    capsys.readouterr()
    assert cli.main(["llm", "setup"]) == 0
    out = capsys.readouterr().out
    assert "사내 내부용" in out and "Apache License 2.0" in out and "Alibaba Cloud" in out
    s = Settings.load()
    assert s.llm_enabled and s.model_path == "" and s.resolved_model_path() == str(models.default_model_path())


def test_notice_appears_in_report(pack):
    from app.report import render

    review = review_bytes("a.hwpx", hwpx_bytes([PLAIN]), pack)
    assert "[사내 내부용]" in render(review, pack)


def test_license_copy_is_shipped():
    from pathlib import Path

    text = (Path(__file__).parents[2] / "licenses" / "Qwen2.5-1.5B-Instruct-LICENSE.txt").read_text()
    assert "Apache License" in text and "Version 2.0" in text and "Alibaba Cloud" in text


def test_optional_verify_pass_drops_unconfirmed_topics(pack):
    def answer(prompt):
        if "실제로 적혀 있습니까" in prompt:                              # 재확인 질문
            return {"판단": "해당없음"}
        return {"해당": [{"번호": topic_no(prompt, "확정되지 않은"), "인용": "내부 검토 중", "이유": "x"}]}

    plain = detector(pack, FakeBackend(answer))
    assert not plain.verify and len(plain.detect(doc(DRAFT))) == 1     # 기본은 재확인하지 않는다
    strict = ContextDetector({**pack.context, "verify": True}, FakeBackend(answer))
    assert strict.detect(doc(DRAFT)) == [] and strict.stats["rejected"] == 1 and strict.stats["calls"] == 2
    unreadable = ContextDetector({**pack.context, "verify": True},
                                 FakeBackend(lambda p: "??" if "실제로" in p else answer(p)))
    assert len(unreadable.detect(doc(DRAFT))) == 1                      # 답을 못 읽으면 지우지 않는다
