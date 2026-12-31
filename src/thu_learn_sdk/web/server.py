"""Zero-dependency local HTTP API & SSE server powering the THU Learn Studio Web UI."""

from __future__ import annotations

import json
import mimetypes
import queue
import subprocess
import sys
import threading
import uuid
from dataclasses import dataclass, field
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from ..client import LearnAuthError, LearnClient, LearnError
from ..models import SyncEvent, SyncOptions, SyncSummary, YuketangSyncOptions, YuketangSyncSummary
from ..syncer import CourseSyncer
from ..yuketang import YuketangClient, YuketangSyncer

STATIC_DIR = Path(__file__).resolve().parent / "static"


@dataclass
class SyncJob:
    id: str
    status: str = "running"  # running | done | error
    events: list[dict[str, Any]] = field(default_factory=list)
    summary: dict[str, Any] | None = None
    error: str = ""
    subscribers: list[queue.Queue[dict[str, Any] | None]] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)

    def publish(self, event: dict[str, Any]) -> None:
        with self.lock:
            self.events.append(event)
            for q in list(self.subscribers):
                q.put(event)

    def finish(self, summary: SyncSummary | YuketangSyncSummary | None = None, error: str = "") -> None:
        with self.lock:
            self.status = "error" if error else "done"
            self.summary = summary.to_dict() if summary else None
            self.error = error
            done_msg = {
                "kind": "job_finished",
                "status": self.status,
                "summary": self.summary,
                "error": self.error,
            }
            self.events.append(done_msg)
            for q in list(self.subscribers):
                q.put(done_msg)
                q.put(None)


class AppState:
    """Thread-safe shared backend state for the local Web UI."""

    def __init__(self, default_output_dir: str) -> None:
        self.client = LearnClient()
        self.client.load_saved_session()
        self.ykt_client = YuketangClient()
        self.ykt_client.load_saved_session()
        self.default_output_dir = str(Path(default_output_dir).expanduser())
        self.lock = threading.Lock()
        self.jobs: dict[str, SyncJob] = {}

    def start_sync_job(
        self,
        semester_id: str | None,
        course_ids: list[str],
        options: SyncOptions,
    ) -> SyncJob:
        job = SyncJob(id=uuid.uuid4().hex[:12])
        with self.lock:
            self.jobs[job.id] = job

        def _worker() -> None:
            try:
                all_courses = self.client.get_courses(semester_id=semester_id, lang=options.language)
                id_set = set(course_ids)
                selected = [c for c in all_courses if c.id in id_set] if id_set else all_courses
                if not selected:
                    job.finish(error="未选择任何课程。")
                    return
                syncer = CourseSyncer(self.client, yuketang_client=self.ykt_client)

                def _cb(ev: SyncEvent) -> None:
                    job.publish(ev.to_dict())

                summary = syncer.sync_courses(selected, options, on_event=_cb)
                job.finish(summary=summary)
            except Exception as exc:
                job.finish(error=str(exc))

        threading.Thread(target=_worker, daemon=True).start()
        return job

    def start_ykt_sync_job(
        self,
        classroom_ids: list[str],
        options: YuketangSyncOptions,
    ) -> SyncJob:
        job = SyncJob(id=uuid.uuid4().hex[:12])
        with self.lock:
            self.jobs[job.id] = job

        def _worker() -> None:
            try:
                all_courses = self.ykt_client.get_courses()
                id_set = set(classroom_ids)
                selected = [c for c in all_courses if c.classroom_id in id_set] if id_set else all_courses
                if not selected:
                    job.finish(error="未选择任何雨课堂班级。")
                    return
                syncer = YuketangSyncer(self.ykt_client)

                def _cb(ev: SyncEvent) -> None:
                    job.publish(ev.to_dict())

                summary = syncer.sync_classrooms(selected, options, on_event=_cb)
                job.finish(summary=summary)
            except Exception as exc:
                job.finish(error=str(exc))

        threading.Thread(target=_worker, daemon=True).start()
        return job


class LearnWebServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, addr: tuple[str, int], state: AppState) -> None:
        self.state = state
        super().__init__(addr, LearnRequestHandler)


