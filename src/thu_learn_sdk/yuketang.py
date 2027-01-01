"""Tsinghua Rain Classroom (荷塘雨课堂 / pro.yuketang.cn) client & incremental archival syncer."""

from __future__ import annotations

import http.cookiejar
import json
import re
import shutil
import ssl
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from .auth import (
    DEFAULT_YKT_SESSION_PATH,
    SessionStore,
    StoredCookie,
    extract_cookies_from_text,
    load_cookies_from_orca_browser,
)
from .client import USER_AGENT, LearnAuthError, LearnError
from .html_utils import sanitize_filename
from .layout import CourseLayout, ensure_course_skeleton, ensure_gitkeep, get_layout
from .models import (
    Course,
    SyncEvent,
    YuketangActivity,
    YuketangChapterLeaf,
    YuketangCourse,
    YuketangLessonDetail,
    YuketangPresentation,
    YuketangReplayStream,
    YuketangSlide,
    YuketangSyncOptions,
    YuketangSyncSummary,
)
from .pdf_utils import images_to_pdf as jpegs_to_pdf

YUKETANG_ORIGIN = "https://pro.yuketang.cn"
EventCallback = Callable[[SyncEvent], None]

_SUB_TIME_RE = re.compile(r"^(\d{1,2}:\d{2}(?::\d{2})?)(?:[.,]\d+)?\s*-->\s*\d{1,2}:\d{2}")
_SUB_TAG_RE = re.compile(r"<[^>]+>")


def _write_subtitle_transcript(sub_path: Path) -> Path | None:
    """Convert a downloaded .vtt/.srt subtitle into a clean timestamped Markdown transcript."""
    raw = sub_path.read_text(encoding="utf-8-sig", errors="replace").replace("\r\n", "\n")
    lines = raw.split("\n")
    cues: list[tuple[str, str]] = []
    i = 0
    while i < len(lines):
        m = _SUB_TIME_RE.match(lines[i].strip())
        if not m:
            i += 1
            continue
        ts = m.group(1)
        i += 1
        buf: list[str] = []
        while i < len(lines) and lines[i].strip():
            txt = _SUB_TAG_RE.sub("", lines[i]).strip()
            if txt:
                buf.append(txt)
            i += 1
        merged = " ".join(buf).strip()
        if merged and (not cues or cues[-1][1] != merged):
            cues.append((ts, merged))
    if not cues:
        return None
    out = sub_path.with_name(f"{sub_path.stem}_讲稿.md")
    md = [f"# {sub_path.stem} — 课堂文字讲稿", "", f"> 来源字幕：`{sub_path.name}` · 共 {len(cues)} 条", ""]
    md.extend(f"- `{ts}` {txt}" for ts, txt in cues)
    md.append("")
    out.write_text("\n".join(md), encoding="utf-8")
    return out


def _fmt_ts_ms(ms: int | float | None) -> str:
    if not ms:
        return "—"
    try:
        return datetime.fromtimestamp(float(ms) / 1000.0).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return "—"


def _fmt_date_ms(ms: int | float | None) -> str:
    if not ms:
        return ""
    try:
        return datetime.fromtimestamp(float(ms) / 1000.0).strftime("%Y-%m-%d")
    except Exception:
        return ""


