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
- 기준팩 빌드·검사
- 데스크톱 화면: 검토(끌어다 놓기), 이력 조회·무결성 확인, 기준 보기·원문 빌드

아직 없는 것: 로컬 언어모델의 문맥 판단, 문자 인식(OCR), 2차(인터넷) 검토, 기준 관리 화면.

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
| `rules/*.yaml` | 탐지 규칙(정규식, 등급, 근거 조항) |
| `names.yaml` | 사람 이름 탐지 설정(성씨, 이름표·직위 낱말, 제외 낱말) |
| `policy.yaml` | 활용 목적별 판정 매트릭스 |

고친 뒤 `python -m app criteria validate`로 규칙의 근거 조항이 기준 문서에 실제로 있는지 검사합니다.
