"""Public interface for thu-learn-sdk."""

from .auth import SessionStore, extract_cookies_from_text, load_cookies_from_orca_browser
from .client import LearnAuthError, LearnClient, LearnError
from .coursex import CourseXClient, CourseXEntry
from .layout import ensure_gitkeep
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
    SyncEvent,
    SyncOptions,
    SyncSummary,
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
from .pdf_utils import images_to_pdf, jpegs_to_pdf
from .syncer import CourseSyncer
from .verify import VerifyReport, verify_archive
from .yuketang import YuketangClient, YuketangSyncer

__all__ = [
    "Attachment",
    "Course",
    "CourseFile",
    "CourseInfo",
    "CourseSyncer",
    "CourseXClient",
    "CourseXEntry",
    "Discussion",
    "FileCategory",
    "Homework",
    "HomeworkDetail",
    "LearnAuthError",
    "LearnClient",
    "LearnError",
    "Notice",
    "Semester",
    "SessionStore",
    "SyncEvent",
    "SyncOptions",
    "SyncSummary",
    "VerifyReport",
    "YuketangActivity",
    "YuketangChapterLeaf",
    "YuketangCourse",
    "YuketangLessonDetail",
    "YuketangPresentation",
    "YuketangReplayStream",
    "YuketangSlide",
    "YuketangSyncOptions",
    "YuketangSyncSummary",
    "YuketangSyncer",
    "ensure_gitkeep",
    "extract_cookies_from_text",
    "images_to_pdf",
    "jpegs_to_pdf",
    "load_cookies_from_orca_browser",
    "verify_archive",
]
__version__ = "0.4.0"