def _fmt_duration_ms(ms: int | float | None) -> str:
    if not ms or ms <= 0:
        return "—"
    sec = int(ms // 1000)
    h, rem = divmod(sec, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}h {m:02d}m {s:02d}s"
    return f"{m}m {s:02d}s"


def _activity_type_label(act_type: int, is_en: bool) -> str:
    if is_en:
        return {
            2: "Courseware",
            5: "Quiz/Survey",
            9: "Notice",
            14: "Lecture",
            15: "Online Module",
            17: "Video",
            19: "Assignment",
        }.get(act_type, f"Type-{act_type}")
    return {
        2: "课后课件",
        5: "试卷/问卷",
        9: "公告",
        14: "课堂",
        15: "线上学习",
        17: "视频",
        19: "作业",
    }.get(act_type, f"类型-{act_type}")


def semester_to_ykt_term(semester_id: str) -> int:
    """Convert Web Learning semester_id (e.g. '2026-2027-1') to Rain Classroom term (202601)."""
    parts = (semester_id or "").split("-")
    if len(parts) == 3 and parts[0].isdigit() and parts[2].isdigit():
        return int(parts[0]) * 100 + int(parts[2])
    return 0


class YuketangClient:
    """Zero-dependency HTTP SDK client for Tsinghua Rain Classroom (pro.yuketang.cn)."""

    def __init__(
        self,
        session_store: SessionStore | None = None,
        origin: str = YUKETANG_ORIGIN,
        timeout: float = 30.0,
        max_retries: int = 3,
    ) -> None:
        self.origin = origin.rstrip("/")
        self.session_store = session_store or SessionStore(DEFAULT_YKT_SESSION_PATH)
        self.timeout = timeout
        self.max_retries = max_retries
        self.cookie_jar = http.cookiejar.CookieJar()
        self._ssl_ctx = ssl.create_default_context()
        self._opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=self._ssl_ctx),
            urllib.request.HTTPCookieProcessor(self.cookie_jar),
        )
        self._user_name: str = ""
        self._school_number: str = ""
        self._user_id: str = ""

    # ------------------------------------------------------------------
    # Authentication & session persistence
    # ------------------------------------------------------------------

    def set_cookies(self, cookies: list[StoredCookie], persist: bool = True) -> None:
        self.cookie_jar.clear()
        default_domain = urllib.parse.urlparse(self.origin).hostname or "pro.yuketang.cn"
        for c in cookies:
            domain = c.domain or default_domain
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
        if persist:
            self.save_session()

    def export_cookies(self) -> list[StoredCookie]:
        return [
            StoredCookie(name=c.name, value=c.value or "", domain=c.domain, path=c.path)
            for c in self.cookie_jar
        ]

    def _csrf_token(self) -> str:
        for c in self.cookie_jar:
            if c.name == "csrftoken" and c.value:
                return c.value
        return ""

    def save_session(self) -> None:
        self.session_store.save(
            self.export_cookies(),
            meta={
                "user_name": self._user_name,
                "school_number": self._school_number,
                "user_id": self._user_id,
            },
        )

    def load_saved_session(self) -> bool:
        cookies, meta = self.session_store.load()
        if not cookies:
            return False
        self.set_cookies(cookies, persist=False)
        self._user_name = str(meta.get("user_name") or "")
        self._school_number = str(meta.get("school_number") or "")
        self._user_id = str(meta.get("user_id") or "")
        return True

    def login_with_cookie_text(self, raw_text: str) -> dict[str, str]:
        cookies = extract_cookies_from_text(raw_text)
        if not cookies:
            raise LearnAuthError("未能从输入中解析出有效雨课堂 Cookie，请粘贴 Cookie 头或 Copy as cURL 内容。")
        host = urllib.parse.urlparse(self.origin).hostname or "pro.yuketang.cn"
        for c in cookies:
            if c.domain == "learn.tsinghua.edu.cn":
                c.domain = host
        self.set_cookies(cookies, persist=False)
        info = self.verify_session()
        self.save_session()
        return info

    def login_from_orca_browser(self, orca_bin: str | None = None) -> dict[str, str]:
        host = urllib.parse.urlparse(self.origin).hostname or "pro.yuketang.cn"
        cookies = load_cookies_from_orca_browser(
            orca_bin=orca_bin,
            url_substring=host,
            domain_filter="yuketang.cn",
        )
        self.set_cookies(cookies, persist=False)
        info = self.verify_session()
        self.save_session()
        return info

    def logout(self) -> None:
        self.cookie_jar.clear()
        self._user_name = ""
        self._school_number = ""
        self._user_id = ""
        self.session_store.clear()

    def verify_session(self) -> dict[str, str]:
        data = self._api_json("GET", "/v2/api/web/userinfo")
        if data.get("errcode") != 0 or not data.get("data"):
            raise LearnAuthError("荷塘雨课堂会话未登录或已过期，请先登录 pro.yuketang.cn。")
        first = data["data"][0] if isinstance(data["data"], list) else data["data"]
        if not isinstance(first, dict) or not first.get("user_id"):
            raise LearnAuthError("荷塘雨课堂用户信息异常，请重新登录。")
        self._user_id = str(first.get("user_id") or "")
        self._user_name = str(first.get("name") or "")
        self._school_number = str(first.get("school_number") or "")
        return {
            "user_id": self._user_id,
            "user_name": self._user_name,
            "school_number": self._school_number,
        }

    # ------------------------------------------------------------------
    # Low-level HTTP helpers
    # ------------------------------------------------------------------

    def _api_json(
        self,
        method: str,
        path: str,
        params: dict[str, Any] | None = None,
        uv_id: int | str = 2598,
        classroom_id: str | int | None = None,
    ) -> dict[str, Any]:
        url = f"{self.origin}{path}"
        if params:
            sep = "&" if "?" in url else "?"
            url = f"{url}{sep}{urllib.parse.urlencode(params)}"

        headers = {
            "User-Agent": USER_AGENT,
            "X-CSRFToken": self._csrf_token(),
            "xtbz": "ykt",
            "university-id": str(uv_id or 2598),
            "Referer": f"{self.origin}/v2/web/index",
        }
        if classroom_id:
            headers["classroom-id"] = str(classroom_id)
            headers["Referer"] = f"{self.origin}/v2/web/studentLog/{classroom_id}"

        last_exc: Exception | None = None
        for attempt in range(self.max_retries):
            req = urllib.request.Request(url, headers=headers, method=method)
            try:
                with self._opener.open(req, timeout=self.timeout) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                    parsed = json.loads(raw)
                    if isinstance(parsed, dict) and parsed.get("errcode") in (401, 40001):
                        raise LearnAuthError("荷塘雨课堂登录态已失效，请重新登录。")
                    return parsed if isinstance(parsed, dict) else {"data": parsed}
            except LearnAuthError:
                raise
            except urllib.error.HTTPError as exc:
                if exc.code == 401:
                    raise LearnAuthError("荷塘雨课堂认证失败（HTTP 401），请重新登录。") from exc
                last_exc = exc
                if attempt + 1 < self.max_retries and exc.code >= 500:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise LearnError(f"雨课堂接口请求失败 HTTP {exc.code}: {path}") from exc
            except Exception as exc:
                last_exc = exc
                if attempt + 1 < self.max_retries:
                    time.sleep(0.5 * (attempt + 1))
                    continue
                raise LearnError(f"雨课堂网络请求错误: {exc}") from exc
        raise LearnError(f"雨课堂请求重试失败: {last_exc}")

    def download_file(
        self,
        url: str,
        dest_dir: Path,
        filename: str,
        progress_cb: Callable[[int, int], None] | None = None,
        expected_size: int = 0,
        max_retries: int = 5,
    ) -> tuple[Path, int]:
        """Stream a Rain Classroom media/slide file to dest_dir with HTTP Range resume, Content-Length verification, and retries."""
        dest_dir.mkdir(parents=True, exist_ok=True)
        safe_name = sanitize_filename(filename)
        target = dest_dir / safe_name
        tmp = target.with_name(f".{target.name}.part")
        attempts = max(1, int(max_retries))
        last_exc: Exception | None = None

        for attempt in range(1, attempts + 1):
            try:
                existing_offset = tmp.stat().st_size if tmp.exists() else 0
                req_headers = {"User-Agent": USER_AGENT, "Referer": f"{self.origin}/"}
                if existing_offset > 0:
                    req_headers["Range"] = f"bytes={existing_offset}-"
                req = urllib.request.Request(url, headers=req_headers)
                with self._opener.open(req, timeout=max(self.timeout, 120.0)) as resp:
                    status = getattr(resp, "status", 200)
                    content_length = int(resp.headers.get("Content-Length") or 0)
                    resuming = status == 206 and existing_offset > 0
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
                            f"雨课堂文件下载不完整（已写入 {written} / 预期 {required_size} 字节）：{safe_name}"
                        )
                    tmp.replace(target)
                    return target, written
            except urllib.error.HTTPError as exc:
                if exc.code == 416:
                    # Stale partial file exceeds remote range; reset and retry from 0
                    tmp.unlink(missing_ok=True)
                    last_exc = exc
                elif 400 <= exc.code < 500:
                    tmp.unlink(missing_ok=True)
                    raise LearnError(f"下载失败 HTTP {exc.code}: {safe_name}") from exc
                else:
                    last_exc = exc
            except Exception as exc:
                last_exc = exc
            if attempt < attempts:
                time.sleep(min(2 * attempt, 8))

        assert last_exc is not None
        raise last_exc

    # ------------------------------------------------------------------
    # High-level Rain Classroom APIs
    # ------------------------------------------------------------------

    def get_courses(self) -> list[YuketangCourse]:
        data = self._api_json("GET", "/v2/api/web/courses/list", params={"identity": 2})
        rows = (data.get("data") or {}).get("list") or []
        out: list[YuketangCourse] = []
        for item in rows:
            course_obj = item.get("course") or {}
            teacher_obj = item.get("teacher") or {}
            uv_id = int(item.get("uv_id") or course_obj.get("university_id") or 2598)
            out.append(
                YuketangCourse(
                    classroom_id=str(item.get("classroom_id") or ""),
                    course_id=str(course_obj.get("id") or ""),
                    course_name=str(course_obj.get("name") or item.get("name") or ""),
                    classroom_name=str(item.get("name") or ""),
                    teacher_name=str(teacher_obj.get("name") or ""),
                    term=int(item.get("term") or 0),
                    university_id=uv_id,
                    student_count=int(item.get("students_count") or 0),
                )
            )
        return out

    def get_activities(
        self,
        classroom_id: str,
        actype: int = -1,
        uv_id: int = 2598,
        page_size: int = 50,
    ) -> list[YuketangActivity]:
        """Fetch all learning log activities for a classroom with automatic pagination."""
        activities: list[YuketangActivity] = []
        seen: set[str] = set()
        page = 0
        prev_id: int | str | None = None

        while page < 100:
            params: dict[str, Any] = {
                "actype": actype,
                "page": page,
                "offset": page_size,
                "sort": -1,
            }
            if prev_id is not None and page > 0:
                params["prev_id"] = prev_id
            data = self._api_json(
                "GET",
                f"/v2/api/web/logs/learn/{urllib.parse.quote(str(classroom_id))}",
                params=params,
                uv_id=uv_id,
                classroom_id=classroom_id,
            )
            payload = data.get("data") or {}
            rows = payload.get("activities") or []
            if not rows:
                break
            added = 0
            for r in rows:
                aid = str(r.get("id") or "")
                cw_id = str(r.get("courseware_id") or "")
                key = f"{r.get('type')}:{aid or cw_id}"
                if key in seen:
                    continue
                seen.add(key)
                added += 1
                activities.append(
                    YuketangActivity(
                        id=aid,
                        activity_type=int(r.get("type") or 0),
                        courseware_id=cw_id,
                        title=str(r.get("title") or ""),
                        create_time_ms=int(r.get("create_time") or 0),
                        score="" if r.get("score") is None else str(r.get("score")),
                        total_score="" if r.get("total_score") is None else str(r.get("total_score")),
                        problem_count=int(r.get("problem_count") or 0),
                        deadline_ms=int(r.get("deadline") or 0),
                        attend_status=bool(r.get("attend_status")),
                        is_finished=bool(r.get("is_finished")),
                        attachments=list(r.get("attachments") or []),
                        raw=r,
                    )
                )
            next_prev = payload.get("prev_id")
            if len(rows) < page_size or added == 0 or (next_prev is not None and next_prev == prev_id):
                break
            prev_id = next_prev
            page += 1

        return activities

    def get_lesson_detail(
        self,
        lesson_id: str,
        classroom_id: str,
        uv_id: int = 2598,
    ) -> YuketangLessonDetail:
        """Fetch lecture summary, all presentation slide lists, and replay video/audio streams."""
        summary_res = self._api_json(
            "GET",
            "/api/v3/lesson-summary/student",
            params={"lesson_id": lesson_id},
            uv_id=uv_id,
            classroom_id=classroom_id,
        )
        sdata = summary_res.get("data") or {}
        lesson_obj = sdata.get("lesson") or {}
        teacher_obj = sdata.get("teacher") or {}

        presentations: list[YuketangPresentation] = []
        for p in sdata.get("presentations") or []:
            pid = str(p.get("id") or "")
            ptitle = str(p.get("title") or lesson_obj.get("title") or pid)
            slides: list[YuketangSlide] = []
            if pid:
                try:
                    ppt_res = self._api_json(
                        "GET",
                        "/api/v3/classroom-report/student/ppt",
                        params={"lesson_id": lesson_id, "presentationId": pid},
                        uv_id=uv_id,
                        classroom_id=classroom_id,
                    )
                    for idx, sl in enumerate((ppt_res.get("data") or {}).get("slideList") or [], 1):
                        url = str(sl.get("cover") or "").strip()
                        if not url:
                            continue
                        slides.append(
                            YuketangSlide(
                                index=int(sl.get("index") or idx),
                                image_url=url,
                                slide_id=str(sl.get("id") or ""),
                                duration_ms=int(sl.get("duration") or 0),
                                has_problem=bool(sl.get("hasProblem")),
                                problem=sl.get("problem") if isinstance(sl.get("problem"), dict) else None,
                            )
                        )
                except LearnError:
                    pass
            presentations.append(
                YuketangPresentation(
                    id=pid,
                    title=ptitle,
                    slides_count=int(p.get("slidesCount") or len(slides)),
                    total_slides_count=int(p.get("totalSlidesCount") or len(slides)),
                    slides=slides,
                )
            )

        replays: list[YuketangReplayStream] = []
        duration_ms = 0
        try:
            rep_res = self._api_json(
                "GET",
                "/api/v3/classroom-report/replay",
                params={"lesson_id": lesson_id, "canFakeLive": 1},
                uv_id=uv_id,
                classroom_id=classroom_id,
            )
            rdata = rep_res.get("data") or {}
            duration_ms = int(rdata.get("lessonDuration") or 0)
            for item in (rdata.get("live") or []) + (rdata.get("record") or []):
                if not isinstance(item, dict):
                    continue
                rurl = str(item.get("url") or "").strip()
                if not rurl:
                    continue
                replays.append(
                    YuketangReplayStream(
                        id=str(item.get("id") or ""),
                        url=rurl,
                        duration_ms=int(item.get("duration") or 0),
                        subtitle_url=str(item.get("subtitlePath") or "").strip(),
                        source=str(item.get("source") or ""),
                    )
                )
        except LearnError:
            pass

        return YuketangLessonDetail(
            lesson_id=str(lesson_id),
            title=str(lesson_obj.get("title") or ""),
            start_time_ms=int(lesson_obj.get("startTime") or 0),
            end_time_ms=int(lesson_obj.get("endTime") or 0),
            duration_ms=duration_ms,
            teacher_name=str(teacher_obj.get("name") or ""),
            presentations=presentations,
            replays=replays,
            memo_content=str(sdata.get("memoContent") or ""),
        )

    def get_card_slides(
        self,
        courseware_id: str,
        classroom_id: str,
        uv_id: int = 2598,
    ) -> tuple[str, list[YuketangSlide]]:
        """Fetch post-class courseware card slide covers."""
        res = self._api_json(
            "GET",
            f"/v2/api/web/cards/detlist/{urllib.parse.quote(str(courseware_id))}",
            params={"classroom_id": classroom_id},
            uv_id=uv_id,
            classroom_id=classroom_id,
        )
        cdata = res.get("data") or {}
        title = str(cdata.get("Title") or courseware_id)
        slides: list[YuketangSlide] = []
        for idx, sl in enumerate(cdata.get("Slides") or [], 1):
            cover = str(sl.get("Cover") or "").strip()
            if not cover:
                continue
            slides.append(
                YuketangSlide(
                    index=int(sl.get("PageIndex") or idx),
                    image_url=cover,
                    slide_id=str(sl.get("SlideID") or ""),
                )
            )
        return title, slides

    def get_chapters(self, classroom_id: str, uv_id: int = 2598) -> list[YuketangChapterLeaf]:
        """Fetch MOOC / online chapter tree for a classroom."""
        try:
            res = self._api_json(
                "GET",
                "/mooc-api/v1/lms/learn/course/chapter",
                params={"cid": classroom_id, "sign": "", "term": "latest", "uv_id": uv_id},
                uv_id=uv_id,
                classroom_id=classroom_id,
            )
        except LearnError:
            return []
        chapters = (res.get("data") or {}).get("course_chapter") or []
        leaves: list[YuketangChapterLeaf] = []
        for ch in chapters:
            ch_name = str(ch.get("name") or "")
            for sec in ch.get("section_leaf_list") or []:
                if "leaf_list" in sec and isinstance(sec["leaf_list"], list):
                    sec_name = str(sec.get("name") or "")
                    for lf in sec["leaf_list"]:
                        leaves.append(
                            YuketangChapterLeaf(
                                chapter_name=ch_name,
                                section_name=sec_name,
                                leaf_id=str(lf.get("id") or ""),
                                name=str(lf.get("name") or ""),
                                leaf_type=int(lf.get("leaf_type") or 0),
                                is_locked=bool(lf.get("is_locked")),
                            )
                        )
                elif sec.get("id"):
                    leaves.append(
                        YuketangChapterLeaf(
                            chapter_name=ch_name,
                            section_name="",
                            leaf_id=str(sec.get("id") or ""),
                            name=str(sec.get("name") or ""),
                            leaf_type=int(sec.get("leaf_type") or 0),
                            is_locked=bool(sec.get("is_locked")),
                        )
                    )
        return leaves

    def get_video_play_url(self, classroom_id: str, leaf_id: str, uv_id: int = 2598) -> str:
        """Resolve an online MOOC video leaf to its highest-quality MP4 download URL."""
        leaf_res = self._api_json(
            "GET",
            f"/mooc-api/v1/lms/learn/leaf_info/{urllib.parse.quote(str(classroom_id))}/{urllib.parse.quote(str(leaf_id))}/",
            params={"sign": "", "term": "latest", "uv_id": uv_id},
            uv_id=uv_id,
            classroom_id=classroom_id,
        )
        ccid = (
            ((leaf_res.get("data") or {}).get("content_info") or {})
            .get("media", {})
            .get("ccid")
        )
        if not ccid:
            return ""
        host = urllib.parse.urlparse(self.origin).hostname or "pro.yuketang.cn"
        play_res = self._api_json(
            "GET",
            "/api/open/audiovideo/playurl",
            params={
                "video_id": ccid,
                "provider": "cc",
                "file_type": 1,
                "is_single": 0,
                "domain": host,
            },
            uv_id=uv_id,
            classroom_id=classroom_id,
        )
        sources = ((play_res.get("data") or {}).get("playurl") or {}).get("sources") or {}
        for key in ("quality20", "quality10", "hd", "sd"):
            urls = sources.get(key)
            if isinstance(urls, list) and urls:
                return str(urls[0])
        for urls in sources.values():
            if isinstance(urls, list) and urls:
                return str(urls[0])
        return ""

    @staticmethod
    def match_classroom(learn_course: Course, classrooms: list[YuketangCourse]) -> YuketangCourse | None:
        """Find the best-matching Rain Classroom classroom for a Web Learning Course."""
        if not classrooms:
            return None
        target_name = (learn_course.name or "").strip().lower()
        target_sem = (learn_course.semester_id or "").strip()
        target_term = semester_to_ykt_term(target_sem)
        target_idx = (learn_course.course_index or "").strip()
        target_teacher = (learn_course.teacher_name or "").strip()

        scored: list[tuple[int, YuketangCourse]] = []
        for yc in classrooms:
            y_dname = (yc.display_name or "").strip().lower()
            y_cname = (yc.course_name or "").strip().lower()
            y_bname = (yc.classroom_name or "").strip().lower()
            score = 0
            if target_name and (y_dname == target_name or y_cname == target_name):
                score += 100
            elif target_name and (target_name in y_dname or target_name in y_cname or target_name in y_bname):
                score += 60
            else:
                continue

            yc_sem = yc.semester_id
            if (target_term and yc.term == target_term) or (target_sem and yc_sem == target_sem):
                score += 50
            elif (target_term and yc.term and yc.term != target_term) or (target_sem and yc_sem and yc_sem != target_sem):
                score -= 30

            if target_idx and (y_bname.endswith(f"-{target_idx}") or f"-{target_idx}-" in y_bname):
                score += 20
            if target_teacher and yc.teacher_name and target_teacher in yc.teacher_name:
                score += 15
            scored.append((score, yc))

        if not scored:
            return None
        scored.sort(key=lambda x: x[0], reverse=True)
        return scored[0][1] if scored[0][0] >= 80 else None


