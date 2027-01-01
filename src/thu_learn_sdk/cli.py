"""Command-line interface for thu-learn-sdk (`thu-learn`)."""

from __future__ import annotations

import argparse
import getpass
import json
import sys
import webbrowser
from pathlib import Path

from .archive import build_archive_index, export_clean_archive, import_local_materials, init_git_archive
from .client import LearnAuthError, LearnClient, LearnError
from .cloud import TsinghuaCloudClient
from .coursex import CourseXClient
from .models import SyncEvent, SyncOptions, YuketangSyncOptions
from .resources import COMMUNITY_RESOURCES, search_cloud_resources, write_resources_guide
from .subtitles import convert_all_subtitles
from .syncer import CourseSyncer
from .verify import verify_archive
from .web.server import create_server
from .yuketang import YuketangClient, YuketangSyncer


def _print_event(ev: SyncEvent) -> None:
    if ev.kind == "file_progress":
        return
    pct = f"{ev.progress * 100:5.1f}%"
    prefix = f"[{pct}] [{ev.kind}]"
    print(f"{prefix} {ev.message}", flush=True)


def _cmd_login(args: argparse.Namespace, client: LearnClient) -> int:
    if args.from_orca:
        info = client.login_from_orca_browser()
    elif args.cookie:
        info = client.login_with_cookie_text(args.cookie)
    elif args.cookie_file:
        raw = Path(args.cookie_file).read_text(encoding="utf-8")
        info = client.login_with_cookie_text(raw)
    else:
        user = args.username or input("清华学号/用户名: ").strip()
        pwd = getpass.getpass("密码: ")
        info = client.login_with_credentials(user, pwd)
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def _ensure_auth(client: LearnClient) -> None:
    if not client.load_saved_session():
        raise LearnAuthError("尚未登录，请先运行 `thu-learn login --from-orca` 或在 Web UI 中登录。")
    client.verify_session()


def _cmd_semesters(args: argparse.Namespace, client: LearnClient) -> int:
    _ensure_auth(client)
    sems = client.get_semesters(lang=args.lang)
    if args.json:
        print(json.dumps([s.to_dict() for s in sems], ensure_ascii=False, indent=2))
        return 0
    for s in sems:
        mark = " *" if s.is_current else ""
        print(f"{s.id:12s}  {s.name}{mark}")
    return 0


def _cmd_courses(args: argparse.Namespace, client: LearnClient) -> int:
    _ensure_auth(client)
    courses = client.get_courses(semester_id=args.semester, lang=args.lang)
    if args.json:
        print(json.dumps([c.to_dict() for c in courses], ensure_ascii=False, indent=2))
        return 0
    for c in courses:
        cname = c.display_name(args.lang)
        if args.lang == "en":
            print(
                f"{c.id}  {cname} ({c.course_number}-{c.course_index})  "
                f"Instructor:{c.teacher_name}  Files:{c.file_count}  Notices:{c.notice_count}  Assignments:{c.homework_count}"
            )
        else:
            print(
                f"{c.id}  {cname} ({c.course_number}-{c.course_index})  "
                f"教师:{c.teacher_name}  课件:{c.file_count}  公告:{c.notice_count}  作业:{c.homework_count}"
            )
    return 0


def _cmd_sync(args: argparse.Namespace, client: LearnClient) -> int:
    _ensure_auth(client)
    if args.all_semesters:
        sem_ids = [s.id for s in client.get_semesters(lang=args.lang)]
    elif args.semester:
        sem_ids = list(dict.fromkeys(args.semester))
    else:
        sem_ids = [None]

    courses = []
    for sid in sem_ids:
        courses.extend(client.get_courses(semester_id=sid, lang=args.lang))

    if args.course:
        keywords = [k.lower() for k in args.course]
        courses = [
            c
            for c in courses
            if any(
                k in c.name.lower()
                or k in c.english_name.lower()
                or k in c.id.lower()
                or k in c.course_number.lower()
                for k in keywords
            )
        ]
    if args.exclude:
        ex_kws = [k.lower() for k in args.exclude]
        courses = [
            c
            for c in courses
            if not any(
                k in c.name.lower()
                or k in c.english_name.lower()
                or k in c.id.lower()
                or k in c.course_number.lower()
                for k in ex_kws
            )
        ]
    if not courses:
        print("No matching courses found." if args.lang == "en" else "未匹配到任何课程。", file=sys.stderr)
        return 1

    opts = SyncOptions(
        output_dir=args.output_dir,
        include_info=not args.no_info,
        include_notices=not args.no_notices,
        include_files=not args.no_files,
        include_homeworks=not args.no_homeworks,
        include_discussions=not args.no_discussions,
        skip_existing=not args.force,
        max_file_size_mb=args.max_size_mb,
        flat_output=args.flat,
        language=args.lang,
        include_yuketang=args.yuketang,
        yuketang_download_videos=args.ykt_videos,
        yuketang_keep_slide_images=args.ykt_keep_images,
        yuketang_video_workers=args.video_workers,
        include_coursex=args.coursex,
        include_cloud_links=args.cloud,
    )
    syncer = CourseSyncer(client)
    summary = syncer.sync_courses(courses, opts, on_event=_print_event)
    if args.json:
        print(json.dumps(summary.to_dict(), ensure_ascii=False, indent=2))
    return 0 if not summary.errors else 1


