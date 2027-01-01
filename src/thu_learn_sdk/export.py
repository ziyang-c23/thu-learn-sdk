"""Privacy-preserving (anonymized) archive exporter for thu-learn-sdk.

Exports a clean, shareable copy of a local course archive while keeping ALL
non-personal course materials (including slides, PDFs, assignment prompts,
announcements, transcripts, and lecture videos) intact by default.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

from .layout import ensure_gitkeep

# Personal submission/grading/project directories excluded from anonymized exports
_PERSONAL_DIRS = {
    "我的提交",
    "答案与批改",
    "我的作业与项目",
    "my_submission",
    "feedback",
}

# Internal sync state or transient files excluded from exported copies
_SKIP_FILES = {
    ".DS_Store",
    ".thu_learn_manifest.json",
    ".yuketang_manifest.json",
}

_MEDIA_EXTS = {".mp4", ".mp3", ".mov", ".avi", ".mkv", ".webm", ".m4a"}

# 10-digit Tsinghua student IDs (e.g. 2023011234); intentionally does not match 8-digit course codes
_STUDENT_ID_RE = re.compile(r"(?<!\d)(20[0-3]\d{7})(?!\d)")
_STUDENT_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@mails\.tsinghua\.edu\.cn", re.IGNORECASE)
_MOBILE_RE = re.compile(r"(?<!\d)(1[3-9]\d{9})(?!\d)")

# Personal metadata rows inside generated homework Markdown tables
_PERSONAL_TABLE_ROW_RE = re.compile(
    r"^(\|\s*(?:\*\*)?(?:状态|提交时间|成绩\s*/\s*等级|成绩|批改时间|批改人|Status|Submitted(?:\s+At)?|Grade|Graded\s+At|Grader)(?:\*\*)?\s*\|\s*)(.*?)(\s*\|)\s*$",
    re.MULTILINE,
)

# Personal bullet metadata lines (e.g. "- **成绩**：98")
_PERSONAL_BULLET_RE = re.compile(
    r"^(\s*-\s*\*\*(?:状态|提交时间|成绩(?:\s*/\s*等级)?|批改时间|批改人|我的提交|Status|Submitted(?:\s+At)?|Grade|Graded\s+At|Grader|My Submission)\*\*[：:]\s*)(.+)$",
    re.MULTILINE,
)

# Whole personal sections inside homework detail Markdown files
_PERSONAL_SECTION_RE = re.compile(
    r"(?ms)^##\s+(?:我的提交(?:内容|说明|附件)?|教师评语|批改评语|批改反馈|My Submission|Instructor Feedback|Feedback)\b.*?(?=^##\s+|\Z)"
)

# Quiz score cell: "| 95 / 100 |" -> "| — / 100 |"
_QUIZ_SCORE_ROW_RE = re.compile(
    r"^(\|\s*\d+\s*\|[^|\n]+\|[^|\n]+\|\s*\d+\s*\|\s*)([^|\n/]+?)(/\s*[^|\n]+?\|.*)$",
    re.MULTILINE,
)


@dataclass(slots=True)
class ExportReport:
    source_dir: str
    output_dir: str
    files_copied: int = 0
    files_cloned: int = 0
    markdown_sanitized: int = 0
    personal_dirs_skipped: int = 0
    files_skipped: int = 0
    bytes_exported: int = 0
    redactions_applied: int = 0
    excluded_videos: bool = False
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def sanitize_markdown_text(
    text: str,
    *,
    filename: str = "",
    redact_terms: Iterable[str] = (),
) -> tuple[str, int]:
    """Redact personal grades, submission status, student IDs, student emails, and custom terms."""
    redactions = 0
    out = text

    # Strip personal submission/feedback sections in homework detail pages
    if filename in ("作业详情.md", "assignment.md"):
        out, n = _PERSONAL_SECTION_RE.subn("", out)
        redactions += n
        out, n = _PERSONAL_TABLE_ROW_RE.subn(r"\1[已脱敏]\3", out)
        redactions += n

    # Mask personal quiz score while keeping quiz title, date, question count & total points
    if filename in ("试卷与测验记录.md", "quizzes.md"):
        def _mask_quiz(m: re.Match[str]) -> str:
            score = m.group(2).strip()
            if score in ("—", "-", ""):
                return m.group(0)
            return f"{m.group(1)}— {m.group(3)}"

        new_out = _QUIZ_SCORE_ROW_RE.sub(_mask_quiz, out)
        if new_out != out:
            redactions += 1
            out = new_out

    out, n = _PERSONAL_BULLET_RE.subn(r"\1[已脱敏]", out)
    redactions += n

    out, n = _STUDENT_ID_RE.subn("[学号已脱敏]", out)
    redactions += n

    out, n = _STUDENT_EMAIL_RE.subn("[学生邮箱已脱敏]", out)
    redactions += n

    out, n = _MOBILE_RE.subn("[手机号已脱敏]", out)
    redactions += n

    for term in redact_terms:
        cleaned = term.strip()
        if not cleaned:
            continue
        pat = re.compile(re.escape(cleaned), re.IGNORECASE)
        out, n = pat.subn("[已脱敏]", out)
        redactions += n

    return out, redactions


def _copy_or_clone_file(src: Path, dst: Path) -> bool:
    """Copy a file, using zero-extra-space APFS copy-on-write clone on macOS when available.

    Returns True if APFS clone succeeded, False if regular copy was used.
    """
    dst.parent.mkdir(parents=True, exist_ok=True)
    if sys.platform == "darwin":
        res = subprocess.run(
            ["cp", "-c", str(src), str(dst)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if res.returncode == 0:
            return True
    shutil.copy2(src, dst)
    return False


def export_anonymized_archive(
    source_dir: str | Path,
    output_dir: str | Path,
    *,
    redact_terms: Iterable[str] = (),
    exclude_videos: bool = False,
    overwrite: bool = False,
) -> ExportReport:
    """Export an anonymized copy of a course archive without modifying the source.

    Preserves all non-personal course materials (slides, PDFs, assignment prompts,
    announcements, transcripts, and lecture/MOOC videos by default) while removing
    personal submissions/feedback and redacting personal metadata in Markdown.
    """
    src_root = Path(source_dir).expanduser().resolve()
    dst_root = Path(output_dir).expanduser().resolve()

    if not src_root.exists() or not src_root.is_dir():
        raise ValueError(f"Source directory does not exist: {src_root}")
    if dst_root == src_root or src_root in dst_root.parents or dst_root in src_root.parents:
        raise ValueError("Output directory must not overlap with source directory.")
    if dst_root.exists():
        if not overwrite:
            raise ValueError(f"Output directory already exists (use --overwrite to replace): {dst_root}")
        shutil.rmtree(dst_root)

    dst_root.mkdir(parents=True, exist_ok=True)
    terms = [t.strip() for t in redact_terms if t and t.strip()]
    report = ExportReport(
        source_dir=str(src_root),
        output_dir=str(dst_root),
        excluded_videos=exclude_videos,
    )

    for dirpath, dirnames, filenames in os.walk(src_root):
        cur_src = Path(dirpath)
        rel_dir = cur_src.relative_to(src_root)
        cur_dst = dst_root / rel_dir
        cur_dst.mkdir(parents=True, exist_ok=True)

        # Prune personal submission/grading subtrees and .git metadata
        kept_dirs: list[str] = []
        for dname in sorted(dirnames):
            if dname == ".git":
                continue
            if dname in _PERSONAL_DIRS:
                report.personal_dirs_skipped += 1
                continue
            kept_dirs.append(dname)
        dirnames[:] = kept_dirs

        for fname in sorted(filenames):
            if fname in _SKIP_FILES or fname.endswith(".part"):
                report.files_skipped += 1
                continue
            src_file = cur_src / fname
            if exclude_videos and src_file.suffix.lower() in _MEDIA_EXTS:
                report.files_skipped += 1
                continue

            dst_file = cur_dst / fname
            if src_file.suffix.lower() == ".md":
                raw = src_file.read_text(encoding="utf-8", errors="replace")
                cleaned, n_red = sanitize_markdown_text(raw, filename=fname, redact_terms=terms)
                dst_file.write_text(cleaned, encoding="utf-8")
                report.files_copied += 1
                report.bytes_exported += dst_file.stat().st_size
                if n_red > 0:
                    report.markdown_sanitized += 1
                    report.redactions_applied += n_red
            else:
                cloned = _copy_or_clone_file(src_file, dst_file)
                report.files_copied += 1
                if cloned:
                    report.files_cloned += 1
                report.bytes_exported += src_file.stat().st_size

    # Keep empty 00-05 directories Git-trackable in the exported archive
    ensure_gitkeep(dst_root)
    return report
