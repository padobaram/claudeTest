import json
from datetime import date

import pytest
import yaml

from app.criteria import builder
from app.criteria.pack import CriteriaPack
from tests.python.conftest import hwpx_bytes

LAW = [
    "시험용 지침",
    "제1조(목적) ..................... 1",          # 목차 줄은 건너뛴다
    "제1조(목적) 이 지침은 시험을 위한 것이다.",
    "제2조(정의) 이 지침에서 쓰는 용어는 다음과 같다.",
    "  11. “기밀등급 업무정보”란 다음을 말한다.",
    "제2조의2(적용범위) 모든 부서에 적용한다. &lt;개정 2026. 1. 1.&gt;",
    "부칙",
    "제1조(시행일) 이 지침은 발령한 날부터 시행한다.",
]


def test_article_segmentation():
    clauses = builder.segment_articles("doc", LAW)
    assert [c["id"] for c in clauses] == ["doc#제1조", "doc#제2조", "doc#제2조의2", "doc#부칙1:제1조"]
    by = {c["id"]: c for c in clauses}
    assert "기밀등급" in by["doc#제2조"]["text"]            # 호는 해당 조에 붙는다
    assert by["doc#제2조"]["title"] == "정의"
    assert "<개정 2026. 1. 1.>" in by["doc#제2조의2"]["text"]   # HTML 개체 복원
    assert "....." not in by["doc#제1조"]["text"]


def test_block_segmentation_keeps_all_text():
    lines = [f"줄 {i} " + "가" * 100 for i in range(60)]
    blocks = builder.segment_blocks("m", lines)
    assert len(blocks) > 1 and blocks[0]["id"] == "m#b1"
    assert sum(b["text"].count("줄 ") for b in blocks) == 60


def test_pack_loads_and_validates(pack):
    assert pack.version == "2026.12-01"
    assert pack.validate() == []
    assert {"PI-RRN", "MARK-DAEOEBI", "SYS-IP"} <= {r.id for r in pack.rules}
    assert pack.describe_ref({"ref": "keco-cyber#제14조", "detail": "제2항제9호"}) == \
        "한국환경공단 사이버보안 업무지침 개정(안) 제14조 제2항제9호"


def test_criteria_notes_reflect_effective_dates(pack):
    before = pack.criteria_notes(date(2026, 12, 9))
    assert any("개인정보 보호법」은 2027-03-09 시행 예정" in n for n in before)
    assert any("개정안" in n for n in before)
    after = pack.criteria_notes(date(2027, 3, 9))
    assert not any("시행 예정" in n for n in after)


def _build_mini(pack_copy, tmp_path):
    """기준팩 사본의 문서 목록을 시험용 문서 하나로 줄이고 빌드한다."""
    manifest = yaml.safe_load((pack_copy / "manifest.yaml").read_text(encoding="utf-8"))
    manifest["documents"] = [{
        "id": "keco-cyber", "title": "시험용 지침", "issuer": "시험", "kind": "내부지침",
        "status": "시행", "usage": "판별기준", "segmenter": "article", "source": "지침.hwpx"}]
    (pack_copy / "manifest.yaml").write_text(yaml.safe_dump(manifest, allow_unicode=True), encoding="utf-8")
    src = tmp_path / "src"
    src.mkdir()
    (src / "지침.hwpx").write_bytes(hwpx_bytes(LAW))
    return builder.build(pack_copy, src)


def test_build_and_reference_validation(pack_copy, tmp_path):
    lock = _build_mini(pack_copy, tmp_path)
    assert lock["documents"]["keco-cyber"]["clauses"] == 4
    assert len(lock["documents"]["keco-cyber"]["sha256"]) == 64
    lines = (pack_copy / "build" / "clauses.jsonl").read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[0])["id"] == "keco-cyber#제1조"

    errors = CriteriaPack(pack_copy).validate()
    # 시험용 문서에는 제14조가 없고, 다른 근거 문서들은 목록에서 뺐다 → 모두 잡혀야 한다
    assert any("근거 조항 'keco-cyber#제14조'가 기준 문서에 없음" in e for e in errors)
    assert any("근거 문서 'pipa'가 기준 목록에 없음" in e for e in errors)
    assert not any("keco-cyber#제2조'" in e for e in errors)      # 있는 조항은 통과


def test_build_reports_missing_source(pack_copy, tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    lock = builder.build(pack_copy, empty)
    assert len(lock["problems"]) >= 10 and "찾을 수 없음" in lock["problems"][0]


def test_validate_catches_bad_policy_and_rules(pack_copy):
    policy = yaml.safe_load((pack_copy / "policy.yaml").read_text(encoding="utf-8"))
    policy["purposes"][0]["verdict"]["S"] = "아마도"
    policy["halt_rules"].append("없는-규칙")
    (pack_copy / "policy.yaml").write_text(yaml.safe_dump(policy, allow_unicode=True), encoding="utf-8")
    (pack_copy / "rules" / "z_bad.yaml").write_text(
        "- {id: PI-RRN, category: B, name: 중복, pattern: 'a', grade: S, basis: [{ref: 'pipa#제2조'}]}\n"
        "- {id: BAD, category: B, name: 깨진 정규식, pattern: '(', grade: S, basis: [{ref: 'pipa#제2조'}]}\n",
        encoding="utf-8")
    errors = CriteriaPack(pack_copy).validate()
    assert any("등급 S의 판정" in e for e in errors)
    assert any("없는-규칙" in e for e in errors)
    assert any("규칙 ID 중복: PI-RRN" in e for e in errors)
    assert any("정규식 오류" in e for e in errors)


def test_real_pack_references_exist_when_built(pack):
    if not pack.built:
        pytest.skip("기준 원문이 빌드되지 않음(python -m app criteria build --sources ...)")
    assert pack.validate() == []
    clause = pack.clauses["keco-cyber#제14조"]
    assert "누출금지정보" in clause["text"]
    assert "주민등록번호" in pack.clauses["pipa#제24조의2"]["text"]