def _ensure_ykt_auth(ykt: YuketangClient) -> None:
    if not ykt.load_saved_session():
        raise LearnAuthError("尚未登录荷塘雨课堂，请先运行 `thu-learn ykt login --from-orca` 或传入 --cookie。")
    ykt.verify_session()


def _cmd_ykt(args: argparse.Namespace) -> int:
    ykt = YuketangClient()
    if args.ykt_command == "login":
        if args.from_orca:
            info = ykt.login_from_orca_browser()
        elif args.cookie:
            info = ykt.login_with_cookie_text(args.cookie)
        elif args.cookie_file:
            raw = Path(args.cookie_file).read_text(encoding="utf-8")
            info = ykt.login_with_cookie_text(raw)
        else:
            raise LearnAuthError("请使用 `--from-orca`、`--cookie` 或 `--cookie-file` 登录荷塘雨课堂。")
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0

    if args.ykt_command == "courses":
        _ensure_ykt_auth(ykt)
        courses = ykt.get_courses()
        if args.semester:
            want_sems = set(args.semester)
            courses = [c for c in courses if c.semester_id in want_sems]
        if args.json:
            print(json.dumps([c.to_dict() for c in courses], ensure_ascii=False, indent=2))
            return 0
        for c in courses:
            sem = c.semester_id or str(c.term or "—")
            print(f"{c.classroom_id:10s}  [{sem:11s}]  {c.display_name} ({c.classroom_name})  教师:{c.teacher_name}")
        return 0

    if args.ykt_command == "sync":
        _ensure_ykt_auth(ykt)
        courses = ykt.get_courses()
        if args.semester:
            want_sems = set(args.semester)
            courses = [c for c in courses if c.semester_id in want_sems]
        if args.course:
            kws = [k.lower() for k in args.course]
            courses = [
                c
                for c in courses
                if any(
                    k in c.display_name.lower()
                    or k in c.course_name.lower()
                    or k in c.classroom_name.lower()
                    or k in c.classroom_id.lower()
                    or k in c.teacher_name.lower()
                    for k in kws
                )
            ]
        if args.exclude:
            ex_kws = [k.lower() for k in args.exclude]
            courses = [
                c
                for c in courses
                if not any(
                    k in c.display_name.lower()
                    or k in c.course_name.lower()
                    or k in c.classroom_name.lower()
                    or k in c.classroom_id.lower()
                    for k in ex_kws
                )
            ]
        if not courses:
            print("未匹配到任何雨课堂班级。", file=sys.stderr)
            return 1
        opts = YuketangSyncOptions(
            output_dir=args.output_dir,
            download_videos=args.videos,
            keep_slide_images=args.keep_images,
            skip_existing=not args.force,
            max_file_size_mb=args.max_size_mb,
            flat_output=args.flat,
            language=args.lang,
            video_workers=args.video_workers,
        )
        summary = YuketangSyncer(ykt).sync_classrooms(courses, opts, on_event=_print_event)
        if args.json:
            print(json.dumps(summary.to_dict(), ensure_ascii=False, indent=2))
        return 0 if not summary.errors else 1

    return 2


