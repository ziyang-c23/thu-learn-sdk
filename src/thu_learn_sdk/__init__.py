"""Public interface for thu-learn-sdk."""

from .archive import (
    ExportSummary,
    GitInitSummary,
    ImportSummary,
    build_archive_index,
    export_clean_archive,
    import_local_materials,
    init_git_archive,
)
from .auth import SessionStore, extract_cookies_from_text, load_cookies_from_orca_browser
from .client import LearnAuthError, LearnClient, LearnError
from .cloud import (
    CloudDownloadResult,
    CloudShareLink,
    TsinghuaCloudClient,
    extract_cloud_links,
    extract_git_links,
)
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
from .resources import COMMUNITY_RESOURCES, CommunityResource, render_resources_markdown, search_cloud_resources, write_resources_guide
from .subtitles import convert_all_subtitles, subtitle_to_markdown
from .syncer import CourseSyncer
from .verify import VerifyReport, verify_archive
from .yuketang import YuketangClient, YuketangSyncer

__all__ = [
    "Attachment",
    "COMMUNITY_RESOURCES",
    "CloudDownloadResult",
    "CloudShareLink",
    "CommunityResource",
    "Course",
    "CourseFile",
    "CourseInfo",
    "CourseSyncer",
    "CourseXClient",
    "CourseXEntry",
    "Discussion",
    "ExportSummary",
    "FileCategory",
    "GitInitSummary",
    "Homework",
    "HomeworkDetail",
    "ImportSummary",
    "LearnAuthError",
    "LearnClient",
    "LearnError",
    "Notice",
    "Semester",
    "SessionStore",
    "SyncEvent",
    "SyncOptions",
    "SyncSummary",
    "TsinghuaCloudClient",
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
    "build_archive_index",
    "convert_all_subtitles",
    "ensure_gitkeep",
    "export_clean_archive",
    "extract_cloud_links",
    "extract_cookies_from_text",
    "extract_git_links",
    "images_to_pdf",
    "import_local_materials",
    "init_git_archive",
    "jpegs_to_pdf",
    "load_cookies_from_orca_browser",
    "render_resources_markdown",
    "search_cloud_resources",
    "subtitle_to_markdown",
    "verify_archive",
    "write_resources_guide",
]
__version__ = "0.4.0"
