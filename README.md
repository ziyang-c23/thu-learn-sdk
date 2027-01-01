# THU Learn SDK & Studio UI (`thu-learn-sdk`)

> **项目官网（GitHub Pages）**：[https://ziyang-c23.github.io/thu-learn-sdk/](https://ziyang-c23.github.io/thu-learn-sdk/)

清华大学课程资料**收集、整理与长期沉淀**工具套件（**零第三方依赖** Python SDK、CLI 与本地 Studio Web UI）。统一打通**网络学堂（`learn.tsinghua.edu.cn`）**、**荷塘雨课堂（`pro.yuketang.cn`）**与 **`courseX` 课程档案（`tsinghua.app/courses`）**，在一套克制统一的 `00`～`05` 目录架构下，自动完成纯标准库 JPEG/PNG 无损合成 PDF、多流并发 HTTP `Range` 断点续传回放视频、字幕自动转讲稿、跨学期防覆盖合流、`.gitkeep` 骨架保护与一键 `thu-learn verify` 全库体检。

---

## 核心特性

- **零外部依赖**：基于 Python 3.11+ 标准库构建（`urllib` + `http.server` + SSE 实时进度流），无需虚拟环境与前端构建步骤，开箱即用。
- **三种安全登录方式**（绝不存储明文密码，本地会话文件 `~/.thu-learn-sdk/session.json` 权限为 `0600`）：
  1. **一键导入 Orca 浏览器会话**（支持清华二次认证与无密码扫码）
  2. **粘贴 Cookie / Copy as cURL**（适配 Chrome / Safari / Edge / Arc）
  3. **清华统一身份认证直连**（若触发二次验证/验证码会自动提示改用浏览器导入）
- **荷塘雨课堂完整归档（`--yuketang` / `thu-learn ykt`）**：采用与网络学堂完全统一的 `00`～`05` 按职能一级目录，内部按 `网络学堂/` 与 `雨课堂/`（英文模式 `learn/` 与 `yuketang/`）区分来源，彻底消除嵌套套娃；内置多线程并发下载与纯标准库无损 JPEG→PDF 编译器，自动把逐页课堂/课后课件合成为完整 `.pdf`，并按需下载课堂回放视频与慕课视频。
- **中英双语拉取与归档模式（`--lang zh|en`）**：支持一键切换英文版网络学堂接口与页面（`en_US`），自动使用英文课程名（如 `A General Introduction to Economics_10510273`）、统一英文目录结构（`00_Course_Info/`、`01_Notices/`、`02_Courseware/`、`03_Assignments/`、`04_Videos_and_Replays/`、`05_Discussions/`）与全英文 `README.md`/元数据文档，并在同步完成后自动恢复原站语言设置。
- **增量去重与完整性校验**：每门课程维护基于相对路径的 `.thu_learn_manifest.json`（移动归档目录后仍可命中增量跳过），下载流严格校验 `Content-Length` 并在断流/超时时自动重试，自动解码 Tomcat Latin-1 UTF-8 中文原文件名，原子写入防损坏。
- **本地可视化 Web UI（THU Learn Studio）**：多学期切换、课程检索与多选、免下载实时预览作业/公告/课件、可勾选同步项、实时 SSE 进度条与日志控制台、一键在 Finder 中打开归档目录。

---

## 快速开始

### 1. 启动本地 Web UI（推荐）

克隆后无需安装第三方依赖即可直接运行：

```bash
git clone https://github.com/ziyang-c23/thu-learn-sdk.git
cd thu-learn-sdk
PYTHONPATH=src python3 -m thu_learn_sdk.cli ui --port 8765
```

或者可编辑安装后直接使用 `thu-learn` 命令：

```bash
pip install -e . --no-build-isolation
thu-learn ui
```

浏览器将自动打开 `http://127.0.0.1:8765`。

### 2. 命令行（CLI）使用

```bash
# 1. 登录（从当前已登录的 Orca 浏览器一键导入，或 --cookie / 交互式账号密码）
thu-learn login --from-orca

# 2. 查看全部学期与当前学期课程（支持 --lang en 查看英文课程名与时间）
thu-learn semesters --lang en
thu-learn courses --lang en

# 3. 增量同步指定课程、多学期或全部历史学期
#    --flat 不套学期层；--lang en 英文模式；--yuketang 联动荷塘雨课堂；--coursex 补全 courseX 档案
#    --video-workers N 多流并发加速视频下载；--exclude 按关键词排除指定课程
thu-learn sync -c 经济学通论 -o ~/Downloads --flat
thu-learn sync -s 2025-2026-1 -s 2025-2026-2 -o ~/Downloads/lessons --flat --yuketang --coursex --ykt-videos --video-workers 8
thu-learn sync --all-semesters --exclude 体育 -o ~/Downloads/lessons --yuketang

# 4. 荷塘雨课堂独立命令（支持按学期筛选、课名清洗还原与排除过滤）
thu-learn ykt login --from-orca
thu-learn ykt courses -s 2025-2026-1
thu-learn ykt sync -s 2025-2026-1 -c 机器学习 -o ~/Downloads/lessons --flat --videos --video-workers 8

# 5. 一键全库完整性体检（校验 PDF / ZIP / Office / MP4 / MP3、.part 残留与 00-05 结构）
thu-learn verify ~/Downloads/lessons
thu-learn verify ~/Downloads/lessons --json

# 6. 脱敏导出（完整保留课件、题目与音视频，仅剔除个人提交/批改并脱敏学号/邮箱/成绩/自定义词）
thu-learn export ~/Downloads/lessons ~/Downloads/lessons-public --redact 你的姓名
```

### 3. 作为 Python SDK 调用

```python
from thu_learn_sdk import CourseSyncer, LearnClient, SyncOptions

client = LearnClient()
client.login_from_orca_browser()  # 或 client.login_with_cookie_text(raw_cookie)

courses = client.get_courses("2026-2027-1")
for c in courses:
    print(c.name, c.file_count, c.unsubmitted_homework_count)

syncer = CourseSyncer(client)
summary = syncer.sync_courses(
    courses,
    SyncOptions(
        output_dir="~/Downloads/THU-Learn-Archive",
        flat_output=False,
        language="en",  # "zh" (默认) 或 "en"（英文课程名、英文目录结构与英文元数据）
    ),
)
print(summary.to_dict())
```

---

## 统一本地归档目录结构（无嵌套双编号）

无论单拉网络学堂、单拉荷塘雨课堂，还是双平台联合同步，每门课均采用**同一套 `00`～`05` 按职能一级目录**，内部按 `网络学堂/` 与 `雨课堂/`（英文模式 `learn/` 与 `yuketang/`）清晰区分来源：

```text
<output_dir>/
└── 2026-2027-1/                             # 加 --flat 时省略此层
    └── 经济学通论_10510273/
        ├── README.md                        # 统一课程总览（含双平台统计与作业一览）
        ├── .thu_learn_manifest.json         # 网络学堂相对路径增量清单
        ├── .yuketang_manifest.json          # 雨课堂相对路径增量清单
        ├── 00_课程信息/
        │   ├── 网络学堂_课程信息.md
        │   ├── 雨课堂_班级信息.md
        │   └── 雨课堂_学习日志.md
        ├── 01_公告/
        │   ├── 网络学堂/                    # 公告汇总.md + 公告正文/ + 附件与图片/
        │   └── 雨课堂/                      # 公告汇总.md
        ├── 02_课件与资料/
        │   ├── 网络学堂/<分类>/             # 保留原中文文件名（PPTX/PDF/DOCX）
        │   └── 雨课堂/
        │       ├── 课堂课件/<堂次>/         # 逐页课件自动合成 PDF + 课堂详情.md
        │       ├── 课后课件/<标题>/         # 课后推送课件自动合成 PDF
        │       └── 线上章节/章节目录.md
        ├── 03_作业与测验/
        │   ├── 网络学堂/<序号>_<作业题目>/  # 作业详情.md + 题目附件/ + 我的提交/ + 答案与批改/
        │   └── 雨课堂/                      # 试卷与测验记录.md + 随堂习题汇总.md
        ├── 04_回放与视频/
        │   └── 雨课堂/                      # 回放与视频索引.md + 课堂回放/ + 慕课视频/
        └── 05_讨论与答疑/
            └── 讨论汇总.md
```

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
