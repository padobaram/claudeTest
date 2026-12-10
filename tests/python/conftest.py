"""시험 공통 준비물. 모든 개인정보·시스템 정보는 시험용으로 지어낸 값이다."""
from __future__ import annotations

import io
import shutil
import zipfile
from pathlib import Path

import pytest

from app.criteria.pack import CriteriaPack

ROOT = Path(__file__).resolve().parents[2]
PACK_DIR = ROOT / "criteria" / "2026.12-01"


def make_rrn(front: str = "900101", gender: str = "1", middle: str = "23456") -> str:
    """검증식이 맞는 가짜 주민등록번호를 만든다."""
    body = front + gender + middle
    weights = [2, 3, 4, 5, 6, 7, 8, 9, 2, 3, 4, 5]
    check = (11 - sum(int(c) * w for c, w in zip(body, weights)) % 11) % 10
    return f"{front}-{gender}{middle}{check}"


@pytest.fixture(scope="session")
def pack() -> CriteriaPack:
    return CriteriaPack(PACK_DIR)


@pytest.fixture
def pack_copy(tmp_path) -> Path:
    """수정해 볼 수 있는 기준팩 사본(원문 빌드 산출물 제외)."""
    dst = tmp_path / "pack"
    shutil.copytree(PACK_DIR, dst, ignore=shutil.ignore_patterns("build", "sources"))
    return dst


def hwpx_bytes(paragraphs: list[str], header: str = "", creator: str = "") -> bytes:
    ns = ('xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
          'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"')
    body = "".join(f"<hp:p><hp:run><hp:t>{p}</hp:t></hp:run></hp:p>" for p in paragraphs)
    if header:
        body = (f"<hp:p><hp:run><hp:ctrl><hp:header><hp:subList><hp:p><hp:run><hp:t>{header}"
                f"</hp:t></hp:run></hp:p></hp:subList></hp:header></hp:ctrl></hp:run></hp:p>") + body
    table = ("<hp:p><hp:run><hp:tbl><hp:tr><hp:tc><hp:subList><hp:p><hp:run><hp:t>표 안의 글"
             "</hp:t></hp:run></hp:p></hp:subList></hp:tc></hp:tr></hp:tbl></hp:run></hp:p>")
    section = f'<?xml version="1.0" encoding="UTF-8"?><hs:sec {ns}>{body}{table}</hs:sec>'
    hpf = ('<?xml version="1.0" encoding="UTF-8"?><opf:package '
           'xmlns:opf="http://www.idpf.org/2007/opf/"><opf:metadata>'
           f'<opf:meta name="creator" content="text">{creator}</opf:meta>'
           '</opf:metadata></opf:package>')
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/hwp+zip")
        z.writestr("Contents/content.hpf", hpf)
        z.writestr("Contents/section0.xml", section)
    return buf.getvalue()


def pdf_bytes(pages: list[str]) -> bytes:
    from reportlab.pdfgen import canvas

    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for text in pages:
        y = 800
        for line in text.splitlines():
            c.drawString(50, y, line)
            y -= 16
        c.showPage()
    c.save()
    return buf.getvalue()


def hwpx_table_bytes(rows: list[list[str]], before: list[str] = ()) -> bytes:
    """표 하나가 들어 있는 HWPX. 실제 한글 파일처럼 칸마다 cellAddr 좌표를 넣는다."""
    ns = ('xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
          'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph"')
    trs = ""
    for r, row in enumerate(rows):
        tcs = "".join(
            f"<hp:tc><hp:subList><hp:p><hp:run><hp:t>{v}</hp:t></hp:run></hp:p></hp:subList>"
            f'<hp:cellAddr colAddr="{c}" rowAddr="{r}"/></hp:tc>' for c, v in enumerate(row))
        trs += f"<hp:tr>{tcs}</hp:tr>"
    paras = "".join(f"<hp:p><hp:run><hp:t>{p}</hp:t></hp:run></hp:p>" for p in before)
    section = (f'<?xml version="1.0" encoding="UTF-8"?><hs:sec {ns}>{paras}'
               f"<hp:p><hp:run><hp:tbl>{trs}</hp:tbl></hp:run></hp:p></hs:sec>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/hwp+zip")
        z.writestr("Contents/section0.xml", section)
    return buf.getvalue()


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    """시험이 사용자의 실제 설정·모델 폴더를 읽거나 쓰지 않게 한다."""
    monkeypatch.setenv("GONGGAE_HOME", str(tmp_path / "home"))
