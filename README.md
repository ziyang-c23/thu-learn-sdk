# THU Learn SDK & Studio UI (`thu-learn-sdk`)

清华大学网络学堂（`learn.tsinghua.edu.cn` / learn2018）与 **荷塘雨课堂（`pro.yuketang.cn`）** **零第三方依赖** Python SDK、命令行工具（CLI）与本地可视化 Web UI。支持按学期与课程一键增量归档**课程信息、公告全文及内嵌图片/二维码、全部课件原文件、作业说明与附件（含题目附件、本人提交及批改附件）、课程讨论、以及荷塘雨课堂课堂课件（自动零依赖无损合成 PDF）、课堂回放视频、课后课件、慕课章节与测验记录**，并自动生成结构化 `README.md`。

---

## 核心特性

- **零外部依赖**：基于 Python 3.11+ 标准库构建（`urllib` + `http.server` + SSE 实时进度流），无需虚拟环境与前端构建步骤，开箱即用。
- **三种安全登录方式**（绝不存储明文密码，本地会话文件 `~/.thu-learn-sdk/session.json` 权限为 `0600`）：
  1. **一键导入 Orca 浏览器会话**（支持清华二次认证与无密码扫码）
  2. **粘贴 Cookie / Copy as cURL**（适配 Chrome / Safari / Edge / Arc）
  3. **清华统一身份认证直连**（若触发二次验证/验证码会自动提示改用浏览器导入）
- **荷塘雨课堂完整归档（`--yuketang` / `thu-learn ykt`）**：支持自动匹配网络学堂课程对应的荷塘雨课堂班级合并归档至 `04_雨课堂/`（英文模式 `04_Rain_Classroom/`），也支持独立拉取任意雨课堂班级；内置纯标准库无损 JPEG→PDF 编译器，自动把逐页课堂/课后课件合成为完整 `.pdf`，并按需下载课堂回放视频与慕课视频。
- **中英双语拉取与归档模式（`--lang zh|en`）**：支持一键切换英文版网络学堂接口与页面（`en_US`），自动使用英文课程名（如 `A General Introduction to Economics_10510273`）、英文目录结构（`00_Course_Info_and_Notices/`、`01_Courseware/`、`02_Assignments/`、`03_Discussions/`、`04_Rain_Classroom/`）与全英文 `README.md`/元数据文档，并在同步完成后自动恢复原站语言设置。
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

# 3. 增量同步指定课程或整学期全部课程
#    --flat 不套学期层；--lang en 英文模式；--yuketang 同时同步关联荷塘雨课堂
thu-learn sync -c 经济学通论 -o ~/Downloads --flat
thu-learn sync -c Economics -o ~/Downloads --flat --lang en --yuketang
thu-learn sync -s 2026-2027-1 -o ~/Downloads/THU-Learn-Archive --yuketang --ykt-videos

# 4. 荷塘雨课堂独立命令（支持任意雨课堂班级，如未央计划/讲座/往期课程）
thu-learn ykt login --from-orca
thu-learn ykt courses
thu-learn ykt sync -c 机器学习 -o ~/Downloads --flat           # 课堂课件自动合成 PDF
thu-learn ykt sync -c 机器学习 -o ~/Downloads --flat --videos  # 同时下载课堂回放视频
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

## 本地归档目录结构

```text
<output_dir>/
└── 2026-2027-1/
    └── 经济学通论_10510273/
        ├── README.md                      # 自动生成的课程总览与作业一览
        ├── .thu_learn_manifest.json       # 增量去重清单
        ├── 00_课程信息与公告/
        │   ├── 课程信息.md
        │   ├── 公告汇总.md                # 内嵌图片已自动重写为本地相对路径
        │   ├── 公告/<日期>_<标题>.md
        │   └── 公告附件与图片/
        ├── 01_课件/<网络学堂分类>/        # 保留原始中文文件名
        ├── 02_作业/<序号>_<作业题目>/
        │   ├── 作业详情.md
        │   ├── 题目附件/
        │   ├── 我的提交/
        │   └── 答案与批改/
        ├── 03_讨论与答疑/
        │   └── 讨论汇总.md
        └── 04_雨课堂/                     # 启用 --yuketang 时自动关联归档
            ├── README.md
            ├── 00_课程信息与日志/
            ├── 01_课堂课件与回放/          # 逐页课件自动合成 PDF + 可选回放 MP4
            ├── 02_课后课件/
            ├── 03_线上学习章节/            # 慕课章节目录与可选视频
            └── 04_公告与测验/
```
