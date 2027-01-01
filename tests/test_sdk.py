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
from thu_learn_sdk.models import (
    Course,
    CourseFile,
    CourseInfo,
    SyncOptions,
    YuketangActivity,
    YuketangCourse,
    YuketangLessonDetail,
    YuketangPresentation,
    YuketangSlide,
    YuketangSyncOptions,
)
from thu_learn_sdk.pdf_utils import jpegs_to_pdf
from thu_learn_sdk.syncer import CourseSyncer
from thu_learn_sdk.web.server import create_server
from thu_learn_sdk.yuketang import YuketangClient, YuketangSyncer, semester_to_ykt_term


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
            self.assertTrue((course_dir1 / "00_课程信息" / "网络学堂_课程信息.md").is_file())
            self.assertTrue((course_dir1 / "04_回放与视频").is_dir())
            self.assertTrue((course_dir1 / "05_讨论与答疑" / "讨论汇总.md").is_file())
            self.assertEqual(s1.files_downloaded, 1)
            self.assertEqual(s1.files_skipped, 0)

            # Manifest must store portable relative path
            manifest = json.loads((course_dir1 / ".thu_learn_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["downloads"]["file:wjid1"]["path"], "02_课件与资料/网络学堂/电子教案/第一讲.pdf")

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
            self.assertTrue((course_dir / "00_Course_Info" / "learn_course_info.md").is_file())
            self.assertTrue((course_dir / "01_Notices" / "learn" / "notices_summary.md").is_file())
            self.assertTrue((course_dir / "02_Courseware" / "learn" / "Courseware" / "Lecture_01.pdf").is_file())
            self.assertTrue((course_dir / "03_Assignments" / "learn").is_dir())
            self.assertTrue((course_dir / "04_Videos_and_Replays").is_dir())
            self.assertTrue((course_dir / "05_Discussions" / "discussions.md").is_file())
            self.assertIn("No discussion posts yet", (course_dir / "05_Discussions" / "discussions.md").read_text(encoding="utf-8"))
            readme = (course_dir / "README.md").read_text(encoding="utf-8")
            self.assertIn("# A General Introduction to Economics (10510273-90)", readme)
            self.assertIn("02_Courseware/", readme)
            manifest = json.loads((course_dir / ".thu_learn_manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["language"], "en")
            self.assertEqual(manifest["downloads"]["file:wjid1"]["path"], "02_Courseware/learn/Courseware/Lecture_01.pdf")
            # Remote language switched to en during sync, then restored back to zh
            self.assertEqual(client.lang_calls, [("en", True), ("zh", True)])
            self.assertEqual(summary.files_downloaded, 1)


class TestYuketangAndPdf(unittest.TestCase):
    @staticmethod
    def _minimal_jpeg_bytes() -> bytes:
        # Minimal valid JPEG header containing SOF0 (width=16, height=9, 3 components) + EOI
        return (
            b"\xff\xd8"
            b"\xff\xc0\x00\x11\x08\x00\x09\x00\x10\x03\x01\x11\x00\x02\x11\x01\x03\x11\x01"
            b"\xff\xd9"
        )

    def test_jpegs_to_pdf_compiler(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            p1 = Path(tmp) / "001.jpg"
            p2 = Path(tmp) / "002.jpg"
            p1.write_bytes(self._minimal_jpeg_bytes())
            p2.write_bytes(self._minimal_jpeg_bytes())
            out_pdf = Path(tmp) / "deck.pdf"
            res = jpegs_to_pdf([p1, p2], out_pdf)
            self.assertEqual(res, out_pdf)
            raw = out_pdf.read_bytes()
            self.assertTrue(raw.startswith(b"%PDF-1.4"))
            self.assertIn(b"/Count 2", raw)
            self.assertIn(b"/DCTDecode", raw)
            self.assertTrue(raw.endswith(b"%%EOF\n"))

    def test_yuketang_classroom_matching(self) -> None:
        self.assertEqual(semester_to_ykt_term("2026-2027-1"), 202601)
        learn_course = Course(
            id="2026-2027-1152225619",
            name="经济学通论",
            english_name="A General Introduction to Economics",
            course_number="10510273",
            course_index="90",
            teacher_name="李稻葵",
            semester_id="2026-2027-1",
        )
        candidates = [
            YuketangCourse(
                classroom_id="1001",
                course_id="c1",
                course_name="机器学习",
                classroom_name="2025秋-机器学习-0",
                teacher_name="龙明盛",
                term=202501,
            ),
            YuketangCourse(
                classroom_id="3204824",
                course_id="1362357",
                course_name="经济学通论",
                classroom_name="2026秋-经济学通论-90",
                teacher_name="李稻葵",
                term=202601,
            ),
        ]
        matched = YuketangClient.match_classroom(learn_course, candidates)
        self.assertIsNotNone(matched)
        assert matched is not None
        self.assertEqual(matched.classroom_id, "3204824")

        # Weiyang Plan umbrella course should resolve to real course name & inferred semester
        wy = YuketangCourse(
            classroom_id="3180782",
            course_id="1379364",
            course_name="2026春季未央计划",
            classroom_name="未央.数据结构与算法",
            teacher_name="韩文弢",
            term=0,
        )
        self.assertEqual(wy.display_name, "数据结构与算法")
        self.assertEqual(wy.semester_id, "2025-2026-2")
        wy_old = YuketangCourse(
            classroom_id="3125450",
            course_id="1374420",
            course_name="2024春未央计划",
            classroom_name="未央·数据与算法(2024春)",
            teacher_name="冯伟",
            term=0,
        )
        self.assertEqual(wy_old.display_name, "数据与算法")
        self.assertEqual(wy_old.semester_id, "2023-2024-2")
        learn_dsa = Course(
            id="2025-2026-2-dsa",
            name="数据结构与算法",
            course_number="30240184",
            teacher_name="韩文弢",
            semester_id="2025-2026-2",
        )
        self.assertEqual(YuketangClient.match_classroom(learn_dsa, [wy]).classroom_id, "3180782")  # type: ignore[union-attr]

    def test_yuketang_syncer_builds_complete_tree_and_pdf(self) -> None:
        jpeg = self._minimal_jpeg_bytes()

        class FakeYktClient:
            def get_activities(self, classroom_id: str, actype: int = -1, uv_id: int = 2598) -> list[YuketangActivity]:
                return [
                    YuketangActivity(
                        id="a1",
                        activity_type=14,
                        courseware_id="L1",
                        title="Lecture 1",
                        create_time_ms=1766387883000,
                        attend_status=True,
                        is_finished=True,
                    )
                ]

            def get_lesson_detail(self, lesson_id: str, classroom_id: str, uv_id: int = 2598) -> YuketangLessonDetail:
                return YuketangLessonDetail(
                    lesson_id=lesson_id,
                    title="Lecture 1",
                    teacher_name="Prof. Demo",
                    presentations=[
                        YuketangPresentation(
                            id="P1",
                            title="Lec1 Slides",
                            slides_count=1,
                            slides=[YuketangSlide(index=1, image_url="https://example.invalid/s1.jpg", slide_id="s1")],
                        )
                    ],
                )

            def get_chapters(self, classroom_id: str, uv_id: int = 2598) -> list:
                return []

            def download_file(self, url: str, dest_dir: Path, filename: str) -> tuple[Path, int]:
                dest_dir.mkdir(parents=True, exist_ok=True)
                p = dest_dir / filename
                p.write_bytes(jpeg)
                return p, len(jpeg)

        yc = YuketangCourse(
            classroom_id="3161026",
            course_id="1363105",
            course_name="机器学习",
            classroom_name="2025秋-机器学习-0",
            teacher_name="Prof. Demo",
            term=202501,
        )
        with tempfile.TemporaryDirectory() as tmp:
            syncer = YuketangSyncer(FakeYktClient())  # type: ignore[arg-type]
            summary = syncer.sync_classrooms(
                [yc],
                YuketangSyncOptions(output_dir=tmp, flat_output=True, language="en"),
            )
            root = Path(tmp) / "机器学习_3161026"
            self.assertEqual(summary.classrooms_synced, 1)
            self.assertEqual(summary.lessons_synced, 1)
            self.assertEqual(summary.pdfs_created, 1)
            self.assertTrue((root / "00_Course_Info" / "yuketang_classroom_info.md").is_file())
            self.assertTrue((root / "00_Course_Info" / "yuketang_activity_log.md").is_file())
            self.assertTrue((root / "01_Notices" / "yuketang" / "notices_summary.md").is_file())
            self.assertTrue((root / "02_Courseware" / "yuketang" / "lecture_slides").is_dir())
            self.assertTrue((root / "02_Courseware" / "yuketang" / "courseware_cards").is_dir())
            self.assertTrue((root / "02_Courseware" / "yuketang" / "online_chapters" / "chapters.md").is_file())
            self.assertTrue((root / "03_Assignments" / "yuketang" / "quizzes_and_exams.md").is_file())
            self.assertTrue((root / "04_Videos_and_Replays" / "yuketang" / "replays_and_videos_index.md").is_file())
            self.assertTrue((root / "05_Discussions").is_dir())
            pdfs = list((root / "02_Courseware" / "yuketang" / "lecture_slides").rglob("*.pdf"))
            self.assertEqual(len(pdfs), 1)
            self.assertTrue(pdfs[0].read_bytes().startswith(b"%PDF-1.4"))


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


class TestVerifyAndCli(unittest.TestCase):
    def test_verify_archive_ok_and_corrupt_detection(self) -> None:
        from thu_learn_sdk.cli import build_parser
        from thu_learn_sdk.layout import ensure_course_skeleton, get_layout
        from thu_learn_sdk.verify import verify_archive

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cdir = root / "测试课程_100001"
            ensure_course_skeleton(cdir, get_layout("zh"))
            (cdir / ".thu_learn_manifest.json").write_text("{}", encoding="utf-8")
            (cdir / "02_课件与资料" / "ok.pdf").write_bytes(b"%PDF-1.4\nhello\n%%EOF\n")
            (cdir / "04_回放与视频" / "ok.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00")
            rep_ok = verify_archive(root)
            self.assertTrue(rep_ok.ok)
            self.assertEqual(rep_ok.courses_checked, 1)
            self.assertEqual(rep_ok.pdfs_checked, 1)
            self.assertEqual(rep_ok.media_checked, 1)

            # Inject a corrupt PDF and leftover .part file
            (cdir / "02_课件与资料" / "broken.pdf").write_bytes(b"NOT_A_PDF")
            (cdir / "04_回放与视频" / ".tmp.mp4.part").write_bytes(b"partial")
            rep_bad = verify_archive(root)
            self.assertFalse(rep_bad.ok)
            self.assertEqual(len(rep_bad.corrupt_pdfs), 1)
            self.assertEqual(len(rep_bad.part_files), 1)

        parser = build_parser()
        ns = parser.parse_args(
            ["sync", "-s", "2025-2026-1", "-s", "2025-2026-2", "--exclude", "深度学习", "--yuketang", "--video-workers", "8"]
        )
        self.assertEqual(ns.semester, ["2025-2026-1", "2025-2026-2"])
        self.assertEqual(ns.exclude, ["深度学习"])
        self.assertEqual(ns.video_workers, 8)
        ns_v = parser.parse_args(["verify", "/tmp/demo", "--json"])
        self.assertEqual(ns_v.command, "verify")
        self.assertTrue(ns_v.json)

    def test_ensure_gitkeep_preserves_empty_and_media_only_dirs(self) -> None:
        from thu_learn_sdk.layout import ensure_course_skeleton, ensure_gitkeep, get_layout

        with tempfile.TemporaryDirectory() as tmp:
            cdir = Path(tmp) / "空课程_123"
            ensure_course_skeleton(cdir, get_layout("zh"))
            (cdir / "02_课件与资料" / "a.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
            (cdir / "04_回放与视频" / "lec1.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42")
            kept = ensure_gitkeep(cdir)
            self.assertEqual(kept, 5)
            self.assertFalse((cdir / "02_课件与资料" / ".gitkeep").exists())
            self.assertTrue((cdir / "04_回放与视频" / ".gitkeep").exists())
            self.assertTrue((cdir / "05_讨论与答疑" / ".gitkeep").exists())
            # Adding a regular file removes stale .gitkeep on next reconciliation
            (cdir / "05_讨论与答疑" / "讨论汇总.md").write_text("# ok\n", encoding="utf-8")
            ensure_gitkeep(cdir)
            self.assertFalse((cdir / "05_讨论与答疑" / ".gitkeep").exists())

    def test_v04_png_pdf_subtitles_and_coursex(self) -> None:
        import struct
        import zlib
        from thu_learn_sdk.coursex import CourseXClient
        from thu_learn_sdk.pdf_utils import images_to_pdf
        from thu_learn_sdk.yuketang import _write_subtitle_transcript

        # 1. Pure-stdlib PNG -> PDF compilation
        def _chunk(ctype: bytes, data: bytes) -> bytes:
            return struct.pack(">I", len(data)) + ctype + data + struct.pack(">I", zlib.crc32(ctype + data) & 0xFFFFFFFF)

        ihdr = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)  # 2x2 RGB
        raw_pixels = b"\x00" + b"\xff\x00\x00\x00\xff\x00" + b"\x00" + b"\x00\x00\xff\xff\xff\x00"
        png = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr) + _chunk(b"IDAT", zlib.compress(raw_pixels)) + _chunk(b"IEND", b"")

        # 1b. Adam7 interlaced 2x2 RGB PNG (passes: (0,0)=1x1, (1,0)=1x1, (0,1)=2x1)
        ihdr_a7 = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 1)
        a7_raw = (
            b"\x00\xff\x00\x00"  # pass 1: (0,0)
            + b"\x00\x00\xff\x00"  # pass 6: (1,0)
            + b"\x00\x00\x00\xff\xff\xff\x00"  # pass 7: (0,1),(1,1)
        )
        png_a7 = b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", ihdr_a7) + _chunk(b"IDAT", zlib.compress(a7_raw)) + _chunk(b"IEND", b"")

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            p_png = root / "slide.png"
            p_png.write_bytes(png)
            p_a7 = root / "slide_a7.png"
            p_a7.write_bytes(png_a7)
            out_pdf = root / "out.pdf"
            compiled = images_to_pdf([p_png, p_a7], out_pdf)
            self.assertIsNotNone(compiled)
            pdf_bytes = out_pdf.read_bytes()
            self.assertTrue(pdf_bytes.startswith(b"%PDF-1.4"))
            self.assertEqual(pdf_bytes.count(b"/FlateDecode"), 2)
            self.assertIn(b"%%EOF", pdf_bytes)

            # 2. Inline subtitle VTT -> Markdown transcript
            vtt = root / "lec1.vtt"
            vtt.write_text("WEBVTT\n\n00:00:01.000 --> 00:00:04.000\n第一句话\n\n00:00:05.000 --> 00:00:08.000\n第二句话\n", encoding="utf-8")
            md = _write_subtitle_transcript(vtt)
            self.assertIsNotNone(md)
            assert md is not None
            self.assertIn("第一句话", md.read_text(encoding="utf-8"))

            # 3. courseX HTML parser
            sample_html = (
                "<html><body><p>星期四 Thursday</p><p>courseX</p><p>课程详情</p>"
                "<p>2025-2026 学年秋季学期</p><p>10421324</p><p>-</p><p>0</p>"
                "<h1>线性代数</h1><p>Linear Algebra</p><h2>张老师</h2>"
                "<ul><li>星期一第1节(全周)六教6A101</li></ul></body></html>"
            )
            cx = CourseXClient.parse_course_page("2025-2026-1123", "https://tsinghua.app/courses/2025-2026-1123", sample_html)
            self.assertIsNotNone(cx)
            assert cx is not None
            self.assertEqual(cx.name_zh, "线性代数")
            self.assertEqual(cx.name_en, "Linear Algebra")
            self.assertEqual(cx.course_number, "10421324")

    def test_anonymized_export_preserves_videos_and_redacts_pii(self) -> None:
        from thu_learn_sdk.export import export_anonymized_archive
        from thu_learn_sdk.layout import ensure_course_skeleton, get_layout

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = root / "lessons"
            cdir = src / "线性代数_10421324"
            ensure_course_skeleton(cdir, get_layout("zh"))
            # Courseware & lecture video (must be preserved by default!)
            (cdir / "02_课件与资料" / "lec1.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
            (cdir / "04_回放与视频" / "lec1.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42video")
            # Homework prompt (keep), my_submission & feedback (must be excluded)
            hw_dir = cdir / "03_作业与测验" / "网络学堂" / "01_HW1"
            (hw_dir / "题目附件").mkdir(parents=True)
            (hw_dir / "题目附件" / "hw1.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
            (hw_dir / "我的提交").mkdir(parents=True)
            (hw_dir / "我的提交" / "2023019999_张三_hw1.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
            (hw_dir / "答案与批改").mkdir(parents=True)
            (hw_dir / "答案与批改" / "graded.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
            (hw_dir / "作业详情.md").write_text(
                "# HW1\n\n| 项目 | 内容 |\n|---|---|\n| 状态 | 已批改 |\n| 提交时间 | 2026-03-01 12:00 |\n| 成绩 / 等级 | 98 |\n\n"
                "## 作业说明\n请完成第 1 章习题，学号 2023019999 邮箱 zhangs23@mails.tsinghua.edu.cn 姓名 张三 课号 10421324。\n\n"
                "## 我的提交\n见附件\n\n## 教师评语\n做得很好\n",
                encoding="utf-8",
            )
            (cdir / ".thu_learn_manifest.json").write_text('{"downloads":{}}', encoding="utf-8")

            dst = root / "lessons_public"
            rep = export_anonymized_archive(src, dst, redact_terms=["张三"])
            out_c = dst / "线性代数_10421324"

            # Courseware, prompts, AND lecture video are preserved intact
            self.assertTrue((out_c / "02_课件与资料" / "lec1.pdf").exists())
            self.assertTrue((out_c / "04_回放与视频" / "lec1.mp4").exists())
            self.assertTrue((out_c / "03_作业与测验" / "网络学堂" / "01_HW1" / "题目附件" / "hw1.pdf").exists())
            # Personal submission, grading, and sync manifest are stripped
            self.assertFalse((out_c / "03_作业与测验" / "网络学堂" / "01_HW1" / "我的提交").exists())
            self.assertFalse((out_c / "03_作业与测验" / "网络学堂" / "01_HW1" / "答案与批改").exists())
            self.assertFalse((out_c / ".thu_learn_manifest.json").exists())
            self.assertEqual(rep.personal_dirs_skipped, 2)

            hw_md = (out_c / "03_作业与测验" / "网络学堂" / "01_HW1" / "作业详情.md").read_text(encoding="utf-8")
            self.assertIn("10421324", hw_md)  # 8-digit course code preserved
            self.assertNotIn("2023019999", hw_md)
            self.assertNotIn("zhangs23@mails.tsinghua.edu.cn", hw_md)
            self.assertNotIn("张三", hw_md)
            self.assertNotIn("98", hw_md)
            self.assertNotIn("做得很好", hw_md)


if __name__ == "__main__":
    unittest.main()
