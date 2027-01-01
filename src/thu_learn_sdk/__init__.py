"""Public interface for thu-learn-sdk."""

from .auth import SessionStore, extract_cookies_from_text, load_cookies_from_orca_browser
from .client import LearnAuthError, LearnClient, LearnError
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
from .syncer import CourseSyncer
from .verify import VerifyReport, verify_archive
from .yuketang import YuketangClient, YuketangSyncer

__all__ = [
    "Attachment",
    "Course",
    "CourseFile",
    "CourseInfo",
    "CourseSyncer",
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
    "YuketangClient",
    "YuketangCourse",
    "YuketangLessonDetail",
    "YuketangPresentation",
    "YuketangReplayStream",
    "YuketangSlide",
    "YuketangSyncOptions",
    "YuketangSyncSummary",
    "YuketangSyncer",
    "extract_cookies_from_text",
    "load_cookies_from_orca_browser",
    "verify_archive",
]
__version__ = "0.3.0"