class LearnRequestHandler(BaseHTTPRequestHandler):
    server: LearnWebServer

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        return

    # ------------------------------------------------------------------
    # Response helpers
    # ------------------------------------------------------------------

    def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        return json.loads(raw.decode("utf-8"))

    def _serve_static(self, rel_path: str) -> None:
        if rel_path in ("", "/"):
            rel_path = "index.html"
        rel_path = rel_path.lstrip("/")
        target = (STATIC_DIR / rel_path).resolve()
        if not target.is_relative_to(STATIC_DIR.resolve()) or not target.is_file():
            self._send_json({"ok": False, "error": "Not found"}, status=HTTPStatus.NOT_FOUND)
            return
        data = target.read_bytes()
        ctype, _ = mimetypes.guess_type(str(target))
        if target.suffix == ".js":
            ctype = "application/javascript; charset=utf-8"
        elif target.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif target.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", ctype or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    # ------------------------------------------------------------------
    # HTTP GET routes
    # ------------------------------------------------------------------

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        qs = parse_qs(parsed.query)
        state = self.server.state

        try:
            if path == "/api/health":
                self._send_json({"ok": True, "default_output_dir": state.default_output_dir})
                return

            if path == "/api/session":
                try:
                    info = state.client.verify_session()
                    self._send_json(
                        {
                            "ok": True,
                            "authenticated": True,
                            "session": info,
                            "default_output_dir": state.default_output_dir,
                        }
                    )
                except LearnAuthError as exc:
                    self._send_json(
                        {
                            "ok": True,
                            "authenticated": False,
                            "message": str(exc),
                            "default_output_dir": state.default_output_dir,
                        }
                    )
                return

            if path == "/api/semesters":
                lang = (qs.get("lang") or ["zh"])[0]
                sems = state.client.get_semesters(lang=lang)
                self._send_json({"ok": True, "semesters": [s.to_dict() for s in sems]})
                return

            if path == "/api/courses":
                sem = (qs.get("semester") or [None])[0]
                lang = (qs.get("lang") or ["zh"])[0]
                courses = state.client.get_courses(semester_id=sem, lang=lang)
                self._send_json({"ok": True, "courses": [c.to_dict() for c in courses]})
                return

            if path == "/api/ykt/session":
                try:
                    info = state.ykt_client.verify_session()
                    self._send_json({"ok": True, "authenticated": True, "session": info})
                except LearnAuthError as exc:
                    self._send_json({"ok": True, "authenticated": False, "message": str(exc)})
                return

            if path == "/api/ykt/courses":
                courses = state.ykt_client.get_courses()
                self._send_json({"ok": True, "courses": [c.to_dict() for c in courses]})
                return

            if path.startswith("/api/course/") and path.endswith("/preview"):
                course_id = path.split("/")[3]
                info = state.client.get_course_info(course_id)
                notices = state.client.get_notices(course_id)
                files = state.client.get_files(course_id)
                hws = state.client.get_homeworks(course_id)
                discussions = state.client.get_discussions(course_id)
                self._send_json(
                    {
                        "ok": True,
                        "info": info.to_dict(),
                        "notices": [n.to_dict() for n in notices],
                        "files": [f.to_dict() for f in files],
                        "homeworks": [h.to_dict() for h in hws],
                        "discussions": [d.to_dict() for d in discussions],
                    }
                )
                return

            if path.startswith("/api/sync/") and path.endswith("/events"):
                job_id = path.split("/")[3]
                job = state.jobs.get(job_id)
                if not job:
                    self._send_json({"ok": False, "error": "任务不存在"}, status=HTTPStatus.NOT_FOUND)
                    return
                self._stream_job_sse(job)
                return

            if path.startswith("/api/sync/"):
                job_id = path.split("/")[3]
                job = state.jobs.get(job_id)
                if not job:
                    self._send_json({"ok": False, "error": "任务不存在"}, status=HTTPStatus.NOT_FOUND)
                    return
                self._send_json(
                    {
                        "ok": True,
                        "id": job.id,
                        "status": job.status,
                        "summary": job.summary,
                        "error": job.error,
                        "event_count": len(job.events),
                    }
                )
                return

            if not path.startswith("/api/"):
                self._serve_static(path)
                return

            self._send_json({"ok": False, "error": f"Unknown endpoint: {path}"}, status=HTTPStatus.NOT_FOUND)
        except LearnAuthError as exc:
            self._send_json({"ok": False, "auth_required": True, "error": str(exc)}, status=HTTPStatus.UNAUTHORIZED)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)

    # ------------------------------------------------------------------
    # HTTP POST routes
    # ------------------------------------------------------------------

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        path = parsed.path
        state = self.server.state

        try:
            body = self._read_json()

            if path == "/api/login/cookie":
                info = state.client.login_with_cookie_text(str(body.get("raw") or ""))
                self._send_json({"ok": True, "session": info})
                return

            if path == "/api/login/orca":
                info = state.client.login_from_orca_browser()
                self._send_json({"ok": True, "session": info})
                return

            if path == "/api/login/credentials":
                info = state.client.login_with_credentials(
                    str(body.get("username") or ""),
                    str(body.get("password") or ""),
                )
                self._send_json({"ok": True, "session": info})
                return

            if path == "/api/logout":
                state.client.logout()
                self._send_json({"ok": True})
                return

            if path == "/api/sync":
                opts = SyncOptions(
                    output_dir=str(body.get("output_dir") or state.default_output_dir),
                    include_info=bool(body.get("include_info", True)),
                    include_notices=bool(body.get("include_notices", True)),
                    include_files=bool(body.get("include_files", True)),
                    include_homeworks=bool(body.get("include_homeworks", True)),
                    include_discussions=bool(body.get("include_discussions", True)),
                    include_submitted_files=bool(body.get("include_submitted_files", True)),
                    skip_existing=bool(body.get("skip_existing", True)),
                    max_file_size_mb=int(body.get("max_file_size_mb") or 0),
                    flat_output=bool(body.get("flat_output", False)),
                    language=str(body.get("language") or "zh"),
                    include_yuketang=bool(body.get("include_yuketang", False)),
                    yuketang_download_videos=bool(body.get("yuketang_download_videos", False)),
                    yuketang_keep_slide_images=bool(body.get("yuketang_keep_slide_images", False)),
                )
                job = state.start_sync_job(
                    semester_id=body.get("semester_id"),
                    course_ids=list(body.get("course_ids") or []),
                    options=opts,
                )
                self._send_json({"ok": True, "job_id": job.id})
                return

            if path == "/api/ykt/login/orca":
                info = state.ykt_client.login_from_orca_browser()
                self._send_json({"ok": True, "session": info})
                return

            if path == "/api/ykt/login/cookie":
                info = state.ykt_client.login_with_cookie_text(str(body.get("raw") or ""))
                self._send_json({"ok": True, "session": info})
                return

            if path == "/api/ykt/logout":
                state.ykt_client.logout()
                self._send_json({"ok": True})
                return

            if path == "/api/ykt/sync":
                opts = YuketangSyncOptions(
                    output_dir=str(body.get("output_dir") or state.default_output_dir),
                    download_videos=bool(body.get("download_videos", False)),
                    keep_slide_images=bool(body.get("keep_slide_images", False)),
                    skip_existing=bool(body.get("skip_existing", True)),
                    max_file_size_mb=int(body.get("max_file_size_mb") or 0),
                    flat_output=bool(body.get("flat_output", False)),
                    language=str(body.get("language") or "zh"),
                )
                job = state.start_ykt_sync_job(
                    classroom_ids=list(body.get("classroom_ids") or []),
                    options=opts,
                )
                self._send_json({"ok": True, "job_id": job.id})
                return

            if path == "/api/open-dir":
                target = Path(str(body.get("path") or state.default_output_dir)).expanduser().resolve()
                target.mkdir(parents=True, exist_ok=True)
                if sys.platform == "darwin":
                    subprocess.Popen(["open", str(target)])
                elif sys.platform.startswith("linux"):
                    subprocess.Popen(["xdg-open", str(target)])
                self._send_json({"ok": True, "path": str(target)})
                return

            self._send_json({"ok": False, "error": f"Unknown endpoint: {path}"}, status=HTTPStatus.NOT_FOUND)
        except LearnAuthError as exc:
            self._send_json({"ok": False, "auth_required": True, "error": str(exc)}, status=HTTPStatus.UNAUTHORIZED)
        except LearnError as exc:
            self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.BAD_REQUEST)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, status=HTTPStatus.INTERNAL_SERVER_ERROR)

    def _stream_job_sse(self, job: SyncJob) -> None:
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.end_headers()

        q: queue.Queue[dict[str, Any] | None] = queue.Queue()
        with job.lock:
            backlog = list(job.events)
            finished = job.status in ("done", "error")
            if not finished:
                job.subscribers.append(q)

        try:
            for ev in backlog:
                self._write_sse(ev)
            if finished:
                return
            while True:
                try:
                    ev = q.get(timeout=15.0)
                except queue.Empty:
                    self.wfile.write(b": keepalive\n\n")
                    self.wfile.flush()
                    continue
                if ev is None:
                    break
                self._write_sse(ev)
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            with job.lock:
                if q in job.subscribers:
                    job.subscribers.remove(q)

    def _write_sse(self, payload: dict[str, Any]) -> None:
        data = json.dumps(payload, ensure_ascii=False)
        self.wfile.write(f"data: {data}\n\n".encode("utf-8"))
        self.wfile.flush()


def create_server(
    host: str = "127.0.0.1",
    port: int = 8765,
    default_output_dir: str | None = None,
) -> LearnWebServer:
    out_dir = default_output_dir or str(Path.home() / "Downloads" / "THU-Learn-Archive")
    state = AppState(default_output_dir=out_dir)
    return LearnWebServer((host, port), state)
