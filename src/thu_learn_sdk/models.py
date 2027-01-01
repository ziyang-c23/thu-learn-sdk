"""Data models for Tsinghua Web Learning (learn2018)."""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(slots=True)
class Semester:
    id: str
    name: str = ""
    start_date: str = ""
    end_date: str = ""
    is_current: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class Course:
    id: str
    name: str
    english_name: str = ""
    course_number: str = ""
    course_index: str = ""
    teacher_name: str = ""
    semester_id: str = ""
    time_location: str = ""
    file_count: int = 0
    notice_count: int = 0
    homework_count: int = 0
    unsubmitted_homework_count: int = 0
    discussion_count: int = 0

    def display_name(self, lang: str = "zh") -> str:
        if lang.lower().startswith("en") and self.english_name.strip():
            return self.english_name.strip()
        return self.name or self.english_name

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class CourseInfo:
    course_id: str
    name: str = ""
    teacher: str = ""
    co_teachers: str = ""
    credits: str = ""
    hours: str = ""
    open_scope: str = ""
    description_zh: str = ""
    description_en: str = ""
    schedule: str = ""
    grading: str = ""
    textbooks: str = ""
    office_hour: str = ""
    raw_sections: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class Attachment:
    name: str
    url: str
    size_text: str = ""
    file_id: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class Notice:
    id: str
    course_id: str
    title: str
    publisher: str = ""
    publish_time: str = ""
    content_html: str = ""
    content_markdown: str = ""
    marked_important: bool = False
    has_read: bool = False
    attachment_name: str = ""
    attachment_url: str = ""
    embedded_image_urls: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class FileCategory:
    id: str
    course_id: str
    title: str
    position: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class CourseFile:
    id: str
    file_id: str
    course_id: str
    title: str
    file_type: str = ""
    size_bytes: int = 0
    size_text: str = ""
    upload_time: str = ""
    category_id: str = ""
    category_title: str = ""
    description: str = ""
    download_url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class Homework:
    id: str
    student_homework_id: str
    course_id: str
    title: str
    index: int = 0
    status: str = ""  # unsubmitted | submitted | graded
    start_time: str = ""
    deadline: str = ""
    late_deadline: str = ""
    submit_time: str = ""
    submitted_filename: str = ""
    submitted_file_id: str = ""
    grade: str = ""
    grade_level: str = ""
    grade_time: str = ""
    grade_comment: str = ""
    completion_mode: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class HomeworkDetail:
    homework: Homework
    description_html: str = ""
    description_markdown: str = ""
    answer_description: str = ""
    attachments: list[Attachment] = field(default_factory=list)
    submitted_attachments: list[Attachment] = field(default_factory=list)
    answer_attachments: list[Attachment] = field(default_factory=list)
    grade_attachments: list[Attachment] = field(default_factory=list)
    embedded_image_urls: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class Discussion:
    id: str
    course_id: str
    title: str
    author: str = ""
    publish_time: str = ""
    reply_count: int = 0
    visit_count: int = 0
    last_reply_time: str = ""
    content_markdown: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class SyncOptions:
    output_dir: str
    include_info: bool = True
    include_notices: bool = True
    include_files: bool = True
    include_homeworks: bool = True
    include_discussions: bool = True
    include_submitted_files: bool = True
    skip_existing: bool = True
    max_file_size_mb: int = 0  # 0 means unlimited
    flat_output: bool = False  # True -> <output_dir>/<course>/ instead of <output_dir>/<semester>/<course>/
    language: str = "zh"  # "zh" | "en" (switches Web Learning language & English folder/doc names)
    include_yuketang: bool = False  # Also archive matched Tsinghua Rain Classroom (荷塘雨课堂) course content
    yuketang_download_videos: bool = False  # Download Rain Classroom replay & MOOC videos (can be large)
    yuketang_keep_slide_images: bool = False  # Keep individual slide JPEGs alongside compiled PDFs
    yuketang_video_workers: int = 4  # Concurrent video download streams for Rain Classroom
    include_coursex: bool = False  # Enrich 00_Course_Info with public https://tsinghua.app/courses catalog data
    include_cloud_links: bool = False  # Auto-download cloud.tsinghua.edu.cn share links found in notices/assignments

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class SyncEvent:
    kind: str  # start | course | step | file_start | file_progress | file_done | file_skip | warn | error | done
    message: str
    course_id: str = ""
    course_name: str = ""
    item: str = ""
    progress: float = 0.0  # 0.0 - 1.0
    bytes_done: int = 0
    bytes_total: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class SyncSummary:
    output_dir: str
    courses_synced: int = 0
    notices_saved: int = 0
    files_downloaded: int = 0
    files_skipped: int = 0
    homeworks_saved: int = 0
    attachments_downloaded: int = 0
    discussions_saved: int = 0
    bytes_downloaded: int = 0
    yuketang_lessons_synced: int = 0
    yuketang_pdfs_created: int = 0
    yuketang_videos_downloaded: int = 0
    errors: list[str] = field(default_factory=list)
    course_dirs: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


