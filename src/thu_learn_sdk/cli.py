"""Command-line interface for thu-learn-sdk (`thu-learn`)."""

from __future__ import annotations

import argparse
import getpass
import json
import sys
import webbrowser
from pathlib import Path

from .client import LearnAuthError, LearnClient, LearnError
from .models import SyncEvent, SyncOptions
from .syncer import CourseSyncer
from .web.server import create_server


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
    courses = client.get_courses(semester_id=args.semester, lang=args.lang)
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
    )
    syncer = CourseSyncer(client)
    summary = syncer.sync_courses(courses, opts, on_event=_print_event)
    if args.json:
        print(json.dumps(summary.to_dict(), ensure_ascii=False, indent=2))
    return 0 if not summary.errors else 1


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
    p_sync.add_argument("-s", "--semester", help="学期 ID（默认当前学期）")
    p_sync.add_argument("-c", "--course", action="append", help="按课程名（中/英文）、课号或 wlkcid 过滤（可重复）")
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
    p_sync.add_argument("--json", action="store_true")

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
        if args.command == "ui":
            return _cmd_ui(args, client)
        return 2
    except LearnError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
