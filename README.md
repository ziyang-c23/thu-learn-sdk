# THU Learn SDK & Studio (`thu-learn-sdk`)

> **项目官网（交互式演示）**：[https://ziyang-c23.github.io/thu-learn-sdk/](https://ziyang-c23.github.io/thu-learn-sdk/)

清华大学课程资料**一站式归档与沉淀工具套件**（**零第三方依赖**，纯 Python 3.11+ 标准库）。提供**本地可视化 Studio Web UI**、**极简 CLI** 与 **Python SDK** 三种使用形态，统一打通**网络学堂（`learn.tsinghua.edu.cn`）**、**荷塘雨课堂（`pro.yuketang.cn`）**与 **`courseX` 课程档案（`tsinghua.app/courses`）**，将课件、作业、回放与讲稿整理为清爽可检索的本地知识库。

---

## 三种使用形态，按需选择

| 形态 | 适用场景 | 入口 |
|---|---|---|
| **THU Learn Studio（本地 Web UI）** | 图形化选课、免下载预览课件/作业/公告、实时进度流、一键打开 Finder | `thu-learn ui` |
| **极简 CLI 命令行** | 批量拉取整学年或大学全部历史学期、多流并发续传回放、全库校验与脱敏导出 | `thu-learn sync / ykt / verify / export` |
| **Python SDK** | 零外部依赖嵌入个人脚本与自动化归档流水线 | `from thu_learn_sdk import ...` |

---

## 核心特性

- **本地可视化工作台（THU Learn Studio）**：一条命令在浏览器打开本地桌面级界面——支持网络学堂 / 荷塘雨课堂双平台切换、多学期筛选、免下载预览作业与公告、实时 SSE 进度条与日志控制台，以及一键在 Finder 打开归档目录。
- **双平台统一归档 + `courseX` 补全**：网络学堂与荷塘雨课堂自动对齐同名课程，共用同一套扁平 `00`～`05` 按职能一级目录，告别嵌套套娃；可选 `--coursex` 自动补齐官方课号、英文课名与排课信息。
- **无损课件 PDF & 字幕自动转讲稿**：纯标准库将雨课堂逐页课堂图片（支持 JPEG、普通 PNG 及 Adam7 隔行扫描 PNG）无损合成为单份 `.pdf`，并将 `.vtt/.srt` 字幕自动沉淀为带时间戳的可检索 Markdown 讲稿。
- **多流并发 + 断点续传**：内置多线程视频并发下载（`--video-workers`）与双端 HTTP `Range` 断点续传、严格 `Content-Length` 校验，大体积课堂回放断流零浪费。
- **一键体检与脱敏导出**：`thu-learn verify` 逐文件核验 PDF / Office / 音视频完整性；`thu-learn export` 在完整保留教学资料与课堂视频的前提下，一键剔除个人提交/批改并脱敏学号、邮箱与成绩。
- **零外部依赖 & 隐私安全**：仅需 Python 3.11+ 标准库，克隆即跑；绝不存储明文密码，本地会话 Cookie 文件权限固定为 `0600`，同时支持中英双语归档（`--lang zh|en`）。

---

## 快速开始

### 1. 启动本地可视化 Studio Web UI（推荐）

无需安装任何第三方依赖，克隆后直接启动：

```bash
git clone https://github.com/ziyang-c23/thu-learn-sdk.git
cd thu-learn-sdk
PYTHONPATH=src python3 -m thu_learn_sdk.cli ui --port 8765
```

浏览器将自动打开 `http://127.0.0.1:8765`，直接在界面内一键导入会话、挑选课程并下载。

> 如需全局使用 `thu-learn` 命令，可执行一次可编辑安装：
> ```bash
> pip install -e . --no-build-isolation
> thu-learn ui
> ```

### 2. 命令行（CLI）批量归档

```bash
# 1. 导入会话（从已登录浏览器一键导入，或 --cookie 粘贴 Cookie / Copy as cURL）
thu-learn login --from-orca
thu-learn ykt login --from-orca

# 2. 联合同步（支持多学期、全部历史学期、荷塘雨课堂联动与 courseX 课程档案）
thu-learn sync -c 线性代数 -o ~/Downloads/lessons --flat --yuketang --coursex
thu-learn sync -s 2025-2026-1 -s 2025-2026-2 -o ~/Downloads/lessons --flat --yuketang --coursex --ykt-videos --video-workers 8
thu-learn sync --all-semesters --exclude 体育 -o ~/Downloads/lessons --flat --yuketang

# 3. 荷塘雨课堂独立命令（支持按学期筛选、课名清洗还原与多流并发回放）
thu-learn ykt courses -s 2025-2026-1
thu-learn ykt sync -s 2025-2026-1 -c 机器学习 -o ~/Downloads/lessons --flat --videos --video-workers 8

# 4. 全库完整性体检（校验全部 PDF / ZIP / Office / MP4 / MP3 与 00–05 结构）
thu-learn verify ~/Downloads/lessons

# 5. 脱敏导出分享副本（完整保留课件、题目与音视频，仅剔除个人提交/批改并脱敏学号/邮箱/成绩）
thu-learn export ~/Downloads/lessons ~/Downloads/lessons-public --redact 你的姓名
```

### 3. 作为 Python SDK 调用

```python
from thu_learn_sdk import CourseSyncer, LearnClient, SyncOptions, verify_archive

client = LearnClient()
client.login_from_orca_browser()  # 或 client.login_with_cookie_text(raw_cookie)

courses = client.get_courses("2025-2026-1")
summary = CourseSyncer(client).sync_courses(
    courses,
    SyncOptions(
        output_dir="~/Downloads/lessons",
        flat_output=True,
        include_yuketang=True,
        include_coursex=True,
        yuketang_video_workers=8,
        language="zh",  # "zh"（默认）或 "en"
    ),
)
assert verify_archive("~/Downloads/lessons").ok
```

---

## 统一 `00`～`05` 本地归档目录结构

无论单拉网络学堂、单拉荷塘雨课堂，还是双平台联合同步，每门课均严格共享同一套按职能划分的一级目录，内部按 `网络学堂/` 与 `雨课堂/`（英文模式 `learn/` 与 `yuketang/`）清晰区分来源：

```text
<output_dir>/
└── 线性代数_10421324/                       # 默认按学期分目录，加 --flat 后扁平直出
    ├── README.md                            # 统一课程总览（含双平台统计与作业一览）
    ├── 00_课程信息/                         # 网络学堂大纲 + 雨课堂班级信息/日志 + courseX 档案
    ├── 01_公告/
    │   ├── 网络学堂/                        # 公告汇总.md + 公告正文/ + 附件与图片/
    │   └── 雨课堂/                          # 公告汇总.md
    ├── 02_课件与资料/
    │   ├── 网络学堂/<官方分类>/             # 保留原始中文文件名（PPTX / PDF / DOCX）
    │   └── 雨课堂/
    │       ├── 课堂课件/<日期_堂次>/*.pdf   # 逐页课件无损合成 PDF + 课堂详情.md
    │       ├── 课后课件/<标题>/*.pdf        # 课后推送课件无损合成 PDF
    │       └── 线上章节/章节目录.md
    ├── 03_作业与测验/
    │   ├── 网络学堂/<序号>_<作业题目>/      # 作业详情.md + 题目附件/ + 我的提交/ + 答案与批改/
    │   └── 雨课堂/                          # 试卷与测验记录.md + 随堂习题汇总.md
    ├── 04_回放与视频/
    │   └── 雨课堂/                          # 回放与视频索引.md + 课堂回放/（含字幕讲稿）+ 慕课视频/
    └── 05_讨论与答疑/
        └── 讨论汇总.md
```

*(注：同步引擎会自动维护相对路径增量清单与空/纯视频目录 `.gitkeep`，确保移动目录后仍命中增量去重、空骨架可直接纳入 Git 版本管理。)*

---

## 延伸参考：清华公开课程资料库汇总（仅保留直达链接）

以下均为清华同学维护的跨课程资料与往年题汇总库。由于各站点与共享网盘目录结构各异，本工具**仅在此作为参考导航列出，不会自动写入或拉取进你的本地个人归档目录**：

| 分类 | 资料库 | 说明 |
|---|---|---|
| 课程信息汇总 | [courseX — 课程信息共享计划](https://tsinghua.app/courses) | 跨学期清华官方课号、英文课名与排课信息查询 |
| 公共基础与往年题 | [华清大学课程攻略共享计划（往年题库）](https://in.closed.social:9443/pastExam/) | 全校公共课与各院系专业课往年试卷与复习题库汇总 |
| 公共基础与往年题 | [THU-math-source（基础数学资料库）](https://github.com/mathsdream/THU-math-source) | 清华公共基础数学课程（微积分、线性代数等）学习资料、讲义与习题汇总 |
| 书院与院系课程汇总 | [THU-Mathematics-Books（数学系资料）](https://github.com/Sparky-Xia/THU-Mathematics-Books) | 清华大学数学系多门专业课程教材、参考书目与课程资料汇总 |
| 书院与院系课程汇总 | [未央学习（未央书院文档）](https://weiyangxuexi.github.io) | 未央书院数理基础课与衔接工科专业课程攻略文档汇总 |
| 书院与院系课程汇总 | [THU-CST-Cracker（计算机系文档）](https://rekcarc-tsc-uht.readthedocs.io/en/latest/) | 清华计算机系课程攻略、实验经验与复习路线 |
| 书院与院系课程汇总 | [PKUanonym/REKCARC-TSC-UHT（计算机系总库）](https://github.com/PKUanonym/REKCARC-TSC-UHT) | 清华计算机系全套课程攻略、往年试卷与 A4 复习纸总库 |
| 书院与院系课程汇总 | [THSS-CRACKER（软件学院）](https://github.com/Starrah/THSS-CRACKER) | 清华软件学院课程评测、作业与大作业经验汇总 |
| 书院与院系课程汇总 | [HelinXu/THUDA-9（自动化系笔记）](https://github.com/HelinXu/THUDA-9) | 清华自动化系课程笔记汇总（控制/信号/电路方向） |
| 书院与院系课程汇总 | [Tsinghua-EE-Undergraduate-Notes（电子系笔记）](https://github.com/wln20/Tsinghua-EE-Undergraduate-Notes) | 清华电子系本科专业课日常笔记与 CheatSheet 汇总 |
| 书院与院系课程汇总 | [车辆学院学习资料库（SVM）](https://gitlab.com/svm.shengxue/learningmaterials/) | 清华大学车辆与运载学院托管在 GitLab 的专业课课件与复习资料汇总 |
| 清华云盘院系学习库 | [未央学习资料共享网盘](https://cloud.tsinghua.edu.cn/d/cc494ee97f884a3b9ffb) | 124 个课程目录，涵盖数学、物理、力学、机械、土木、工物、电类、材料与能源动力等 15 大基础与工科门类 |
| 清华云盘院系学习库 | [行健书院学习网盘](https://cloud.tsinghua.edu.cn/d/f60f12191bb1462fac36/?p=%2F&mode=list) | 行健书院大一至大四课程资料、课组选修、各级培养方案、学习手册与网盘导图 |
| 清华云盘院系学习库 | [医 / 药 / 生医工学习资料网盘](https://cloud.tsinghua.edu.cn/d/0e830015c1b0494ababd/?p=%2F&mode=list) | 医学实验班、生物医学工程与药学院课程资料、电子书及推研手册，并附带 14 个其他院系课程目录 |
| 清华云盘院系学习库 | [机械系学习资料网盘](https://cloud.tsinghua.edu.cn/d/f60074ea86454216bf21/) | 清华大学机械工程系大一至大四必限/任选课程、教材专区、学习笔记、辅修与推研资料 |

> **免责声明**：以上导航仅收录公开可访问的课程资料库链接，本项目不抓取、不托管亦不转存任何第三方网盘或仓库内容。若有侵权、内部使用范围限制或其他顾虑，请相关资源的作者或维护者通过 [GitHub Issues（@ziyang-c23）](https://github.com/ziyang-c23/thu-learn-sdk/issues) 告知，核实后将尽快删除；也欢迎通过 Issue 补充更多公开课程资料库。
