# 공개적합성 검토기

업무 파일을 외부에 공개하거나 AI 학습 등에 활용하기 전에, 파일 내용을 PC 안에서 분석해
보안상 문제가 없는지 판별하고 근거를 기록으로 남기는 프로그램입니다.
계획은 [docs/개발계획서.md](docs/개발계획서.md)에 있습니다.

프로그램의 판정은 자동 추정입니다. 외부 공개·활용 전에 담당자의 확인이 필요합니다.

## 현재 구현 범위 (v0.1)

- 파일 인식·추출: HWPX, HWP, PDF(텍스트), DOCX, XLSX, PPTX, 텍스트·CSV·소스코드, ZIP
- 규칙 기반 탐지(등급 표시, 개인정보, 시스템 보안정보 등), 등급 추정, 활용 목적별 판정
- 사람 이름 탐지(성씨 + 문맥: 이름표, 직위, 표의 성명 열, 다른 식별정보와의 동반)
- 판별 이력 저장(추가 전용, 해시 체인)과 결과서 출력
- 문맥 판단(선택): PC 안의 언어모델(GGUF)로 규칙이 잡지 못하는 내용을 한 번 더 살핌
- 기준팩 빌드·검사
- 데스크톱 화면: 검토(끌어다 놓기), 이력 조회·무결성 확인, 기준 보기·원문 빌드, 설정(문맥 판단)

아직 없는 것: 문자 인식(OCR), 2차(인터넷) 검토, 기준 관리 화면.

## 설치와 실행

```bash
pip install pypdf python-docx openpyxl python-pptx olefile PyYAML charset-normalizer PySide6-Essentials
```

기준 원문은 저장소에 들어 있지 않습니다. 처음 한 번 원문 폴더나 압축파일을 지정해 기준팩을 빌드합니다.

```bash
python -m app criteria build --sources 관련법.zip
```

화면으로 실행:

```bash
python -m app gui
```

명령줄로 실행:

```bash
python -m app review 검토할파일.hwpx
```

```bash
python -m app history
```

```bash
python -m app history --verify
```

이력 DB 기본 위치는 `~/.gonggae-checker/history.db`이며 `--db` 또는 환경변수 `GONGGAE_DB`로 바꿀 수 있습니다.

## 문맥 판단(로컬 언어모델, 선택)

기본은 규칙 전용입니다. 문맥 판단을 쓰려면 실행기와 모델 파일이 따로 필요합니다.

```bash
pip install llama-cpp-python
```

기본 모델은 **Qwen2.5-1.5B-Instruct**(GGUF 4비트 양자화, 1.1GB)입니다. 모델 파일은 저장소와 프로그램에 들어 있지 않습니다.

인터넷망 PC: 아래 명령이 모델을 내려받아 원본과 같은지(SHA-256) 확인한 뒤 문맥 판단을 켭니다.

```bash
python -m app llm setup
```

업무망 PC: 승인된 경로로 반입한 `qwen2.5-1.5b-instruct-q4_k_m.gguf` 파일을 `~/.gonggae-checker/models/` 폴더에 두고 같은 명령을 실행하거나(내려받지 않고 확인만 함), 화면의 "설정" 탭에서 "기본 모델 적용"을 누릅니다. 화면에서는 내려받지 않습니다.

다른 모델을 쓰려면 "설정" 탭이나 명령줄에서 파일을 직접 지정합니다.

```bash
python -m app review 검토할파일.hwpx --model 모델.gguf
```

대상 PC에서의 속도와 정확도 측정:

```bash
python -m app llm bench
```

- 모델은 이 PC에서만 실행되고 문서 내용을 외부로 보내지 않습니다.
- 언어모델에게는 "이 글이 기준팩 `context.yaml`의 주제에 해당하는가"만 묻습니다. 판단은 항상 "확인필요"로 기록되고, 규칙이 찾은 결과를 지우거나 등급을 낮추지 못합니다.
- 주제 범위 밖의 번호를 답하거나 글에 없는 구절을 근거로 든 답은 버립니다.
- 모델을 읽지 못하거나 실행 중 오류가 나면 규칙 결과만으로 판정하고 그 사실을 유의사항에 남깁니다.
- `--thorough`(정밀)는 본문 전체를 묻고, 기본(선별)은 주제 낱말이 있는 부분만 묻습니다. `--no-llm`은 설정과 무관하게 규칙만 씁니다.
- 소형 모델은 놓치는 것도, 잘못 짚는 것도 있습니다. 측정 결과와 한계는 `docs/언어모델_측정.md`를 보세요.

## 시험

```bash
pip install pytest reportlab
```

```bash
python -m pytest
```

## 기준 고치기

`criteria/<버전>/` 아래의 파일만 고치면 됩니다. 프로그램 코드는 건드리지 않습니다.

| 파일 | 내용 |
|---|---|
| `manifest.yaml` | 기준 문서 목록(시행일, 상태, 용도) |
| `context.yaml` | 언어모델에게 물을 문맥 판단 주제(질문, 선별 낱말, 근거) |
| `rules/*.yaml` | 탐지 규칙(정규식, 등급, 근거 조항) |
| `names.yaml` | 사람 이름 탐지 설정(성씨, 이름표·직위 낱말, 제외 낱말) |
| `policy.yaml` | 활용 목적별 판정 매트릭스 |

고친 뒤 `python -m app criteria validate`로 규칙의 근거 조항이 기준 문서에 실제로 있는지 검사합니다.

## 사내 내부용 알림과 라이선스

- 이 프로그램과 판별 결과는 기관 내부 업무용입니다. 화면 아래쪽, 설정 탭, 결과서, `llm setup` 출력에 같은 알림이 표시됩니다(문구는 `app/notice.py`).
- 기본 모델 Qwen2.5-1.5B-Instruct는 Apache License 2.0으로 배포됩니다(Copyright 2024 Alibaba Cloud). 라이선스 사본은 `licenses/Qwen2.5-1.5B-Instruct-LICENSE.txt`에 있습니다.
- "사내 내부용"은 이 프로그램의 운용 방침이며, Apache License 2.0이 요구하는 조건은 아닙니다. 이 라이선스가 요구하는 것은 모델 파일을 다른 곳에 전달할 때 라이선스 사본과 저작권 고지를 함께 전달하는 것입니다.
- 모델을 기관 PC에 설치해 쓰는 것이 보안성 검토 등의 대상인지는 보안담당부서 확인이 필요합니다.
