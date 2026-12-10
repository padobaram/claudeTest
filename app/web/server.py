"""로컬 웹 화면. 이 PC의 브라우저에서만 쓰는 작은 서버다.

보안 원칙
 - 127.0.0.1 에만 연다. 다른 PC에서는 접속할 수 없다.
 - 실행할 때마다 만드는 접속 토큰이 있어야 기능(API)을 쓸 수 있다.
 - Host·Origin 을 확인해 다른 웹사이트가 이 서버를 부르지 못하게 한다.
 - 올라온 파일은 메모리에서만 검토하고 디스크에 쓰지 않는다. 외부 자원을 불러오지 않는다.
외부 라이브러리 없이 표준 라이브러리만 쓴다(오프라인 설치를 쉽게 하기 위함).
"""
from __future__ import annotations

import hmac
import json
import queue
import secrets
import threading
import time
import urllib.parse
import urllib.request
import uuid
import webbrowser
from dataclasses import asdict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from app import __version__
from app.audit.store import AuditStore
from app.criteria.pack import CriteriaPack
from app.llm.factory import build_context_detector
from app.llm.models import DEFAULT_MODEL, default_model_path
from app.notice import INTERNAL_NOTICE, MODEL_NOTICE
from app.pipeline import review_bytes
from app.report import DISCLAIMER, render
from app.settings import Settings, config_dir
from app.simple import simplify
from app.ui import viewmodel as vm

STATIC = Path(__file__).with_name("static")
MIME = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8"}
TOKEN_HEADER = "X-Gonggae-Token"
MAX_UPLOAD = 300 * 1024 * 1024          # 한 파일 최대 크기
MAX_JOBS = 500                          # 한 번 실행하는 동안 기억하는 검토 건수
IDLE_SECONDS = 90                       # 브라우저 신호가 이만큼 끊기면 스스로 종료
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
                               "connect-src 'self'; img-src 'self' data:; base-uri 'none'; "
                               "form-action 'none'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


