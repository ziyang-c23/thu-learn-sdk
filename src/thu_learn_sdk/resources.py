"""Curated Tsinghua open course-resource directory & live cloud folder search."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from .cloud import TsinghuaCloudClient


@dataclass(frozen=True)
class CommunityResource:
    id: str
    name_zh: str
    name_en: str
    category_zh: str
    category_en: str
    url: str
    desc_zh: str
    desc_en: str
    cloud_token: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


COMMUNITY_RESOURCES: tuple[CommunityResource, ...] = (
    CommunityResource(
        id="coursex",
        name_zh="courseX — 课程信息共享计划",
        name_en="courseX — Tsinghua Course Catalog",
        category_zh="课程档案与攻略",
        category_en="Catalog & Guides",
        url="https://tsinghua.app/courses",
        desc_zh="跨学期清华课程档案、中英文课名、授课教师与排课信息查询（SDK 已支持 thu-learn coursex 自动补全）。",
        desc_en="Cross-semester Tsinghua course catalog with bilingual names, instructors, and schedules (supported natively by `thu-learn coursex`).",
    ),
    CommunityResource(
        id="weiyang",
        name_zh="未央学习（未央书院学习资料站）",
        name_en="Weiyang Learning Hub",
        category_zh="书院与院系攻略",
        category_en="College & Dept Guides",
        url="https://weiyangxuexi.github.io",
        desc_zh="未央书院数理基础课与各衔接专业方向课程经验、学习指南与参考资料汇总。",
        desc_en="Weiyang College study guides, math/physics foundations, and engineering track references.",
    ),
    CommunityResource(
        id="thu-cst-cracker",
        name_zh="THU-CST-Cracker（计算机系课程攻略文档）",
        name_en="THU-CST-Cracker (CS Course Guide Docs)",
        category_zh="书院与院系攻略",
        category_en="College & Dept Guides",
        url="https://rekcarc-tsc-uht.readthedocs.io/en/latest/",
        desc_zh="清华大学计算机系经典课程攻略、实验经验与复习路线在线文档。",
        desc_en="Tsinghua Dept. of Computer Science course reviews, lab guides, and exam tips.",
    ),
    CommunityResource(
        id="rekcarc-repo",
        name_zh="PKUanonym/REKCARC-TSC-UHT（★38k 计算机系总库）",
        name_en="PKUanonym/REKCARC-TSC-UHT (★38k CS Repo)",
        category_zh="书院与院系攻略",
        category_en="College & Dept Guides",
        url="https://github.com/PKUanonym/REKCARC-TSC-UHT",
        desc_zh="GitHub 标星 3.8 万+ 的清华计算机系课程攻略、往年试卷、A4 复习纸与实验参考总库。",
        desc_en="38k-star GitHub repository of Tsinghua CS course guides, past exams, cheat sheets, and labs.",
    ),
    CommunityResource(
        id="thss-cracker",
        name_zh="THSS-CRACKER（软件学院课程攻略）",
        name_en="THSS-CRACKER (Software Eng Guide)",
        category_zh="书院与院系攻略",
        category_en="College & Dept Guides",
        url="https://github.com/Starrah/THSS-CRACKER",
        desc_zh="清华大学软件学院课程评测、作业与大作业经验汇总仓库。",
        desc_en="Tsinghua School of Software course guides, homework notes, and project tips.",
    ),
    CommunityResource(
        id="thuda-9",
        name_zh="HelinXu/THUDA-9（自动化系课程笔记）",
        name_en="HelinXu/THUDA-9 (Automation Notes)",
        category_zh="书院与院系攻略",
        category_en="College & Dept Guides",
        url="https://github.com/HelinXu/THUDA-9",
        desc_zh="清华大学自动化系专业课程笔记与复习整理（控制/信号/电路方向高价值参考）。",
        desc_en="Tsinghua Dept. of Automation course notes covering control, signals, and circuits.",
    ),
    CommunityResource(
        id="thu-ee-notes",
        name_zh="Tsinghua-EE-Undergraduate-Notes（电子系笔记）",
        name_en="Tsinghua-EE-Undergraduate-Notes (EE)",
        category_zh="书院与院系攻略",
        category_en="College & Dept Guides",
        url="https://github.com/wln20/Tsinghua-EE-Undergraduate-Notes",
        desc_zh="清华大学电子系部分专业课程日常笔记、考前复习总结与 CheatSheet。",
        desc_en="Tsinghua Electronic Engineering lecture notes, exam reviews, and cheat sheets.",
    ),
    CommunityResource(
        id="past-exam",
        name_zh="华清大学课程攻略共享计划（往年题库）",
        name_en="Past Exam & Course Share Hub",
        category_zh="往年题库与硬核课仓",
        category_en="Past Exams & Course Repos",
        url="https://in.closed.social:9443/pastExam/",
        desc_zh="各院系公共课与专业课往年试卷、复习资料与课程攻略在线索引。",
        desc_en="Community index of past exam papers, review packs, and course guides.",
    ),
    CommunityResource(
        id="svm-learning",
        name_zh="SVM.shengxue LearningMaterials（车辆/工科资料库）",
        name_en="SVM.shengxue LearningMaterials (GitLab)",
        category_zh="往年题库与硬核课仓",
        category_en="Past Exams & Course Repos",
        url="https://gitlab.com/svm.shengxue/learningmaterials/",
        desc_zh="GitLab 托管的工科/车辆方向课程课件、实验参考与复习资料仓库。",
        desc_en="GitLab repository of engineering course notes, labs, and exam prep materials.",
    ),
    CommunityResource(
        id="learningos",
        name_zh="LearningOS/os-lectures（★825 清华操作系统）",
        name_en="LearningOS/os-lectures (★825 Tsinghua OS)",
        category_zh="往年题库与硬核课仓",
        category_en="Past Exams & Course Repos",
        url="https://github.com/LearningOS/os-lectures",
        desc_zh="清华操作系统课程开源 Slides、实验指导、思维导图与挑战项目仓库。",
        desc_en="Open Tsinghua Operating Systems slides, lab guides, mindmaps, and projects.",
    ),
    CommunityResource(
        id="thuoop",
        name_zh="thu-coai/THUOOP（清华面向对象程序设计）",
        name_en="thu-coai/THUOOP (Tsinghua C++ OOP)",
        category_zh="往年题库与硬核课仓",
        category_en="Past Exams & Course Repos",
        url="https://github.com/thu-coai/THUOOP",
        desc_zh="清华大学面向对象程序设计（C++）课程公开材料、示例代码与答疑。",
        desc_en="Tsinghua Object-Oriented Programming (C++) course materials and Q&A.",
    ),
    CommunityResource(
        id="thuthesis",
        name_zh="tuna/thuthesis（★5.5k 清华学位论文模板）",
        name_en="tuna/thuthesis (★5.5k Thesis Template)",
        category_zh="学术模板与校园导航",
        category_en="Templates & Campus Hubs",
        url="https://github.com/tuna/thuthesis",
        desc_zh="TUNA 维护的清华大学本/硕/博学位论文与综合论文训练官方级 LaTeX 模板。",
        desc_en="Canonical LaTeX thesis template for Tsinghua undergraduate & graduate theses.",
    ),
    CommunityResource(
        id="thu-services",
        name_zh="THU Services（清华校园服务与工具指北）",
        name_en="THU Services (Campus Guide)",
        category_zh="学术模板与校园导航",
        category_en="Templates & Campus Hubs",
        url="https://thu.services",
        desc_zh="清华常用校园服务、校园网配置、文献下载、选课与实用脚本综合导航站。",
        desc_en="Comprehensive guide to Tsinghua campus services, networking, papers, and scripts.",
    ),
    CommunityResource(
        id="awesome-thu",
        name_zh="awesome-thu-student-software（清华开源软件合集）",
        name_en="awesome-thu-student-software",
        category_zh="学术模板与校园导航",
        category_en="Templates & Campus Hubs",
        url="https://github.com/ssast-tech/awesome-thu-student-software",
        desc_zh="收录清华大学在校学生开发维护的实用开源学习、选课与校园工具合集。",
        desc_en="Curated list of open-source software created by Tsinghua students.",
    ),
    CommunityResource(
        id="cloud-general-1",
        name_zh="清华云盘共享库 · 学习资料与软件资源",
        name_en="Tsinghua Cloud Share · Study & Software",
        category_zh="清华云盘共享库",
        category_en="Tsinghua Cloud Shares",
        url="https://cloud.tsinghua.edu.cn/d/0e830015c1b0494ababd/?p=%2F&mode=list",
        desc_zh="包含「学习资料」与「软件资源」目录，可按需用 `thu-learn cloud` 局部拉取。",
        desc_en="Shared Tsinghua Cloud drive with study materials and software tools.",
        cloud_token="0e830015c1b0494ababd",
    ),
    CommunityResource(
        id="cloud-xingjian",
        name_zh="行健书院学习网盘",
        name_en="Xingjian College Study Cloud",
        category_zh="清华云盘共享库",
        category_en="Tsinghua Cloud Shares",
        url="https://cloud.tsinghua.edu.cn/d/f60f12191bb1462fac36/?p=%2F&mode=list",
        desc_zh="含行健课程资料、培养方案、PPT 模板、常用软件与网盘导图。",
        desc_en="Xingjian College shared drive with course packs, curricula, PPT templates, and software.",
        cloud_token="f60f12191bb1462fac36",
    ),
    CommunityResource(
        id="cloud-general-2",
        name_zh="清华综合共享学习网盘（课程/笔记/推研/辅修）",
        name_en="Tsinghua General Study Cloud",
        category_zh="清华云盘共享库",
        category_en="Tsinghua Cloud Shares",
        url="https://cloud.tsinghua.edu.cn/d/f60074ea86454216bf21/",
        desc_zh="涵盖课程相关、学习笔记、推研、四六级、校级计划与辅修相关资料。",
        desc_en="Comprehensive shared drive covering courses, study notes, grad-school prep, and minors.",
        cloud_token="f60074ea86454216bf21",
    ),
)


def render_resources_markdown(language: str = "zh") -> str:
    """Render a clean Markdown guide of Tsinghua community course resources."""
    is_en = (language or "zh").strip().lower().startswith("en")
    if is_en:
        lines = [
            "# Tsinghua Community Course Resources & Past Exams",
            "",
            "> External community repositories and shared drives have heterogeneous layouts and large volumes, so they are intentionally **indexed rather than blindly mirrored**.",
            "> Browse by course when preparing for exams or projects, or fetch specific Tsinghua Cloud shares on demand with `thu-learn cloud <url> -o <dir>`.",
            "",
            "| Category | Resource | Description |",
            "|---|---|---|",
        ]
        for r in COMMUNITY_RESOURCES:
            lines.append(f"| {r.category_en} | [{r.name_en}]({r.url}) | {r.desc_en} |")
        lines.append("")
        return "\n".join(lines)

    lines = [
        "# 清华公共课程参考资料与往年题库索引",
        "",
        "> 外部社区资料库与共享网盘目录结构各异、体量庞大，因此默认**只保留清晰直达索引与提醒，不盲目整盘镜像拉取**，避免弄乱本地 `00`～`05` 归档。",
        "> 复习备考或查找往年题时可直接按需访问；对清华云盘目录也可用 `thu-learn resources --search <课名>` 检索定位，再按需用 `thu-learn cloud <链接> -o <目录>` 局部下载。",
        "",
        "| 分类 | 资料站 / 共享库 | 内容说明 |",
        "|---|---|---|",
    ]
    for r in COMMUNITY_RESOURCES:
        lines.append(f"| {r.category_zh} | [{r.name_zh}]({r.url}) | {r.desc_zh} |")
    lines.append("")
    return "\n".join(lines)


def write_resources_guide(root_dir: str | Path, language: str = "zh") -> Path:
    """Write the community resources reminder & index Markdown into an archive root."""
    root = Path(root_dir).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    is_en = (language or "zh").strip().lower().startswith("en")
    fname = "COMMUNITY_RESOURCES.md" if is_en else "公共参考资料索引.md"
    out = root / fname
    out.write_text(render_resources_markdown(language=language), encoding="utf-8")
    return out


def search_cloud_resources(keyword: str, max_depth: int = 2) -> list[dict[str, str]]:
    """Search top levels of the curated Tsinghua Cloud shares for folders/files matching keyword."""
    kw = (keyword or "").strip().lower()
    if not kw:
        return []
    client = TsinghuaCloudClient(timeout=12.0)
    matches: list[dict[str, str]] = []

    for res in COMMUNITY_RESOURCES:
        if not res.cloud_token:
            continue
        queue: list[tuple[str, int]] = [("/", 0)]
        while queue:
            cur_path, depth = queue.pop(0)
            try:
                entries = client._list_dirents(res.cloud_token, cur_path)
            except Exception:
                continue
            for item in entries:
                is_dir = bool(item.get("is_dir"))
                name = str(item.get("folder_name") or item.get("file_name") or "")
                full_path = str(item.get("folder_path") or item.get("file_path") or "")
                if kw in name.lower():
                    matches.append(
                        {
                            "resource": res.name_zh,
                            "token": res.cloud_token,
                            "type": "dir" if is_dir else "file",
                            "path": full_path,
                            "url": f"https://cloud.tsinghua.edu.cn/d/{res.cloud_token}/?p={full_path}&mode=list",
                        }
                    )
                if is_dir and depth + 1 < max_depth and full_path:
                    queue.append((full_path, depth + 1))
    return matches
