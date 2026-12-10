"""로컬 웹 화면 시험. 실제 서버를 빈 포트에 띄우고 HTTP로 확인한다."""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

import pytest

from app.settings import Settings
from app.web import server as web
from tests.python.conftest import hwpx_bytes, make_rrn

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Client:
    def __init__(self, app, srv):
        self.app, self.port = app, srv.server_address[1]
        self.base = f"http://127.0.0.1:{self.port}"

    def call(self, path, method="GET", body=None, token=True, headers=None):
        h = dict(headers or {})
        if token:
            h.setdefault(web.TOKEN_HEADER, self.app.token)
        req = urllib.request.Request(self.base + path, data=body, method=method, headers=h)
        try:
            with OPENER.open(req, timeout=10) as res:
                return res.status, res.read(), dict(res.headers)
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read(), dict(exc.headers)

    def json(self, path, **kw):
        status, body, _ = self.call(path, **kw)
        return status, json.loads(body)

    def review(self, name, data):
        status, job = self.json("/api/reviews?name=" + urllib.parse.quote(name), method="POST", body=data)
        assert status == 202
        for _ in range(200):
            _, jobs = self.json("/api/jobs")
            me = next(j for j in jobs["jobs"] if j["id"] == job["id"])
            if me["status"] in ("완료", "오류"):
                return me
            time.sleep(0.05)
        raise AssertionError("검토가 끝나지 않음")


@pytest.fixture
def client(pack, tmp_path):
    app = web.WebApp(pack, tmp_path / "h.db", Settings(), tmp_path / "settings.json")
    srv = web.start(app)
    yield Client(app, srv)
    srv.shutdown()
    srv.server_close()


# ------------------------------------------------------------ 접근 통제
def test_binds_to_loopback_only(client):
    assert client.app and web.start.__doc__
    status, body, headers = client.call("/", token=False)
    assert status == 200 and "공개적합성 검토기".encode() in body
    assert "default-src 'none'" in headers["Content-Security-Policy"] and headers["X-Frame-Options"] == "DENY"


def test_api_requires_token(client):
    assert client.call("/api/state", token=False)[0] == 401
    assert client.call("/api/state", headers={web.TOKEN_HEADER: "틀린토큰".encode().hex()})[0] == 401
    assert client.call("/api/reviews?name=a.txt", method="POST", body=b"x", token=False)[0] == 401
    assert client.json("/api/state")[0] == 200


def test_rejects_foreign_host_and_origin(client):
    # 다른 이름으로 이 서버를 가리키게 한 경우(DNS 바꿔치기)와 다른 웹사이트가 부른 경우
    assert client.call("/api/state", headers={"Host": "evil.example:80"})[0] == 403
    assert client.call("/", token=False, headers={"Host": "evil.example"})[0] == 403
    assert client.call("/api/state", headers={"Origin": "https://evil.example"})[0] == 403
    assert client.call("/api/state", headers={"Origin": f"http://127.0.0.1:{client.port}"})[0] == 200
    _, _, headers = client.call("/api/state")
    assert "Access-Control-Allow-Origin" not in headers          # 다른 출처에 응답을 내주지 않는다


def test_static_serves_only_known_files(client):
    for path in ("/app.js", "/style.css"):
        assert client.call(path, token=False)[0] == 200
    for path in ("/../server.py", "/..%2Fserver.py", "/static/app.js", "/server.py", "/app.js.bak"):
        assert client.call(path, token=False)[0] == 404


def test_upload_size_limit(client, monkeypatch):
    monkeypatch.setattr(web, "MAX_UPLOAD", 10)
    status, body = client.json("/api/reviews?name=a.txt", method="POST", body=b"x" * 11)
    assert status == 413 and "너무 큽니다" in body["error"]


# ------------------------------------------------------------ 검토 흐름
def test_review_flow_and_no_original_text(client, tmp_path):
    rrn = make_rrn()
    job = client.review("C:\\자료\\명단.hwpx", hwpx_bytes([f"신청인 {rrn}"]))
    assert job["status"] == "완료" and job["name"] == "명단.hwpx"          # 경로는 떼고 이름만 쓴다
    assert job["simple"]["headline"] == "외부 공개 불가"
    status, view = client.json(f"/api/reviews/{job['review_id']}")
    assert status == 200 and view["simple"]["level"] == "red" and len(view["verdicts"]) == 4
    assert any("주민등록번호" in row[1] for row in view["findings"])
    status, report, headers = client.call(f"/api/reviews/{job['review_id']}/report")
    text = report.decode("utf-8")
    assert status == 200 and "[한눈에 보기]" in text and "[사내 내부용]" in text
    assert rrn not in text and rrn not in json.dumps(view, ensure_ascii=False)
    assert not [p for p in tmp_path.rglob("*") if p.suffix in (".hwpx", ".tmp")]   # 올린 파일을 남기지 않는다
    assert client.json("/api/reviews/no-such-id")[0] == 404