# ------------------------------------------------------------------
# Tsinghua Rain Classroom (荷塘雨课堂 / pro.yuketang.cn) models
# ------------------------------------------------------------------


@dataclass(slots=True)
class YuketangCourse:
    classroom_id: str
    course_id: str
    course_name: str
    classroom_name: str = ""
    teacher_name: str = ""
    term: int = 0  # e.g., 202601 -> 2026-2027-1
    university_id: int = 2598
    student_count: int = 0

    @property
    def display_name(self) -> str:
        """Return the real course name (stripping umbrella prefixes like '未央计划' / '未央.')."""
        cname = (self.course_name or "").strip()
        bname = (self.classroom_name or "").strip()
        if ("未央计划" in cname or re.match(r"^未央[.·\-_\s]", bname)) and bname:
            cleaned = re.sub(r"^未央[.·\-_\s]+", "", bname).strip()
            cleaned = re.sub(r"[（(]\s*\d{4}\s*[春夏秋冬]季?[）)]$", "", cleaned).strip()
            if cleaned:
                return cleaned
        return cname or bname

    @property
    def semester_id(self) -> str:
        if self.term >= 200000:
            year = self.term // 100
            num = self.term % 100
            return f"{year}-{year + 1}-{num}"
        # Fallback: infer Tsinghua academic semester from course/classroom title (e.g. '2026春季未央计划' -> '2025-2026-2')
        text = f"{self.course_name} {self.classroom_name}"
        m = re.search(r"(20\d{2})\s*年?\s*([春夏秋])", text)
        if m:
            yr = int(m.group(1))
            season = m.group(2)
            if season == "秋":
                return f"{yr}-{yr + 1}-1"
            if season == "春":
                return f"{yr - 1}-{yr}-2"
            if season == "夏":
                return f"{yr - 1}-{yr}-3"
        return ""

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["display_name"] = self.display_name
        d["semester_id"] = self.semester_id
        return d


@dataclass(slots=True)
class YuketangActivity:
    id: str
    activity_type: int  # 2=card/slides, 5=quiz/exam, 9=notice, 14=lesson, 15=mooc, 17=video, 19=homework
    courseware_id: str
    title: str
    create_time_ms: int = 0
    score: str = ""
    total_score: str = ""
    problem_count: int = 0
    deadline_ms: int = 0
    attend_status: bool = False
    is_finished: bool = False
    attachments: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class YuketangSlide:
    index: int
    image_url: str
    slide_id: str = ""
    duration_ms: int = 0
    has_problem: bool = False
    problem: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class YuketangPresentation:
    id: str
    title: str
    slides_count: int = 0
    total_slides_count: int = 0
    slides: list[YuketangSlide] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class YuketangReplayStream:
    id: str
    url: str
    duration_ms: int = 0
    subtitle_url: str = ""
    source: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class YuketangLessonDetail:
    lesson_id: str
    title: str
    start_time_ms: int = 0
    end_time_ms: int = 0
    duration_ms: int = 0
    teacher_name: str = ""
    presentations: list[YuketangPresentation] = field(default_factory=list)
    replays: list[YuketangReplayStream] = field(default_factory=list)
    memo_content: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class YuketangChapterLeaf:
    chapter_name: str
    section_name: str
    leaf_id: str
    name: str
    leaf_type: int = 0  # 0=video, 3=article, 4=discussion, 6=homework
    is_locked: bool = False

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class YuketangSyncOptions:
    output_dir: str
    include_lessons: bool = True
    include_cards: bool = True
    include_chapters: bool = True
    include_notices_quizzes: bool = True
    download_videos: bool = False
    keep_slide_images: bool = False
    skip_existing: bool = True
    max_file_size_mb: int = 0
    flat_output: bool = False
    language: str = "zh"
    video_workers: int = 4

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(slots=True)
class YuketangSyncSummary:
    output_dir: str
    classrooms_synced: int = 0
    lessons_synced: int = 0
    cards_synced: int = 0
    pdfs_created: int = 0
    slides_downloaded: int = 0
    videos_downloaded: int = 0
    videos_skipped: int = 0
    chapters_saved: int = 0
    notices_saved: int = 0
    quizzes_saved: int = 0
    bytes_downloaded: int = 0
    errors: list[str] = field(default_factory=list)
    course_dirs: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
