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
)
from .syncer import CourseSyncer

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
    "extract_cookies_from_text",
    "load_cookies_from_orca_browser",
]
__version__ = "0.1.0"
