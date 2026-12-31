"""Unit and integration tests for thu-learn-sdk (zero external dependencies)."""

from __future__ import annotations

import base64
import json
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from thu_learn_sdk.auth import SessionStore, StoredCookie, extract_cookies_from_text
from thu_learn_sdk.client import LearnClient, LearnError
from thu_learn_sdk.html_utils import (
    decode_content_disposition_filename,
    decode_notice_content_html,
    extract_csrf_token,
    html_to_markdown,
    parse_course_info_html,
    parse_homework_detail_html,
    sanitize_filename,
)
from thu_learn_sdk.models import Course, CourseFile, CourseInfo, SyncOptions
from thu_learn_sdk.syncer import CourseSyncer
from thu_learn_sdk.web.server import create_server


class TestHtmlAndAuthUtils(unittest.TestCase):
    def test_tomcat_latin1_filename_decoding(self) -> None:
        utf8_name = "《经济学通论》课程大纲 2026 v3.docx"
        garbled = utf8_name.encode("utf-8").decode("latin-1")
        header = f'attachment; filename="{garbled}"'
        self.assertEqual(decode_content_disposition_filename(header), utf8_name)

    def test_rfc5987_filename_decoding(self) -> None:
        header = "attachment; filename*=UTF-8''%E6%9C%9F%E6%9C%AB%E8%A6%81%E6%B1%82.docx"
        self.assertEqual(decode_content_disposition_filename(header), "期末要求.docx")

    def test_sanitize_filename(self) -> None:
        self.assertEqual(sanitize_filename('a/b:c*d?e"f<g>h|i.pdf'), "a_b_c_d_e_f_g_h_i.pdf")
        self.assertEqual(sanitize_filename("   "), "unnamed")

    def test_notice_base64_and_markdown(self) -> None:
        raw_html = (
            '<p>请扫码进群</p>'
            '<p><a href="https://wenjuan.tsinghua.edu.cn/s/7JzqUz/#">问卷</a></p>'
            '<p><img src="https://learn.tsinghua.edu.cn/b/wlxt/common/downloadFiles?wjid=123"></p>'
        )
        b64 = base64.b64encode(raw_html.encode("utf-8")).decode("ascii")
        decoded = decode_notice_content_html(b64, None)
        md, imgs = html_to_markdown(decoded)
        self.assertIn("请扫码进群", md)
        self.assertIn("[问卷](https://wenjuan.tsinghua.edu.cn/s/7JzqUz/#)", md)
        self.assertEqual(len(imgs), 1)
        self.assertIn("wjid=123", imgs[0])

    def test_csrf_extraction(self) -> None:
        self.assertEqual(
            extract_csrf_token('<meta name="_csrf" content="00000000-1111-2222-3333-444455556666">'),
            "00000000-1111-2222-3333-444455556666",
        )
        self.assertEqual(
            extract_csrf_token('<a href="/b/test?_csrf=1234abcd-1111-2222-3333-444455556666">x</a>'),
            "1234abcd-1111-2222-3333-444455556666",
        )

    def test_homework_detail_parsing(self) -> None:
        sample = """
        <div>作业说明</div>
        <div><p>请提交约1500字期末体会。</p></div>
        <div>作业附件</div>
        <div>
          <a href="/f/wlxt/kc/wj_wjb/student/openNewWindow?fileId=1">期末要求.docx</a>
          <a href="/b/wlxt/kczy/zy/student/downloadFile/2026-2027-1/file1?_csrf=abc">下载</a>
        </div>
        <div>本人提交的作业：</div>
        <div>上交作业附件</div>
        <div>
          <a href="/f/wlxt/kc/wj_wjb/student/openNewWindow?fileId=2">我的报告.pdf</a>
          <a href="/b/wlxt/kczy/zy/student/downloadFile/2026-2027-1/file2?_csrf=abc">下载</a>
        </div>
        """
        parsed = parse_homework_detail_html(sample)
        self.assertIn("1500字", parsed["description_markdown"])
        self.assertEqual(len(parsed["attachments"]), 1)
        self.assertEqual(parsed["attachments"][0]["name"], "期末要求.docx")
        self.assertEqual(len(parsed["submitted_attachments"]), 1)
        self.assertEqual(parsed["submitted_attachments"][0]["name"], "我的报告.pdf")

    def test_english_course_info_and_homework_parsing(self) -> None:
        info_html = """
        <table>
          <tr><th>Leading Instructor</th><td>Prof. Demo</td></tr>
          <tr><th>Credits</th><td>3.0</td></tr>
          <tr><th>Credit hours</th><td>48.0</td></tr>
        </table>
        <h4>Description in English</h4>
        <p>Introductory economics course.</p>
        <h4>Course Schedule</h4>
        <p>15 lectures.</p>
        """
        sec = parse_course_info_html("c1", info_html)
        self.assertEqual(sec["Leading Instructor"], "Prof. Demo")
        self.assertEqual(sec["Credits"], "3.0")
        self.assertIn("Introductory economics", sec["Description in English"])

        hw_html = """
        <div class="ttee">Contents and Requirements：</div>
        <!--comment-->
        <div class="left">Description</div>
        <div class="right"><p>Write a 1500-word reflection.</p></div>
        <div class="left">Attach.</div>
        <div>
          <a href="/f/wlxt/kc/wj_wjb/student/openNewWindow?fileId=10">prompt.docx</a>
          <a href="/b/wlxt/kczy/zy/student/downloadFile/2026-2027-1/f10?_csrf=abc">Download</a>
        </div>
        <div class="ttee">My coursework submitted：</div>
        <!--作业附件-->
        <div class="left">Attach.</div>
        <div>
          <a href="/f/wlxt/kc/wj_wjb/student/openNewWindow?fileId=11">submission.pdf</a>
          <a href="/b/wlxt/kczy/zy/student/downloadFile/2026-2027-1/f11?_csrf=abc">Download</a>
        </div>
        """
        parsed = parse_homework_detail_html(hw_html)
        self.assertIn("1500-word reflection", parsed["description_markdown"])
        self.assertNotIn("<!--", parsed["description_markdown"])
        self.assertEqual(len(parsed["attachments"]), 1)
        self.assertEqual(parsed["attachments"][0]["name"], "prompt.docx")
        self.assertEqual(len(parsed["submitted_attachments"]), 1)
        self.assertEqual(parsed["submitted_attachments"][0]["name"], "submission.pdf")

    def test_cookie_extraction_formats(self) -> None:
        # Raw Cookie header
        c1 = extract_cookies_from_text("Cookie: JSESSIONID=abc123; XSRF-TOKEN=xyz987")
        self.assertEqual({c.name: c.value for c in c1}, {"JSESSIONID": "abc123", "XSRF-TOKEN": "xyz987"})

        # Copy as cURL
        curl = "curl 'https://learn.tsinghua.edu.cn/' -H 'cookie: JSESSIONID=foo; foo=bar'"
        c2 = extract_cookies_from_text(curl)
        self.assertEqual({c.name: c.value for c in c2}, {"JSESSIONID": "foo", "foo": "bar"})

        # JSON array
        c3 = extract_cookies_from_text(json.dumps([{"name": "SESSION", "value": "999"}]))
        self.assertEqual(c3[0].name, "SESSION")
        self.assertEqual(c3[0].value, "999")

    def test_session_store_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = SessionStore(Path(tmp) / "session.json")
            store.save([StoredCookie("JSESSIONID", "secret")], meta={"user_name": "测试"})
            cookies, meta = store.load()
            self.assertEqual(len(cookies), 1)
            self.assertEqual(cookies[0].value, "secret")
            self.assertEqual(meta["user_name"], "测试")
            store.clear()
            self.assertEqual(store.load()[0], [])


