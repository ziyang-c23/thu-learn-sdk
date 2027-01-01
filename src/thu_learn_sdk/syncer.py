"""Incremental full-course archival syncer built on top of LearnClient."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Callable

from .client import LearnClient
from .cloud import TsinghuaCloudClient, extract_cloud_links, extract_git_links
from .coursex import CourseXClient
from .html_utils import sanitize_filename
from .layout import ALL_SECTION_MARKERS, CourseLayout, ensure_course_skeleton, ensure_gitkeep, get_layout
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
    YuketangCourse,
    YuketangSyncOptions,
    YuketangSyncSummary,
)
from .yuketang import YuketangClient, YuketangSyncer

EventCallback = Callable[[SyncEvent], None]

_EN_CATEGORY_MAP = {
    "电子教案": "Courseware",
    "教学课件": "Slides",
    "课件": "Courseware",
    "课程文件": "Course_Files",
    "参考资料": "References",
    "授课资料": "Lecture_Materials",
    "作业资料": "Assignment_Materials",
    "实验资料": "Lab_Materials",
    "未分类": "Uncategorized",
}


class CourseSyncer:
    """Download and organize complete Web Learning (+ Rain Classroom) course archives."""

    MANIFEST_NAME = ".thu_learn_manifest.json"

    def __init__(
        self,
        client: LearnClient,
        yuketang_client: YuketangClient | None = None,
    ) -> None:
        self.client = client
        self.yuketang_client = yuketang_client

    @staticmethod
    def _localize_category(title: str, layout: CourseLayout) -> str:
        raw = (title or "").strip()
        if layout.lang == "en":
            mapped = _EN_CATEGORY_MAP.get(raw, raw or layout.default_file_category)
            return sanitize_filename(mapped, fallback=layout.default_file_category)
        return sanitize_filename(raw or layout.default_file_category, fallback=layout.default_file_category)

    def sync_courses(
        self,
        courses: list[Course],
        options: SyncOptions,
        on_event: EventCallback | None = None,
    ) -> SyncSummary:
        emit = on_event or (lambda _ev: None)
        layout = get_layout(options.language)
        is_en = layout.lang == "en"
        base_out = Path(options.output_dir).expanduser().resolve()
        base_out.mkdir(parents=True, exist_ok=True)
        summary = SyncSummary(output_dir=str(base_out))

        emit(
            SyncEvent(
                kind="start",
                message=(
                    f"Starting sync for {len(courses)} course(s) to {base_out} (lang=en)"
                    if is_en
                    else f"开始同步 {len(courses)} 门课程至 {base_out}"
                ),
                progress=0.0,
            )
        )

        # Switch Web Learning site language while syncing, and restore previous setting afterward
        prev_lang: str | None = None
        switched_remote = False
        if hasattr(self.client, "set_language"):
            prev_lang = getattr(self.client, "language", "zh")
            if is_en or prev_lang != layout.lang:
                try:
                    self.client.set_language(layout.lang, remote=True)
                    switched_remote = True
                except Exception:
                    switched_remote = False

        # Prepare Rain Classroom (荷塘雨课堂) course list once if enabled
        ykt_client: YuketangClient | None = None
        ykt_courses: list[YuketangCourse] = []
        ykt_error: str = ""
        if options.include_yuketang:
            ykt_client = self.yuketang_client or YuketangClient()
            try:
                if self.yuketang_client is None:
                    ykt_client.load_saved_session()
                ykt_courses = ykt_client.get_courses()
            except Exception as exc:
                ykt_error = str(exc)
                emit(
                    SyncEvent(
                        kind="warn",
                        message=(
                            f"Rain Classroom unavailable (skipped): {exc}"
                            if is_en
                            else f"荷塘雨课堂未登录或不可用（将跳过雨课堂同步）：{exc}"
                        ),
                    )
                )

        total_courses = max(len(courses), 1)
        try:
            for idx, course in enumerate(courses):
                course_prog_base = idx / total_courses
                course_prog_span = 1.0 / total_courses
                cname = course.display_name(layout.lang)
                try:
                    course_dir = self._sync_one_course(
                        course=course,
                        base_out=base_out,
                        options=options,
                        layout=layout,
                        summary=summary,
                        emit=emit,
                        prog_base=course_prog_base,
                        prog_span=course_prog_span,
                        ykt_client=ykt_client if not ykt_error else None,
                        ykt_courses=ykt_courses,
                        ykt_error=ykt_error,
                    )
                    summary.courses_synced += 1
                    summary.course_dirs.append(str(course_dir))
                except Exception as exc:
                    err_msg = f"[{cname}] Sync failed: {exc}" if is_en else f"[{cname}] 同步失败: {exc}"
                    summary.errors.append(err_msg)
                    emit(
                        SyncEvent(
                            kind="error",
                            course_id=course.id,
                            course_name=cname,
                            message=err_msg,
                            progress=course_prog_base + course_prog_span,
                        )
                    )
        finally:
            if switched_remote and prev_lang is not None and prev_lang != layout.lang:
                try:
                    self.client.set_language(prev_lang, remote=True)
                except Exception:
                    pass

        emit(
            SyncEvent(
                kind="done",
                message=(
                    (
                        f"Sync complete: {summary.courses_synced}/{len(courses)} course(s), "
                        f"{summary.files_downloaded} file(s) downloaded, {summary.files_skipped} skipped, "
                        f"{summary.notices_saved} notice(s) and {summary.homeworks_saved} assignment(s) archived."
                    )
                    if is_en
                    else (
                        f"同步完成：{summary.courses_synced}/{len(courses)} 门课，"
                        f"下载 {summary.files_downloaded} 份课件、跳过 {summary.files_skipped} 份、"
                        f"归档 {summary.notices_saved} 条公告与 {summary.homeworks_saved} 次作业。"
                    )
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
        layout: CourseLayout,
        summary: SyncSummary,
        emit: EventCallback,
        prog_base: float,
        prog_span: float,
        ykt_client: YuketangClient | None = None,
        ykt_courses: list[YuketangCourse] | None = None,
        ykt_error: str = "",
    ) -> Path:
        is_en = layout.lang == "en"
        cname = course.display_name(layout.lang)
        course_tag = f"{cname}_{course.course_number}" if course.course_number else cname
        if options.flat_output:
            course_dir = base_out / sanitize_filename(course_tag)
        else:
            sem_folder = sanitize_filename(course.semester_id or layout.unassigned_semester)
            course_dir = base_out / sem_folder / sanitize_filename(course_tag)
        ensure_course_skeleton(course_dir, layout)
        manifest = self._load_manifest(course_dir)
        prev_sem = str((manifest.get("course") or {}).get("semester_id") or "")
        is_cross_semester_merge = bool(
            options.flat_output and prev_sem and course.semester_id and prev_sem != course.semester_id
        )

        emit(
            SyncEvent(
                kind="course",
                course_id=course.id,
                course_name=cname,
                message=(
                    f"Syncing course: {cname} ({course.course_number}-{course.course_index})"
                    if is_en
                    else f"正在同步课程：{cname}（{course.course_number}-{course.course_index}）"
                ),
                progress=prog_base,
            )
        )

        course_info: CourseInfo | None = None
        notices: list[Notice] = []
        files: list[CourseFile] = []
        hw_details: list[HomeworkDetail] = []
        discussions: list[Discussion] = []

        # 1. Course info -> 00_课程信息/网络学堂_课程信息.md
        if options.include_info:
            emit(
                SyncEvent(
                    kind="step",
                    course_id=course.id,
                    course_name=cname,
                    message="Fetching course info..." if is_en else "拉取课程信息...",
                    progress=prog_base + prog_span * 0.08,
                )
            )
            course_info = self.client.get_course_info(course.id)
            self._write_course_info(
                course,
                course_info,
                course_dir / layout.dir_info,
                layout,
                semester_suffix=course.semester_id if is_cross_semester_merge else "",
            )

        # 2. Notices -> 01_公告/网络学堂/
        if options.include_notices:
            emit(
                SyncEvent(
                    kind="step",
                    course_id=course.id,
                    course_name=cname,
                    message="Fetching notices, embedded images, and attachments..." if is_en else "拉取课程公告、内嵌图片与附件...",
                    progress=prog_base + prog_span * 0.20,
                )
            )
            notices = self.client.get_notices(course.id)
            self._save_notices(
                course,
                notices,
                course_dir,
                course_dir / layout.dir_notices / layout.src_learn,
                manifest,
                options,
                layout,
                summary,
                emit,
            )

        # 3. Course files -> 02_课件与资料/网络学堂/<分类>/
        if options.include_files:
            emit(
                SyncEvent(
                    kind="step",
                    course_id=course.id,
                    course_name=cname,
                    message="Fetching courseware list..." if is_en else "拉取课程文件列表...",
                    progress=prog_base + prog_span * 0.35,
                )
            )
            files = self.client.get_files(course.id)
            self._save_files(
                course,
                files,
                course_dir,
                course_dir / layout.dir_courseware / layout.src_learn,
                manifest,
                options,
                layout,
                summary,
                emit,
                prog_base + prog_span * 0.35,
                prog_span * 0.38,
            )

        # 4. Homeworks -> 03_作业与测验/网络学堂/
        if options.include_homeworks:
            emit(
                SyncEvent(
                    kind="step",
                    course_id=course.id,
                    course_name=cname,
                    message="Fetching assignments and attachments..." if is_en else "拉取课程作业详情与附件...",
                    progress=prog_base + prog_span * 0.76,
                )
            )
            try:
                hws = self.client.get_homeworks(course.id, lang=layout.lang)
            except TypeError:
                hws = self.client.get_homeworks(course.id)
            for hw in hws:
                detail = self.client.get_homework_detail(hw)
                hw_details.append(detail)
            self._save_homeworks(
                course,
                hw_details,
                course_dir,
                course_dir / layout.dir_assignments / layout.src_learn,
                manifest,
                options,
                layout,
                summary,
                emit,
            )

        # 5. Discussions -> 05_讨论与答疑/
        if options.include_discussions:
            emit(
                SyncEvent(
                    kind="step",
                    course_id=course.id,
                    course_name=cname,
                    message="Fetching discussions..." if is_en else "拉取课程讨论...",
                    progress=prog_base + prog_span * 0.86,
                )
            )
            discussions = self.client.get_discussions(course.id)
            self._save_discussions(course, discussions, course_dir / layout.dir_discussions, layout)
            summary.discussions_saved += len(discussions)

        # 6. Matched Tsinghua Rain Classroom -> merged directly into 00~04 under 雨课堂/ (yuketang/)
        matched_ykt: YuketangCourse | None = None
        ykt_sum: YuketangSyncSummary | None = None
        if options.include_yuketang:
            if ykt_client is not None:
                matched_ykt = YuketangClient.match_classroom(course, ykt_courses or [])
            if ykt_client is not None and matched_ykt is not None:
                emit(
                    SyncEvent(
                        kind="step",
                        course_id=course.id,
                        course_name=cname,
                        message=(
                            f"Syncing linked Rain Classroom: {matched_ykt.classroom_name} ({matched_ykt.classroom_id})..."
                            if is_en
                            else f"同步关联荷塘雨课堂：{matched_ykt.classroom_name}（{matched_ykt.classroom_id}）..."
                        ),
                        progress=prog_base + prog_span * 0.90,
                    )
                )
                ykt_opts = YuketangSyncOptions(
                    output_dir=str(course_dir),
                    download_videos=options.yuketang_download_videos,
                    keep_slide_images=options.yuketang_keep_slide_images,
                    skip_existing=options.skip_existing,
                    max_file_size_mb=options.max_file_size_mb,
                    flat_output=True,
                    language=layout.lang,
                    video_workers=options.yuketang_video_workers,
                )
                ykt_sum = YuketangSyncer(ykt_client).sync_classroom_to_dir(
                    classroom=matched_ykt,
                    target_dir=course_dir,
                    options=ykt_opts,
                    emit=emit,
                    prog_base=prog_base + prog_span * 0.90,
                    prog_span=prog_span * 0.09,
                    write_readme=False,
                )
                summary.yuketang_lessons_synced += ykt_sum.lessons_synced
                summary.yuketang_pdfs_created += ykt_sum.pdfs_created
                summary.yuketang_videos_downloaded += ykt_sum.videos_downloaded
                summary.bytes_downloaded += ykt_sum.bytes_downloaded
                summary.errors.extend(ykt_sum.errors)
            else:
                reason = (
                    (f"Rain Classroom unavailable: {ykt_error}" if ykt_error else "No matching Rain Classroom found for this course.")
                    if is_en
                    else (f"荷塘雨课堂未连接：{ykt_error}" if ykt_error else "未在荷塘雨课堂中匹配到对应的班级。")
                )
                (course_dir / layout.dir_info / layout.file_ykt_info).write_text(
                    (f"# {cname} — Rain Classroom\n\n*({reason})*\n" if is_en else f"# {cname} — 荷塘雨课堂\n\n*（{reason}）*\n"),
                    encoding="utf-8",
                )

        # 7. Auto-generate unified README.md & save manifest
        # 7. Optional courseX catalog enrichment -> 00_课程信息/courseX_课程档案.md
        if options.include_coursex:
            try:
                CourseXClient().enrich_course_dir(course_dir, language=layout.lang)
            except Exception as exc:
                emit(SyncEvent(kind="warn", course_id=course.id, course_name=cname, message=f"courseX skipped: {exc}"))

        # 8. Optional Tsinghua Cloud & Git repo links auto-archival from notices & assignments
        if options.include_cloud_links:
            self._archive_external_links(course_dir, notices, hw_details, options, layout, summary, emit)

        # 9. Unified course README & portable manifest (preserve existing README on cross-semester flat merge)
        if not (is_cross_semester_merge and (course_dir / "README.md").exists()):
            self._write_course_readme(
                course,
                course_info,
                notices,
                files,
                hw_details,
                discussions,
                course_dir,
                layout,
                include_yuketang=options.include_yuketang,
                matched_ykt=matched_ykt,
                ykt_summary=ykt_sum,
            )
        manifest["last_synced_at"] = datetime.now().isoformat(timespec="seconds")
        manifest["language"] = layout.lang
        manifest["layout_version"] = 2
        if is_cross_semester_merge:
            extra_sems = list(manifest.get("merged_semesters") or [])
            if course.semester_id and course.semester_id not in extra_sems:
                extra_sems.append(course.semester_id)
            manifest["merged_semesters"] = extra_sems
        else:
            manifest["course"] = course.to_dict()
        self._save_manifest(course_dir, manifest)
        ensure_gitkeep(course_dir)

        return course_dir

    def _archive_external_links(
        self,
        course_dir: Path,
        notices: list[Notice],
        hw_details: list[HomeworkDetail],
        options: SyncOptions,
        layout: CourseLayout,
        summary: SyncSummary,
        emit: EventCallback,
    ) -> None:
        is_en = layout.lang == "en"
        corpus_parts: list[str] = []
        for n in notices:
            corpus_parts.append(n.content_markdown or "")
        for hd in hw_details:
            corpus_parts.append(hd.description_markdown or "")
        corpus = "\n".join(corpus_parts)

        cloud_links = extract_cloud_links(corpus)
        git_links = extract_git_links(corpus)
        if cloud_links:
            cloud_client = TsinghuaCloudClient()
            cloud_root = course_dir / layout.dir_courseware / ("tsinghua_cloud" if is_en else "清华云盘")
            for cl in cloud_links:
                res = cloud_client.download_share(
                    cl,
                    dest_dir=cloud_root / sanitize_filename(cl.token),
                    skip_existing=options.skip_existing,
                    max_file_size_mb=options.max_file_size_mb,
                )
                summary.files_downloaded += res.files_downloaded
                summary.files_skipped += res.files_skipped
                summary.bytes_downloaded += res.bytes_downloaded
                summary.errors.extend(res.errors)
        if cloud_links or git_links:
            ext_path = course_dir / layout.dir_courseware / ("external_links.md" if is_en else "课程外链与仓库.md")
            lines = ["# External Links & Repositories" if is_en else "# 课程外链与代码仓库", ""]
            if cloud_links:
                lines.append("## Tsinghua Cloud" if is_en else "## 清华云盘分享")
                lines.append("")
                for cl in cloud_links:
                    pwd_note = f" (password: `{cl.password}`)" if cl.password else ""
                    lines.append(f"- [{cl.url}]({cl.url}){pwd_note}")
                lines.append("")
            if git_links:
                lines.append("## Git Repositories" if is_en else "## 代码仓库")
                lines.append("")
                for gl in git_links:
                    lines.append(f"- [{gl}]({gl})")
                lines.append("")
            ext_path.write_text("\n".join(lines), encoding="utf-8")

    # ------------------------------------------------------------------
    # Section writers
    # ------------------------------------------------------------------

    def _write_course_info(
        self,
        course: Course,
        info: CourseInfo,
        out_dir: Path,
        layout: CourseLayout,
        semester_suffix: str = "",
    ) -> None:
        out_dir.mkdir(parents=True, exist_ok=True)
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        cname = course.display_name(layout.lang)

        if layout.lang == "en":
            lines = [
                f"# {cname} — Course Information (Web Learning)",
                "",
                f"> Synced at: {now_str} · Course No.: `{course.course_number}-{course.course_index}`",
                "",
                "| Field | Value |",
                "|---|---|",
                f"| Course Name (EN) | {course.english_name or course.name or '—'} |",
                f"| Course Name (ZH) | {course.name or '—'} |",
                f"| Semester | {course.semester_id} |",
                f"| Instructor | {info.teacher or course.teacher_name or '—'} |",
                f"| Credits / Hours | {info.credits or '—'} / {info.hours or '—'} |",
                f"| Schedule & Location | {course.time_location or '—'} |",
                f"| Open Office Hour | {info.office_hour or '—'} |",
                "",
            ]
            sections = [
                ("Course Description (English)", info.description_en),
                ("Course Description (Chinese)", info.description_zh),
                ("Course Schedule", info.schedule),
                ("Assessment Methods", info.grading),
                ("Textbooks & References", info.textbooks),
            ]
        else:
            lines = [
                f"# {cname} — 网络学堂课程信息",
                "",
                f"> 同步时间：{now_str} · 课号：`{course.course_number}-{course.course_index}`",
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
            sections = [
                ("中文课程简介", info.description_zh),
                ("英文课程简介", info.description_en),
                ("进度安排", info.schedule),
                ("考核方式", info.grading),
                ("教材及参考书", info.textbooks),
            ]

        for heading, val in sections:
            if val:
                lines.extend([f"## {heading}", "", val, ""])
        fname = layout.file_learn_info
        if semester_suffix:
            stem = Path(fname).stem
            suffix = Path(fname).suffix
            fname = f"{stem}_{sanitize_filename(semester_suffix)}{suffix}"
        (out_dir / fname).write_text("\n".join(lines), encoding="utf-8")

    def _save_notices(
        self,
        course: Course,
        notices: list[Notice],
        course_dir: Path,
        out_dir: Path,
        manifest: dict,
        options: SyncOptions,
        layout: CourseLayout,
        summary: SyncSummary,
        emit: EventCallback,
    ) -> None:
        is_en = layout.lang == "en"
        cname = course.display_name(layout.lang)
        out_dir.mkdir(parents=True, exist_ok=True)
        per_notice_dir = out_dir / layout.dir_notices_items
        media_dir = out_dir / layout.dir_notices_media
        per_notice_dir.mkdir(parents=True, exist_ok=True)
        media_dir.mkdir(parents=True, exist_ok=True)
        dl_records = manifest.setdefault("downloads", {})

        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        combined: list[str] = (
            [
                f"# {cname} — Web Learning Notices ({len(notices)} total)",
                "",
                f"> Synced at: {now_str}",
                "",
            ]
            if is_en
            else [
                f"# {cname} — 网络学堂公告汇总（共 {len(notices)} 条）",
                "",
                f"> 同步时间：{now_str}",
                "",
            ]
        )

        if not notices:
            combined.extend(["*(No notices.)*" if is_en else "*（当前暂无公告）*", ""])

        for idx, n in enumerate(notices, 1):
            date_prefix = (n.publish_time or "")[:10] or f"{idx:02d}"
            stem = sanitize_filename(f"{date_prefix}_{n.title}", fallback=f"notice_{idx}")
            local_md = n.content_markdown
            local_media_links: list[tuple[str, str]] = []

            for img_idx, img_url in enumerate(n.embedded_image_urls, 1):
                if img_url.startswith("data:"):
                    continue
                key = f"notice_img:{n.id}:{img_idx}"
                preferred = f"{stem}_{layout.img_suffix}{img_idx}"
                saved_path = self._download_cached(
                    key=key,
                    url=img_url,
                    course_dir=course_dir,
                    dest_dir=media_dir,
                    preferred_filename=preferred,
                    manifest_downloads=dl_records,
                    options=options,
                    layout=layout,
                    summary=summary,
                    emit=emit,
                    course=course,
                    label=(f"Notice image: {n.title}" if is_en else f"公告图片: {n.title}"),
                    is_attachment=True,
                )
                if saved_path:
                    rel_from_notice = f"../{layout.dir_notices_media}/{saved_path.name}"
                    rel_from_summary = f"{layout.dir_notices_media}/{saved_path.name}"
                    local_md = local_md.replace(img_url, rel_from_notice)
                    local_media_links.append((saved_path.name, rel_from_summary))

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
                    layout=layout,
                    summary=summary,
                    emit=emit,
                    course=course,
                    label=(f"Notice attachment: {n.attachment_name}" if is_en else f"公告附件: {n.attachment_name}"),
                    is_attachment=True,
                )
                if saved_att:
                    att_rel_summary = f"{layout.dir_notices_media}/{saved_att.name}"

            if is_en:
                item_lines = [
                    f"# {n.title}",
                    "",
                    f"- **Publisher**: {n.publisher or '—'}",
                    f"- **Published at**: {n.publish_time or '—'}",
                    "",
                    local_md or "*(No body text)*",
                    "",
                ]
                if att_rel_summary:
                    item_lines.append(f"- **Attachment**: [{n.attachment_name}](../{att_rel_summary})")
            else:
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

            summary_md = n.content_markdown
            for img_idx, img_url in enumerate(n.embedded_image_urls, 1):
                if img_idx - 1 < len(local_media_links):
                    summary_md = summary_md.replace(img_url, local_media_links[img_idx - 1][1])
            if is_en:
                combined.extend(
                    [
                        f"## {idx}. {n.title}",
                        "",
                        f"- **Publisher / Time**: {n.publisher or '—'} · `{n.publish_time or '—'}`",
                        "",
                        summary_md or "*(No body text)*",
                        "",
                    ]
                )
                if att_rel_summary:
                    combined.extend([f"- **Attachment**: [{n.attachment_name}]({att_rel_summary})", ""])
            else:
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

        (out_dir / layout.file_notices_summary).write_text("\n".join(combined), encoding="utf-8")

    def _save_files(
        self,
        course: Course,
        files: list[CourseFile],
        course_dir: Path,
        out_dir: Path,
        manifest: dict,
        options: SyncOptions,
        layout: CourseLayout,
        summary: SyncSummary,
        emit: EventCallback,
        prog_base: float,
        prog_span: float,
    ) -> None:
        is_en = layout.lang == "en"
        cname = course.display_name(layout.lang)
        out_dir.mkdir(parents=True, exist_ok=True)
        dl_records = manifest.setdefault("downloads", {})
        total = max(len(files), 1)
        max_bytes = options.max_file_size_mb * 1024 * 1024 if options.max_file_size_mb > 0 else 0

        for idx, cf in enumerate(files):
            cat_dir = out_dir / self._localize_category(cf.category_title, layout)
            key = f"file:{cf.file_id}"
            label = f"{cf.title}.{cf.file_type}" if cf.file_type and not cf.title.endswith(f".{cf.file_type}") else cf.title

            if max_bytes and cf.size_bytes > max_bytes:
                summary.files_skipped += 1
                emit(
                    SyncEvent(
                        kind="file_skip",
                        course_id=course.id,
                        course_name=cname,
                        item=label,
                        message=(
                            f"Skipped oversized file (> {options.max_file_size_mb} MB): {label}"
                            if is_en
                            else f"跳过超大文件（超过 {options.max_file_size_mb} MB 限制）：{label}"
                        ),
                        progress=prog_base + prog_span * ((idx + 1) / total),
                    )
                )
                continue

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
                            course_name=cname,
                            item=old_path.name,
                            message=(f"Skipped existing: {old_path.name}" if is_en else f"已存在跳过：{old_path.name}"),
                            progress=prog_base + prog_span * ((idx + 1) / total),
                        )
                    )
                    continue

            emit(
                SyncEvent(
                    kind="file_start",
                    course_id=course.id,
                    course_name=cname,
                    item=label,
                    message=(
                        f"Downloading file ({idx + 1}/{len(files)}): {label}"
                        if is_en
                        else f"下载课件 ({idx + 1}/{len(files)})：{label}"
                    ),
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
                        course_name=cname,
                        item=_label,
                        message=(f"Downloading: {_label}" if is_en else f"下载中：{_label}"),
                        progress=prog_base + prog_span * ((_idx + frac) / total),
                        bytes_done=done,
                        bytes_total=total_b or cf.size_bytes,
                    )
                )

            try:
                saved_path, size_written = self.client.download_file(
                    cf.download_url,
                    dest_dir=cat_dir,
                    preferred_filename=None,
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
                        course_name=cname,
                        item=saved_path.name,
                        message=(
                            f"Downloaded: {saved_path.name} ({size_written / 1024 / 1024:.2f} MB)"
                            if is_en
                            else f"已下载：{saved_path.name} ({size_written / 1024 / 1024:.2f} MB)"
                        ),
                        progress=prog_base + prog_span * ((idx + 1) / total),
                        bytes_done=size_written,
                        bytes_total=size_written,
                    )
                )
            except Exception as exc:
                msg = (
                    f"[{cname}] File download failed ({label}): {exc}"
                    if is_en
                    else f"[{cname}] 课件下载失败 ({label}): {exc}"
                )
                summary.errors.append(msg)
                emit(SyncEvent(kind="warn", course_id=course.id, course_name=cname, item=label, message=msg))

    def _save_homeworks(
        self,
        course: Course,
        details: list[HomeworkDetail],
        course_dir: Path,
        out_dir: Path,
        manifest: dict,
        options: SyncOptions,
        layout: CourseLayout,
        summary: SyncSummary,
        emit: EventCallback,
    ) -> None:
        is_en = layout.lang == "en"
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
                    dest_dir=hw_dir / layout.dir_hw_attachments,
                    preferred_filename=att.name if att.name != "attachment" else None,
                    manifest_downloads=dl_records,
                    options=options,
                    layout=layout,
                    summary=summary,
                    emit=emit,
                    course=course,
                    label=(f"Assignment attachment: {att.name}" if is_en else f"作业附件: {att.name}"),
                    is_attachment=True,
                )
                if saved:
                    saved_att_links.append((saved.name, f"{layout.dir_hw_attachments}/{saved.name}"))

            saved_sub_links: list[tuple[str, str]] = []
            if options.include_submitted_files:
                for s_idx, att in enumerate(d.submitted_attachments, 1):
                    saved = self._download_cached(
                        key=f"hw_sub:{hw.id}:{s_idx}",
                        url=att.url,
                        course_dir=course_dir,
                        dest_dir=hw_dir / layout.dir_hw_submissions,
                        preferred_filename=hw.submitted_filename or (att.name if att.name != "attachment" else None),
                        manifest_downloads=dl_records,
                        options=options,
                        layout=layout,
                        summary=summary,
                        emit=emit,
                        course=course,
                        label=(
                            f"Submitted file: {hw.submitted_filename or att.name}"
                            if is_en
                            else f"已提交文件: {hw.submitted_filename or att.name}"
                        ),
                        is_attachment=True,
                    )
                    if saved:
                        saved_sub_links.append((saved.name, f"{layout.dir_hw_submissions}/{saved.name}"))

            saved_ans_links: list[tuple[str, str]] = []
            for ans_idx, att in enumerate(d.answer_attachments + d.grade_attachments, 1):
                saved = self._download_cached(
                    key=f"hw_ans:{hw.id}:{ans_idx}",
                    url=att.url,
                    course_dir=course_dir,
                    dest_dir=hw_dir / layout.dir_hw_answers,
                    preferred_filename=att.name if att.name != "attachment" else None,
                    manifest_downloads=dl_records,
                    options=options,
                    layout=layout,
                    summary=summary,
                    emit=emit,
                    course=course,
                    label=(f"Answer/grading attachment: {att.name}" if is_en else f"答案/批改附件: {att.name}"),
                    is_attachment=True,
                )
                if saved:
                    saved_ans_links.append((saved.name, f"{layout.dir_hw_answers}/{saved.name}"))

            if is_en:
                status_lbl = {"unsubmitted": "Unsubmitted", "submitted": "Submitted", "graded": "Graded"}.get(
                    hw.status, hw.status
                )
                lines = [
                    f"# {hw.title}",
                    "",
                    "| Field | Value |",
                    "|---|---|",
                    f"| Status | {status_lbl} |",
                    f"| Type | {hw.completion_mode or '—'} |",
                    f"| Open Time | {hw.start_time or '—'} |",
                    f"| Deadline | {hw.deadline or '—'} |",
                    f"| Late Deadline | {hw.late_deadline or '—'} |",
                    f"| Submitted At | {hw.submit_time or '—'} |",
                    f"| Grade / Level | {hw.grade or hw.grade_level or '—'} |",
                    "",
                    "## Description",
                    "",
                    d.description_markdown or "*(No inline text; please check attachments)*",
                    "",
                ]
                if saved_att_links:
                    lines.extend(["## Attachments", ""])
                    for name, rel in saved_att_links:
                        lines.append(f"- [{name}]({rel})")
                    lines.append("")
                if saved_sub_links:
                    lines.extend(["## My Submissions", ""])
                    for name, rel in saved_sub_links:
                        lines.append(f"- [{name}]({rel})")
                    lines.append("")
                if d.answer_description or hw.grade_comment or saved_ans_links:
                    lines.extend(["## Answers & Grading", ""])
                    if d.answer_description:
                        lines.extend([d.answer_description, ""])
                    if hw.grade_comment:
                        lines.extend([f"**Instructor Comment**: {hw.grade_comment}", ""])
                    for name, rel in saved_ans_links:
                        lines.append(f"- [{name}]({rel})")
                    lines.append("")
            else:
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
                    lines.extend(["## 题目附件", ""])
                    for name, rel in saved_att_links:
                        lines.append(f"- [{name}]({rel})")
                    lines.append("")
                if saved_sub_links:
                    lines.extend(["## 我的提交", ""])
                    for name, rel in saved_sub_links:
                        lines.append(f"- [{name}]({rel})")
                    lines.append("")
                if d.answer_description or hw.grade_comment or saved_ans_links:
                    lines.extend(["## 答案与批改", ""])
                    if d.answer_description:
                        lines.extend([d.answer_description, ""])
                    if hw.grade_comment:
                        lines.extend([f"**教师评语**：{hw.grade_comment}", ""])
                    for name, rel in saved_ans_links:
                        lines.append(f"- [{name}]({rel})")
                    lines.append("")

            (hw_dir / layout.file_hw_detail).write_text("\n".join(lines), encoding="utf-8")
            summary.homeworks_saved += 1

    def _save_discussions(self, course: Course, discussions: list[Discussion], out_dir: Path, layout: CourseLayout) -> None:
        out_dir.mkdir(parents=True, exist_ok=True)
        cname = course.display_name(layout.lang)
        if layout.lang == "en":
            lines = [f"# {cname} — Course Discussions ({len(discussions)} total)", ""]
            if not discussions:
                lines.extend(["*(No discussion posts yet.)*", ""])
            else:
                lines.extend(
                    [
                        "| Title | Author | Posted At | Replies / Views | Last Reply |",
                        "|---|---|---|---:|---|",
                    ]
                )
                for d in discussions:
                    lines.append(
                        f"| {d.title} | {d.author} | {d.publish_time} | {d.reply_count} / {d.visit_count} | {d.last_reply_time} |"
                    )
        else:
            lines = [f"# {cname} — 课程讨论列表（共 {len(discussions)} 条）", ""]
            if not discussions:
                lines.extend(["*（当前暂无课程讨论帖）*", ""])
            else:
                lines.extend(
                    [
                        "| 标题 | 发帖人 | 发布时间 | 回复 / 浏览 | 最后回复 |",
                        "|---|---|---|---:|---|",
                    ]
                )
                for d in discussions:
                    lines.append(
                        f"| {d.title} | {d.author} | {d.publish_time} | {d.reply_count} / {d.visit_count} | {d.last_reply_time} |"
                    )
        (out_dir / layout.file_discussions_summary).write_text("\n".join(lines), encoding="utf-8")

    def _write_course_readme(
        self,
        course: Course,
        info: CourseInfo | None,
        notices: list[Notice],
        files: list[CourseFile],
        hw_details: list[HomeworkDetail],
        discussions: list[Discussion],
        course_dir: Path,
        layout: CourseLayout,
        include_yuketang: bool = False,
        matched_ykt: YuketangCourse | None = None,
        ykt_summary: YuketangSyncSummary | None = None,
    ) -> None:
        cname = course.display_name(layout.lang)
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        teacher = course.teacher_name or (info.teacher if info else "—")

        if layout.lang == "en":
            ykt_line = ""
            if include_yuketang:
                if matched_ykt and ykt_summary:
                    ykt_line = (
                        f"- Rain Classroom: `{matched_ykt.classroom_name}` (ID `{matched_ykt.classroom_id}`) · "
                        f"{ykt_summary.lessons_synced} lecture(s), {ykt_summary.pdfs_created} PDF(s), "
                        f"{ykt_summary.videos_downloaded} video(s)"
                    )
                else:
                    ykt_line = "- Rain Classroom: not linked or unavailable"
            lines = [
                f"# {cname} ({course.course_number}-{course.course_index})",
                "",
                f"> Semester: `{course.semester_id}` · Instructor: {teacher} · Synced at: {now_str}",
                "",
                f"- Chinese Name: {course.name or '—'}",
                f"- Schedule & Location: {course.time_location or '—'}",
                f"- Web Learning: {len(notices)} notice(s) · {len(files)} file(s) · {len(hw_details)} assignment(s) · {len(discussions)} discussion(s)",
                *([ykt_line] if ykt_line else []),
                "",
                "## Unified Directory Structure",
                "",
                f"- `{layout.dir_info}/`: Course info (`{layout.file_learn_info}`) & Rain Classroom info/activity log",
                f"- `{layout.dir_notices}/`: Notices grouped by source (`{layout.src_learn}/`, `{layout.src_ykt}/`)",
                f"- `{layout.dir_courseware}/`: Slides & materials grouped by source (`{layout.src_learn}/`, `{layout.src_ykt}/`)",
                f"- `{layout.dir_assignments}/`: Assignments, submissions & quizzes (`{layout.src_learn}/`, `{layout.src_ykt}/`)",
                f"- `{layout.dir_videos}/`: Lecture replays & MOOC videos (`{layout.src_ykt}/`)",
                f"- `{layout.dir_discussions}/`: Course discussion archive",
                "",
            ]
            if hw_details:
                lines.extend(["## Assignments Overview", "", "| # | Title | Status | Deadline |", "|---:|---|---|---|"])
                status_map = {"unsubmitted": "Unsubmitted", "submitted": "Submitted", "graded": "Graded"}
                for idx, d in enumerate(hw_details, 1):
                    hw = d.homework
                    lines.append(
                        f"| {hw.index or idx} | {hw.title} | {status_map.get(hw.status, hw.status)} | {hw.deadline or '—'} |"
                    )
                lines.append("")
        else:
            ykt_line = ""
            if include_yuketang:
                if matched_ykt and ykt_summary:
                    ykt_line = (
                        f"- 荷塘雨课堂：`{matched_ykt.classroom_name}`（ID `{matched_ykt.classroom_id}`）· "
                        f"{ykt_summary.lessons_synced} 节课堂、{ykt_summary.pdfs_created} 份合成 PDF、"
                        f"{ykt_summary.videos_downloaded} 份视频"
                    )
                else:
                    ykt_line = "- 荷塘雨课堂：未匹配到班级或未连接"
            lines = [
                f"# {cname}（{course.course_number}-{course.course_index}）",
                "",
                f"> 学期：`{course.semester_id}` · 教师：{teacher} · 同步时间：{now_str}",
                "",
                f"- 上课时间地点：{course.time_location or '—'}",
                f"- 网络学堂：{len(notices)} 条公告 · {len(files)} 份课件 · {len(hw_details)} 次作业 · {len(discussions)} 条讨论",
                *([ykt_line] if ykt_line else []),
                "",
                "## 统一目录导航",
                "",
                f"- `{layout.dir_info}/`：网络学堂课程信息与荷塘雨课堂班级信息/学习日志",
                f"- `{layout.dir_notices}/`：按来源分列的课程公告与附件图片（`{layout.src_learn}/`、`{layout.src_ykt}/`）",
                f"- `{layout.dir_courseware}/`：按来源分列的课件与资料（`{layout.src_learn}/`、`{layout.src_ykt}/`）",
                f"- `{layout.dir_assignments}/`：网络学堂作业与雨课堂测验/随堂习题（`{layout.src_learn}/`、`{layout.src_ykt}/`）",
                f"- `{layout.dir_videos}/`：雨课堂课堂回放视频与线上慕课视频（`{layout.src_ykt}/`）",
                f"- `{layout.dir_discussions}/`：课程讨论区归档",
                "",
            ]
            if hw_details:
                lines.extend(["## 作业一览", "", "| 序号 | 作业题目 | 状态 | 截止时间 |", "|---:|---|---|---|"])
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
        parts = p.parts
        for marker in ALL_SECTION_MARKERS:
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
        layout: CourseLayout,
        summary: SyncSummary,
        emit: EventCallback,
        course: Course,
        label: str,
        is_attachment: bool = False,
    ) -> Path | None:
        is_en = layout.lang == "en"
        cname = course.display_name(layout.lang)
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
                    course_name=cname,
                    item=saved_path.name,
                    message=(
                        f"Downloaded {label} -> {saved_path.name}"
                        if is_en
                        else f"已下载 {label} -> {saved_path.name}"
                    ),
                    bytes_done=size_written,
                    bytes_total=size_written,
                )
            )
            return saved_path
        except Exception as exc:
            msg = (
                f"[{cname}] Download failed ({label}): {exc}"
                if is_en
                else f"[{cname}] 下载失败 ({label}): {exc}"
            )
            summary.errors.append(msg)
            emit(SyncEvent(kind="warn", course_id=course.id, course_name=cname, item=label, message=msg))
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
