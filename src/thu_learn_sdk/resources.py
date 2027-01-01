"""Curated reference links to Tsinghua multi-course open study material repositories."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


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

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


COMMUNITY_RESOURCES: tuple[CommunityResource, ...] = (
    CommunityResource(
        id="coursex",
        name_zh="courseX — 课程信息共享计划",
        name_en="courseX — Tsinghua Course Catalog",
        category_zh="课程信息汇总",
        category_en="Course Catalog",
        url="https://tsinghua.app/courses",
        desc_zh="跨学期清华课程档案、官方课号、英文课名与排课信息汇总。",
        desc_en="Cross-semester Tsinghua course catalog with official course numbers, English titles, and schedules.",
    ),
    CommunityResource(
        id="weiyang",
        name_zh="未央学习（未央书院课程资料站）",
        name_en="Weiyang Learning Hub",
        category_zh="书院与院系课程汇总",
        category_en="College & Dept Archives",
        url="https://weiyangxuexi.github.io",
        desc_zh="未央书院数理基础课与衔接工科专业课程学习资料与经验汇总。",
        desc_en="Weiyang College math/physics foundations and engineering track course materials.",
    ),
    CommunityResource(
        id="thu-cst-cracker",
        name_zh="THU-CST-Cracker（计算机系课程攻略文档）",
        name_en="THU-CST-Cracker (CS Course Docs)",
        category_zh="书院与院系课程汇总",
        category_en="College & Dept Archives",
        url="https://rekcarc-tsc-uht.readthedocs.io/en/latest/",
        desc_zh="清华大学计算机系课程攻略、实验经验与复习路线在线文档。",
        desc_en="Tsinghua Dept. of Computer Science course reviews, lab guides, and exam tips.",
    ),
    CommunityResource(
        id="rekcarc-repo",
        name_zh="PKUanonym/REKCARC-TSC-UHT（计算机系资料总库）",
        name_en="PKUanonym/REKCARC-TSC-UHT (CS Repo)",
        category_zh="书院与院系课程汇总",
        category_en="College & Dept Archives",
        url="https://github.com/PKUanonym/REKCARC-TSC-UHT",
        desc_zh="清华计算机系全套课程攻略、往年试卷、A4 复习纸与大作业参考总库。",
        desc_en="Comprehensive Tsinghua CS repository of course guides, past exams, cheat sheets, and labs.",
    ),
    CommunityResource(
        id="thss-cracker",
        name_zh="THSS-CRACKER（软件学院课程攻略）",
        name_en="THSS-CRACKER (Software Eng)",
        category_zh="书院与院系课程汇总",
        category_en="College & Dept Archives",
        url="https://github.com/Starrah/THSS-CRACKER",
        desc_zh="清华大学软件学院课程评测、作业与大作业经验汇总仓库。",
        desc_en="Tsinghua School of Software course guides, homework notes, and project tips.",
    ),
    CommunityResource(
        id="thuda-9",
        name_zh="HelinXu/THUDA-9（自动化系课程笔记）",
        name_en="HelinXu/THUDA-9 (Automation Notes)",
        category_zh="书院与院系课程汇总",
        category_en="College & Dept Archives",
        url="https://github.com/HelinXu/THUDA-9",
        desc_zh="清华大学自动化系专业课程笔记汇总（控制/信号/电路等方向）。",
        desc_en="Tsinghua Dept. of Automation course notes covering control, signals, and circuits.",
    ),
    CommunityResource(
        id="thu-ee-notes",
        name_zh="Tsinghua-EE-Undergraduate-Notes（电子系笔记）",
        name_en="Tsinghua-EE-Undergraduate-Notes (EE)",
        category_zh="书院与院系课程汇总",
        category_en="College & Dept Archives",
        url="https://github.com/wln20/Tsinghua-EE-Undergraduate-Notes",
        desc_zh="清华大学电子系本科专业课日常笔记、考前总结与 CheatSheet 汇总。",
        desc_en="Tsinghua Electronic Engineering lecture notes, exam reviews, and cheat sheets.",
    ),
    CommunityResource(
        id="past-exam",
        name_zh="华清大学课程攻略共享计划（往年题库）",
        name_en="Past Exam & Course Share Hub",
        category_zh="往年题与综合课程库",
        category_en="Past Exams & Multi-Dept",
        url="https://in.closed.social:9443/pastExam/",
        desc_zh="全校公共课与各院系专业课往年试卷、复习资料与课程攻略汇总。",
        desc_en="Community index of past exam papers, review packs, and course guides across Tsinghua.",
    ),
    CommunityResource(
        id="svm-learning",
        name_zh="SVM.shengxue LearningMaterials（车辆/工科资料库）",
        name_en="SVM.shengxue LearningMaterials",
        category_zh="往年题与综合课程库",
        category_en="Past Exams & Multi-Dept",
        url="https://gitlab.com/svm.shengxue/learningmaterials/",
        desc_zh="GitLab 托管的工科/车辆方向课程课件、实验参考与复习资料汇总。",
        desc_en="GitLab repository of engineering course notes, labs, and exam prep materials.",
    ),
    CommunityResource(
        id="cloud-general-1",
        name_zh="清华云盘共享库 · 学习资料",
        name_en="Tsinghua Cloud · Study Materials",
        category_zh="清华云盘课程共享库",
        category_en="Tsinghua Cloud Shares",
        url="https://cloud.tsinghua.edu.cn/d/0e830015c1b0494ababd/?p=%2F&mode=list",
        desc_zh="汇总公共基础与专业课程学习资料的清华云盘共享链接。",
        desc_en="Shared Tsinghua Cloud link containing curated course study materials.",
    ),
    CommunityResource(
        id="cloud-xingjian",
        name_zh="行健书院学习网盘",
        name_en="Xingjian College Study Cloud",
        category_zh="清华云盘课程共享库",
        category_en="Tsinghua Cloud Shares",
        url="https://cloud.tsinghua.edu.cn/d/f60f12191bb1462fac36/?p=%2F&mode=list",
        desc_zh="行健书院课程资料、培养方案与学习导图共享网盘链接。",
        desc_en="Xingjian College shared drive with course packs, curricula, and study maps.",
    ),
    CommunityResource(
        id="cloud-general-2",
        name_zh="清华综合共享学习网盘",
        name_en="Tsinghua General Study Cloud",
        category_zh="清华云盘课程共享库",
        category_en="Tsinghua Cloud Shares",
        url="https://cloud.tsinghua.edu.cn/d/f60074ea86454216bf21/",
        desc_zh="按大一至大四必限/任选分类的课程资料、教材与学习笔记共享网盘链接。",
        desc_en="Shared drive organized by year covering course packs, textbooks, and study notes.",
    ),
)
