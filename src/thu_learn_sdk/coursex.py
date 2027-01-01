"""Zero-dependency client for courseX (https://tsinghua.app/courses) course catalog enrichment."""

from __future__ import annotations

import html
import json
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .client import USER_AGENT
from .layout import get_layout

COURSEX_ORIGIN = "https://tsinghua.app"


@dataclass(slots=True)
class CourseXEntry:
    course_id: str
    url: str
    semester_name: str = ""
    course_number: str = ""
    course_index: str = ""
    name_zh: str = ""
    name_en: str = ""
    teacher: str = ""
    schedules: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _strip_tags_lines(raw_html: str) -> list[str]:
    body = re.sub(r"<script[^>]*>.*?</script>", "", raw_html, flags=re.S | re.I)
    body = re.sub(r"<style[^>]*>.*?</style>", "", body, flags=re.S | re.I)
    body = re.sub(r"<[^>]+>", "\n", body)
    return [html.unescape(line).strip() for line in body.splitlines() if html.unescape(line).strip()]


class CourseXClient:
    """Fetch public Tsinghua course catalog details from https://tsinghua.app/courses."""

    def __init__(self, origin: str = COURSEX_ORIGIN, timeout: float = 15.0) -> None:
        self.origin = origin.rstrip("/")
        self.timeout = timeout
        self._ssl_ctx = ssl.create_default_context()

    def _get_html(self, url: str) -> str:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"},
        )
        with urllib.request.urlopen(req, timeout=self.timeout, context=self._ssl_ctx) as resp:
            return resp.read().decode("utf-8", errors="replace")

    def get_course(self, wlkcid: str) -> CourseXEntry | None:
        """Fetch structured courseX metadata by Web Learning wlkcid."""
        cid = (wlkcid or "").strip()
        if not cid:
            return None
        url = f"{self.origin}/courses/{urllib.parse.quote(cid)}"
        try:
            page = self._get_html(url)
        except Exception:
            return None
        return self.parse_course_page(cid, url, page)

    @staticmethod
    def parse_course_page(course_id: str, url: str, page_html: str) -> CourseXEntry | None:
        lines = _strip_tags_lines(page_html)
        # Expect header prefix: 星期四 Thursday / courseX / 课程详情 / <title> / <semester> / <course_no> / - / <idx> / <zh> / <en> / <teacher> / [schedules...]
        sem_idx = -1
        for i, ln in enumerate(lines):
            if re.match(r"^20\d{2}-20\d{2}\s*学年", ln):
                sem_idx = i
                break
        if sem_idx < 0 or sem_idx + 5 >= len(lines):
            return None

        sem_name = lines[sem_idx]
        cno = lines[sem_idx + 1] if sem_idx + 1 < len(lines) else ""
        # Handle "-" separator between course_number and course_index
        ptr = sem_idx + 2
        if ptr < len(lines) and lines[ptr] == "-":
            ptr += 1
        cidx = lines[ptr] if ptr < len(lines) else ""
        ptr += 1
        name_zh = lines[ptr] if ptr < len(lines) else ""
        ptr += 1
        name_en = ""
        if ptr < len(lines) and re.search(r"[A-Za-z]", lines[ptr]):
            name_en = lines[ptr]
            ptr += 1
        teacher = lines[ptr] if ptr < len(lines) else ""
        ptr += 1
        schedules = [
            ln
            for ln in lines[ptr:]
            if ln and not ln.startswith("courseX") and "Thursday" not in ln
        ]
        if not name_zh:
            return None
        return CourseXEntry(
            course_id=course_id,
            url=url,
            semester_name=sem_name,
            course_number=cno,
            course_index=cidx,
            name_zh=name_zh,
            name_en=name_en,
            teacher=teacher,
            schedules=schedules,
        )

    def search_courses(self, query: str, semester: str = "", limit: int = 10) -> list[CourseXEntry]:
        """Search courseX by course name, course number, or instructor."""
        q = (query or "").strip()
        if not q:
            return []
        params: dict[str, str] = {"q": q}
        if semester:
            params["s"] = semester.strip()
        url = f"{self.origin}/courses?{urllib.parse.urlencode(params)}"
        try:
            page = self._get_html(url)
        except Exception:
            return []
        hrefs = list(dict.fromkeys(re.findall(r'href="(/courses/20\d{2}-20\d{2}-[^"]+)"', page)))
        results: list[CourseXEntry] = []
        for href in hrefs[: max(1, int(limit))]:
            cid = href.rsplit("/", 1)[-1]
            entry = self.get_course(cid)
            if entry:
                results.append(entry)
        return results

    def enrich_course_dir(
        self,
        course_dir: str | Path,
        language: str = "zh",
        rename_to_course_number: bool = False,
    ) -> CourseXEntry | None:
        """Enrich an archived course folder with `00_课程信息/courseX_课程档案.md`."""
        cdir = Path(course_dir).expanduser().resolve()
        layout = get_layout(language)
        is_en = layout.lang == "en"

        wlkcid = ""
        course_name = ""
        teacher = ""
        semester_id = ""
        course_number = ""

        lman = cdir / ".thu_learn_manifest.json"
        if lman.exists():
            try:
                c = (json.loads(lman.read_text(encoding="utf-8")).get("course") or {})
                wlkcid = str(c.get("id") or "")
                course_name = str(c.get("name") or "")
                teacher = str(c.get("teacher_name") or "")
                semester_id = str(c.get("semester_id") or "")
                course_number = str(c.get("course_number") or "")
            except Exception:
                pass

        yman = cdir / ".yuketang_manifest.json"
        if not course_name and yman.exists():
            try:
                yc = (json.loads(yman.read_text(encoding="utf-8")).get("classroom") or {})
                course_name = str(yc.get("display_name") or yc.get("course_name") or "")
                teacher = str(yc.get("teacher_name") or "")
                semester_id = str(yc.get("semester_id") or "")
            except Exception:
                pass

        entry: CourseXEntry | None = None
        if wlkcid:
            entry = self.get_course(wlkcid)
        if entry is None and (course_number or course_name):
            q = course_number or course_name
            candidates = self.search_courses(q, semester=semester_id, limit=6)
            if not candidates and semester_id:
                candidates = self.search_courses(q, semester="", limit=6)
            if candidates:
                # Prefer teacher match, then exact name match
                candidates.sort(
                    key=lambda e: (
                        1 if (teacher and teacher in e.teacher) else 0,
                        1 if (course_name and e.name_zh == course_name) else 0,
                    ),
                    reverse=True,
                )
                entry = candidates[0]

        if entry is None:
            return None

        info_dir = cdir / layout.dir_info
        info_dir.mkdir(parents=True, exist_ok=True)
        out_name = "courseX_catalog.md" if is_en else "courseX_课程档案.md"
        out_path = info_dir / out_name

        if is_en:
            lines = [
                f"# {entry.name_en or entry.name_zh} — courseX Catalog Record",
                "",
                f"> Source: [{entry.url}]({entry.url})",
                "",
                "| Field | Value |",
                "|---|---|",
                f"| Course No. | `{entry.course_number}-{entry.course_index}` |",
                f"| Course Name (ZH) | {entry.name_zh} |",
                f"| Course Name (EN) | {entry.name_en or '—'} |",
                f"| Semester | {entry.semester_name} |",
                f"| Instructor | {entry.teacher or '—'} |",
                f"| Schedule & Location | {' ; '.join(entry.schedules) if entry.schedules else '—'} |",
                "",
            ]
        else:
            lines = [
                f"# {entry.name_zh} — courseX 课程档案",
                "",
                f"> 数据来源：[{entry.url}]({entry.url})（清华大学 courseX 课程信息共享计划）",
                "",
                "| 项目 | 内容 |",
                "|---|---|",
                f"| 课号-课序号 | `{entry.course_number}-{entry.course_index}` |",
                f"| 中文课名 | {entry.name_zh} |",
                f"| 英文课名 | {entry.name_en or '—'} |",
                f"| 开课学期 | {entry.semester_name} |",
                f"| 主讲教师 | {entry.teacher or '—'} |",
                f"| 上课时间地点 | {'；'.join(entry.schedules) if entry.schedules else '—'} |",
                "",
            ]
        out_path.write_text("\n".join(lines), encoding="utf-8")
        if rename_to_course_number and entry.course_number and not lman.exists() and yman.exists():
            # Replace Rain Classroom numeric classroom_id suffix with official 8-digit Tsinghua course number
            new_name = re.sub(r"_\d{6,8}$", f"_{entry.course_number}", cdir.name)
            if new_name != cdir.name:
                target_renamed = cdir.with_name(new_name)
                if not target_renamed.exists():
                    cdir.rename(target_renamed)
        return entry
