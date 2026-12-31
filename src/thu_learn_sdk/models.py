"""Data models for Tsinghua Web Learning (learn2018)."""

from __future__ import annotations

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
    errors: list[str] = field(default_factory=list)
    course_dirs: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
