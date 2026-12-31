"""Incremental full-course archival syncer built on top of LearnClient."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Callable

from .client import LearnClient
from .html_utils import sanitize_filename
from .models import (
    Course,
    CourseFile,
    CourseInfo,
    Discussion,
    HomeworkDetail,
    Notice,
    SyncEvent,
    SyncOptions,
    SyncSummary,
)

EventCallback = Callable[[SyncEvent], None]


class CourseSyncer:
    """Download and organize complete Web Learning course archives with incremental deduplication."""

    MANIFEST_NAME = ".thu_learn_manifest.json"

    def __init__(self, client: LearnClient) -> None:
        self.client = client

    def sync_courses(
        self,
        courses: list[Course],
        options: SyncOptions,
        on_event: EventCallback | None = None,
    ) -> SyncSummary:
        emit = on_event or (lambda _ev: None)
        base_out = Path(options.output_dir).expanduser().resolve()
        base_out.mkdir(parents=True, exist_ok=True)
        summary = SyncSummary(output_dir=str(base_out))

        emit(SyncEvent(kind="start", message=f"开始同步 {len(courses)} 门课程至 {base_out}", progress=0.0))

        total_courses = max(len(courses), 1)
        for idx, course in enumerate(courses):
            course_prog_base = idx / total_courses
            course_prog_span = 1.0 / total_courses
            try:
                course_dir = self._sync_one_course(
                    course=course,
                    base_out=base_out,
                    options=options,
                    summary=summary,
                    emit=emit,
                    prog_base=course_prog_base,
                    prog_span=course_prog_span,
                )
                summary.courses_synced += 1
                summary.course_dirs.append(str(course_dir))
            except Exception as exc:
                err_msg = f"[{course.name}] 同步失败: {exc}"
                summary.errors.append(err_msg)
                emit(
                    SyncEvent(
                        kind="error",
                        course_id=course.id,
                        course_name=course.name,
                        message=err_msg,
                        progress=course_prog_base + course_prog_span,
                    )
                )

        emit(
            SyncEvent(
                kind="done",
                message=(
                    f"同步完成：{summary.courses_synced}/{len(courses)} 门课，"
                    f"下载 {summary.files_downloaded} 份课件、跳过 {summary.files_skipped} 份、"
                    f"归档 {summary.notices_saved} 条公告与 {summary.homeworks_saved} 次作业。"
                ),
                progress=1.0,
            )
        )
        return summary

    def _sync_one_course(
        self,
        course: Course,
        base_out: Path,
        options: SyncOptions,
        summary: SyncSummary,
        emit: EventCallback,
        prog_base: float,
        prog_span: float,
    ) -> Path:
        course_tag = f"{course.name}_{course.course_number}" if course.course_number else course.name
        if options.flat_output:
            course_dir = base_out / sanitize_filename(course_tag)
        else:
            sem_folder = sanitize_filename(course.semester_id or "未分学期")
            course_dir = base_out / sem_folder / sanitize_filename(course_tag)
        course_dir.mkdir(parents=True, exist_ok=True)
        manifest = self._load_manifest(course_dir)

        emit(
            SyncEvent(
                kind="course",
                course_id=course.id,
                course_name=course.name,
                message=f"正在同步课程：{course.name}（{course.course_number}-{course.course_index}）",
                progress=prog_base,
            )
        )

        course_info: CourseInfo | None = None
        notices: list[Notice] = []
        files: list[CourseFile] = []
        hw_details: list[HomeworkDetail] = []
        discussions: list[Discussion] = []

        # 1. Course info
        if options.include_info:
            emit(
                SyncEvent(
                    kind="step",
                    course_id=course.id,
                    course_name=course.name,
                    message="拉取课程信息...",
                    progress=prog_base + prog_span * 0.08,
                )
            )
            course_info = self.client.get_course_info(course.id)
            self._write_course_info(course, course_info, course_dir / "00_课程信息与公告")

        # 2. Notices + embedded images + attachments
        if options.include_notices:
            emit(
                SyncEvent(
                    kind="step",
                    course_id=course.id,
                    course_name=course.name,
                    message="拉取课程公告、内嵌图片与附件...",
                    progress=prog_base + prog_span * 0.20,
                )
            )
            notices = self.client.get_notices(course.id)
            self._save_notices(course, notices, course_dir, course_dir / "00_课程信息与公告", manifest, options, summary, emit)

        # 3. Course files
        if options.include_files:
            emit(
                SyncEvent(
                    kind="step",
                    course_id=course.id,
                    course_name=course.name,
                    message="拉取课程文件列表...",
                    progress=prog_base + prog_span * 0.35,
                )
            )
            files = self.client.get_files(course.id)
            self._save_files(
                course,
                files,
                course_dir,
                course_dir / "01_课件",
                manifest,
                options,
                summary,
                emit,
                prog_base + prog_span * 0.35,
                prog_span * 0.40,
            )

        # 4. Homeworks + details + attachments
        if options.include_homeworks:
            emit(
                SyncEvent(
                    kind="step",
                    course_id=course.id,
                    course_name=course.name,
                    message="拉取课程作业详情与附件...",
                    progress=prog_base + prog_span * 0.78,
                )
            )
            hws = self.client.get_homeworks(course.id)
            for hw in hws:
                detail = self.client.get_homework_detail(hw)
                hw_details.append(detail)
            self._save_homeworks(course, hw_details, course_dir, course_dir / "02_作业", manifest, options, summary, emit)

        # 5. Discussions
        if options.include_discussions:
            emit(
                SyncEvent(
                    kind="step",
                    course_id=course.id,
                    course_name=course.name,
                    message="拉取课程讨论...",
                    progress=prog_base + prog_span * 0.92,
                )
            )
            discussions = self.client.get_discussions(course.id)
            if discussions:
                self._save_discussions(course, discussions, course_dir / "03_讨论与答疑")
                summary.discussions_saved += len(discussions)

        # 6. Auto-generate README.md & save manifest
        self._write_course_readme(course, course_info, notices, files, hw_details, discussions, course_dir)
        manifest["last_synced_at"] = datetime.now().isoformat(timespec="seconds")
        manifest["course"] = course.to_dict()
        self._save_manifest(course_dir, manifest)

        return course_dir

    # ------------------------------------------------------------------
    # Section writers
    # ------------------------------------------------------------------

    def _write_course_info(self, course: Course, info: CourseInfo, out_dir: Path) -> None:
        out_dir.mkdir(parents=True, exist_ok=True)
        lines = [
            f"# {course.name} — 课程信息",
            "",
            f"> 同步时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} · 课号：`{course.course_number}-{course.course_index}`",
            "",
            "| 项目 | 内容 |",
            "|---|---|",
            f"| 课程名称 | {course.name} |",
            f"| 英文名称 | {course.english_name or '—'} |",
            f"| 学期 | {course.semester_id} |",
            f"| 主讲教师 | {info.teacher or course.teacher_name or '—'} |",
            f"| 学分 / 学时 | {info.credits or '—'} / {info.hours or '—'} |",
            f"| 上课时间地点 | {course.time_location or '—'} |",
            f"| Open Office Hour | {info.office_hour or '—'} |",
            "",
        ]
        for heading, val in [
            ("中文课程简介", info.description_zh),
            ("英文课程简介", info.description_en),
            ("进度安排", info.schedule),
            ("考核方式", info.grading),
            ("教材及参考书", info.textbooks),
        ]:
            if val:
                lines.extend([f"## {heading}", "", val, ""])
        (out_dir / "课程信息.md").write_text("\n".join(lines), encoding="utf-8")

    def _save_notices(
        self,
        course: Course,
        notices: list[Notice],
        course_dir: Path,
        out_dir: Path,
        manifest: dict,
        options: SyncOptions,
        summary: SyncSummary,
        emit: EventCallback,
    ) -> None:
        out_dir.mkdir(parents=True, exist_ok=True)
        per_notice_dir = out_dir / "公告"
        media_dir = out_dir / "公告附件与图片"
        per_notice_dir.mkdir(parents=True, exist_ok=True)
        dl_records = manifest.setdefault("downloads", {})

        combined: list[str] = [
            f"# {course.name} — 课程公告汇总（共 {len(notices)} 条）",
            "",
            f"> 同步时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            "",
        ]

        for idx, n in enumerate(notices, 1):
            date_prefix = (n.publish_time or "")[:10] or f"{idx:02d}"
            stem = sanitize_filename(f"{date_prefix}_{n.title}", fallback=f"notice_{idx}")
            local_md = n.content_markdown
            local_media_links: list[str] = []

            # Download embedded images and rewrite links to local relative paths
            for img_idx, img_url in enumerate(n.embedded_image_urls, 1):
                if img_url.startswith("data:"):
                    continue
                key = f"notice_img:{n.id}:{img_idx}"
                preferred = f"{stem}_图{img_idx}"
                saved_path = self._download_cached(
                    key=key,
                    url=img_url,
                    course_dir=course_dir,
                    dest_dir=media_dir,
                    preferred_filename=preferred,
                    manifest_downloads=dl_records,
                    options=options,
                    summary=summary,
                    emit=emit,
                    course=course,
                    label=f"公告图片: {n.title}",
                    is_attachment=True,
                )
                if saved_path:
                    rel_from_notice = f"../公告附件与图片/{saved_path.name}"
                    rel_from_summary = f"公告附件与图片/{saved_path.name}"
                    local_md = local_md.replace(img_url, rel_from_notice)
                    local_media_links.append((saved_path.name, rel_from_summary))

            # Download notice attachment if present
            att_rel_summary = ""
            if n.attachment_url and n.attachment_name:
                key = f"notice_att:{n.id}"
                saved_att = self._download_cached(
                    key=key,
                    url=n.attachment_url,
                    course_dir=course_dir,
                    dest_dir=media_dir,
                    preferred_filename=f"{stem}_{n.attachment_name}",
                    manifest_downloads=dl_records,
                    options=options,
                    summary=summary,
                    emit=emit,
                    course=course,
                    label=f"公告附件: {n.attachment_name}",
                    is_attachment=True,
                )
                if saved_att:
                    att_rel_summary = f"公告附件与图片/{saved_att.name}"

            # Write individual notice markdown
            item_lines = [
                f"# {n.title}",
                "",
                f"- **发布者**：{n.publisher or '—'}",
                f"- **发布时间**：{n.publish_time or '—'}",
                "",
                local_md or "*（无正文内容）*",
                "",
            ]
            if att_rel_summary:
                item_lines.append(f"- **公告附件**：[{n.attachment_name}](../{att_rel_summary})")
            (per_notice_dir / f"{stem}.md").write_text("\n".join(item_lines), encoding="utf-8")

            # Append to combined markdown
            summary_md = n.content_markdown
            for img_idx, img_url in enumerate(n.embedded_image_urls, 1):
                if img_idx - 1 < len(local_media_links):
                    summary_md = summary_md.replace(img_url, local_media_links[img_idx - 1][1])
            combined.extend(
                [
                    f"## {idx}. {n.title}",
                    "",
                    f"- **发布者 / 时间**：{n.publisher or '—'} · `{n.publish_time or '—'}`",
                    "",
                    summary_md or "*（无正文内容）*",
                    "",
                ]
            )
            if att_rel_summary:
                combined.extend([f"- **公告附件**：[{n.attachment_name}]({att_rel_summary})", ""])
            summary.notices_saved += 1

        (out_dir / "公告汇总.md").write_text("\n".join(combined), encoding="utf-8")

    def _save_files(
        self,
        course: Course,
        files: list[CourseFile],
        course_dir: Path,
        out_dir: Path,
        manifest: dict,
        options: SyncOptions,
        summary: SyncSummary,
        emit: EventCallback,
        prog_base: float,
        prog_span: float,
    ) -> None:
        out_dir.mkdir(parents=True, exist_ok=True)
        dl_records = manifest.setdefault("downloads", {})
        total = max(len(files), 1)
        max_bytes = options.max_file_size_mb * 1024 * 1024 if options.max_file_size_mb > 0 else 0

        for idx, cf in enumerate(files):
            cat_dir = out_dir / sanitize_filename(cf.category_title or "课件")
            key = f"file:{cf.file_id}"
            label = f"{cf.title}.{cf.file_type}" if cf.file_type and not cf.title.endswith(f".{cf.file_type}") else cf.title

            if max_bytes and cf.size_bytes > max_bytes:
                summary.files_skipped += 1
                emit(
                    SyncEvent(
                        kind="file_skip",
                        course_id=course.id,
                        course_name=course.name,
                        item=label,
                        message=f"跳过超大文件（超过 {options.max_file_size_mb} MB 限制）：{label}",
                        progress=prog_base + prog_span * ((idx + 1) / total),
                    )
                )
                continue

            # Check incremental skip via manifest (supports portable relative paths & moved folders)
            existing = dl_records.get(key)
            if options.skip_existing and existing:
                old_path = self._resolve_manifest_path(course_dir, str(existing.get("path", "")))
                if old_path.exists() and (cf.size_bytes == 0 or old_path.stat().st_size == cf.size_bytes):
                    existing["path"] = self._to_manifest_path(course_dir, old_path)
                    summary.files_skipped += 1
                    emit(
                        SyncEvent(
                            kind="file_skip",
                            course_id=course.id,
                            course_name=course.name,
                            item=old_path.name,
                            message=f"已存在跳过：{old_path.name}",
                            progress=prog_base + prog_span * ((idx + 1) / total),
                        )
                    )
                    continue

            emit(
                SyncEvent(
                    kind="file_start",
                    course_id=course.id,
                    course_name=course.name,
                    item=label,
                    message=f"下载课件 ({idx + 1}/{len(files)})：{label}",
                    progress=prog_base + prog_span * (idx / total),
                    bytes_total=cf.size_bytes,
                )
            )

            def _progress(done: int, total_b: int, _label: str = label, _idx: int = idx) -> None:
                frac = (done / total_b) if total_b > 0 else 0.0
                emit(
                    SyncEvent(
                        kind="file_progress",
                        course_id=course.id,
                        course_name=course.name,
                        item=_label,
                        message=f"下载中：{_label}",
                        progress=prog_base + prog_span * ((_idx + frac) / total),
                        bytes_done=done,
                        bytes_total=total_b or cf.size_bytes,
                    )
                )

            try:
                saved_path, size_written = self.client.download_file(
                    cf.download_url,
                    dest_dir=cat_dir,
                    preferred_filename=None,  # Prefer exact original filename from Content-Disposition
                    progress_cb=_progress,
                    expected_size=cf.size_bytes,
                )
                dl_records[key] = {
                    "path": self._to_manifest_path(course_dir, saved_path),
                    "size": size_written,
                    "title": cf.title,
                    "upload_time": cf.upload_time,
                }
                summary.files_downloaded += 1
                summary.bytes_downloaded += size_written
                emit(
                    SyncEvent(
                        kind="file_done",
                        course_id=course.id,
                        course_name=course.name,
                        item=saved_path.name,
                        message=f"已下载：{saved_path.name} ({size_written / 1024 / 1024:.2f} MB)",
                        progress=prog_base + prog_span * ((idx + 1) / total),
                        bytes_done=size_written,
                        bytes_total=size_written,
                    )
                )
            except Exception as exc:
                msg = f"[{course.name}] 课件下载失败 ({label}): {exc}"
                summary.errors.append(msg)
                emit(SyncEvent(kind="warn", course_id=course.id, course_name=course.name, item=label, message=msg))

    def _save_homeworks(
        self,
        course: Course,
        details: list[HomeworkDetail],
        course_dir: Path,
        out_dir: Path,
        manifest: dict,
        options: SyncOptions,
        summary: SyncSummary,
        emit: EventCallback,
    ) -> None:
        out_dir.mkdir(parents=True, exist_ok=True)
        dl_records = manifest.setdefault("downloads", {})

        for idx, d in enumerate(details, 1):
            hw = d.homework
            prefix = f"{hw.index:02d}" if hw.index > 0 else f"{idx:02d}"
            hw_dir = out_dir / sanitize_filename(f"{prefix}_{hw.title}")
            hw_dir.mkdir(parents=True, exist_ok=True)

            saved_att_links: list[tuple[str, str]] = []
            for a_idx, att in enumerate(d.attachments, 1):
                saved = self._download_cached(
                    key=f"hw_att:{hw.id}:{a_idx}",
                    url=att.url,
                    course_dir=course_dir,
                    dest_dir=hw_dir / "题目附件",
                    preferred_filename=att.name if att.name != "attachment" else None,
                    manifest_downloads=dl_records,
                    options=options,
                    summary=summary,
                    emit=emit,
                    course=course,
                    label=f"作业附件: {att.name}",
                    is_attachment=True,
                )
                if saved:
                    saved_att_links.append((saved.name, f"题目附件/{saved.name}"))

            saved_sub_links: list[tuple[str, str]] = []
            if options.include_submitted_files:
                for s_idx, att in enumerate(d.submitted_attachments, 1):
                    saved = self._download_cached(
                        key=f"hw_sub:{hw.id}:{s_idx}",
                        url=att.url,
                        course_dir=course_dir,
                        dest_dir=hw_dir / "我的提交",
                        preferred_filename=hw.submitted_filename or (att.name if att.name != "attachment" else None),
                        manifest_downloads=dl_records,
                        options=options,
                        summary=summary,
                        emit=emit,
                        course=course,
                        label=f"已提交文件: {hw.submitted_filename or att.name}",
                        is_attachment=True,
                    )
                    if saved:
                        saved_sub_links.append((saved.name, f"我的提交/{saved.name}"))

            saved_ans_links: list[tuple[str, str]] = []
            for ans_idx, att in enumerate(d.answer_attachments + d.grade_attachments, 1):
                saved = self._download_cached(
                    key=f"hw_ans:{hw.id}:{ans_idx}",
                    url=att.url,
                    course_dir=course_dir,
                    dest_dir=hw_dir / "答案与批改",
                    preferred_filename=att.name if att.name != "attachment" else None,
                    manifest_downloads=dl_records,
                    options=options,
                    summary=summary,
                    emit=emit,
                    course=course,
                    label=f"答案/批改附件: {att.name}",
                    is_attachment=True,
                )
                if saved:
                    saved_ans_links.append((saved.name, f"答案与批改/{saved.name}"))

            status_cn = {"unsubmitted": "未提交", "submitted": "已提交未批改", "graded": "已批改"}.get(
                hw.status, hw.status
            )
            lines = [
                f"# {hw.title}",
                "",
                "| 项目 | 内容 |",
                "|---|---|",
                f"| 状态 | {status_cn} |",
                f"| 完成方式 | {hw.completion_mode or '—'} |",
                f"| 生效时间 | {hw.start_time or '—'} |",
                f"| 截止时间 | {hw.deadline or '—'} |",
                f"| 补交截止 | {hw.late_deadline or '—'} |",
                f"| 提交时间 | {hw.submit_time or '—'} |",
                f"| 成绩 / 等级 | {hw.grade or hw.grade_level or '—'} |",
                "",
                "## 作业说明",
                "",
                d.description_markdown or "*（网络学堂正文为空，请查看题目附件）*",
                "",
            ]
            if saved_att_links:
                lines.append("## 题目附件")
                lines.append("")
                for name, rel in saved_att_links:
                    lines.append(f"- [{name}]({rel})")
                lines.append("")
            if saved_sub_links:
                lines.append("## 我的提交")
                lines.append("")
                for name, rel in saved_sub_links:
                    lines.append(f"- [{name}]({rel})")
                lines.append("")
            if d.answer_description or hw.grade_comment or saved_ans_links:
                lines.append("## 答案与批改")
                lines.append("")
                if d.answer_description:
                    lines.extend([d.answer_description, ""])
                if hw.grade_comment:
                    lines.extend([f"**教师评语**：{hw.grade_comment}", ""])
                for name, rel in saved_ans_links:
                    lines.append(f"- [{name}]({rel})")
                lines.append("")

            (hw_dir / "作业详情.md").write_text("\n".join(lines), encoding="utf-8")
            summary.homeworks_saved += 1

    def _save_discussions(self, course: Course, discussions: list[Discussion], out_dir: Path) -> None:
        out_dir.mkdir(parents=True, exist_ok=True)
        lines = [
            f"# {course.name} — 课程讨论列表（共 {len(discussions)} 条）",
            "",
            "| 标题 | 发帖人 | 发布时间 | 回复 / 浏览 | 最后回复 |",
            "|---|---|---|---:|---|",
        ]
        for d in discussions:
            lines.append(
                f"| {d.title} | {d.author} | {d.publish_time} | {d.reply_count} / {d.visit_count} | {d.last_reply_time} |"
            )
        (out_dir / "讨论汇总.md").write_text("\n".join(lines), encoding="utf-8")

    def _write_course_readme(
        self,
        course: Course,
        info: CourseInfo | None,
        notices: list[Notice],
        files: list[CourseFile],
        hw_details: list[HomeworkDetail],
        discussions: list[Discussion],
        course_dir: Path,
    ) -> None:
        lines = [
            f"# {course.name}（{course.course_number}-{course.course_index}）",
            "",
            f"> 学期：`{course.semester_id}` · 教师：{course.teacher_name or (info.teacher if info else '—')} · "
            f"同步时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
            "",
            f"- 上课时间地点：{course.time_location or '—'}",
            f"- 已同步内容：{len(notices)} 条公告 · {len(files)} 份课件 · {len(hw_details)} 次作业 · {len(discussions)} 条讨论",
            "",
            "## 目录导航",
            "",
            "- `00_课程信息与公告/`：课程信息、公告全文与内嵌图片/附件",
            "- `01_课件/`：按网络学堂分类整理的原始课件文件",
            "- `02_作业/`：每次作业的题目说明、题目附件、本人提交及批改记录",
            "- `03_讨论与答疑/`：课程讨论区归档（如有帖子）",
            "",
        ]
        if hw_details:
            lines.extend(
                [
                    "## 作业一览",
                    "",
                    "| 序号 | 作业题目 | 状态 | 截止时间 |",
                    "|---:|---|---|---|",
                ]
            )
            status_map = {"unsubmitted": "未提交", "submitted": "已提交", "graded": "已批改"}
            for idx, d in enumerate(hw_details, 1):
                hw = d.homework
                lines.append(
                    f"| {hw.index or idx} | {hw.title} | {status_map.get(hw.status, hw.status)} | {hw.deadline or '—'} |"
                )
            lines.append("")

        (course_dir / "README.md").write_text("\n".join(lines), encoding="utf-8")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _resolve_manifest_path(self, course_dir: Path, stored_path: str) -> Path:
        if not stored_path:
            return course_dir / "__missing__"
        p = Path(stored_path)
        if not p.is_absolute():
            return course_dir / p
        if p.exists():
            return p
        # Backward compatibility when a previously archived course directory was moved
        parts = p.parts
        for marker in ("00_课程信息与公告", "01_课件", "02_作业", "03_讨论与答疑"):
            if marker in parts:
                idx = parts.index(marker)
                candidate = course_dir.joinpath(*parts[idx:])
                if candidate.exists():
                    return candidate
        return p

    def _to_manifest_path(self, course_dir: Path, saved_path: Path) -> str:
        try:
            return saved_path.resolve().relative_to(course_dir.resolve()).as_posix()
        except ValueError:
            return str(saved_path)

    def _download_cached(
        self,
        key: str,
        url: str,
        course_dir: Path,
        dest_dir: Path,
        preferred_filename: str | None,
        manifest_downloads: dict,
        options: SyncOptions,
        summary: SyncSummary,
        emit: EventCallback,
        course: Course,
        label: str,
        is_attachment: bool = False,
    ) -> Path | None:
        existing = manifest_downloads.get(key)
        if options.skip_existing and existing:
            p = self._resolve_manifest_path(course_dir, str(existing.get("path", "")))
            expected_sz = int(existing.get("size") or 0)
            if p.exists() and p.stat().st_size > 0 and (expected_sz == 0 or p.stat().st_size == expected_sz):
                existing["path"] = self._to_manifest_path(course_dir, p)
                return p
        try:
            saved_path, size_written = self.client.download_file(
                url, dest_dir=dest_dir, preferred_filename=preferred_filename
            )
            manifest_downloads[key] = {"path": self._to_manifest_path(course_dir, saved_path), "size": size_written}
            summary.bytes_downloaded += size_written
            if is_attachment:
                summary.attachments_downloaded += 1
            emit(
                SyncEvent(
                    kind="file_done",
                    course_id=course.id,
                    course_name=course.name,
                    item=saved_path.name,
                    message=f"已下载 {label} -> {saved_path.name}",
                    bytes_done=size_written,
                    bytes_total=size_written,
                )
            )
            return saved_path
        except Exception as exc:
            msg = f"[{course.name}] 下载失败 ({label}): {exc}"
            summary.errors.append(msg)
            emit(SyncEvent(kind="warn", course_id=course.id, course_name=course.name, item=label, message=msg))
            return None

    def _load_manifest(self, course_dir: Path) -> dict:
        p = course_dir / self.MANIFEST_NAME
        if not p.exists():
            return {"downloads": {}}
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return {"downloads": {}}

    def _save_manifest(self, course_dir: Path, manifest: dict) -> None:
        p = course_dir / self.MANIFEST_NAME
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(p)