def _cmd_verify(args: argparse.Namespace) -> int:
    report = verify_archive(args.path)
    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        gb = report.total_bytes / (1024 * 1024 * 1024)
        print(f"Archive: {report.root_dir}")
        print(f"Courses: {report.courses_checked} | Files: {report.total_files} ({gb:.2f} GB)")
        print(
            f"PDFs: {report.pdfs_checked} (corrupt={len(report.corrupt_pdfs)}) | "
            f"ZIP/Office: {report.zips_checked} (corrupt={len(report.corrupt_zips)}) | "
            f"Media: {report.media_checked} (corrupt={len(report.corrupt_media)})"
        )
        print(
            f"Temp .part: {len(report.part_files)} | "
            f"Zero-byte: {len(report.zero_byte_files)} | "
            f"Layout warnings: {len(report.layout_warnings)}"
        )
        for label, items in (
            ("Corrupt PDFs", report.corrupt_pdfs),
            ("Corrupt ZIP/Office", report.corrupt_zips),
            ("Corrupt Media", report.corrupt_media),
            ("Leftover .part", report.part_files),
            ("Layout warnings", report.layout_warnings),
        ):
            if items:
                print(f"\n[{label}]:")
                for it in items:
                    print(f"  - {it}")
    return 0 if report.ok else 1


def _cmd_coursex(args: argparse.Namespace) -> int:
    cx = CourseXClient()
    target = Path(args.target).expanduser()
    if target.exists() and target.is_dir():
        # Enrich a single course dir or all course dirs under an archive root
        if (target / ".thu_learn_manifest.json").exists() or (target / ".yuketang_manifest.json").exists():
            dirs = [target]
        else:
            dirs = [
                d
                for d in sorted(target.iterdir())
                if d.is_dir() and ((d / ".thu_learn_manifest.json").exists() or (d / ".yuketang_manifest.json").exists())
            ]
        enriched = []
        for d in dirs:
            entry = cx.enrich_course_dir(d, language=args.lang, rename_to_course_number=args.rename)
            if entry:
                enriched.append({"dir": d.name, "course": entry.to_dict()})
                if not args.json:
                    print(f"[OK] {d.name} -> {entry.name_zh} ({entry.course_number}-{entry.course_index}, {entry.teacher})")
            elif not args.json:
                print(f"[SKIP] {d.name} (未在 courseX 匹配到记录)")
        if args.json:
            print(json.dumps(enriched, ensure_ascii=False, indent=2))
        return 0

    results = cx.search_courses(args.target, semester=args.semester or "", limit=args.limit)
    if args.json:
        print(json.dumps([r.to_dict() for r in results], ensure_ascii=False, indent=2))
    else:
        for r in results:
            sched = "；".join(r.schedules) if r.schedules else "—"
            print(f"{r.course_id}  [{r.semester_name}]  {r.course_number}-{r.course_index} {r.name_zh} ({r.teacher})  {sched}")
    return 0 if results else 1


def _cmd_cloud(args: argparse.Namespace) -> int:
    res = TsinghuaCloudClient().download_share(
        args.url,
        dest_dir=args.output_dir,
        password=args.password or "",
        skip_existing=not args.force,
        max_file_size_mb=args.max_size_mb,
    )
    print(json.dumps(res.to_dict(), ensure_ascii=False, indent=2))
    return 0 if not res.errors else 1


def _cmd_import(args: argparse.Namespace) -> int:
    summary = import_local_materials(
        source_dir=args.source,
        course_dir=args.into,
        language=args.lang,
        subfolder=args.subfolder or "",
    )
    print(json.dumps(summary.to_dict(), ensure_ascii=False, indent=2))
    return 0


def _cmd_index(args: argparse.Namespace) -> int:
    out = build_archive_index(args.path, language=args.lang)
    print(f"Updated archive index: {out}")
    return 0


def _cmd_git_init(args: argparse.Namespace) -> int:
    summary = init_git_archive(args.path, max_file_mb=args.max_mb, language=args.lang)
    print(json.dumps(summary.to_dict(), ensure_ascii=False, indent=2))
    return 0


def _cmd_export(args: argparse.Namespace) -> int:
    summary = export_clean_archive(
        source_dir=args.source,
        output_dir=args.output,
        anonymize=args.anonymize,
        include_videos=args.include_videos,
    )
    print(json.dumps(summary.to_dict(), ensure_ascii=False, indent=2))
    return 0


def _cmd_subtitles(args: argparse.Namespace) -> int:
    created = convert_all_subtitles(args.path)
    if args.json:
        print(json.dumps([str(p) for p in created], ensure_ascii=False, indent=2))
    else:
        print(f"Converted {len(created)} subtitle file(s) to Markdown transcripts.")
        for p in created:
            print(f"  - {p}")
    return 0