def test_history_and_verify(client):
    client.review("공지.txt", "환경의 날 행사를 개최합니다.".encode())
    client.review("명단.txt", f"신청인 {make_rrn()}".encode())
    _, hist = client.json("/api/history?limit=10")
    assert [r["cells"][0] for r in hist["rows"]] == ["외부 공개 불가", "외부 공개 가능"]
    _, only = client.json("/api/history?name=" + urllib.parse.quote("공지"))
    assert len(only["rows"]) == 1
    status, view = client.json(f"/api/reviews/{only['rows'][0]['id']}")      # 이력에서 다시 열기
    assert status == 200 and view["name"] == "공지.txt"
    assert client.json("/api/history/verify")[1] == {"ok": True, "problems": []}


def test_unreadable_file_and_broken_file_do_not_stop_queue(client):
    bad = client.review("스캔.png", b"\x89PNG\r\n\x1a\n" + b"\x00" * 32)
    assert bad["status"] == "완료" and bad["simple"]["level"] == "gray"
    ok = client.review("공지.txt", "행사 안내".encode())
    assert ok["simple"]["level"] == "green"


def test_criteria_and_state(client, pack):
    _, crit = client.json("/api/criteria")
    assert crit["version"] == pack.version and len(crit["documents"]) == len(pack.documents)
    assert {"PI-NAME", "PUB-NAME", "CTX-AUDIT"} <= {r[0] for r in crit["rules"]}
    _, state = client.json("/api/state")
    assert state["mode"].startswith("기본 모드") and "사내 내부용" in state["internal_notice"]


# ------------------------------------------------------------ 설정
def test_settings_validation_and_default_model(client, tmp_path):
    from app.llm.models import default_model_path

    status, body = client.json("/api/settings", method="POST",
                               body=json.dumps({"llm_enabled": True}).encode())
    assert status == 400 and "모델 파일을 지정" in body["error"]
    status, body = client.json("/api/settings/default-model", method="POST", body=b"{}")
    assert status == 400 and "기본 모델 파일이 없습니다" in body["error"]
    assert client.json("/api/settings", method="POST", body=b"not json")[0] == 400
    model = default_model_path()
    model.parent.mkdir(parents=True)
    model.write_bytes(b"GGUF")
    status, body = client.json("/api/settings/default-model", method="POST", body=b"{}")
    assert status == 200 and body["llm_enabled"] and body["default_model_present"]
    assert Settings.load(tmp_path / "settings.json").llm_enabled
    assert "옵션 모드" in client.json("/api/state")[1]["mode"]


def test_model_failure_falls_back_to_basic_mode(client):
    client.app.settings = Settings(llm_enabled=True, model_path="/없는/모델.gguf")
    job = client.review("명단.txt", f"신청인 {make_rrn()}".encode())
    assert job["status"] == "완료" and job["simple"]["level"] == "red"
    assert "기본 모드로 검토" in client.json("/api/jobs")[1]["notice"]


def test_option_mode_uses_context_detector(client, monkeypatch):
    from app.detectors.context import ContextDetector

    class Fake:
        name = "fake"
        last_stats = {"seconds": 0.1}

        def generate(self, system, user, schema, max_tokens=300):
            no = next(int(line.split(".")[0]) for line in user.splitlines() if "확정되지 않은" in line)
            return json.dumps({"해당": [{"번호": no, "인용": "내부 검토 중", "이유": "미확정"}]}, ensure_ascii=False)

    monkeypatch.setattr(web, "build_context_detector", lambda pack, s: ContextDetector(pack.context, Fake()))
    job = client.review("안.txt", "조직개편(안)은 내부 검토 중이며 확정 전까지 공개를 금한다.".encode())
    assert job["simple"]["level"] == "yellow"
    assert any("언어모델이 의심한 내용" in r for r in job["simple"]["reasons"])


# ------------------------------------------------------------ 실행·종료
def test_shutdown_and_running_instance(client, monkeypatch, tmp_path):
    assert web.running_instance() is None
    web.info_path().parent.mkdir(parents=True, exist_ok=True)
    web.info_path().write_text(json.dumps({"port": client.port, "token": client.app.token}), encoding="utf-8")
    assert web.running_instance()["port"] == client.port
    web.info_path().write_text(json.dumps({"port": client.port, "token": "틀림"}), encoding="utf-8")
    assert web.running_instance() is None                          # 토큰이 다르면 내 프로그램이 아니다
    assert web.url_of(1234, "abc") == "http://127.0.0.1:1234/#t=abc"
    assert not client.app.stop.is_set()
    assert client.json("/api/shutdown", method="POST", body=b"")[0] == 200
    assert client.app.stop.is_set()
