"""Pure-stdlib HTTP client & SDK for Tsinghua Web Learning (learn.tsinghua.edu.cn)."""

from __future__ import annotations

import html
import http.cookiejar
import json
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

from .auth import SessionStore, StoredCookie, extract_cookies_from_text, load_cookies_from_orca_browser
from .html_utils import (
    LEARN_ORIGIN,
    decode_content_disposition_filename,
    decode_notice_content_html,
    extract_csrf_token,
    html_to_markdown,
    parse_course_info_html,
    parse_homework_detail_html,
)
from .models import (
    Attachment,
    Course,
    CourseFile,
    CourseInfo,
    Discussion,
    FileCategory,
    Homework,
    HomeworkDetail,
    Notice,
    Semester,
)

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class LearnError(RuntimeError):
    """Base error raised by LearnClient."""


class LearnAuthError(LearnError):
    """Raised when the Web Learning session is missing, expired, or rejected."""


class LearnClient:
    """High-level Python SDK client for Tsinghua Web Learning (learn2018)."""

    def __init__(
        self,
        session_store: SessionStore | None = None,
        timeout: float = 30.0,
        max_retries: int = 3,
    ) -> None:
        self.session_store = session_store or SessionStore()
        self.timeout = timeout
        self.max_retries = max_retries
        self.cookie_jar = http.cookiejar.CookieJar()
        self._ssl_ctx = ssl.create_default_context()
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=self._ssl_ctx),
            urllib.request.HTTPCookieProcessor(self.cookie_jar),
        )
        self._csrf: str = ""
        self._user_name: str = ""
        self._student_id: str = ""
        self._language: str = "zh"

    @staticmethod
    def normalize_language(lang: str | None) -> str:
        """Normalize language code to 'en' or 'zh'."""
        if (lang or "").strip().lower().startswith("en"):
            return "en"
        return "zh"

    @property
    def language(self) -> str:
        return self._language

    def set_language(self, lang: str = "zh", remote: bool = True) -> str:
        """Switch SDK & optionally Web Learning server-side display language ('zh' or 'en')."""
        norm = self.normalize_language(lang)
        self._language = norm
        if remote:
            site_lang = "en_US" if norm == "en" else "zh_CN"
            self._raw_request(
                "POST",
                f"{LEARN_ORIGIN}/f/wlxt/common/language?websiteShowLanguage={site_lang}",
                data=b"",
            )
        return norm

    # ------------------------------------------------------------------
    # Authentication & session helpers
    # ------------------------------------------------------------------

    def set_cookies(self, cookies: list[StoredCookie], persist: bool = True) -> None:
        """Load cookies into the client's CookieJar."""
        self.cookie_jar.clear()
        for c in cookies:
            domain = c.domain or "learn.tsinghua.edu.cn"
            cookie = http.cookiejar.Cookie(
                version=0,
                name=c.name,
                value=c.value,
                port=None,
                port_specified=False,
                domain=domain,
                domain_specified=True,
                domain_initial_dot=domain.startswith("."),
                path=c.path or "/",
                path_specified=True,
                secure=True,
                expires=None,
                discard=True,
                comment=None,
                comment_url=None,
                rest={},
            )
            self.cookie_jar.set_cookie(cookie)
        self._csrf = ""
        if persist:
            self.save_session()

    def export_cookies(self) -> list[StoredCookie]:
        out: list[StoredCookie] = []
        for c in self.cookie_jar:
            out.append(StoredCookie(name=c.name, value=c.value or "", domain=c.domain, path=c.path))
        return out

    def save_session(self) -> None:
        self.session_store.save(
            self.export_cookies(),
            meta={"user_name": self._user_name, "student_id": self._student_id},
        )

    def load_saved_session(self) -> bool:
        cookies, meta = self.session_store.load()
        if not cookies:
            return False
        self.set_cookies(cookies, persist=False)
        self._user_name = str(meta.get("user_name") or "")
        self._student_id = str(meta.get("student_id") or "")
        return True

    def login_with_cookie_text(self, raw_text: str) -> dict[str, str]:
        """Authenticate using a Cookie header, Copy-as-cURL command, or JSON cookie dump."""
        cookies = extract_cookies_from_text(raw_text)
        if not cookies:
            raise LearnAuthError("未能从输入中解析出有效 Cookie，请粘贴 Cookie 头或 Copy as cURL 内容。")
        self.set_cookies(cookies, persist=False)
        info = self.verify_session()
        self.save_session()
        return info

    def login_from_orca_browser(self, orca_bin: str | None = None) -> dict[str, str]:
        """Import the active learn.tsinghua.edu.cn session directly from Orca's built-in browser."""
        cookies = load_cookies_from_orca_browser(orca_bin=orca_bin)
        self.set_cookies(cookies, persist=False)
        info = self.verify_session()
        self.save_session()
        return info

    def login_with_credentials(self, username: str, password: str) -> dict[str, str]:
        """Sign in via Tsinghua SSO (id.tsinghua.edu.cn). Falls back cleanly if 2FA/verification is required."""
        if not username.strip() or not password:
            raise LearnAuthError("请输入学号/账号与密码。")
        self.cookie_jar.clear()
        self._csrf = ""

        # Step 1: Enter SSO flow from learn.tsinghua.edu.cn
        sso_url = (
            "https://id.tsinghua.edu.cn/do/off/ui/auth/login/form/"
            "bb5df85216504820be7bba2b0ae1535b/0"
        )
        form_html, final_url = self._raw_request("GET", sso_url)
        if "learn.tsinghua.edu.cn/f/wlxt/index/course/student" in final_url:
            info = self.verify_session()
            self.save_session()
            return info

        action_match = re.search(r'<form[^>]+id=["\']theform["\'][^>]+action=["\']([^"\']+)["\']', form_html, re.I)
        if not action_match:
            action_match = re.search(r'<form[^>]+action=["\']([^"\']+check)["\']', form_html, re.I)
        post_url = (
            urllib.parse.urljoin(final_url, action_match.group(1))
            if action_match
            else "https://id.tsinghua.edu.cn/do/off/ui/auth/login/check"
        )

        # Collect hidden form inputs (e.g. i_user / i_pass / _csrf / singleLogin)
        payload: dict[str, str] = {}
        for m in re.finditer(r"<input[^>]+>", form_html, re.I):
            tag = m.group(0)
            nm = re.search(r'name=["\']([^"\']+)["\']', tag, re.I)
            if not nm:
                continue
            val = re.search(r'value=["\']([^"\']*)["\']', tag, re.I)
            payload[nm.group(1)] = val.group(1) if val else ""
        payload["i_user"] = username.strip()
        payload["i_pass"] = password
        payload["atOnce"] = "true"

        body = urllib.parse.urlencode(payload).encode("utf-8")
        resp_html, after_url = self._raw_request(
            "POST",
            post_url,
            data=body,
            headers={"Content-Type": "application/x-www-form-urlencoded", "Referer": final_url},
        )

        # Detect 2FA / captcha / credential failure
        if any(k in resp_html for k in ("二次认证", "动态口令", "短信验证", "实名认证", "验证码")):
            raise LearnAuthError(
                "账号触发了清华统一身份认证二次校验或验证码。请在浏览器完成登录后使用“粘贴 Cookie / cURL”或“从 Orca 浏览器导入”。"
            )
        if "用户名或密码错误" in resp_html or "密码错误" in resp_html:
            raise LearnAuthError("清华统一身份认证用户名或密码错误。")

        # Follow ticket redirect if present in JS/link
        ticket_match = re.search(r'https://learn\.tsinghua\.edu\.cn/b/j_spring_security_thauth_roaming_entry\?ticket=[^"\'\s<]+', resp_html)
        if ticket_match:
            self._raw_request("GET", ticket_match.group(0))
        elif "learn.tsinghua.edu.cn" not in after_url:
            # Try explicit roaming entry
            self._raw_request("GET", f"{LEARN_ORIGIN}/f/wlxt/index/course/student/")

        info = self.verify_session()
        self.save_session()
        return info

    def logout(self) -> None:
        self.cookie_jar.clear()
        self._csrf = ""
        self._user_name = ""
        self._student_id = ""
        self.session_store.clear()

    def verify_session(self) -> dict[str, str]:
        """Verify that the current session is authenticated and refresh the CSRF token."""
        page_html, final_url = self._raw_request("GET", f"{LEARN_ORIGIN}/f/wlxt/index/course/student/")
        if (
            "id.tsinghua.edu.cn" in final_url
            or "/f/login" in final_url
            or "登录超时" in page_html
            or "您未登录或登录失效" in page_html
        ):
            raise LearnAuthError("网络学堂会话未登录或已超时，请重新登录。")

        csrf = extract_csrf_token(page_html)
        if not csrf:
            raise LearnAuthError("无法获取网络学堂 CSRF 令牌，请确认已完整登录。")
        self._csrf = csrf

        # Parse student name from top nav if visible
        m_name = re.search(r'id=["\']filtericon2["\'][^>]*>\s*([^<\n]+)', page_html)
        if m_name:
            self._user_name = m_name.group(1).strip()

        # Fetch current semester to confirm JSON API access
        cur_sem = self.get_current_semester()
        return {
            "user_name": self._user_name,
            "student_id": self._student_id,
            "csrf": self._csrf,
            "current_semester": cur_sem.id,
            "current_semester_name": cur_sem.name,
        }

    # ------------------------------------------------------------------
    # Low-level HTTP helpers
    # ------------------------------------------------------------------

    def _ensure_csrf(self) -> str:
        if not self._csrf:
            self.verify_session()
        return self._csrf

    def _raw_request(
        self,
        method: str,
        url: str,
        data: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[str, str]:
        req_headers = {"User-Agent": USER_AGENT}
        if headers:
            req_headers.update(headers)
        last_exc: Exception | None = None
        for attempt in range(self.max_retries):
            req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
            try:
                with self._opener.open(req, timeout=self.timeout) as resp:
                    raw = resp.read()
                    charset = resp.headers.get_content_charset() or "utf-8"
                    return raw.decode(charset, errors="replace"), resp.geturl()
            except urllib.error.HTTPError as exc:
                if exc.code in (401, 403):
                    raise LearnAuthError(f"认证失败（HTTP {exc.code}），请重新登录网络学堂。") from exc
                last_exc = exc
                if attempt + 1 < self.max_retries and exc.code >= 500:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise LearnError(f"请求失败 HTTP {exc.code}: {url}") from exc
            except Exception as exc:
                last_exc = exc
                if attempt + 1 < self.max_retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise LearnError(f"网络请求错误: {exc}") from exc
        raise LearnError(f"请求重试失败: {last_exc}")

    def _api_json(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        form: dict[str, Any] | None = None,
    ) -> Any:
        csrf = self._ensure_csrf()
        query = dict(params or {})
        query["_csrf"] = csrf
        sep = "&" if "?" in path else "?"
        url = f"{LEARN_ORIGIN}{path}{sep}{urllib.parse.urlencode(query)}"
        data = urllib.parse.urlencode(form).encode("utf-8") if form is not None else (b"" if method == "POST" else None)
        headers = {"X-Requested-With": "XMLHttpRequest"}
        if method == "POST":
            headers["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
        text, final_url = self._raw_request(method, url, data=data, headers=headers)
        if "id.tsinghua.edu.cn" in final_url or "登录超时" in text or "您未登录" in text:
            raise LearnAuthError("网络学堂登录会话已过期，请重新登录。")
        try:
            return json.loads(text)
        except json.JSONDecodeError as exc:
            raise LearnError(f"接口未返回合法 JSON ({path}): {text[:180]}") from exc

    # ------------------------------------------------------------------
    # High-level Web Learning SDK API
    # ------------------------------------------------------------------

    def get_current_semester(self) -> Semester:
        data = self._api_json("GET", "/b/kc/zhjw_v_code_xnxq/getCurrentAndNextSemester")
        res = data.get("result") or {}
        return Semester(
            id=str(res.get("xnxq") or res.get("id") or ""),
            name=str(res.get("xnxqmc") or ""),
            start_date=str(res.get("kssj") or ""),
            end_date=str(res.get("jssj") or ""),
            is_current=True,
        )

    def get_semesters(self, lang: str | None = None) -> list[Semester]:
        use_lang = self.normalize_language(lang or self._language)
        current = self.get_current_semester()
        raw_ids = self._api_json("GET", "/b/wlxt/kc/v_wlkc_xs_xktjb_coassb/queryxnxq")
        semesters: list[Semester] = []
        if isinstance(raw_ids, list):
            for sid in raw_ids:
                if not sid:
                    continue
                sid_s = str(sid)
                semesters.append(
                    Semester(
                        id=sid_s,
                        name=self._format_semester_name(sid_s, current, lang=use_lang),
                        start_date=current.start_date if sid_s == current.id else "",
                        end_date=current.end_date if sid_s == current.id else "",
                        is_current=(sid_s == current.id),
                    )
                )
        return semesters

    @staticmethod
    def _format_semester_name(semester_id: str, current: Semester, lang: str = "zh") -> str:
        if lang == "en":
            parts = semester_id.split("-")
            if len(parts) == 3:
                term_map_en = {"1": "Fall", "2": "Spring", "3": "Summer"}
                return f"{parts[0]}-{parts[1]} {term_map_en.get(parts[2], f'Term {parts[2]}')}".strip()
            return semester_id
        if semester_id == current.id and current.name:
            return current.name
        parts = semester_id.split("-")
        if len(parts) == 3:
            term_map = {"1": "秋季学期", "2": "春季学期", "3": "夏季学期"}
            return f"{parts[0]}-{parts[1]}{term_map.get(parts[2], '')}"
        return semester_id

    def get_courses(self, semester_id: str | None = None, lang: str | None = None) -> list[Course]:
        use_lang = self.normalize_language(lang or self._language)
        sid = semester_id or self.get_current_semester().id
        data = self._api_json(
            "POST",
            f"/b/wlxt/kc/v_wlkc_xs_xkb_kcb_extend/student/loadCourseBySemesterId/{urllib.parse.quote(sid)}/{use_lang}",
        )
        if data.get("currentUser"):
            self._student_id = str(data["currentUser"])
        courses: list[Course] = []
        for row in data.get("resultList") or []:
            courses.append(
                Course(
                    id=str(row.get("wlkcid") or ""),
                    name=html.unescape(str(row.get("kcm") or row.get("zywkcm") or "")),
                    english_name=html.unescape(str(row.get("ywkcm") or "")),
                    course_number=str(row.get("kch") or ""),
                    course_index=str(row.get("kxhnumber") or row.get("kxh") or ""),
                    teacher_name=html.unescape(str(row.get("jsm") or "")),
                    semester_id=str(row.get("xnxq") or sid),
                    time_location=html.unescape(str(row.get("sjddb") or "")),
                    file_count=int(row.get("xskjs") or row.get("jxkjs") or 0),
                    notice_count=int(row.get("ggzs") or row.get("ggs") or 0),
                    homework_count=int(row.get("zyzs") or row.get("zys") or 0),
                    unsubmitted_homework_count=int(row.get("wjzys") or 0),
                    discussion_count=int(row.get("tlts") or 0),
                )
            )
        return courses

    def get_course_info(self, course_id: str) -> CourseInfo:
        url = f"{LEARN_ORIGIN}/f/wlxt/kc/v_kcxx_jskcxx/student/beforeXskcxx?wlkcid={urllib.parse.quote(course_id)}&sfgk=0"
        page_html, _ = self._raw_request("GET", url)
        sections = parse_course_info_html(course_id, page_html)
        return CourseInfo(
            course_id=course_id,
            name=sections.get("课程名称") or sections.get("Course Name", ""),
            teacher=sections.get("主讲教师") or sections.get("授课教师") or sections.get("Leading Instructor", ""),
            co_teachers=sections.get("合开教师") or sections.get("Co-teaching", ""),
            credits=sections.get("课程学分") or sections.get("Credits", ""),
            hours=sections.get("课程学时") or sections.get("Credit hours", ""),
            open_scope=sections.get("课程开放范围") or sections.get("Open to", ""),
            description_zh=sections.get("课程简介") or sections.get("Description in Chinese", ""),
            description_en=sections.get("英文课程简介") or sections.get("Description in English", ""),
            schedule=sections.get("进度安排") or sections.get("Course Schedule", ""),
            grading=sections.get("考核方式") or sections.get("Assessment Methods", ""),
            textbooks=sections.get("教材及参考书") or sections.get("Textbook and Reference Book", ""),
            office_hour=sections.get("Open Office Hour", ""),
            raw_sections=sections,
        )

    def get_notices(self, course_id: str) -> list[Notice]:
        csrf = self._ensure_csrf()
        ao = json.dumps([{"name": "wlkcid", "value": course_id}])
        data = self._api_json("POST", "/b/wlxt/kcgg/wlkc_ggb/student/pageListXs", form={"aoData": ao})
        rows = (data.get("object") or {}).get("aaData") or []
        notices: list[Notice] = []
        for row in rows:
            ggid = str(row.get("ggid") or "")
            raw_html = decode_notice_content_html(row.get("ggnr"), row.get("ggnrStr"))
            md, imgs = html_to_markdown(raw_html)
            embedded_imgs = [u for u in imgs if "common/downloadFiles" in u or u.startswith("data:")]
            fjmc = str(row.get("fjmc") or "").strip()
            fj_url = ""
            if fjmc and ggid:
                try:
                    detail_url = (
                        f"{LEARN_ORIGIN}/f/wlxt/kcgg/wlkc_ggb/student/beforeViewXs"
                        f"?wlkcid={urllib.parse.quote(course_id)}&id={urllib.parse.quote(ggid)}"
                    )
                    detail_html, _ = self._raw_request("GET", detail_url)
                    m_att = re.search(
                        r'href=["\']([^"\']*?/b/wlxt/kcgg/wlkc_ggb/student/kcggFjxz\?[^"\']*wjid=[^"\'&]+[^"\']*)["\']',
                        detail_html,
                        flags=re.IGNORECASE,
                    )
                    if m_att:
                        import html as _html

                        fj_url = urllib.parse.urljoin(LEARN_ORIGIN, _html.unescape(m_att.group(1)))
                except Exception:
                    fj_url = ""
            notices.append(
                Notice(
                    id=ggid,
                    course_id=course_id,
                    title=html.unescape(str(row.get("bt") or "")),
                    publisher=str(row.get("fbrxm") or row.get("fbr") or ""),
                    publish_time=str(row.get("fbsjStr") or row.get("fbsj") or ""),
                    content_html=raw_html,
                    content_markdown=md,
                    marked_important=str(row.get("sfqd") or "") == "1",
                    has_read=str(row.get("sfyd") or "") == "是",
                    attachment_name=fjmc,
                    attachment_url=fj_url,
                    embedded_image_urls=embedded_imgs,
                )
            )
        return notices

    def get_file_categories(self, course_id: str) -> list[FileCategory]:
        data = self._api_json("GET", "/b/wlxt/kj/wlkc_kjflb/student/pageList", params={"wlkcid": course_id})
        rows = (data.get("object") or {}).get("rows") or []
        return [
            FileCategory(
                id=str(r.get("kjflid") or r.get("id") or ""),
                course_id=course_id,
                title=str(r.get("bt") or "未分类"),
                position=int(r.get("wz") or 0),
            )
            for r in rows
        ]

    def get_files(self, course_id: str, size: int = 500) -> list[CourseFile]:
        csrf = self._ensure_csrf()
        cats = {c.id: c.title for c in self.get_file_categories(course_id)}
        data = self._api_json(
            "GET",
            "/b/wlxt/kj/wlkc_kjxxb/student/kjxxbByWlkcidAndSizeForStudent",
            params={"wlkcid": course_id, "size": size},
        )
        rows = data.get("object") or []
        files: list[CourseFile] = []
        for r in rows:
            wjid = str(r.get("wjid") or "")
            cat_id = str(r.get("kjflid") or "")
            files.append(
                CourseFile(
                    id=str(r.get("kjxxid") or wjid),
                    file_id=wjid,
                    course_id=course_id,
                    title=html.unescape(str(r.get("bt") or "")),
                    file_type=str(r.get("wjlx") or "").lstrip("."),
                    size_bytes=int(r.get("wjdx") or 0),
                    size_text=str(r.get("fileSize") or ""),
                    upload_time=str(r.get("scsj") or ""),
                    category_id=cat_id,
                    category_title=cats.get(cat_id, "课件"),
                    description=str(r.get("ms") or ""),
                    download_url=(
                        f"{LEARN_ORIGIN}/b/wlxt/kj/wlkc_kjxxb/student/downloadFile"
                        f"?sfgk=0&wjid={urllib.parse.quote(wjid)}&_csrf={csrf}"
                    ),
                )
            )
        return files

    def get_homeworks(self, course_id: str, lang: str | None = None) -> list[Homework]:
        use_lang = self.normalize_language(lang or self._language)
        ao = json.dumps([{"name": "wlkcid", "value": course_id}])
        endpoints = [
            ("unsubmitted", "/b/wlxt/kczy/zy/student/zyListWj"),
            ("submitted", "/b/wlxt/kczy/zy/student/zyListYjwg"),
            ("graded", "/b/wlxt/kczy/zy/student/zyListYpg"),
        ]
        seen: set[str] = set()
        items: list[Homework] = []
        for status, ep in endpoints:
            data = self._api_json("POST", ep, form={"aoData": ao})
            for r in (data.get("object") or {}).get("aaData") or []:
                zyid = str(r.get("zyid") or "")
                if not zyid or zyid in seen:
                    continue
                seen.add(zyid)
                items.append(
                    Homework(
                        id=zyid,
                        student_homework_id=str(r.get("xszyid") or ""),
                        course_id=course_id,
                        title=html.unescape(str(r.get("bt") or "")),
                        index=int(r.get("wz") or 0),
                        status=status,
                        start_time=str(r.get("kssjStr") or ""),
                        deadline=str(r.get("jzsjStr") or ""),
                        late_deadline=str(r.get("bjjzsjStr") or ""),
                        submit_time=str(r.get("scsjStr") or ""),
                        submitted_filename=str(r.get("wjmc") or ""),
                        submitted_file_id=str(r.get("zyfjid") or ""),
                        grade=str(r.get("cj")) if r.get("cj") is not None else "",
                        grade_level=str(r.get("djzcj") or ""),
                        grade_time=str(r.get("pysjStr") or ""),
                        grade_comment=str(r.get("pynr") or ""),
                        completion_mode=(
                            ("Individual" if r.get("zywcfs") == 1 else "Group")
                            if use_lang == "en"
                            else ("个人" if r.get("zywcfs") == 1 else "小组")
                        ),
                    )
                )
        items.sort(key=lambda h: (h.index, h.deadline))
        return items

    def get_homework_detail(self, hw: Homework) -> HomeworkDetail:
        view = "viewZy" if hw.status == "unsubmitted" else ("viewCj" if hw.status == "graded" else "viewTj")
        sfgq = "0" if hw.status == "unsubmitted" else "1"
        url = (
            f"{LEARN_ORIGIN}/f/wlxt/kczy/zy/student/{view}"
            f"?wlkcid={urllib.parse.quote(hw.course_id)}&sfgq={sfgq}"
            f"&zyid={urllib.parse.quote(hw.id)}&xszyid={urllib.parse.quote(hw.student_homework_id)}"
        )
        page_html, _ = self._raw_request("GET", url)
        parsed = parse_homework_detail_html(page_html)
        return HomeworkDetail(
            homework=hw,
            description_html=str(parsed["description_html"]),
            description_markdown=str(parsed["description_markdown"]),
            answer_description=str(parsed["answer_description"]),
            attachments=[Attachment(**a) for a in parsed["attachments"]],  # type: ignore[arg-type]
            submitted_attachments=[Attachment(**a) for a in parsed["submitted_attachments"]],  # type: ignore[arg-type]
            answer_attachments=[Attachment(**a) for a in parsed["answer_attachments"]],  # type: ignore[arg-type]
            grade_attachments=[Attachment(**a) for a in parsed["grade_attachments"]],  # type: ignore[arg-type]
            embedded_image_urls=list(parsed["embedded_image_urls"]),  # type: ignore[arg-type]
        )

    def get_discussions(self, course_id: str, size: int = 100) -> list[Discussion]:
        try:
            data = self._api_json(
                "GET",
                "/b/wlxt/bbs/bbs_tltb/student/kctlList",
                params={"wlkcid": course_id, "size": size},
            )
        except LearnError:
            return []
        rows = (data.get("object") or {}).get("resultsList") or []
        out: list[Discussion] = []
        for r in rows:
            out.append(
                Discussion(
                    id=str(r.get("id") or ""),
                    course_id=course_id,
                    title=html.unescape(str(r.get("bt") or "")),
                    author=str(r.get("fbrxm") or r.get("fbr") or ""),
                    publish_time=str(r.get("fbsj") or ""),
                    reply_count=int(r.get("hfcs") or 0),
                    visit_count=int(r.get("llcs") or 0),
                    last_reply_time=str(r.get("zhhfsj") or ""),
                )
            )
        return out

    # ------------------------------------------------------------------
    # Streaming file download with atomic replacement & progress callback
    # ------------------------------------------------------------------

    def download_file(
        self,
        url: str,
        dest_dir: Path,
        preferred_filename: str | None = None,
        progress_cb: Callable[[int, int], None] | None = None,
        expected_size: int = 0,
        max_retries: int = 5,
        avoid_overwrite: bool = False,
        fallback_stem: str = "",
    ) -> tuple[Path, int]:
        """Stream a file to dest_dir with HTTP Range resume, Content-Length verification, and retries.

        Uses Content-Disposition when available. Returns (path, size_bytes).
        """
        dest_dir.mkdir(parents=True, exist_ok=True)
        attempts = max(1, int(max_retries))
        last_exc: Exception | None = None

        from .html_utils import sanitize_filename

        known_tmp: Path | None = (
            dest_dir / f".{sanitize_filename(preferred_filename)}.part"
            if preferred_filename and "." in preferred_filename
            else None
        )

        for attempt in range(1, attempts + 1):
            tmp: Path | None = known_tmp
            try:
                existing_offset = tmp.stat().st_size if (tmp and tmp.exists()) else 0
                req_headers = {"User-Agent": USER_AGENT}
                if existing_offset > 0:
                    req_headers["Range"] = f"bytes={existing_offset}-"
                req = urllib.request.Request(url, headers=req_headers)
                with self._opener.open(req, timeout=max(self.timeout, 120.0)) as resp:
                    status = getattr(resp, "status", 200)
                    ct = (resp.headers.get("Content-Type") or "").lower()
                    cd_name = decode_content_disposition_filename(resp.headers.get("Content-Disposition"))
                    content_length = int(resp.headers.get("Content-Length") or 0)
                    filename = preferred_filename or cd_name or "downloaded_file"
                    # If server returned an HTML login/error page instead of binary when not expecting HTML
                    if "text/html" in ct and not filename.lower().endswith((".html", ".htm")):
                        snippet = resp.read(512).decode("utf-8", errors="replace")
                        if "登录" in snippet or "错误" in snippet:
                            raise LearnAuthError(f"下载被重定向至登录或错误页：{url}")
                        raise LearnError(f"下载地址返回了 HTML 页面而非文件：{url}")

                    # Append extension from Content-Disposition or Content-Type if missing
                    if "." not in filename:
                        if cd_name and "." in cd_name:
                            filename = f"{filename}.{cd_name.rsplit('.', 1)[1]}"
                        elif "image/png" in ct:
                            filename += ".png"
                        elif "image/jpeg" in ct:
                            filename += ".jpg"
                        elif "application/pdf" in ct:
                            filename += ".pdf"

                    safe_name = sanitize_filename(filename)
                    target = dest_dir / safe_name
                    if avoid_overwrite and target.exists():
                        stem = target.stem
                        ext = target.suffix
                        fb = sanitize_filename(fallback_stem, fallback="")
                        if fb and ext and fb.lower().endswith(ext.lower()):
                            fb = fb[: -len(ext)]
                        if fb and fb != stem and not (dest_dir / f"{fb}{ext}").exists():
                            target = dest_dir / f"{fb}{ext}"
                        else:
                            n = 2
                            base = fb or stem
                            while (dest_dir / f"{base}_{n}{ext}").exists():
                                n += 1
                            target = dest_dir / f"{base}_{n}{ext}"
                        safe_name = target.name
                    tmp = target.with_name(f".{target.name}.part")
                    known_tmp = tmp

                    resuming = status == 206 and existing_offset > 0 and tmp.exists() and tmp.stat().st_size == existing_offset
                    if resuming:
                        cr = resp.headers.get("Content-Range") or ""
                        total_from_cr = 0
                        if "/" in cr:
                            tail = cr.rsplit("/", 1)[1].strip()
                            if tail.isdigit():
                                total_from_cr = int(tail)
                        required_size = total_from_cr or (
                            existing_offset + content_length if content_length > 0 else max(0, int(expected_size))
                        )
                        written = existing_offset
                        mode = "ab"
                    else:
                        required_size = content_length if content_length > 0 else max(0, int(expected_size))
                        written = 0
                        mode = "wb"

                    with tmp.open(mode) as fh:
                        while True:
                            chunk = resp.read(262144)
                            if not chunk:
                                break
                            fh.write(chunk)
                            written += len(chunk)
                            if progress_cb:
                                progress_cb(written, required_size)

                    if required_size > 0 and written != required_size:
                        raise LearnError(
                            f"文件下载不完整（已写入 {written} / 预期 {required_size} 字节）：{safe_name}"
                        )
                    tmp.replace(target)
                    return target, written
            except LearnAuthError:
                if tmp and tmp.exists():
                    tmp.unlink(missing_ok=True)
                raise
            except urllib.error.HTTPError as exc:
                if exc.code == 416:
                    if tmp and tmp.exists():
                        tmp.unlink(missing_ok=True)
                    last_exc = exc
                elif 400 <= exc.code < 500:
                    if tmp and tmp.exists():
                        tmp.unlink(missing_ok=True)
                    raise
                else:
                    last_exc = exc
            except Exception as exc:
                last_exc = exc

            if attempt < attempts:
                time.sleep(min(2 * attempt, 8))

        if known_tmp and known_tmp.exists():
            known_tmp.unlink(missing_ok=True)
        assert last_exc is not None
        raise last_exc
