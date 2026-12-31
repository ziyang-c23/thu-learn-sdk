"""Unit and integration tests for thu-learn-sdk (zero external dependencies)."""

from __future__ import annotations

import base64
import json
import sys
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from thu_learn_sdk.auth import SessionStore, StoredCookie, extract_cookies_from_text
from thu_learn_sdk.html_utils import (
    decode_content_disposition_filename,
    decode_notice_content_html,
    extract_csrf_token,
    html_to_markdown,
    parse_homework_detail_html,
    sanitize_filename,
)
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