# ------------------------------------------------------------------
# Rain Classroom archival syncer (unified 00-05 functional layout)
# ------------------------------------------------------------------


class YuketangSyncer:
    """Download and organize Rain Classroom content into the unified 00-05 course directory tree."""

    MANIFEST_NAME = ".yuketang_manifest.json"

    def __init__(self, client: YuketangClient, slide_workers: int = 8) -> None:
        self.client = client
        self.slide_workers = max(1, int(slide_workers))

    def sync_classrooms(
        self,
        classrooms: list[YuketangCourse],
        options: YuketangSyncOptions,
        on_event: EventCallback | None = None,
    ) -> YuketangSyncSummary:
        emit = on_event or (lambda _ev: None)
        layout = get_layout(options.language)
        is_en = layout.lang == "en"
        base_out = Path(options.output_dir).expanduser().resolve()
        base_out.mkdir(parents=True, exist_ok=True)
        summary = YuketangSyncSummary(output_dir=str(base_out))

        emit(
            SyncEvent(
                kind="start",
                message=(
                    f"Starting Rain Classroom sync for {len(classrooms)} classroom(s) to {base_out}"
                    if is_en
                    else f"开始同步 {len(classrooms)} 个雨课堂班级至 {base_out}"
                ),
                progress=0.0,
            )
        )

        total = max(len(classrooms), 1)
        for idx, yc in enumerate(classrooms):
            prog_base = idx / total
            prog_span = 1.0 / total
            tag = sanitize_filename(f"{yc.display_name}_{yc.classroom_id}")
            if options.flat_output:
                target_dir = base_out / tag
            else:
                sem = sanitize_filename(yc.semester_id or layout.unassigned_semester)
                target_dir = base_out / sem / tag
            try:
                self.sync_classroom_to_dir(
                    classroom=yc,
                    target_dir=target_dir,
                    options=options,
                    summary=summary,
                    emit=emit,
                    prog_base=prog_base,
                    prog_span=prog_span,
                    write_readme=True,
                )
                summary.classrooms_synced += 1
                summary.course_dirs.append(str(target_dir))
            except Exception as exc:
                msg = (
                    f"[Rain Classroom: {yc.course_name}] Sync failed: {exc}"
                    if is_en
                    else f"[雨课堂: {yc.course_name}] 同步失败: {exc}"
                )
                summary.errors.append(msg)
                emit(SyncEvent(kind="error", course_id=yc.classroom_id, course_name=yc.course_name, message=msg))

        emit(
            SyncEvent(
                kind="done",
                message=(
                    (
                        f"Rain Classroom sync complete: {summary.classrooms_synced}/{len(classrooms)} classroom(s), "
                        f"{summary.lessons_synced} lecture(s), {summary.pdfs_created} PDF(s), "
                        f"{summary.videos_downloaded} video(s)."
                    )
                    if is_en
                    else (
                        f"雨课堂同步完成：{summary.classrooms_synced}/{len(classrooms)} 个班级，"
                        f"{summary.lessons_synced} 节课堂、生成 {summary.pdfs_created} 份课件 PDF、"
                        f"下载 {summary.videos_downloaded} 份视频。"
                    )
                ),
                progress=1.0,
            )
        )
        return summary

    def sync_classroom_to_dir(
        self,
        classroom: YuketangCourse,
        target_dir: Path,
        options: YuketangSyncOptions,
        summary: YuketangSyncSummary | None = None,
        emit: EventCallback | None = None,
        prog_base: float = 0.0,
        prog_span: float = 1.0,
        write_readme: bool = True,
    ) -> YuketangSyncSummary:
        """Archive Rain Classroom content directly into the unified 00-05 course directory tree."""
        emit_fn = emit or (lambda _ev: None)
        sum_obj = summary or YuketangSyncSummary(output_dir=str(target_dir))
        layout = get_layout(options.language)
        is_en = layout.lang == "en"

        ensure_course_skeleton(target_dir, layout)
        manifest = self._load_manifest(target_dir)
        dl_records = manifest.setdefault("downloads", {})

        # Unified functional destinations with clean source subfolder (雨课堂/ or yuketang/)
        info_dir = target_dir / layout.dir_info
        notices_dir = target_dir / layout.dir_notices / layout.src_ykt
        cw_root = target_dir / layout.dir_courseware / layout.src_ykt
        lecture_slides_dir = cw_root / layout.dir_ykt_lecture_slides
        cards_dir = cw_root / layout.dir_ykt_cards
        chapters_dir = cw_root / layout.dir_ykt_chapters
        assign_dir = target_dir / layout.dir_assignments / layout.src_ykt
        videos_root = target_dir / layout.dir_videos / layout.src_ykt
        lecture_replays_dir = videos_root / layout.dir_lecture_replays
        mooc_videos_dir = videos_root / layout.dir_mooc_videos

        for d in (
            info_dir,
            notices_dir,
            lecture_slides_dir,
            cards_dir,
            chapters_dir,
            assign_dir,
            lecture_replays_dir,
            mooc_videos_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)

        emit_fn(
            SyncEvent(
                kind="step",
                course_id=classroom.classroom_id,
                course_name=classroom.display_name,
                message=(
                    f"Fetching Rain Classroom activity log for {classroom.display_name} ({classroom.classroom_id})..."
                    if is_en
                    else f"拉取雨课堂学习日志：{classroom.display_name}（{classroom.classroom_id}）..."
                ),
                progress=prog_base + prog_span * 0.05,
            )
        )

        activities = self.client.get_activities(classroom.classroom_id, actype=-1, uv_id=classroom.university_id)
        self._write_classroom_info_and_log(classroom, activities, info_dir, layout)

        lessons = [a for a in activities if a.activity_type == 14]
        cards = [a for a in activities if a.activity_type == 2]
        notices = [a for a in activities if a.activity_type == 9]
        quizzes = [a for a in activities if a.activity_type in (5, 19)]

        all_replay_rows: list[str] = []
        all_problem_sections: list[str] = []

        # 1. Live & recorded lectures -> 02_课件与资料/雨课堂/课堂课件/ + 04_回放与视频/雨课堂/课堂回放/
        if options.include_lessons and lessons:
            prefetched_details: dict[int, YuketangLessonDetail] = {}
            pre_downloaded_keys: set[str] = set()
            video_workers = max(1, int(getattr(options, "video_workers", 1) or 1))
            if options.download_videos and video_workers > 1 and len(lessons) > 1:
                max_bytes = options.max_file_size_mb * 1024 * 1024 if options.max_file_size_mb > 0 else 0
                pending_vids: list[tuple[str, str, str]] = []
                for l_idx, act in enumerate(lessons, 1):
                    date_str = _fmt_date_ms(act.create_time_ms)
                    folder_name = sanitize_filename(
                        f"{l_idx:02d}_{date_str}_{act.title}" if date_str else f"{l_idx:02d}_{act.title}",
                        fallback=f"lesson_{l_idx:02d}",
                    )
                    try:
                        det = self.client.get_lesson_detail(
                            act.courseware_id, classroom.classroom_id, uv_id=classroom.university_id
                        )
                        prefetched_details[l_idx] = det
                    except Exception:
                        continue
                    for r_idx, rep in enumerate(det.replays, 1):
                        ext = ".mp3" if ".mp3" in rep.url.lower() else ".mp4"
                        vid_name = sanitize_filename(
                            f"{folder_name}_part{r_idx}{ext}" if len(det.replays) > 1 else f"{folder_name}{ext}"
                        )
                        rkey = f"lesson_replay:{det.lesson_id}:{rep.id or r_idx}"
                        existing = dl_records.get(rkey)
                        if options.skip_existing and existing:
                            p = self._resolve_path(target_dir, str(existing.get("path", "")))
                            if p.exists() and p.stat().st_size > 0:
                                continue
                        pending_vids.append((rkey, vid_name, rep.url))

                if pending_vids:
                    man_lock = threading.Lock()

                    def _dl_replay(item: tuple[str, str, str]) -> None:
                        rkey, vid_name, rurl = item
                        try:
                            saved, size_w = self.client.download_file(rurl, dest_dir=lecture_replays_dir, filename=vid_name)
                            if max_bytes and size_w > max_bytes:
                                saved.unlink(missing_ok=True)
                                with man_lock:
                                    sum_obj.videos_skipped += 1
                                return
                            with man_lock:
                                dl_records[rkey] = {"path": self._to_rel_path(target_dir, saved), "size": size_w}
                                pre_downloaded_keys.add(rkey)
                                sum_obj.videos_downloaded += 1
                                sum_obj.bytes_downloaded += size_w
                                self._save_manifest(target_dir, manifest)
                            emit_fn(
                                SyncEvent(
                                    kind="file_done",
                                    course_id=classroom.classroom_id,
                                    course_name=classroom.display_name,
                                    item=saved.name,
                                    message=(
                                        f"Downloaded Rain Classroom replay: {saved.name}"
                                        if is_en
                                        else f"已下载雨课堂回放：{saved.name}"
                                    ),
                                    bytes_done=size_w,
                                    bytes_total=size_w,
                                )
                            )
                        except Exception as exc:
                            with man_lock:
                                sum_obj.errors.append(
                                    f"[{classroom.display_name}] Replay download failed ({vid_name}): {exc}"
                                )

                    with ThreadPoolExecutor(max_workers=min(video_workers, len(pending_vids))) as pool:
                        list(pool.map(_dl_replay, pending_vids))

            for l_idx, act in enumerate(lessons, 1):
                date_str = _fmt_date_ms(act.create_time_ms)
                folder_name = sanitize_filename(
                    f"{l_idx:02d}_{date_str}_{act.title}" if date_str else f"{l_idx:02d}_{act.title}",
                    fallback=f"lesson_{l_idx:02d}",
                )
                ldir = lecture_slides_dir / folder_name
                ldir.mkdir(parents=True, exist_ok=True)
                emit_fn(
                    SyncEvent(
                        kind="step",
                        course_id=classroom.classroom_id,
                        course_name=classroom.course_name,
                        item=act.title,
                        message=(
                            f"Syncing Rain Classroom lecture ({l_idx}/{len(lessons)}): {act.title}"
                            if is_en
                            else f"同步雨课堂课堂 ({l_idx}/{len(lessons)})：{act.title}"
                        ),
                        progress=prog_base + prog_span * (0.10 + 0.55 * (l_idx - 1) / max(len(lessons), 1)),
                    )
                )
                try:
                    detail = prefetched_details.get(l_idx) or self.client.get_lesson_detail(
                        act.courseware_id, classroom.classroom_id, uv_id=classroom.university_id
                    )
                    rep_rows, prob_lines = self._archive_lesson(
                        classroom=classroom,
                        act=act,
                        detail=detail,
                        folder_name=folder_name,
                        root_dir=target_dir,
                        slide_dir=ldir,
                        replay_dir=lecture_replays_dir,
                        dl_records=dl_records,
                        options=options,
                        layout=layout,
                        summary=sum_obj,
                        emit=emit_fn,
                        pre_downloaded_keys=pre_downloaded_keys,
                    )
                    all_replay_rows.extend(rep_rows)
                    if prob_lines:
                        all_problem_sections.append(f"## {folder_name}\n\n" + "\n".join(prob_lines) + "\n")
                    sum_obj.lessons_synced += 1
                    self._save_manifest(target_dir, manifest)
                except Exception as exc:
                    msg = (
                        f"[Rain Classroom: {classroom.course_name}] Lecture failed ({act.title}): {exc}"
                        if is_en
                        else f"[雨课堂: {classroom.course_name}] 课堂同步失败 ({act.title}): {exc}"
                    )
                    sum_obj.errors.append(msg)
                    emit_fn(SyncEvent(kind="warn", course_id=classroom.classroom_id, course_name=classroom.course_name, message=msg))

        # 2. Courseware slide decks -> 02_课件与资料/雨课堂/课后课件/
        if options.include_cards and cards:
            for c_idx, act in enumerate(cards, 1):
                try:
                    title, slides = self.client.get_card_slides(
                        act.courseware_id, classroom.classroom_id, uv_id=classroom.university_id
                    )
                    card_dir = cards_dir / sanitize_filename(f"{c_idx:02d}_{title or act.title}", fallback=f"card_{c_idx:02d}")
                    card_dir.mkdir(parents=True, exist_ok=True)
                    pdf_key = f"card_pdf:{act.courseware_id}"
                    self._download_slides_and_build_pdf(
                        key=pdf_key,
                        pdf_name=f"{sanitize_filename(title or act.title, fallback='courseware')}.pdf",
                        slides=slides,
                        root_dir=target_dir,
                        dest_dir=card_dir,
                        dl_records=dl_records,
                        options=options,
                        layout=layout,
                        summary=sum_obj,
                        emit=emit_fn,
                        classroom=classroom,
                    )
                    sum_obj.cards_synced += 1
                except Exception as exc:
                    msg = (
                        f"[Rain Classroom: {classroom.course_name}] Courseware card failed ({act.title}): {exc}"
                        if is_en
                        else f"[雨课堂: {classroom.course_name}] 课后课件同步失败 ({act.title}): {exc}"
                    )
                    sum_obj.errors.append(msg)
                    emit_fn(SyncEvent(kind="warn", course_id=classroom.classroom_id, course_name=classroom.course_name, message=msg))

        # 3. Online MOOC chapters -> 02_课件与资料/雨课堂/线上章节/ + videos -> 04_回放与视频/雨课堂/慕课视频/
        chapters: list[YuketangChapterLeaf] = []
        if options.include_chapters:
            chapters = self.client.get_chapters(classroom.classroom_id, uv_id=classroom.university_id)
            mooc_rows = self._save_chapters(
                classroom, chapters, target_dir, chapters_dir, mooc_videos_dir, dl_records, options, layout, sum_obj, emit_fn
            )
            all_replay_rows.extend(mooc_rows)
            sum_obj.chapters_saved += len(chapters)

        # 4. Write unified replay & video index -> 04_回放与视频/雨课堂/回放与视频索引.md
        self._write_replays_index(classroom, all_replay_rows, videos_root, layout)

        # 5. Notices -> 01_公告/雨课堂/ ; Quizzes & in-class problems -> 03_作业与测验/雨课堂/
        if options.include_notices_quizzes:
            self._save_notices(classroom, notices, notices_dir, layout)
            self._save_quizzes_and_problems(classroom, quizzes, all_problem_sections, assign_dir, layout)
            sum_obj.notices_saved += len(notices)
            sum_obj.quizzes_saved += len(quizzes)

        # 6. Standalone README (when not embedded inside Web Learning sync) & manifest
        if write_readme:
            self._write_standalone_readme(classroom, lessons, cards, chapters, notices, quizzes, target_dir, layout)
        manifest["last_synced_at"] = datetime.now().isoformat(timespec="seconds")
        manifest["language"] = layout.lang
        manifest["layout_version"] = 2
        manifest["classroom"] = classroom.to_dict()
        self._save_manifest(target_dir, manifest)
        ensure_gitkeep(target_dir)
        return sum_obj

    # ------------------------------------------------------------------
    # Internal writers
    # ------------------------------------------------------------------

    def _archive_lesson(
        self,
        classroom: YuketangCourse,
        act: YuketangActivity,
        detail: YuketangLessonDetail,
        folder_name: str,
        root_dir: Path,
        slide_dir: Path,
        replay_dir: Path,
        dl_records: dict[str, Any],
        options: YuketangSyncOptions,
        layout: CourseLayout,
        summary: YuketangSyncSummary,
        emit: EventCallback,
        pre_downloaded_keys: set[str] | None = None,
    ) -> tuple[list[str], list[str]]:
        is_en = layout.lang == "en"
        pdf_links: list[tuple[str, str]] = []
        problem_notes: list[str] = []

        for p_idx, pres in enumerate(detail.presentations, 1):
            base_name = sanitize_filename(pres.title or detail.title or f"presentation_{p_idx}", fallback=f"slides_{p_idx}")
            pdf_name = f"{p_idx:02d}_{base_name}.pdf" if len(detail.presentations) > 1 else f"{base_name}.pdf"
            pdf_path = self._download_slides_and_build_pdf(
                key=f"lesson_pdf:{detail.lesson_id}:{pres.id}",
                pdf_name=pdf_name,
                slides=pres.slides,
                root_dir=root_dir,
                dest_dir=slide_dir,
                dl_records=dl_records,
                options=options,
                layout=layout,
                summary=summary,
                emit=emit,
                classroom=classroom,
            )
            if pdf_path:
                pdf_links.append((pdf_path.name, urllib.parse.quote(pdf_path.name, safe="/")))
            for sl in pres.slides:
                if sl.has_problem and sl.problem:
                    body = sl.problem.get("Body") or sl.problem.get("body") or ""
                    if body:
                        problem_notes.append(f"- Slide {sl.index}: {body}")

        replay_links: list[str] = []
        replay_table_rows: list[str] = []
        max_bytes = options.max_file_size_mb * 1024 * 1024 if options.max_file_size_mb > 0 else 0
        for r_idx, rep in enumerate(detail.replays, 1):
            ext = ".mp3" if ".mp3" in rep.url.lower() else ".mp4"
            vid_name = sanitize_filename(
                f"{folder_name}_part{r_idx}{ext}" if len(detail.replays) > 1 else f"{folder_name}{ext}"
            )
            rkey = f"lesson_replay:{detail.lesson_id}:{rep.id or r_idx}"
            dur = _fmt_duration_ms(rep.duration_ms)
            if options.download_videos:
                existing = dl_records.get(rkey)
                if (options.skip_existing or (pre_downloaded_keys and rkey in pre_downloaded_keys)) and existing:
                    p = self._resolve_path(root_dir, str(existing.get("path", "")))
                    if p.exists() and p.stat().st_size > 0:
                        existing["path"] = self._to_rel_path(root_dir, p)
                        if not (pre_downloaded_keys and rkey in pre_downloaded_keys):
                            summary.videos_skipped += 1
                        rel_vid = f"{layout.dir_lecture_replays}/{p.name}"
                        rel_vid_href = urllib.parse.quote(rel_vid, safe="/")
                        replay_links.append(f"- {p.name} ({dur}) → `{layout.dir_videos}/{layout.src_ykt}/{rel_vid}`")
                        replay_table_rows.append(
                            f"| {detail.title or act.title} | {'Lecture Replay' if is_en else '课堂回放'} | {dur} | [{p.name}]({rel_vid_href}) |"
                        )
                        continue
                try:
                    saved, size_w = self.client.download_file(rep.url, dest_dir=replay_dir, filename=vid_name)
                    if max_bytes and size_w > max_bytes:
                        saved.unlink(missing_ok=True)
                        summary.videos_skipped += 1
                        replay_table_rows.append(
                            f"| {detail.title or act.title} | {'Lecture Replay' if is_en else '课堂回放'} | {dur} | {'Skipped (> size cap)' if is_en else '超限跳过'} |"
                        )
                    else:
                        dl_records[rkey] = {"path": self._to_rel_path(root_dir, saved), "size": size_w}
                        summary.videos_downloaded += 1
                        summary.bytes_downloaded += size_w
                        rel_vid = f"{layout.dir_lecture_replays}/{saved.name}"
                        rel_vid_href = urllib.parse.quote(rel_vid, safe="/")
                        replay_links.append(
                            f"- {saved.name} ({dur}, {size_w / 1024 / 1024:.1f} MB) → `{layout.dir_videos}/{layout.src_ykt}/{rel_vid}`"
                        )
                        replay_table_rows.append(
                            f"| {detail.title or act.title} | {'Lecture Replay' if is_en else '课堂回放'} | {dur} | [{saved.name}]({rel_vid_href}) |"
                        )
                        emit(
                            SyncEvent(
                                kind="file_done",
                                course_id=classroom.classroom_id,
                                course_name=classroom.course_name,
                                item=saved.name,
                                message=(
                                    f"Downloaded Rain Classroom replay: {saved.name}"
                                    if is_en
                                    else f"已下载雨课堂回放：{saved.name}"
                                ),
                                bytes_done=size_w,
                                bytes_total=size_w,
                            )
                        )
                except Exception as exc:
                    summary.errors.append(f"[{classroom.course_name}] Replay download failed ({vid_name}): {exc}")
            else:
                hint = (
                    "Not downloaded (use `--videos` / `--ykt-videos`)"
                    if is_en
                    else "未下载（加 `--videos` 或 `--ykt-videos` 下载）"
                )
                replay_links.append(f"- Stream #{r_idx} ({dur}, `{rep.source or 'live'}`) — {hint}")
                replay_table_rows.append(
                    f"| {detail.title or act.title} | {'Lecture Replay' if is_en else '课堂回放'} | {dur} | {hint} |"
                )

            if rep.subtitle_url:
                sub_key = f"lesson_sub:{detail.lesson_id}:{rep.id or r_idx}"
                if not (options.skip_existing and sub_key in dl_records):
                    try:
                        sub_ext = ".vtt" if ".vtt" in rep.subtitle_url.lower() else ".srt"
                        sub_path, sub_sz = self.client.download_file(
                            rep.subtitle_url, dest_dir=replay_dir, filename=f"{folder_name}_sub{r_idx}{sub_ext}"
                        )
                        dl_records[sub_key] = {"path": self._to_rel_path(root_dir, sub_path), "size": sub_sz}
                        summary.bytes_downloaded += sub_sz
                        try:
                            _write_subtitle_transcript(sub_path)
                        except Exception:
                            pass
                    except Exception:
                        pass

        if is_en:
            lines = [
                f"# {detail.title or act.title}",
                "",
                "| Field | Value |",
                "|---|---|",
                f"| Lesson ID | `{detail.lesson_id}` |",
                f"| Instructor | {detail.teacher_name or classroom.teacher_name or '—'} |",
                f"| Start Time | {_fmt_ts_ms(detail.start_time_ms or act.create_time_ms)} |",
                f"| End Time | {_fmt_ts_ms(detail.end_time_ms)} |",
                f"| Duration | {_fmt_duration_ms(detail.duration_ms)} |",
                f"| Attended | {'Yes' if act.attend_status else 'No'} |",
                f"| Slide Decks | {len(detail.presentations)} |",
                f"| Replay Streams | {len(detail.replays)} |",
                "",
            ]
            if pdf_links:
                lines.extend(["## Lecture Slides (PDF)", ""])
                for name, rel in pdf_links:
                    lines.append(f"- [{name}]({rel})")
                lines.append("")
            if replay_links:
                lines.extend(["## Lecture Replays", "", *replay_links, ""])
            if problem_notes:
                lines.extend(["## In-Class Problems", "", *problem_notes, ""])
            if detail.memo_content:
                lines.extend(["## Notes", "", detail.memo_content, ""])
        else:
            lines = [
                f"# {detail.title or act.title}",
                "",
                "| 项目 | 内容 |",
                "|---|---|",
                f"| 课堂 ID | `{detail.lesson_id}` |",
                f"| 授课教师 | {detail.teacher_name or classroom.teacher_name or '—'} |",
                f"| 开始时间 | {_fmt_ts_ms(detail.start_time_ms or act.create_time_ms)} |",
                f"| 结束时间 | {_fmt_ts_ms(detail.end_time_ms)} |",
                f"| 课堂时长 | {_fmt_duration_ms(detail.duration_ms)} |",
                f"| 签到状态 | {'已签到' if act.attend_status else '未签到'} |",
                f"| 课件份数 | {len(detail.presentations)} |",
                f"| 回放流数 | {len(detail.replays)} |",
                "",
            ]
            if pdf_links:
                lines.extend(["## 课堂课件（PDF）", ""])
                for name, rel in pdf_links:
                    lines.append(f"- [{name}]({rel})")
                lines.append("")
            if replay_links:
                lines.extend(["## 课堂回放", "", *replay_links, ""])
            if problem_notes:
                lines.extend(["## 课堂习题", "", *problem_notes, ""])
            if detail.memo_content:
                lines.extend(["## 课堂备注", "", detail.memo_content, ""])

        (slide_dir / layout.file_ykt_lesson_detail).write_text("\n".join(lines), encoding="utf-8")
        return replay_table_rows, problem_notes

    def _download_slides_and_build_pdf(
        self,
        key: str,
        pdf_name: str,
        slides: list[YuketangSlide],
        root_dir: Path,
        dest_dir: Path,
        dl_records: dict[str, Any],
        options: YuketangSyncOptions,
        layout: CourseLayout,
        summary: YuketangSyncSummary,
        emit: EventCallback,
        classroom: YuketangCourse,
    ) -> Path | None:
        if not slides:
            return None
        is_en = layout.lang == "en"
        existing = dl_records.get(key)
        if options.skip_existing and existing:
            old_pdf = self._resolve_path(root_dir, str(existing.get("path", "")))
            if old_pdf.exists() and old_pdf.stat().st_size > 0 and int(existing.get("slide_count") or 0) == len(slides):
                existing["path"] = self._to_rel_path(root_dir, old_pdf)
                return old_pdf

        slides_dir = (
            (dest_dir / layout.dir_slides_images)
            if options.keep_slide_images
            else Path(tempfile.mkdtemp(prefix="ykt_slides_"))
        )
        ordered = sorted(slides, key=lambda s: s.index)
        try:
            slides_dir.mkdir(parents=True, exist_ok=True)

            def _fetch_one(pair: tuple[int, YuketangSlide]) -> tuple[int, Path, int]:
                i, sl = pair
                ext = ".png" if ".png" in sl.image_url.lower().split("?")[0] else ".jpg"
                img_path, sz = self.client.download_file(sl.image_url, dest_dir=slides_dir, filename=f"{i:03d}{ext}")
                return i, img_path, sz

            workers = min(self.slide_workers, len(ordered))
            if workers > 1:
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    results = list(pool.map(_fetch_one, enumerate(ordered, 1)))
            else:
                results = [_fetch_one(pair) for pair in enumerate(ordered, 1)]

            results.sort(key=lambda x: x[0])
            downloaded_imgs: list[Path] = []
            for _, img_path, sz in results:
                downloaded_imgs.append(img_path)
                summary.slides_downloaded += 1
                summary.bytes_downloaded += sz

            pdf_target = dest_dir / sanitize_filename(pdf_name, fallback="slides.pdf")
            compiled = jpegs_to_pdf(downloaded_imgs, pdf_target)
            if compiled:
                dl_records[key] = {
                    "path": self._to_rel_path(root_dir, compiled),
                    "size": compiled.stat().st_size,
                    "slide_count": len(slides),
                }
                summary.pdfs_created += 1
                emit(
                    SyncEvent(
                        kind="file_done",
                        course_id=classroom.classroom_id,
                        course_name=classroom.course_name,
                        item=compiled.name,
                        message=(
                            f"Compiled Rain Classroom PDF ({len(downloaded_imgs)} slides): {compiled.name}"
                            if is_en
                            else f"已合成雨课堂课件 PDF（{len(downloaded_imgs)} 页）：{compiled.name}"
                        ),
                        bytes_done=compiled.stat().st_size,
                        bytes_total=compiled.stat().st_size,
                    )
                )
                return compiled
            return None
        finally:
            if not options.keep_slide_images and slides_dir.exists():
                shutil.rmtree(slides_dir, ignore_errors=True)

    def _save_chapters(
        self,
        classroom: YuketangCourse,
        leaves: list[YuketangChapterLeaf],
        root_dir: Path,
        chapters_dir: Path,
        mooc_videos_dir: Path,
        dl_records: dict[str, Any],
        options: YuketangSyncOptions,
        layout: CourseLayout,
        summary: YuketangSyncSummary,
        emit: EventCallback,
    ) -> list[str]:
        is_en = layout.lang == "en"
        chapters_dir.mkdir(parents=True, exist_ok=True)
        leaf_type_names = (
            {0: "Video", 3: "Article", 4: "Discussion", 6: "Quiz"}
            if is_en
            else {0: "视频", 3: "图文", 4: "讨论", 6: "习题"}
        )

        lines = (
            [f"# {classroom.course_name} — Online Chapters ({len(leaves)} item(s))", ""]
            if is_en
            else [f"# {classroom.course_name} — 线上学习章节（共 {len(leaves)} 项）", ""]
        )
        mooc_video_rows: list[str] = []
        if not leaves:
            lines.extend(["*(No online chapter items.)*" if is_en else "*（当前暂无线上学习章节）*", ""])
        else:
            lines.extend(
                [
                    "| Chapter | Section | Title | Type | Video Status |"
                    if is_en
                    else "| 章 | 节 | 标题 | 类型 | 视频状态 |",
                    "|---|---|---|---|---|",
                ]
            )
            for idx, lf in enumerate(leaves, 1):
                status_col = "—"
                if lf.leaf_type == 0:
                    if options.download_videos and not lf.is_locked:
                        vkey = f"mooc_video:{lf.leaf_id}"
                        existing = dl_records.get(vkey)
                        if options.skip_existing and existing:
                            p = self._resolve_path(root_dir, str(existing.get("path", "")))
                            if p.exists() and p.stat().st_size > 0:
                                existing["path"] = self._to_rel_path(root_dir, p)
                                summary.videos_skipped += 1
                                rel_v = f"{layout.dir_mooc_videos}/{p.name}"
                                rel_v_href = urllib.parse.quote(rel_v, safe="/")
                                status_col = f"`{layout.dir_videos}/{layout.src_ykt}/{rel_v}`"
                                mooc_video_rows.append(
                                    f"| {lf.name} | {'MOOC Video' if is_en else '慕课视频'} | — | [{p.name}]({rel_v_href}) |"
                                )
                            else:
                                existing = None
                        if not (options.skip_existing and existing):
                            try:
                                play_url = self.client.get_video_play_url(
                                    classroom.classroom_id, lf.leaf_id, uv_id=classroom.university_id
                                )
                                if play_url:
                                    saved, sz = self.client.download_file(
                                        play_url,
                                        dest_dir=mooc_videos_dir,
                                        filename=f"{idx:03d}_{lf.name}.mp4",
                                    )
                                    dl_records[vkey] = {"path": self._to_rel_path(root_dir, saved), "size": sz}
                                    summary.videos_downloaded += 1
                                    summary.bytes_downloaded += sz
                                    rel_v = f"{layout.dir_mooc_videos}/{saved.name}"
                                    rel_v_href = urllib.parse.quote(rel_v, safe="/")
                                    status_col = f"`{layout.dir_videos}/{layout.src_ykt}/{rel_v}`"
                                    mooc_video_rows.append(
                                        f"| {lf.name} | {'MOOC Video' if is_en else '慕课视频'} | — | [{saved.name}]({rel_v_href}) |"
                                    )
                                    emit(
                                        SyncEvent(
                                            kind="file_done",
                                            course_id=classroom.classroom_id,
                                            course_name=classroom.course_name,
                                            item=saved.name,
                                            message=(
                                                f"Downloaded MOOC video: {saved.name}"
                                                if is_en
                                                else f"已下载慕课视频：{saved.name}"
                                            ),
                                            bytes_done=sz,
                                            bytes_total=sz,
                                        )
                                    )
                            except Exception as exc:
                                summary.errors.append(f"[{classroom.course_name}] MOOC video failed ({lf.name}): {exc}")
                    else:
                        hint = "Not downloaded (`--videos`)" if is_en else "未下载（加 `--videos`）"
                        status_col = hint
                        mooc_video_rows.append(
                            f"| {lf.name} | {'MOOC Video' if is_en else '慕课视频'} | — | {hint} |"
                        )
                t_name = leaf_type_names.get(lf.leaf_type, str(lf.leaf_type))
                lines.append(f"| {lf.chapter_name or '—'} | {lf.section_name or '—'} | {lf.name} | {t_name} | {status_col} |")
            lines.append("")

        (chapters_dir / layout.file_ykt_chapters).write_text("\n".join(lines), encoding="utf-8")
        return mooc_video_rows

    def _write_replays_index(
        self,
        classroom: YuketangCourse,
        rows: list[str],
        videos_root: Path,
        layout: CourseLayout,
    ) -> None:
        is_en = layout.lang == "en"
        lines = (
            [f"# {classroom.course_name} — Lecture Replays & MOOC Videos ({len(rows)} item(s))", ""]
            if is_en
            else [f"# {classroom.course_name} — 课堂回放与慕课视频索引（共 {len(rows)} 项）", ""]
        )
        if not rows:
            lines.extend(["*(No replay streams or MOOC videos.)*" if is_en else "*（当前暂无可下载的课堂回放或慕课视频）*", ""])
        else:
            lines.extend(
                [
                    "| Title | Type | Duration | File / Status |"
                    if is_en
                    else "| 标题 | 类型 | 时长 | 本地文件 / 状态 |",
                    "|---|---|---|---|",
                    *rows,
                    "",
                ]
            )
        (videos_root / layout.file_replays_index).write_text("\n".join(lines), encoding="utf-8")

    def _save_notices(
        self,
        classroom: YuketangCourse,
        notices: list[YuketangActivity],
        notices_dir: Path,
        layout: CourseLayout,
    ) -> None:
        is_en = layout.lang == "en"
        notices_dir.mkdir(parents=True, exist_ok=True)
        n_lines = (
            [f"# {classroom.course_name} — Rain Classroom Notices ({len(notices)} total)", ""]
            if is_en
            else [f"# {classroom.course_name} — 雨课堂公告汇总（共 {len(notices)} 条）", ""]
        )
        if not notices:
            n_lines.extend(["*(No Rain Classroom notices.)*" if is_en else "*（当前暂无雨课堂公告）*", ""])
        else:
            n_lines.extend(
                [
                    "| # | Time | Title | Attachments |" if is_en else "| 序号 | 发布时间 | 标题 | 附件数 |",
                    "|---:|---|---|---:|",
                ]
            )
            for idx, n in enumerate(notices, 1):
                n_lines.append(f"| {idx} | {_fmt_ts_ms(n.create_time_ms)} | {n.title} | {len(n.attachments)} |")
            n_lines.append("")
        (notices_dir / layout.file_notices_summary).write_text("\n".join(n_lines), encoding="utf-8")

    def _save_quizzes_and_problems(
        self,
        classroom: YuketangCourse,
        quizzes: list[YuketangActivity],
        problem_sections: list[str],
        assign_dir: Path,
        layout: CourseLayout,
    ) -> None:
        is_en = layout.lang == "en"
        assign_dir.mkdir(parents=True, exist_ok=True)

        q_lines = (
            [f"# {classroom.course_name} — Rain Classroom Quizzes & Exams ({len(quizzes)} total)", ""]
            if is_en
            else [f"# {classroom.course_name} — 雨课堂试卷与测验记录（共 {len(quizzes)} 项）", ""]
        )
        if not quizzes:
            q_lines.extend(["*(No quizzes or exams.)*" if is_en else "*（当前暂无雨课堂试卷或测验）*", ""])
        else:
            q_lines.extend(
                [
                    "| # | Published | Title | Problems | Score | Deadline |"
                    if is_en
                    else "| 序号 | 发布时间 | 标题 | 题数 | 得分 / 总分 | 截止时间 |",
                    "|---:|---|---|---:|---|---|",
                ]
            )
            for idx, q in enumerate(quizzes, 1):
                sc = f"{q.score or '—'} / {q.total_score or '—'}"
                q_lines.append(
                    f"| {idx} | {_fmt_ts_ms(q.create_time_ms)} | {q.title} | {q.problem_count} | {sc} | {_fmt_ts_ms(q.deadline_ms)} |"
                )
            q_lines.append("")
        (assign_dir / layout.file_ykt_quizzes).write_text("\n".join(q_lines), encoding="utf-8")

        p_lines = (
            [f"# {classroom.course_name} — In-Class Problems", ""]
            if is_en
            else [f"# {classroom.course_name} — 雨课堂随堂习题汇总", ""]
        )
        if not problem_sections:
            p_lines.extend(["*(No in-class problems found.)*" if is_en else "*（当前暂无随堂习题记录）*", ""])
        else:
            p_lines.extend(problem_sections)
        (assign_dir / layout.file_ykt_problems).write_text("\n".join(p_lines), encoding="utf-8")

    def _write_classroom_info_and_log(
        self,
        classroom: YuketangCourse,
        activities: list[YuketangActivity],
        out_dir: Path,
        layout: CourseLayout,
    ) -> None:
        is_en = layout.lang == "en"
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        title = classroom.display_name
        if is_en:
            info_lines = [
                f"# {title} — Rain Classroom Info",
                "",
                f"> Synced at: {now_str} · Source: `pro.yuketang.cn`",
                "",
                "| Field | Value |",
                "|---|---|",
                f"| Course Name | {title} |",
                f"| Series / Program | {classroom.course_name or '—'} |",
                f"| Classroom Name | {classroom.classroom_name or '—'} |",
                f"| Classroom ID | `{classroom.classroom_id}` |",
                f"| Course ID | `{classroom.course_id}` |",
                f"| Semester | `{classroom.semester_id or '—'}` (term `{classroom.term}`) |",
                f"| Instructor | {classroom.teacher_name or '—'} |",
                f"| Students | {classroom.student_count} |",
                f"| Total Activities | {len(activities)} |",
                "",
            ]
        else:
            info_lines = [
                f"# {title} — 荷塘雨课堂班级信息",
                "",
                f"> 同步时间：{now_str} · 来源：`pro.yuketang.cn`",
                "",
                "| 项目 | 内容 |",
                "|---|---|",
                f"| 课程名称 | {title} |",
                f"| 所属项目/系列 | {classroom.course_name or '—'} |",
                f"| 班级名称 | {classroom.classroom_name or '—'} |",
                f"| 班级 ID | `{classroom.classroom_id}` |",
                f"| 课程 ID | `{classroom.course_id}` |",
                f"| 学期 | `{classroom.semester_id or '—'}`（term `{classroom.term}`） |",
                f"| 授课教师 | {classroom.teacher_name or '—'} |",
                f"| 班级人数 | {classroom.student_count} |",
                f"| 学习活动总数 | {len(activities)} |",
                "",
            ]
        (out_dir / layout.file_ykt_info).write_text("\n".join(info_lines), encoding="utf-8")

        log_lines = (
            [f"# {classroom.course_name} — Rain Classroom Activity Log ({len(activities)} total)", ""]
            if is_en
            else [f"# {classroom.course_name} — 雨课堂学习日志汇总（共 {len(activities)} 条）", ""]
        )
        if not activities:
            log_lines.extend(["*(No teaching activities published yet.)*" if is_en else "*（老师还没有发布教学活动）*", ""])
        else:
            log_lines.extend(
                [
                    "| # | Time | Type | Title | ID |" if is_en else "| 序号 | 时间 | 类型 | 标题 | 活动 ID |",
                    "|---:|---|---|---|---|",
                ]
            )
            for idx, a in enumerate(activities, 1):
                log_lines.append(
                    f"| {idx} | {_fmt_ts_ms(a.create_time_ms)} | {_activity_type_label(a.activity_type, is_en)} | {a.title} | `{a.courseware_id or a.id}` |"
                )
            log_lines.append("")
        (out_dir / layout.file_ykt_log).write_text("\n".join(log_lines), encoding="utf-8")

    def _write_standalone_readme(
        self,
        classroom: YuketangCourse,
        lessons: list[YuketangActivity],
        cards: list[YuketangActivity],
        chapters: list[YuketangChapterLeaf],
        notices: list[YuketangActivity],
        quizzes: list[YuketangActivity],
        target_dir: Path,
        layout: CourseLayout,
    ) -> None:
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        title = classroom.display_name
        if layout.lang == "en":
            lines = [
                f"# {title} (Rain Classroom `{classroom.classroom_id}`)",
                "",
                f"> Classroom: `{classroom.classroom_name or classroom.classroom_id}` · Instructor: {classroom.teacher_name or '—'} · Synced at: {now_str}",
                "",
                f"- Summary: {len(lessons)} lecture(s) · {len(cards)} courseware deck(s) · {len(chapters)} online chapter item(s) · {len(notices)} notice(s) · {len(quizzes)} quiz/exam(s)",
                "",
                "## Unified Directory Structure",
                "",
                f"- `{layout.dir_info}/`: `{layout.file_ykt_info}` & `{layout.file_ykt_log}`",
                f"- `{layout.dir_notices}/{layout.src_ykt}/`: Rain Classroom notices",
                f"- `{layout.dir_courseware}/{layout.src_ykt}/`: Lecture slide PDFs (`{layout.dir_ykt_lecture_slides}/`), post-class cards (`{layout.dir_ykt_cards}/`), and online chapter outline (`{layout.dir_ykt_chapters}/`)",
                f"- `{layout.dir_assignments}/{layout.src_ykt}/`: Quizzes, exams, and in-class problems",
                f"- `{layout.dir_videos}/{layout.src_ykt}/`: Replay index, lecture replay videos, and MOOC videos",
                f"- `{layout.dir_discussions}/`: Reserved for Web Learning discussions",
                "",
            ]
        else:
            lines = [
                f"# {title}（荷塘雨课堂 `{classroom.classroom_id}`）",
                "",
                f"> 班级：`{classroom.classroom_name or classroom.classroom_id}` · 教师：{classroom.teacher_name or '—'} · 同步时间：{now_str}",
                "",
                f"- 统计：{len(lessons)} 节课堂 · {len(cards)} 份课后课件 · {len(chapters)} 项线上章节 · {len(notices)} 条公告 · {len(quizzes)} 次测验/问卷",
                "",
                "## 统一目录导航",
                "",
                f"- `{layout.dir_info}/`：雨课堂班级信息与完整学习日志",
                f"- `{layout.dir_notices}/{layout.src_ykt}/`：雨课堂公告汇总",
                f"- `{layout.dir_courseware}/{layout.src_ykt}/`：课堂课件 PDF（`{layout.dir_ykt_lecture_slides}/`）、课后课件 PDF（`{layout.dir_ykt_cards}/`）与线上章节目录（`{layout.dir_ykt_chapters}/`）",
                f"- `{layout.dir_assignments}/{layout.src_ykt}/`：试卷测验记录与随堂习题汇总",
                f"- `{layout.dir_videos}/{layout.src_ykt}/`：回放与视频索引、课堂回放（`{layout.dir_lecture_replays}/`）与慕课视频（`{layout.dir_mooc_videos}/`）",
                f"- `{layout.dir_discussions}/`：讨论区归档（预留与网络学堂对齐）",
                "",
            ]
        (target_dir / "README.md").write_text("\n".join(lines), encoding="utf-8")

    # ------------------------------------------------------------------
    # Portable manifest helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _resolve_path(root_dir: Path, stored: str) -> Path:
        if not stored:
            return root_dir / "__missing__"
        p = Path(stored)
        return p if p.is_absolute() else (root_dir / p)

    @staticmethod
    def _to_rel_path(root_dir: Path, saved: Path) -> str:
        try:
            return saved.resolve().relative_to(root_dir.resolve()).as_posix()
        except ValueError:
            return str(saved)

    def _load_manifest(self, target_dir: Path) -> dict[str, Any]:
        p = target_dir / self.MANIFEST_NAME
        if not p.exists():
            return {"downloads": {}}
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return {"downloads": {}}

    def _save_manifest(self, target_dir: Path, manifest: dict[str, Any]) -> None:
        p = target_dir / self.MANIFEST_NAME
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(p)