def _cmd_resources(args: argparse.Namespace) -> int:
    if args.write:
        out = write_resources_guide(args.write, language=args.lang)
        print(f"Wrote community resources guide: {out}")
        return 0
    if args.search:
        hits = search_cloud_resources(args.search, max_depth=args.depth)
        if args.json:
            print(json.dumps(hits, ensure_ascii=False, indent=2))
        elif not hits:
            print(f"未在共享清华云盘前 {args.depth} 层目录中匹配到：{args.search}")
        else:
            for h in hits:
                print(f"[{h['type']:4s}] {h['resource']} -> {h['path']}\n       {h['url']}")
        return 0
    if args.json:
        print(json.dumps([r.to_dict() for r in COMMUNITY_RESOURCES], ensure_ascii=False, indent=2))
    else:
        for r in COMMUNITY_RESOURCES:
            print(f"[{r.category_zh}] {r.name_zh}\n  {r.url}\n  {r.desc_zh}")
    return 0


def _cmd_ui(args: argparse.Namespace, client: LearnClient) -> int:
    server = create_server(host=args.host, port=args.port, default_output_dir=args.output_dir)
    host, port = server.server_address
    url = f"http://{host}:{port}"
    print(f"THU Learn Studio UI running at {url}", flush=True)
    if not args.no_open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server...")
    finally:
        server.server_close()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="thu-learn",
        description="清华大学网络学堂 (learn.tsinghua.edu.cn) 全量归档 SDK、CLI 与本地 Web UI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_login = sub.add_parser("login", help="登录网络学堂并保存本地会话 Cookie")
    p_login.add_argument("--from-orca", action="store_true", help="直接从已登录的 Orca 浏览器标签页导入会话")
    p_login.add_argument("--cookie", help="直接传入 Cookie 头或 Copy-as-cURL 文本")
    p_login.add_argument("--cookie-file", help="从文本文件读取 Cookie 或 cURL")
    p_login.add_argument("-u", "--username", help="清华学号/账号")

    p_sem = sub.add_parser("semesters", help="列出全部学期")
    p_sem.add_argument("--lang", choices=("zh", "en"), default="zh", help="语言模式：zh（中文，默认）或 en（英文）")
    p_sem.add_argument("--json", action="store_true")

    p_courses = sub.add_parser("courses", help="列出指定学期的课程")
    p_courses.add_argument("-s", "--semester", help="学期 ID，例如 2026-2027-1（默认当前学期）")
    p_courses.add_argument("--lang", choices=("zh", "en"), default="zh", help="语言模式：zh（中文，默认）或 en（英文）")
    p_courses.add_argument("--json", action="store_true")

    p_sync = sub.add_parser("sync", help="增量下载同步课程全部内容（信息/公告/课件/作业/讨论）")
    p_sync.add_argument("-s", "--semester", action="append", help="学期 ID（可重复，如 -s 2025-2026-1 -s 2025-2026-2；默认当前学期）")
    p_sync.add_argument("--all-semesters", action="store_true", help="同步账号下全部历史学期的课程")
    p_sync.add_argument("-c", "--course", action="append", help="按课程名（中/英文）、课号或 wlkcid 过滤（可重复）")
    p_sync.add_argument("--exclude", action="append", help="按关键词或课号排除指定课程（可重复）")
    p_sync.add_argument("-o", "--output-dir", default=str(Path.home() / "Downloads" / "THU-Learn-Archive"))
    p_sync.add_argument("--lang", choices=("zh", "en"), default="zh", help="使用中文或英文版网络学堂拉取，并输出对应语言目录名与文档（zh/en）")
    p_sync.add_argument("--no-info", action="store_true")
    p_sync.add_argument("--no-notices", action="store_true")
    p_sync.add_argument("--no-files", action="store_true")
    p_sync.add_argument("--no-homeworks", action="store_true")
    p_sync.add_argument("--no-discussions", action="store_true")
    p_sync.add_argument("--force", action="store_true", help="忽略增量缓存，强制重新下载")
    p_sync.add_argument("--max-size-mb", type=int, default=0, help="跳过超过指定大小(MB)的单文件，0为不限")
    p_sync.add_argument("--flat", action="store_true", help="直接输出到 <output_dir>/<课程名_课号>/，不嵌套学期子目录")
    p_sync.add_argument("--yuketang", action="store_true", help="同时匹配并拉取荷塘雨课堂（pro.yuketang.cn）对应课程全部内容")
    p_sync.add_argument("--ykt-videos", action="store_true", help="下载雨课堂课堂回放视频与慕课视频（需配合 --yuketang）")
    p_sync.add_argument("--ykt-keep-images", action="store_true", help="保留雨课堂逐页课件原图（默认已合成 PDF）")
    p_sync.add_argument("--video-workers", type=int, default=4, help="雨课堂回放视频并发下载线程数（默认 4）")
    p_sync.add_argument("--coursex", action="store_true", help="同时从 tsinghua.app/courses (courseX) 补全课程英文名、课表与档案")
    p_sync.add_argument("--cloud", action="store_true", help="自动扫描公告与作业中的清华云盘分享链接并递归下载")
    p_sync.add_argument("--json", action="store_true")

    p_ykt = sub.add_parser("ykt", help="荷塘雨课堂（pro.yuketang.cn）独立登录、查课与全量归档")
    ykt_sub = p_ykt.add_subparsers(dest="ykt_command", required=True)

    p_ykt_login = ykt_sub.add_parser("login", help="登录荷塘雨课堂并保存会话")
    p_ykt_login.add_argument("--from-orca", action="store_true", help="从已登录的 Orca 浏览器标签页导入 pro.yuketang.cn Cookie")
    p_ykt_login.add_argument("--cookie", help="粘贴 Cookie 头或 Copy as cURL 文本")
    p_ykt_login.add_argument("--cookie-file", help="从文本文件读取 Cookie 或 cURL")

    p_ykt_courses = ykt_sub.add_parser("courses", help="列出荷塘雨课堂全部班级")
    p_ykt_courses.add_argument("-s", "--semester", action="append", help="按学期过滤（可重复，如 -s 2025-2026-1）")
    p_ykt_courses.add_argument("--json", action="store_true")

    p_ykt_sync = ykt_sub.add_parser("sync", help="拉取荷塘雨课堂课件(自动合成PDF)、回放、章节、公告与测验")
    p_ykt_sync.add_argument("-s", "--semester", action="append", help="按学期过滤（可重复，如 -s 2025-2026-1）")
    p_ykt_sync.add_argument("-c", "--course", action="append", help="按课程名、班级名、教师或 classroom_id 过滤（可重复）")
    p_ykt_sync.add_argument("--exclude", action="append", help="按关键词或 classroom_id 排除指定班级（可重复）")
    p_ykt_sync.add_argument("-o", "--output-dir", default=str(Path.home() / "Downloads" / "THU-Yuketang-Archive"))
    p_ykt_sync.add_argument("--lang", choices=("zh", "en"), default="zh", help="目录与文档语言（zh/en）")
    p_ykt_sync.add_argument("--flat", action="store_true", help="直接输出到 <output_dir>/<课程名_班级ID>/，不嵌套学期子目录")
    p_ykt_sync.add_argument("--videos", action="store_true", help="下载课堂回放视频与线上慕课视频")
    p_ykt_sync.add_argument("--video-workers", type=int, default=4, help="并发视频下载线程数（默认 4，应对单流限速）")
    p_ykt_sync.add_argument("--keep-images", action="store_true", help="保留逐页课件 JPEG 原图")
    p_ykt_sync.add_argument("--force", action="store_true", help="忽略增量缓存，强制重新下载")
    p_ykt_sync.add_argument("--max-size-mb", type=int, default=0, help="跳过超过指定大小(MB)的单视频，0为不限")
    p_ykt_sync.add_argument("--json", action="store_true")

    p_verify = sub.add_parser("verify", help="对本地归档目录执行全量完整性体检（PDF/ZIP/Office/音视频/目录规范）")
    p_verify.add_argument("path", help="课程归档根目录或单门课程目录路径")
    p_verify.add_argument("--json", action="store_true")

    p_cx = sub.add_parser("coursex", help="查询 tsinghua.app/courses (courseX) 或为本地归档目录批量补齐课程档案")
    p_cx.add_argument("target", help="本地课程目录/归档根目录路径，或搜索关键词（课名/课号/教师）")
    p_cx.add_argument("-s", "--semester", help="搜索时指定学期（如 2025-2026-1）")
    p_cx.add_argument("--limit", type=int, default=10)
    p_cx.add_argument("--lang", choices=("zh", "en"), default="zh")
    p_cx.add_argument("--rename", action="store_true", help="将纯雨课堂目录后缀由班级 ID 自动更名为官方 8 位课号")
    p_cx.add_argument("--json", action="store_true")

    p_cloud = sub.add_parser("cloud", help="递归下载清华云盘（cloud.tsinghua.edu.cn）分享链接中的文件与目录")
    p_cloud.add_argument("url", help="清华云盘分享链接（https://cloud.tsinghua.edu.cn/d/... 或 /f/...）")
    p_cloud.add_argument("-o", "--output-dir", required=True, help="下载保存目录")
    p_cloud.add_argument("-p", "--password", help="提取码/访问密码（如有）")
    p_cloud.add_argument("--force", action="store_true")
    p_cloud.add_argument("--max-size-mb", type=int, default=0)

    p_imp = sub.add_parser("import", help="将本地个人作业/笔记/教材导入指定课程目录（自动 SHA-256 去重与 00-05 归位）")
    p_imp.add_argument("source", help="本地待导入文件或目录路径")
    p_imp.add_argument("--into", required=True, help="目标课程目录路径")
    p_imp.add_argument("--subfolder", help="可选子目录名（如 项目名称）")
    p_imp.add_argument("--lang", choices=("zh", "en"), default="zh")

    p_idx = sub.add_parser("index", help="扫描归档根目录并自动刷新跨课程总索引 README.md")
    p_idx.add_argument("path", help="课程归档根目录")
    p_idx.add_argument("--lang", choices=("zh", "en"), default="zh")

    p_git = sub.add_parser("git-init", help="一键就绪 Git 仓库（自动生成 >=100MB .gitignore、补齐 .gitkeep 并刷新 README.md）")
    p_git.add_argument("path", help="课程归档根目录")
    p_git.add_argument("--max-mb", type=int, default=100, help="单文件忽略阈值 MB（默认 100）")
    p_git.add_argument("--lang", choices=("zh", "en"), default="zh")

    p_exp = sub.add_parser("export", help="导出干净可分享的课程资料沉淀包（可选脱敏剔除学号与个人提交）")
    p_exp.add_argument("source", help="源课程目录或归档根目录")
    p_exp.add_argument("output", help="导出目标目录")
    p_exp.add_argument("--anonymize", action="store_true", help="剥离个人提交、批改、清单并脱敏学号")
    p_exp.add_argument("--include-videos", action="store_true", help="同时包含音视频文件（默认跳过）")

    p_sub = sub.add_parser("subtitles", help="将归档目录中的雨课堂 .vtt/.srt 字幕批量转为可读 Markdown 讲稿")
    p_sub.add_argument("path", help="课程目录或归档根目录")
    p_sub.add_argument("--json", action="store_true")

    p_res = sub.add_parser("resources", help="查看/生成清华社区参考资料与往年题库索引，或检索共享清华云盘目录")
    p_res.add_argument("--write", help="将《公共参考资料索引.md》写入指定归档目录")
    p_res.add_argument("--search", help="按课程关键词实时检索内置清华云盘共享库目录")
    p_res.add_argument("--depth", type=int, default=2, help="云盘检索最大目录深度（默认 2）")
    p_res.add_argument("--lang", choices=("zh", "en"), default="zh")
    p_res.add_argument("--json", action="store_true")

    p_ui = sub.add_parser("ui", help="启动本地可视化 Web UI")
    p_ui.add_argument("--host", default="127.0.0.1")
    p_ui.add_argument("--port", type=int, default=8765)
    p_ui.add_argument("-o", "--output-dir", default=str(Path.home() / "Downloads" / "THU-Learn-Archive"))
    p_ui.add_argument("--no-open", action="store_true", help="启动后不自动打开浏览器")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    client = LearnClient()
    try:
        if args.command == "login":
            return _cmd_login(args, client)
        if args.command == "semesters":
            return _cmd_semesters(args, client)
        if args.command == "courses":
            return _cmd_courses(args, client)
        if args.command == "sync":
            return _cmd_sync(args, client)
        if args.command == "ykt":
            return _cmd_ykt(args)
        if args.command == "verify":
            return _cmd_verify(args)
        if args.command == "coursex":
            return _cmd_coursex(args)
        if args.command == "cloud":
            return _cmd_cloud(args)
        if args.command == "import":
            return _cmd_import(args)
        if args.command == "index":
            return _cmd_index(args)
        if args.command == "git-init":
            return _cmd_git_init(args)
        if args.command == "export":
            return _cmd_export(args)
        if args.command == "subtitles":
            return _cmd_subtitles(args)
        if args.command == "resources":
            return _cmd_resources(args)
        if args.command == "ui":
            return _cmd_ui(args, client)
        return 2
    except LearnError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