class WebApp:
    """서버가 쓰는 상태와 동작. HTTP와 분리해 따로 시험할 수 있다."""

    def __init__(self, pack: CriteriaPack, db_path: Path, settings: Settings | None = None,
                 settings_path: Path | None = None):
        self.pack, self.db_path = pack, Path(db_path)
        self.settings = settings or Settings()
        self.settings_path = settings_path
        self.token = secrets.token_urlsafe(32)
        self.jobs: dict[str, dict] = {}
        self.order: list[str] = []
        self.lock = threading.Lock()
        self.queue: queue.Queue = queue.Queue()
        self.last_seen = time.monotonic()
        self.stop = threading.Event()
        self.notice = ""
        self._context = None
        self._context_key = None
        threading.Thread(target=self._work, daemon=True, name="review-worker").start()

    # ------------------------------------------------------------ 검토
    def submit(self, name: str, data: bytes) -> dict:
        job = {"id": uuid.uuid4().hex, "name": name, "status": "대기", "error": "",
               "review_id": "", "simple": None}
        with self.lock:
            self.jobs[job["id"]] = job
            self.order.append(job["id"])
            for old in self.order[:-MAX_JOBS]:
                self.jobs.pop(old, None)
            self.order = self.order[-MAX_JOBS:]
        self.queue.put((job["id"], data))
        return self.public(job)

    @staticmethod
    def public(job: dict) -> dict:
        return {k: job[k] for k in ("id", "name", "status", "error", "review_id", "simple")}

    def busy(self) -> bool:
        with self.lock:
            return any(j["status"] in ("대기", "검토 중") for j in self.jobs.values())

    def _detector(self):
        """설정이 바뀌었을 때만 문맥 판단기를 다시 만든다. 모델을 못 읽으면 기본 모드로 계속한다."""
        s = self.settings
        key = (s.llm_enabled, s.resolved_model_path(), s.llm_mode, s.llm_threads, s.llm_max_chunks,
               self.pack.version)
        if key != self._context_key:
            self._context_key, self._context, self.notice = key, None, ""
            try:
                self._context = build_context_detector(self.pack, s)
            except Exception as exc:
                self.notice = f"언어모델을 쓸 수 없어 기본 모드로 검토합니다: {exc}"
        return self._context

    def _work(self) -> None:
        store = None
        while True:
            job_id, data = self.queue.get()
            job = self.jobs.get(job_id)
            if job is None:
                continue
            job["status"] = "검토 중"
            try:
                store = store or AuditStore(self.db_path)      # SQLite 연결은 쓰는 스레드에서 연다
                review = review_bytes(job["name"], data, self.pack, store=store, context=self._detector())
                job["review"] = review
                job["review_id"] = review["review_id"]
                job["simple"] = simplify(review)
                job["status"] = "완료"
            except Exception as exc:                            # 한 파일의 오류가 나머지를 막지 않게 한다
                job["status"], job["error"] = "오류", f"{type(exc).__name__}: {exc}"
            finally:
                del data

    # ------------------------------------------------------------ 조회
    def view(self, review: dict) -> dict:
        """화면에 필요한 모양으로 바꾼다. 원문은 들어 있지 않다(가려진 근거만)."""
        return {
            "review_id": review["review_id"], "name": review["file"]["name"],
            "simple": simplify(review), "grade_name": review["grade_name"],
            "summary": vm.summary_lines(review), "notices": vm.notice_lines(review),
            "verdict_headers": vm.VERDICT_HEADERS, "verdicts": vm.verdict_rows(review, self.pack),
            "finding_headers": vm.FINDING_HEADERS, "findings": vm.finding_rows(review, self.pack),
        }

    def find_review(self, review_id: str) -> dict | None:
        with self.lock:
            for job in self.jobs.values():
                if job.get("review_id") == review_id:
                    return job["review"]
        store = AuditStore(self.db_path)
        try:
            return store.get(review_id)
        finally:
            store.close()

    def history(self, name: str | None, limit: int) -> dict:
        store = AuditStore(self.db_path)
        try:
            rows = store.search(name=name or None, limit=limit)
        finally:
            store.close()
        return {"headers": ["결과"] + vm.HISTORY_HEADERS,
                "rows": [{"id": r["review_id"], "color": simplify(r)["color"],
                          "cells": [simplify(r)["headline"]] + vm.history_row(r)} for r in rows]}

    def verify(self) -> dict:
        store = AuditStore(self.db_path)
        try:
            problems = store.verify()
        finally:
            store.close()
        return {"ok": not problems, "problems": problems}

    def state(self) -> dict:
        s = self.settings
        model = s.resolved_model_path()
        mode = (f"옵션 모드: 지침 + 언어모델 추가 검토({s.llm_mode}, {Path(model).name or '모델 없음'})"
                if s.llm_enabled else "기본 모드: 지침 기반 검토")
        return {"version": __version__, "pack": self.pack.version, "mode": mode, "notice": self.notice,
                "internal_notice": INTERNAL_NOTICE, "model_notice": MODEL_NOTICE, "disclaimer": DISCLAIMER,
                "max_upload": MAX_UPLOAD}

    def criteria(self) -> dict:
        pack = self.pack
        errors = pack.validate()
        lines = [f"문서 {len(pack.documents)}개, 탐지 규칙 {len(pack.rules)}개, "
                 f"문맥 판단 주제 {len((pack.context or {}).get('topics', []))}개",
                 f"원문 빌드: {pack.lock.get('built_at', '-')}" if pack.built else
                 "원문이 빌드되지 않았습니다. 명령줄의 criteria build 로 빌드하세요."]
        lines.append("기준팩 검사: 통과" if not errors else "기준팩 검사 문제: " + "; ".join(errors))
        return {"version": pack.version, "state": lines,
                "document_headers": vm.DOCUMENT_HEADERS, "documents": vm.document_rows(pack),
                "rule_headers": ["규칙 ID", "분류", "탐지 항목", "등급", "근거"], "rules": vm.rule_rows(pack)}

    def settings_view(self) -> dict:
        return {**asdict(self.settings), "default_model_name": DEFAULT_MODEL["name"],
                "default_model_path": str(default_model_path()),
                "default_model_present": default_model_path().is_file()}

    def save_settings(self, data: dict) -> dict:
        """설정을 검사하고 저장한다. 문제가 있으면 {'error': ...}."""
        try:
            new = Settings(
                llm_enabled=bool(data.get("llm_enabled")), model_path=str(data.get("model_path") or "").strip(),
                llm_mode=data.get("llm_mode") if data.get("llm_mode") in ("선별", "정밀") else "선별",
                llm_threads=max(0, min(64, int(data.get("llm_threads") or 0))),
                llm_max_chunks=max(1, min(1000, int(data.get("llm_max_chunks") or 40))))
        except (TypeError, ValueError):
            return {"error": "설정 값이 올바르지 않습니다."}
        if new.llm_enabled:
            path = new.resolved_model_path()
            if not path:
                return {"error": f"모델 파일을 지정하세요. 기본 모델은 다음 위치에 두면 됩니다: {default_model_path()}"}
            if not Path(path).is_file():
                return {"error": f"모델 파일이 없습니다: {path}"}
        new.save(self.settings_path)
        self.settings = new
        return {"ok": True, **self.settings_view()}

    def apply_default_model(self) -> dict:
        if not default_model_path().is_file():
            return {"error": f"기본 모델 파일이 없습니다. {DEFAULT_MODEL['filename']} 파일을 다음 위치에 두세요: "
                             f"{default_model_path()}"}
        return self.save_settings({**asdict(self.settings), "llm_enabled": True, "model_path": ""})