class TestDownloadAndSyncer(unittest.TestCase):
    def test_download_file_content_length_verification_and_retry(self) -> None:
        payload = b"A" * 2048
        state = {"hits": 0}

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:  # noqa: A002
                return

            def do_GET(self) -> None:
                state["hits"] += 1
                if self.path == "/flaky":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Disposition", 'attachment; filename="lecture.pptx"')
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    if state["hits"] == 1:
                        # Simulate mid-stream server disconnect (truncated body)
                        self.wfile.write(payload[:256])
                    else:
                        self.wfile.write(payload)
                elif self.path == "/always-truncated":
                    self.send_response(200)
                    self.send_header("Content-Type", "application/octet-stream")
                    self.send_header("Content-Disposition", 'attachment; filename="broken.pptx"')
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload[:128])

        srv = HTTPServer(("127.0.0.1", 0), Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            client = LearnClient()
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp)
                # First attempt truncated -> automatic retry succeeds on attempt 2
                saved, size = client.download_file(
                    f"http://127.0.0.1:{port}/flaky",
                    dest_dir=out,
                    max_retries=2,
                )
                self.assertEqual(state["hits"], 2)
                self.assertEqual(saved.name, "lecture.pptx")
                self.assertEqual(size, len(payload))
                self.assertEqual(saved.read_bytes(), payload)

                # Permanently truncated file must fail and leave no corrupt file or .part
                with self.assertRaises(LearnError):
                    client.download_file(
                        f"http://127.0.0.1:{port}/always-truncated",
                        dest_dir=out,
                        max_retries=1,
                    )
                self.assertFalse((out / "broken.pptx").exists())
                self.assertFalse((out / ".broken.pptx.part").exists())
        finally:
            srv.shutdown()
            srv.server_close()

    def test_flat_output_and_portable_manifest_after_move(self) -> None:
        payload = b"hello course file"

        class FakeClient:
            def __init__(self) -> None:
                self.download_calls = 0

            def get_course_info(self, course_id: str) -> CourseInfo:
                return CourseInfo(course_id=course_id, name="测试课程")

            def get_notices(self, course_id: str) -> list:
                return []

            def get_files(self, course_id: str) -> list[CourseFile]:
                return [
                    CourseFile(
                        id="f1",
                        file_id="wjid1",
                        course_id=course_id,
                        title="第一讲",
                        file_type="pdf",
                        size_bytes=len(payload),
                        category_title="电子教案",
                        download_url="https://example.invalid/f1",
                    )
                ]

            def get_homeworks(self, course_id: str) -> list:
                return []

            def get_discussions(self, course_id: str) -> list:
                return []

            def download_file(
                self,
                url: str,
                dest_dir: Path,
                preferred_filename: str | None = None,
                progress_cb: object = None,
                expected_size: int = 0,
            ) -> tuple[Path, int]:
                self.download_calls += 1
                dest_dir.mkdir(parents=True, exist_ok=True)
                target = dest_dir / "第一讲.pdf"
                target.write_bytes(payload)
                return target, len(payload)

        course = Course(id="c1", name="经济学通论", course_number="10510273", course_index="90", semester_id="2026-2027-1")
        with tempfile.TemporaryDirectory() as tmp:
            base1 = Path(tmp) / "dir1"
            base2 = Path(tmp) / "dir2"
            client = FakeClient()
            syncer = CourseSyncer(client)  # type: ignore[arg-type]

            # Sync in flat mode directly under dir1/经济学通论_10510273
            s1 = syncer.sync_courses([course], SyncOptions(output_dir=str(base1), flat_output=True))
            course_dir1 = base1 / "经济学通论_10510273"
            self.assertTrue(course_dir1.is_dir())
            self.assertTrue((course_dir1 / "03_讨论与答疑" / "讨论汇总.md").is_file())
            self.assertEqual(s1.files_downloaded, 1)
            self.assertEqual(s1.files_skipped, 0)

            # Manifest must store portable relative path
            manifest = json.loads((course_dir1 / ".thu_learn_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["downloads"]["file:wjid1"]["path"], "01_课件/电子教案/第一讲.pdf")

            # Move the course folder to dir2 and re-sync -> must skip existing without re-downloading
            base2.mkdir(parents=True, exist_ok=True)
            shutil.move(str(course_dir1), str(base2 / "经济学通论_10510273"))
            s2 = syncer.sync_courses([course], SyncOptions(output_dir=str(base2), flat_output=True))
            self.assertEqual(s2.files_downloaded, 0)
            self.assertEqual(s2.files_skipped, 1)
            self.assertEqual(client.download_calls, 1)

    def test_english_language_sync_layout(self) -> None:
        payload = b"english archive content"

        class FakeEnClient:
            def __init__(self) -> None:
                self.language = "zh"
                self.lang_calls: list[tuple[str, bool]] = []

            def set_language(self, lang: str = "zh", remote: bool = True) -> str:
                self.language = lang
                self.lang_calls.append((lang, remote))
                return lang

            def get_course_info(self, course_id: str) -> CourseInfo:
                return CourseInfo(
                    course_id=course_id,
                    name="A General Introduction to Economics",
                    teacher="Prof. Li",
                    credits="3.0",
                    hours="48.0",
                    description_en="Foundations of economics.",
                )

            def get_notices(self, course_id: str) -> list:
                return []

            def get_files(self, course_id: str) -> list[CourseFile]:
                return [
                    CourseFile(
                        id="f1",
                        file_id="wjid1",
                        course_id=course_id,
                        title="Lecture 1",
                        file_type="pdf",
                        size_bytes=len(payload),
                        category_title="电子教案",
                        download_url="https://example.invalid/f1",
                    )
                ]

            def get_homeworks(self, course_id: str, lang: str = "zh") -> list:
                return []

            def get_discussions(self, course_id: str) -> list:
                return []

            def download_file(
                self,
                url: str,
                dest_dir: Path,
                preferred_filename: str | None = None,
                progress_cb: object = None,
                expected_size: int = 0,
            ) -> tuple[Path, int]:
                dest_dir.mkdir(parents=True, exist_ok=True)
                target = dest_dir / "Lecture_01.pdf"
                target.write_bytes(payload)
                return target, len(payload)

        course = Course(
            id="c1",
            name="经济学通论",
            english_name="A General Introduction to Economics",
            course_number="10510273",
            course_index="90",
            semester_id="2026-2027-1",
            time_location="Auditorium, Week 1-16 Tues. Section 6",
        )
        with tempfile.TemporaryDirectory() as tmp:
            client = FakeEnClient()
            syncer = CourseSyncer(client)  # type: ignore[arg-type]
            summary = syncer.sync_courses(
                [course],
                SyncOptions(output_dir=tmp, flat_output=True, language="en"),
            )
            course_dir = Path(tmp) / "A General Introduction to Economics_10510273"
            self.assertTrue(course_dir.is_dir())
            self.assertTrue((course_dir / "00_Course_Info_and_Notices" / "course_info.md").is_file())
            self.assertTrue((course_dir / "00_Course_Info_and_Notices" / "notices_summary.md").is_file())
            self.assertTrue((course_dir / "01_Courseware" / "Courseware" / "Lecture_01.pdf").is_file())
            self.assertTrue((course_dir / "02_Assignments").is_dir())
            self.assertTrue((course_dir / "03_Discussions" / "discussions.md").is_file())
            self.assertIn("No discussion posts yet", (course_dir / "03_Discussions" / "discussions.md").read_text(encoding="utf-8"))
            readme = (course_dir / "README.md").read_text(encoding="utf-8")
            self.assertIn("# A General Introduction to Economics (10510273-90)", readme)
            self.assertIn("01_Courseware/", readme)
            manifest = json.loads((course_dir / ".thu_learn_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["language"], "en")
            self.assertEqual(manifest["downloads"]["file:wjid1"]["path"], "01_Courseware/Courseware/Lecture_01.pdf")
            # Remote language switched to en during sync, then restored back to zh
            self.assertEqual(client.lang_calls, [("en", True), ("zh", True)])
            self.assertEqual(summary.files_downloaded, 1)


class TestWebServer(unittest.TestCase):
    def test_health_and_static_index(self) -> None:
        server = create_server(host="127.0.0.1", port=0)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=5) as r:
                data = json.loads(r.read().decode("utf-8"))
                self.assertTrue(data["ok"])
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5) as r:
                html = r.read().decode("utf-8")
                self.assertIn("THU Learn Studio", html)
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
