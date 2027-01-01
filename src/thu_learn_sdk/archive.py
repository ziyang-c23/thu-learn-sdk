"""Archive consolidation & governance utilities: import, index, git-init, and anonymized export."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import urllib.parse
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from .layout import ensure_course_skeleton, ensure_gitkeep, get_layout
from .resources import COMMUNITY_RESOURCES, write_resources_guide

_VIDEO_EXTS = {".mp4", ".mp3", ".mov", ".avi", ".mkv", ".wav", ".m4a"}
_COURSEWARE_HINTS = ("课件", "讲义", "教材", "参考", "复习", "笔记", "slides", "lecture", "book", "notes", "review")
_ASSIGNMENT_HINTS = ("作业", "实验", "报告", "项目", "汇报", "pre", "hw", "lab", "project", "report", "translation")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


@dataclass(slots=True)
class ImportSummary:
    source_dir: str
    target_course_dir: str
    files_copied: int = 0
    bytes_copied: int = 0
    duplicates_skipped: int = 0
    duplicate_bytes_saved: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def import_local_materials(
    source_dir: str | Path,
    course_dir: str | Path,
    language: str = "zh",
    subfolder: str = "",
) -> ImportSummary:
    """Import local personal files into a unified 00-05 course directory with SHA-256 deduplication."""
    src = Path(source_dir).expanduser().resolve()
    cdir = Path(course_dir).expanduser().resolve()
    if not src.exists():
        raise FileNotFoundError(f"Source path not found: {src}")

    layout = get_layout(language)
    is_en = layout.lang == "en"
    ensure_course_skeleton(cdir, layout)

    # Index existing SHA-256 hashes (skipping large Rain Classroom replay videos for speed)
    existing_hashes: set[str] = set()
    skip_prefix = f"{layout.dir_videos}/{layout.src_ykt}/"
    for p in cdir.rglob("*"):
        if not p.is_file() or p.name.startswith("."):
            continue
        if p.relative_to(cdir).as_posix().startswith(skip_prefix):
            continue
        try:
            existing_hashes.add(_sha256_file(p))
        except Exception:
            pass

    summary = ImportSummary(source_dir=str(src), target_course_dir=str(cdir))
    files = [src] if src.is_file() else sorted(
        p for p in src.rglob("*") if p.is_file() and p.name != ".DS_Store" and not p.name.startswith("._")
    )

    for f in files:
        sz = f.stat().st_size
        digest = _sha256_file(f)
        if digest in existing_hashes:
            summary.duplicates_skipped += 1
            summary.duplicate_bytes_saved += sz
            continue

        rel = Path(f.name) if src.is_file() else f.relative_to(src)
        rel_lower = rel.as_posix().lower()
        ext = f.suffix.lower()

        if ext in _VIDEO_EXTS:
            slot = cdir / layout.dir_videos / ("personal_videos" if is_en else "个人实验与作品录像")
        elif any(k in rel_lower for k in _COURSEWARE_HINTS) and not any(k in rel_lower for k in _ASSIGNMENT_HINTS):
            slot = cdir / layout.dir_courseware / ("personal_materials" if is_en else "个人补充与复习资料")
        else:
            slot = cdir / layout.dir_assignments / ("personal_work" if is_en else "个人作业与项目")

        if subfolder:
            slot = slot / subfolder
        out_path = slot / rel
        out_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(f, out_path)
        existing_hashes.add(digest)
        summary.files_copied += 1
        summary.bytes_copied += sz

    ensure_gitkeep(cdir)
    return summary


def _fmt_size(n: int) -> str:
    if n >= 1024 * 1024 * 1024:
        return f"{n / 1024 / 1024 / 1024:.2f} GB"
    if n >= 1024 * 1024:
        return f"{n / 1024 / 1024:.1f} MB"
    return f"{n / 1024:.0f} KB"


def build_archive_index(root_dir: str | Path, language: str = "zh") -> Path:
    """Generate or refresh a master README.md indexing all archived courses under root_dir."""
    root = Path(root_dir).expanduser().resolve()
    is_en = (language or "zh").strip().lower().startswith("en")

    course_dirs: list[Path] = []
    for d in sorted(root.iterdir()):
        if not d.is_dir() or d.name.startswith("."):
            continue
        if (d / ".thu_learn_manifest.json").exists() or (d / ".yuketang_manifest.json").exists() or (d / "00_课程信息").is_dir() or (d / "00_Course_Info").is_dir():
            course_dirs.append(d)

    rows: list[tuple[str, str, int, int, int, int, int, str]] = []
    tot_files = tot_bytes = tot_pdfs = tot_media = 0

    for cdir in course_dirs:
        sem = "—"
        sources: list[str] = []
        lman = cdir / ".thu_learn_manifest.json"
        yman = cdir / ".yuketang_manifest.json"
        if lman.exists():
            sources.append("Web Learning" if is_en else "网络学堂")
            try:
                ldata = json.loads(lman.read_text(encoding="utf-8"))
                c = ldata.get("course") or {}
                sems: list[str] = []
                for ms in ldata.get("merged_semesters") or []:
                    if ms and str(ms) not in sems:
                        sems.append(str(ms))
                if c.get("semester_id") and str(c["semester_id"]) not in sems:
                    sems.append(str(c["semester_id"]))
                if sems:
                    sems.sort()
                    sem = " + ".join(sems)
            except Exception:
                pass
        if yman.exists():
            sources.append("Rain Classroom" if is_en else "雨课堂")
            try:
                yc = json.loads(yman.read_text(encoding="utf-8")).get("classroom") or {}
                if sem == "—" and yc.get("semester_id"):
                    sem = str(yc["semester_id"])
            except Exception:
                pass
        if (cdir / "00_课程信息" / "courseX_课程档案.md").exists() or (cdir / "00_Course_Info" / "courseX_catalog.md").exists():
            sources.append("courseX")

        cf = cb = cpdf = cmedia = cmedia_b = 0
        for p in cdir.rglob("*"):
            if not p.is_file() or p.name.startswith(".") or p.name == ".DS_Store":
                continue
            sz = p.stat().st_size
            cf += 1
            cb += sz
            ext = p.suffix.lower()
            if ext == ".pdf":
                cpdf += 1
            elif ext in (".mp4", ".mp3"):
                cmedia += 1
                cmedia_b += sz

        tot_files += cf
        tot_bytes += cb
        tot_pdfs += cpdf
        tot_media += cmedia
        rows.append((sem, cdir.name, cf, cb, cpdf, cmedia, cmedia_b, " + ".join(sources) or "—"))

    # Sort newest semester first (using latest semester token when merged), then largest size first
    def _sem_sort_key(r: tuple[str, str, int, int, int, int, int, str]) -> tuple[str, int]:
        latest = "" if r[0] == "—" else r[0].split(" + ")[-1]
        return (latest, r[3])

    rows.sort(key=_sem_sort_key, reverse=True)

    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    if is_en:
        lines = [
            "# Course Archive Index",
            "",
            f"> Updated: `{now}` · **{len(rows)} courses**, **{tot_files:,} files** (**`{_fmt_size(tot_bytes)}`**, **{tot_pdfs} PDFs**, **{tot_media} videos/audio**).",
            "",
            "| Semester | Course Directory | Size | Files | PDFs | Media | Sources |",
            "|---|---|---:|---:|---:|---:|---|",
        ]
    else:
        lines = [
            "# 课程总归档（lessons）",
            "",
            f"> 更新时间：`{now}` · 共收录 **{len(rows)} 门课程**、**{tot_files:,} 个文件**（合计 **`{_fmt_size(tot_bytes)}`**，含 **{tot_pdfs} 份 PDF** 与 **{tot_media} 段音视频**）。",
            "> 所有课程均采用统一 `00`～`05` 职能目录规范，空目录与纯视频目录已通过 `.gitkeep` 保护，超大单文件已写入 [.gitignore](.gitignore)。",
            "",
            "| 学期 | 课程目录 | 体积 | 文件数 | PDF | 音视频 | 数据来源 |",
            "|---|---|---:|---:|---:|---:|---|",
        ]

    for sem, name, cf, cb, cpdf, cmedia, cmedia_b, src_lbl in rows:
        href = urllib.parse.quote(name) + "/README.md"
        mcol = f"{cmedia} ({_fmt_size(cmedia_b)})" if cmedia else "—"
        lines.append(f"| {sem} | [{name}]({href}) | {_fmt_size(cb)} | {cf} | {cpdf} | {mcol} | {src_lbl} |")

    lines.append("")
    # Append a concise reminder linking to curated Tsinghua community resources & past exams
    guide_path = write_resources_guide(root, language=language)
    if is_en:
        lines.extend(
            [
                "## Community Course Resources & Past Exams",
                "",
                f"> Looking for past exams, study guides, or extra course packs? See the full curated index in [{guide_path.name}]({urllib.parse.quote(guide_path.name)}) (indexed on demand without cluttering local `00–05` archives):",
                "",
            ]
        )
        for r in COMMUNITY_RESOURCES:
            lines.append(f"- [{r.name_en}]({r.url}) — {r.desc_en}")
    else:
        lines.extend(
            [
                "## 公共参考资料与往年题库提醒",
                "",
                f"> 需要查往年真题、课程攻略或拓展资料？外部共享库结构各异，已统一整理在 [{guide_path.name}]({urllib.parse.quote(guide_path.name)}) 中按需查阅（支持 `thu-learn resources --search <课名>` 检索云盘目录）：",
                "",
            ]
        )
        for r in COMMUNITY_RESOURCES:
            lines.append(f"- [{r.name_zh}]({r.url}) — {r.desc_zh}")
    lines.append("")
    out = root / "README.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    return out


@dataclass(slots=True)
class GitInitSummary:
    root_dir: str
    gitignore_path: str
    readme_path: str
    large_files_ignored: int = 0
    gitkeep_count: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def init_git_archive(
    root_dir: str | Path,
    max_file_mb: int = 100,
    language: str = "zh",
) -> GitInitSummary:
    """Prepare a course archive root for GitHub: precise .gitignore (>=max_file_mb), .gitkeep, and README.md."""
    root = Path(root_dir).expanduser().resolve()
    threshold = max(1, int(max_file_mb)) * 1024 * 1024

    gitkeep_total = 0
    for d in sorted(root.iterdir()):
        if d.is_dir() and not d.name.startswith("."):
            gitkeep_total += ensure_gitkeep(d)

    large_non_media: list[str] = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.name.startswith(".") or ".git/" in p.relative_to(root).as_posix():
            continue
        if p.suffix.lower() in _VIDEO_EXTS:
            continue
        if p.stat().st_size >= threshold:
            large_non_media.append(p.relative_to(root).as_posix())

    ig_lines = [
        "# OS & temporary files",
        ".DS_Store",
        "._*",
        "*.part",
        "*.tmp",
        "__pycache__/",
        "",
        "# Video & audio recordings (kept locally; excluded from Git to stay under repo limits)",
        "*.mp4",
        "*.mp3",
        "*.mov",
        "*.avi",
        "",
        f"# Non-media binary files >= {max_file_mb} MB (GitHub hard per-file limit is 100 MB)",
    ]
    ig_lines.extend(large_non_media)
    ig_lines.append("")

    ig_path = root / ".gitignore"
    ig_path.write_text("\n".join(ig_lines), encoding="utf-8")
    readme_path = build_archive_index(root, language=language)

    return GitInitSummary(
        root_dir=str(root),
        gitignore_path=str(ig_path),
        readme_path=str(readme_path),
        large_files_ignored=len(large_non_media),
        gitkeep_count=gitkeep_total,
    )


@dataclass(slots=True)
class ExportSummary:
    source_dir: str
    output_dir: str
    files_exported: int = 0
    files_skipped_private: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


_PRIVATE_DIR_NAMES = {"我的提交", "my_submissions", "答案与批改", "answers_and_grading", "个人作业过程稿"}
_STUDENT_ID_RE = re.compile(r"\b20\d{8}\b")


def export_clean_archive(
    source_dir: str | Path,
    output_dir: str | Path,
    anonymize: bool = True,
    include_videos: bool = False,
) -> ExportSummary:
    """Export a shareable copy of an archive, optionally stripping student submissions, manifests, and student IDs."""
    src = Path(source_dir).expanduser().resolve()
    dst = Path(output_dir).expanduser().resolve()
    dst.mkdir(parents=True, exist_ok=True)
    summary = ExportSummary(source_dir=str(src), output_dir=str(dst))

    for p in sorted(src.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(src)
        if any(part.startswith(".") for part in rel.parts):
            summary.files_skipped_private += 1
            continue
        if anonymize and any(part in _PRIVATE_DIR_NAMES for part in rel.parts):
            summary.files_skipped_private += 1
            continue
        if not include_videos and p.suffix.lower() in _VIDEO_EXTS:
            summary.files_skipped_private += 1
            continue

        # Anonymize 10-digit Tsinghua student IDs in filenames if requested
        out_parts = [_STUDENT_ID_RE.sub("STUDENT_ID", part) if anonymize else part for part in rel.parts]
        target = dst.joinpath(*out_parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        if anonymize and p.suffix.lower() in (".md", ".txt", ".json"):
            content = p.read_text(encoding="utf-8", errors="replace")
            content = _STUDENT_ID_RE.sub("STUDENT_ID", content)
            target.write_text(content, encoding="utf-8")
        else:
            shutil.copy2(p, target)
        summary.files_exported += 1

    return summary