def make_handler(app: WebApp):
    class Handler(BaseHTTPRequestHandler):
        server_version = "Gonggae"
        sys_version = ""
        protocol_version = "HTTP/1.1"

        def log_message(self, *args) -> None:       # 접속 기록에 파일명이 남지 않게 출력하지 않는다
            pass

        # -------------------------------------------------------- 응답
        def _send(self, status: int, body: bytes, content_type: str, extra: dict | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            for k, v in {**SECURITY_HEADERS, **(extra or {})}.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data, status: int = 200) -> None:
            self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"),
                       "application/json; charset=utf-8")

        def _error(self, status: int, message: str) -> None:
            self._json({"error": message}, status)

        # -------------------------------------------------------- 검사
        def _host_ok(self) -> bool:
            """주소창의 호스트가 이 PC여야 한다(DNS 바꿔치기 공격 방지)."""
            port = self.server.server_address[1]
            return self.headers.get("Host", "") in (f"127.0.0.1:{port}", f"localhost:{port}")

        def _origin_ok(self) -> bool:
            origin = self.headers.get("Origin")
            if origin is None:
                return True
            port = self.server.server_address[1]
            return origin in (f"http://127.0.0.1:{port}", f"http://localhost:{port}")

        def _token_ok(self) -> bool:
            return hmac.compare_digest(self.headers.get(TOKEN_HEADER, ""), app.token)

        def _guard(self, api: bool) -> bool:
            if not self._host_ok() or not self._origin_ok():
                self._error(HTTPStatus.FORBIDDEN, "허용되지 않은 접근입니다.")
                return False
            if api and not self._token_ok():
                self._error(HTTPStatus.UNAUTHORIZED, "접속 토큰이 없거나 맞지 않습니다. 프로그램을 다시 실행하세요.")
                return False
            return True

        def _body(self, limit: int) -> bytes | None:
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                self._error(HTTPStatus.LENGTH_REQUIRED, "크기를 알 수 없는 요청입니다.")
                return None
            if length < 0 or length > limit:
                self.close_connection = True
                self._error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                            f"파일이 너무 큽니다(최대 {limit // (1024 * 1024)}MB).")
                return None
            return self.rfile.read(length)

        # -------------------------------------------------------- 길 찾기
        def do_GET(self) -> None:
            url = urllib.parse.urlsplit(self.path)
            path, query = url.path, urllib.parse.parse_qs(url.query)
            if not path.startswith("/api/"):
                if self._guard(api=False):
                    self._static(path)
                return
            if not self._guard(api=True):
                return
            app.last_seen = time.monotonic()
            if path == "/api/state":
                self._json(app.state())
            elif path == "/api/jobs":
                with app.lock:
                    jobs = [app.public(app.jobs[i]) for i in app.order if i in app.jobs]
                self._json({"jobs": jobs, "notice": app.notice})
            elif path.startswith("/api/reviews/"):
                parts = path.split("/")
                review = app.find_review(parts[3]) if len(parts) >= 4 else None
                if review is None:
                    self._error(HTTPStatus.NOT_FOUND, "검토 결과를 찾을 수 없습니다.")
                elif len(parts) == 5 and parts[4] == "report":
                    self._send(200, render(review, app.pack, max_findings=10_000).encode("utf-8"),
                               "text/plain; charset=utf-8")
                elif len(parts) == 4:
                    self._json(app.view(review))
                else:
                    self._error(HTTPStatus.NOT_FOUND, "없는 주소입니다.")
            elif path == "/api/history":
                try:
                    limit = max(1, min(1000, int(query.get("limit", ["200"])[0])))
                except ValueError:
                    limit = 200
                self._json(app.history(query.get("name", [""])[0], limit))
            elif path == "/api/history/verify":
                self._json(app.verify())
            elif path == "/api/criteria":
                self._json(app.criteria())
            elif path == "/api/settings":
                self._json(app.settings_view())
            else:
                self._error(HTTPStatus.NOT_FOUND, "없는 주소입니다.")

        def do_POST(self) -> None:
            url = urllib.parse.urlsplit(self.path)
            path, query = url.path, urllib.parse.parse_qs(url.query)
            if not self._guard(api=True):
                return
            app.last_seen = time.monotonic()
            if path == "/api/reviews":
                data = self._body(MAX_UPLOAD)
                if data is None:
                    return
                name = Path(query.get("name", ["이름없음"])[0].replace("\\", "/")).name or "이름없음"
                self._json(app.submit(name[:255], data), HTTPStatus.ACCEPTED)
                return
            raw = self._body(64 * 1024)
            if raw is None:
                return
            if path == "/api/heartbeat":
                self._json({"ok": True})
            elif path == "/api/settings":
                try:
                    data = json.loads(raw or b"{}")
                    assert isinstance(data, dict)
                except Exception:
                    self._error(HTTPStatus.BAD_REQUEST, "요청 형식이 올바르지 않습니다.")
                    return
                result = app.save_settings(data)
                self._json(result, 400 if "error" in result else 200)
            elif path == "/api/settings/default-model":
                result = app.apply_default_model()
                self._json(result, 400 if "error" in result else 200)
            elif path == "/api/shutdown":
                self._json({"ok": True})
                app.stop.set()
            else:
                self._error(HTTPStatus.NOT_FOUND, "없는 주소입니다.")

        def _static(self, path: str) -> None:
            name = "index.html" if path in ("/", "/index.html") else path.lstrip("/")
            target = STATIC / name
            # 정해진 폴더의 정해진 종류 파일만 준다(경로 거슬러 올라가기 방지).
            if "/" in name or "\\" in name or target.suffix not in MIME or not target.is_file():
                self._error(HTTPStatus.NOT_FOUND, "없는 주소입니다.")
                return
            self._send(200, target.read_bytes(), MIME[target.suffix])

    return Handler


