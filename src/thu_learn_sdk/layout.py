"""Unified functional directory layout shared by Web Learning and Rain Classroom syncers."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CourseLayout:
    """Single flat 00-05 functional layout; platform sources are separated only at sub-level."""

    lang: str
    unassigned_semester: str

    # Top-level 00-05 functional directories (shared across Web Learning & Rain Classroom)
    dir_info: str
    dir_notices: str
    dir_courseware: str
    dir_assignments: str
    dir_videos: str
    dir_discussions: str

    # Platform sub-folder names
    src_learn: str
    src_ykt: str

    # 00_Course_Info files
    file_learn_info: str
    file_ykt_info: str
    file_ykt_log: str

    # 01_Notices subpaths
    file_notices_summary: str
    dir_notices_items: str
    dir_notices_media: str
    img_suffix: str

    # 02_Courseware subpaths
    default_file_category: str
    dir_ykt_lecture_slides: str
    dir_ykt_cards: str
    dir_ykt_chapters: str
    file_ykt_lesson_detail: str
    file_ykt_chapters: str
    dir_slides_images: str

    # 03_Assignments subpaths
    file_hw_detail: str
    dir_hw_attachments: str
    dir_hw_submissions: str
    dir_hw_answers: str
    file_ykt_quizzes: str
    file_ykt_problems: str

    # 04_Videos_and_Replays subpaths
    file_replays_index: str
    dir_lecture_replays: str
    dir_mooc_videos: str

    # 05_Discussions files
    file_discussions_summary: str


LAYOUT_ZH = CourseLayout(
    lang="zh",
    unassigned_semester="未分学期",
    dir_info="00_课程信息",
    dir_notices="01_公告",
    dir_courseware="02_课件与资料",
    dir_assignments="03_作业与测验",
    dir_videos="04_回放与视频",
    dir_discussions="05_讨论与答疑",
    src_learn="网络学堂",
    src_ykt="雨课堂",
    file_learn_info="网络学堂_课程信息.md",
    file_ykt_info="雨课堂_班级信息.md",
    file_ykt_log="雨课堂_学习日志.md",
    file_notices_summary="公告汇总.md",
    dir_notices_items="公告正文",
    dir_notices_media="附件与图片",
    img_suffix="图",
    default_file_category="课件",
    dir_ykt_lecture_slides="课堂课件",
    dir_ykt_cards="课后课件",
    dir_ykt_chapters="线上章节",
    file_ykt_lesson_detail="课堂详情.md",
    file_ykt_chapters="章节目录.md",
    dir_slides_images="slides_images",
    file_hw_detail="作业详情.md",
    dir_hw_attachments="题目附件",
    dir_hw_submissions="我的提交",
    dir_hw_answers="答案与批改",
    file_ykt_quizzes="试卷与测验记录.md",
    file_ykt_problems="随堂习题汇总.md",
    file_replays_index="回放与视频索引.md",
    dir_lecture_replays="课堂回放",
    dir_mooc_videos="慕课视频",
    file_discussions_summary="讨论汇总.md",
)

LAYOUT_EN = CourseLayout(
    lang="en",
    unassigned_semester="Unassigned",
    dir_info="00_Course_Info",
    dir_notices="01_Notices",
    dir_courseware="02_Courseware",
    dir_assignments="03_Assignments",
    dir_videos="04_Videos_and_Replays",
    dir_discussions="05_Discussions",
    src_learn="learn",
    src_ykt="yuketang",
    file_learn_info="learn_course_info.md",
    file_ykt_info="yuketang_classroom_info.md",
    file_ykt_log="yuketang_activity_log.md",
    file_notices_summary="notices_summary.md",
    dir_notices_items="notices",
    dir_notices_media="attachments",
    img_suffix="img",
    default_file_category="Courseware",
    dir_ykt_lecture_slides="lecture_slides",
    dir_ykt_cards="courseware_cards",
    dir_ykt_chapters="online_chapters",
    file_ykt_lesson_detail="lecture_details.md",
    file_ykt_chapters="chapters.md",
    dir_slides_images="slides_images",
    file_hw_detail="assignment_details.md",
    dir_hw_attachments="attachments",
    dir_hw_submissions="my_submissions",
    dir_hw_answers="answers_and_grading",
    file_ykt_quizzes="quizzes_and_exams.md",
    file_ykt_problems="in_class_problems.md",
    file_replays_index="replays_and_videos_index.md",
    dir_lecture_replays="lecture_replays",
    dir_mooc_videos="mooc_videos",
    file_discussions_summary="discussions.md",
)

ALL_SECTION_MARKERS = (
    # Current unified layout markers (zh & en)
    "00_课程信息",
    "01_公告",
    "02_课件与资料",
    "03_作业与测验",
    "04_回放与视频",
    "05_讨论与答疑",
    "00_Course_Info",
    "01_Notices",
    "02_Courseware",
    "03_Assignments",
    "04_Videos_and_Replays",
    "05_Discussions",
    # Legacy v0.1 markers for backward-compatible manifest path resolution
    "00_课程信息与公告",
    "01_课件",
    "02_作业",
    "03_讨论与答疑",
    "00_Course_Info_and_Notices",
    "01_Courseware",
    "02_Assignments",
    "03_Discussions",
)


def get_layout(lang: str) -> CourseLayout:
    return LAYOUT_EN if (lang or "").strip().lower().startswith("en") else LAYOUT_ZH


def ensure_course_skeleton(course_dir: "Path", layout: CourseLayout) -> None:
    """Always create all 6 top-level functional directories so every course has a uniform tree."""
    from pathlib import Path

    root = Path(course_dir)
    for name in (
        layout.dir_info,
        layout.dir_notices,
        layout.dir_courseware,
        layout.dir_assignments,
        layout.dir_videos,
        layout.dir_discussions,
    ):
        (root / name).mkdir(parents=True, exist_ok=True)


def ensure_gitkeep(course_dir: "Path", ignored_media_exts: tuple[str, ...] = (".mp4", ".mp3", ".mov", ".avi")) -> int:
    """Ensure empty (or media-only) leaf directories contain `.gitkeep` so Git preserves the full 00-05 tree.

    Removes stale `.gitkeep` files from directories that now have regular tracked content.
    Returns the number of `.gitkeep` files present after reconciliation.
    """
    from pathlib import Path

    root = Path(course_dir)
    if not root.is_dir():
        return 0

    kept = 0
    # Walk bottom-up so parent checks see updated child state
    all_dirs = sorted(
        (p for p in root.rglob("*") if p.is_dir() and not p.name.startswith(".")),
        key=lambda p: len(p.parts),
        reverse=True,
    )
    for d in all_dirs:
        subdirs = [p for p in d.iterdir() if p.is_dir() and not p.name.startswith(".")]
        regular_files = [
            p
            for p in d.iterdir()
            if p.is_file()
            and not p.name.startswith(".")
            and p.suffix.lower() not in ignored_media_exts
        ]
        gitkeep = d / ".gitkeep"
        if not subdirs and not regular_files:
            if not gitkeep.exists():
                gitkeep.write_text("", encoding="utf-8")
            kept += 1
        elif gitkeep.exists():
            gitkeep.unlink(missing_ok=True)
    return kept