# ---------------------------------------------------------------- 실행
def info_path() -> Path:
    return config_dir() / "web.json"


def running_instance() -> dict | None:
    """이미 떠 있는 프로그램이 있으면 그 주소 정보를 돌려준다."""
    try:
        info = json.loads(info_path().read_text(encoding="utf-8"))
        req = urllib.request.Request(f"http://127.0.0.1:{int(info['port'])}/api/state",
                                     headers={TOKEN_HEADER: str(info["token"])})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))   # 프록시를 거치지 않는다
        with opener.open(req, timeout=2) as res:
            return info if res.status == 200 else None
    except Exception:
        return None


def url_of(port: int, token: str) -> str:
    return f"http://127.0.0.1:{port}/#t={token}"


def start(app: WebApp, port: int = 0) -> ThreadingHTTPServer:
    """127.0.0.1 에만 서버를 연다. port=0 이면 빈 포트를 고른다."""
    server = ThreadingHTTPServer(("127.0.0.1", port), make_handler(app))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True, name="web-server").start()
    return server


def run(pack: CriteriaPack, db_path: Path, port: int = 0, open_browser: bool = True,
        auto_exit: bool = True) -> int:
    existing = running_instance()
    if existing:
        print("이미 실행 중입니다. 브라우저를 다시 엽니다.")
        if open_browser:
            webbrowser.open(url_of(existing["port"], existing["token"]))
        return 0
    app = WebApp(pack, db_path, Settings.load())
    server = start(app, port)
    actual = server.server_address[1]
    path = info_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"port": actual, "token": app.token}), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    url = url_of(actual, app.token)
    print(f"공개적합성 검토기 {__version__} - 이 PC에서만 접속할 수 있습니다.\n  {url}\n"
          "브라우저 화면의 '종료'를 누르거나 이 창에서 Ctrl+C 를 누르면 끝납니다.", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        while not app.stop.wait(1.0):
            idle = time.monotonic() - app.last_seen
            if auto_exit and idle > IDLE_SECONDS and not app.busy():
                print("브라우저가 닫혀 프로그램을 끝냅니다.")
                break
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        path.unlink(missing_ok=True)
    return 0
