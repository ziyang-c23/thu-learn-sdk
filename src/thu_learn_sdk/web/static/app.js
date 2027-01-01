(() => {
  const $ = (id) => document.getElementById(id);

  const state = {
    authenticated: false,
    session: null,
    yktAuthenticated: false,
    yktSession: null,
    source: "learn", // "learn" | "ykt"
    semesters: [],
    currentSemester: "",
    language: "zh",
    courses: [],
    yktCourses: [],
    selectedIds: new Set(),
    yktSelectedIds: new Set(),
    previewCourse: null,
    previewData: null,
    previewTab: "homeworks",
    activeEventSource: null,
  };

  async function api(path, options = {}) {
    const res = await fetch(path, {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    });
    const data = await res.json().catch(() => ({ ok: false, error: `HTTP ${res.status}` }));
    if (!res.ok || data.ok === false) {
      const err = new Error(data.error || `请求失败 (${res.status})`);
      err.authRequired = Boolean(data.auth_required);
      throw err;
    }
    return data;
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function formatBytes(bytes) {
    if (!bytes) return "0 B";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
  }

  function setAuthError(msg) {
    const box = $("authError");
    if (!msg) {
      box.classList.add("hidden");
      box.textContent = "";
      return;
    }
    box.textContent = msg;
    box.classList.remove("hidden");
  }

  function updateSessionUI() {
    const badge = $("sessionBadge");
    if (state.authenticated && state.session) {
      const name = state.session.user_name || state.session.student_id || "已连接";
      const sem = state.session.current_semester_name || state.session.current_semester || "";
      badge.textContent = `${name}${sem ? " · " + sem : ""}`;
      badge.className = "pill pill-ok";
      $("authView").classList.add("hidden");
      $("workspaceView").classList.remove("hidden");
      $("btnLogout").classList.remove("hidden");
      $("btnOpenDirTop").classList.remove("hidden");
      $("btnConnectYkt").classList.remove("hidden");
    } else {
      badge.textContent = "未连接网络学堂";
      badge.className = "pill pill-muted";
      $("authView").classList.remove("hidden");
      $("workspaceView").classList.add("hidden");
      $("btnLogout").classList.add("hidden");
      $("btnOpenDirTop").classList.add("hidden");
      $("btnConnectYkt").classList.add("hidden");
    }
    updateYktUI();
  }

  function updateYktUI() {
    const yb = $("yktBadge");
    if (state.yktAuthenticated && state.yktSession) {
      yb.textContent = `雨课堂：${state.yktSession.user_name || "已连接"}`;
      yb.className = "pill pill-ok";
      $("btnConnectYkt").textContent = "刷新雨课堂";
    } else {
      yb.textContent = "雨课堂未连接";
      yb.className = "pill pill-muted";
      $("btnConnectYkt").textContent = "导入雨课堂会话";
    }
  }

  function updateSelectedPill() {
    const count = state.source === "ykt" ? state.yktSelectedIds.size : state.selectedIds.size;
    $("selectedCountPill").textContent = state.source === "ykt" ? `已选 ${count} 班` : `已选 ${count} 门`;
    $("btnStartSync").disabled = count === 0;
  }

  function renderStats(list) {
    const totalFiles = list.reduce((a, c) => a + (c.file_count || 0), 0);
    const totalNotices = list.reduce((a, c) => a + (c.notice_count || 0), 0);
    const unsubmitted = list.reduce((a, c) => a + (c.unsubmitted_homework_count || 0), 0);
    $("statsRow").innerHTML = `
      <div class="stat-tile"><div class="stat-val">${list.length}</div><div class="stat-lbl">当前学期课程</div></div>
      <div class="stat-tile"><div class="stat-val">${totalFiles}</div><div class="stat-lbl">课件总数</div></div>
      <div class="stat-tile"><div class="stat-val">${totalNotices}</div><div class="stat-lbl">公告总数</div></div>
      <div class="stat-tile"><div class="stat-val" style="color:${unsubmitted > 0 ? 'var(--warn)' : 'var(--ok)'}">${unsubmitted}</div><div class="stat-lbl">待交作业</div></div>
    `;
  }

  function renderCourses() {
    if (state.source === "ykt") {
      renderYktCourses();
      return;
    }
    const q = $("courseSearch").value.trim().toLowerCase();
    const filtered = state.courses.filter((c) => {
      if (!q) return true;
      return (
        (c.name || "").toLowerCase().includes(q) ||
        (c.english_name || "").toLowerCase().includes(q) ||
        (c.course_number || "").toLowerCase().includes(q) ||
        (c.teacher_name || "").toLowerCase().includes(q)
      );
    });
    renderStats(state.courses);
    const container = $("courseList");
    if (!filtered.length) {
      container.innerHTML = `<div class="empty-state">当前条件下没有匹配的课程。</div>`;
      updateSelectedPill();
      return;
    }

    container.innerHTML = filtered
      .map((c) => {
        const checked = state.selectedIds.has(c.id);
        const unsubBadge =
          c.unsubmitted_homework_count > 0
            ? `<span class="pill pill-warn">待交 ${c.unsubmitted_homework_count}</span>`
            : `<span class="pill pill-ok">无待交</span>`;
        const primaryName = state.language === "en" && c.english_name ? c.english_name : c.name;
        const secondaryName = state.language === "en" ? (c.name || c.semester_id) : (c.english_name || c.semester_id);
        return `
          <article class="course-card ${checked ? "selected" : ""}" data-course-id="${escapeHtml(c.id)}">
            <div class="course-top">
              <input type="checkbox" class="course-cb" data-id="${escapeHtml(c.id)}" ${checked ? "checked" : ""} />
              <div>
                <div class="course-name">${escapeHtml(primaryName)}</div>
                <div class="course-code">${escapeHtml(c.course_number)}-${escapeHtml(c.course_index)} · ${escapeHtml(c.teacher_name || "未知教师")}</div>
              </div>
            </div>
            <div class="course-meta">${escapeHtml(c.time_location || "暂无上课时间地点")}</div>
            <div class="course-badges">
              <span class="pill pill-muted">课件 ${c.file_count}</span>
              <span class="pill pill-muted">公告 ${c.notice_count}</span>
              <span class="pill pill-muted">作业 ${c.homework_count}</span>
              ${unsubBadge}
            </div>
            <div class="course-foot">
              <span class="muted">${escapeHtml(secondaryName)}</span>
              <button class="btn btn-ghost btn-sm btn-preview" data-id="${escapeHtml(c.id)}" type="button">预览详情</button>
            </div>
          </article>
        `;
      })
      .join("");

    container.querySelectorAll(".course-cb").forEach((cb) => {
      cb.addEventListener("change", () => {
        const id = cb.dataset.id;
        if (cb.checked) state.selectedIds.add(id);
        else state.selectedIds.delete(id);
        cb.closest(".course-card").classList.toggle("selected", cb.checked);
        updateSelectedPill();
      });
    });

    container.querySelectorAll(".btn-preview").forEach((btn) => {
      btn.addEventListener("click", () => loadCoursePreview(btn.dataset.id));
    });

    updateSelectedPill();
  }

  function renderYktCourses() {
    const q = $("courseSearch").value.trim().toLowerCase();
    const container = $("courseList");
    if (!state.yktAuthenticated) {
      $("statsRow").innerHTML = "";
      container.innerHTML = `<div class="empty-state">尚未连接荷塘雨课堂。请先在 Orca 浏览器登录 <code>pro.yuketang.cn</code>，然后点击右上角「导入雨课堂会话」。</div>`;
      updateSelectedPill();
      return;
    }
    const filtered = state.yktCourses.filter((c) => {
      if (!q) return true;
      return (
        (c.display_name || "").toLowerCase().includes(q) ||
        (c.course_name || "").toLowerCase().includes(q) ||
        (c.classroom_name || "").toLowerCase().includes(q) ||
        (c.teacher_name || "").toLowerCase().includes(q) ||
        (c.classroom_id || "").toLowerCase().includes(q)
      );
    });
    $("statsRow").innerHTML = `
      <div class="stat-tile"><div class="stat-val">${state.yktCourses.length}</div><div class="stat-lbl">荷塘雨课堂班级</div></div>
      <div class="stat-tile"><div class="stat-val">${state.yktSelectedIds.size}</div><div class="stat-lbl">已选同步班级</div></div>
    `;
    if (!filtered.length) {
      container.innerHTML = `<div class="empty-state">当前条件下没有匹配的雨课堂班级。</div>`;
      updateSelectedPill();
      return;
    }
    container.innerHTML = filtered
      .map((c) => {
        const checked = state.yktSelectedIds.has(c.classroom_id);
        return `
          <article class="course-card ${checked ? "selected" : ""}" data-ykt-id="${escapeHtml(c.classroom_id)}">
            <div class="course-top">
              <input type="checkbox" class="ykt-cb" data-id="${escapeHtml(c.classroom_id)}" ${checked ? "checked" : ""} />
              <div>
                <div class="course-name">${escapeHtml(c.display_name || c.course_name)}</div>
                <div class="course-code">${escapeHtml(c.classroom_name || c.classroom_id)} · ${escapeHtml(c.teacher_name || "未知教师")}</div>
              </div>
            </div>
            <div class="course-badges">
              <span class="pill pill-purple">雨课堂 ID ${escapeHtml(c.classroom_id)}</span>
              ${c.semester_id ? `<span class="pill pill-muted">${escapeHtml(c.semester_id)}</span>` : ""}
              <span class="pill pill-muted">人数 ${c.student_count || 0}</span>
            </div>
          </article>
        `;
      })
      .join("");
    container.querySelectorAll(".ykt-cb").forEach((cb) => {
      cb.addEventListener("change", () => {
        const id = cb.dataset.id;
        if (cb.checked) state.yktSelectedIds.add(id);
        else state.yktSelectedIds.delete(id);
        cb.closest(".course-card").classList.toggle("selected", cb.checked);
        updateSelectedPill();
      });
    });
    updateSelectedPill();
  }

  async function loadYktCourses() {
    if (!state.yktAuthenticated) {
      renderYktCourses();
      return;
    }
    $("courseList").innerHTML = `<div class="empty-state">正在加载荷塘雨课堂班级列表...</div>`;
    const data = await api("/api/ykt/courses");
    state.yktCourses = data.courses || [];
    renderYktCourses();
  }

  async function loadSemestersAndCourses() {
    const semData = await api(`/api/semesters?lang=${encodeURIComponent(state.language)}`);
    state.semesters = semData.semesters || [];
    const sel = $("semesterSelect");
    const prevSem = state.currentSemester;
    sel.innerHTML = state.semesters
      .map((s) => `<option value="${escapeHtml(s.id)}" ${(prevSem ? s.id === prevSem : s.is_current) ? "selected" : ""}>${escapeHtml(s.name || s.id)}${s.is_current ? (state.language === "en" ? " (Current)" : "（当前）") : ""}</option>`)
      .join("");
    const current = (prevSem && state.semesters.find((s) => s.id === prevSem)) || state.semesters.find((s) => s.is_current) || state.semesters[0];
    state.currentSemester = current ? current.id : "";
    await loadCourses(state.currentSemester);
  }

  async function loadCourses(semesterId) {
    $("courseList").innerHTML = `<div class="empty-state">正在加载课程列表...</div>`;
    const data = await api(`/api/courses?semester=${encodeURIComponent(semesterId || "")}&lang=${encodeURIComponent(state.language)}`);
    state.courses = data.courses || [];
    state.selectedIds = new Set(state.courses.map((c) => c.id));
    renderCourses();
  }

  async function loadCoursePreview(courseId) {
    const course = state.courses.find((c) => c.id === courseId);
    state.previewCourse = course;
    $("previewTitle").textContent = course ? course.name : "课程详情";
    $("previewMeta").textContent = "加载中...";
    $("previewTabs").classList.remove("hidden");
    $("previewBody").innerHTML = `<div class="empty-state">正在实时拉取网络学堂数据...</div>`;
    try {
      const data = await api(`/api/course/${encodeURIComponent(courseId)}/preview`);
      state.previewData = data;
      $("previewMeta").textContent = `${data.files.length} 份课件 · ${data.notices.length} 条公告 · ${data.homeworks.length} 次作业`;
      renderPreviewBody();
    } catch (err) {
      $("previewBody").innerHTML = `<div class="alert alert-error">${escapeHtml(err.message)}</div>`;
    }
  }

  function renderPreviewBody() {
    const data = state.previewData;
    const body = $("previewBody");
    if (!data) return;

    if (state.previewTab === "homeworks") {
      if (!data.homeworks.length) {
        body.innerHTML = `<div class="empty-state">本课程暂无作业。</div>`;
        return;
      }
      const statusMap = {
        unsubmitted: ["待提交", "pill-warn"],
        submitted: ["已提交", "pill-ok"],
        graded: ["已批改", "pill-purple"],
      };
      body.innerHTML = data.homeworks
        .map((h) => {
          const [lbl, cls] = statusMap[h.status] || [h.status, "pill-muted"];
          return `
            <div class="preview-item">
              <div class="preview-item-title">
                <span>${escapeHtml(h.title)}</span>
                <span class="pill ${cls}">${lbl}</span>
              </div>
              <div class="preview-item-meta">
                截止：${escapeHtml(h.deadline || "—")} · 提交：${escapeHtml(h.submit_time || "未交")}${h.grade ? " · 成绩：" + escapeHtml(h.grade) : ""}
              </div>
            </div>
          `;
        })
        .join("");
    } else if (state.previewTab === "notices") {
      if (!data.notices.length) {
        body.innerHTML = `<div class="empty-state">本课程暂无公告。</div>`;
        return;
      }
      body.innerHTML = data.notices
        .map(
          (n) => `
          <div class="preview-item">
            <div class="preview-item-title">
              <span>${escapeHtml(n.title)}</span>
              <span class="muted">${escapeHtml(n.publish_time)}</span>
            </div>
            <div class="preview-item-meta">发布者：${escapeHtml(n.publisher || "—")}${n.embedded_image_urls.length ? ` · 含 ${n.embedded_image_urls.length} 张内嵌图` : ""}</div>
            <div class="preview-item-body">${escapeHtml((n.content_markdown || "").slice(0, 320))}</div>
          </div>
        `
        )
        .join("");
    } else if (state.previewTab === "files") {
      if (!data.files.length) {
        body.innerHTML = `<div class="empty-state">本课程暂无课件文件。</div>`;
        return;
      }
      body.innerHTML = data.files
        .map(
          (f) => `
          <div class="preview-item">
            <div class="preview-item-title">
              <span>${escapeHtml(f.title)}</span>
              <span class="pill pill-muted">${escapeHtml(f.file_type || "file")} · ${escapeHtml(f.size_text || formatBytes(f.size_bytes))}</span>
            </div>
            <div class="preview-item-meta">分类：${escapeHtml(f.category_title || "课件")} · 上传：${escapeHtml(f.upload_time || "—")}</div>
          </div>
        `
        )
        .join("");
    } else if (state.previewTab === "info") {
      const info = data.info || {};
      body.innerHTML = `
        <div class="preview-item">
          <div class="preview-item-title"><span>基本信息</span></div>
          <div class="preview-item-meta">主讲：${escapeHtml(info.teacher || "—")} · 学分：${escapeHtml(info.credits || "—")} · 学时：${escapeHtml(info.hours || "—")}</div>
          ${info.office_hour ? `<div class="preview-item-meta">Open Office Hour：${escapeHtml(info.office_hour)}</div>` : ""}
          <div class="preview-item-body">${escapeHtml(info.description_zh || "暂无课程简介")}</div>
        </div>
      `;
    }
  }

  function appendLog(kind, msg) {
    const log = $("syncLog");
    const div = document.createElement("div");
    const clsMap = {
      file_done: "log-done",
      done: "log-done",
      file_skip: "log-skip",
      warn: "log-warn",
      error: "log-err",
      course: "log-course",
    };
    div.className = `log-line ${clsMap[kind] || ""}`;
    div.textContent = `[${kind}] ${msg}`;
    log.appendChild(div);
    log.scrollTop = log.scrollHeight;
  }

  async function startSync() {
    const isYkt = state.source === "ykt";
    if (isYkt ? !state.yktSelectedIds.size : !state.selectedIds.size) return;
    if (state.activeEventSource) {
      state.activeEventSource.close();
      state.activeEventSource = null;
    }

    $("progressBox").classList.remove("hidden");
    $("summaryBanner").classList.add("hidden");
    $("syncLog").innerHTML = "";
    $("progressFill").style.width = "2%";
    $("progressPct").textContent = "0%";
    $("progressLabel").textContent = "正在创建同步任务...";
    $("btnStartSync").disabled = true;

    try {
      let job_id;
      if (isYkt) {
        const payload = {
          classroom_ids: Array.from(state.yktSelectedIds),
          output_dir: $("outputDirInput").value.trim(),
          download_videos: $("optYktVideos").checked,
          skip_existing: $("optSkipExisting").checked,
          flat_output: $("optFlatOutput").checked,
          language: $("optLanguage").value,
          max_file_size_mb: Number($("optMaxSize").value || 0),
        };
        ({ job_id } = await api("/api/ykt/sync", { method: "POST", body: JSON.stringify(payload) }));
      } else {
        const payload = {
          semester_id: state.currentSemester,
          course_ids: Array.from(state.selectedIds),
          output_dir: $("outputDirInput").value.trim(),
          include_info: $("optInfo").checked,
          include_notices: $("optNotices").checked,
          include_files: $("optFiles").checked,
          include_homeworks: $("optHomeworks").checked,
          include_submitted_files: $("optSubmitted").checked,
          include_discussions: $("optDiscussions").checked,
          include_yuketang: $("optYuketang").checked,
          yuketang_download_videos: $("optYktVideos").checked,
          skip_existing: $("optSkipExisting").checked,
          flat_output: $("optFlatOutput").checked,
          language: $("optLanguage").value,
          max_file_size_mb: Number($("optMaxSize").value || 0),
        };
        ({ job_id } = await api("/api/sync", { method: "POST", body: JSON.stringify(payload) }));
      }

      const es = new EventSource(`/api/sync/${encodeURIComponent(job_id)}/events`);
      state.activeEventSource = es;

      es.onmessage = (ev) => {
        const msg = JSON.parse(ev.data);
        if (msg.kind === "job_finished") {
          es.close();
          state.activeEventSource = null;
          $("btnStartSync").disabled = false;
          if (msg.status === "error") {
            appendLog("error", msg.error || "同步失败");
            $("progressLabel").textContent = "同步出错";
          } else {
            const s = msg.summary || {};
            $("progressFill").style.width = "100%";
            $("progressPct").textContent = "100%";
            $("progressLabel").textContent = "全部同步完成";
            const banner = $("summaryBanner");
            if (isYkt) {
              banner.textContent = `雨课堂同步完成！${s.classrooms_synced || 0} 个班级 · ${s.lessons_synced || 0} 节课堂 · 合成 ${s.pdfs_created || 0} 份 PDF · 视频 ${s.videos_downloaded || 0} 份（共 ${formatBytes(s.bytes_downloaded || 0)}）`;
            } else {
              const yktNote = s.yuketang_pdfs_created || s.yuketang_lessons_synced ? ` · 雨课堂 ${s.yuketang_lessons_synced || 0} 堂 / ${s.yuketang_pdfs_created || 0} PDF` : "";
              banner.textContent = `完成！同步 ${s.courses_synced || 0} 门课 · 新增课件 ${s.files_downloaded || 0} 份（跳过 ${s.files_skipped || 0} 份）· 公告 ${s.notices_saved || 0} 条 · 作业 ${s.homeworks_saved || 0} 次${yktNote}（共 ${formatBytes(s.bytes_downloaded || 0)}）`;
            }
            banner.classList.remove("hidden");
          }
          return;
        }
        if (typeof msg.progress === "number") {
          const pct = Math.min(100, Math.max(0, Math.round(msg.progress * 100)));
          $("progressFill").style.width = `${pct}%`;
          $("progressPct").textContent = `${pct}%`;
        }
        if (msg.kind === "file_progress") {
          $("progressLabel").textContent = `${msg.message} (${formatBytes(msg.bytes_done)} / ${formatBytes(msg.bytes_total)})`;
        } else {
          $("progressLabel").textContent = msg.message || "";
          appendLog(msg.kind, msg.message || "");
        }
      };

      es.onerror = () => {
        es.close();
        state.activeEventSource = null;
        $("btnStartSync").disabled = false;
      };
    } catch (err) {
      appendLog("error", err.message);
      $("btnStartSync").disabled = false;
    }
  }

  async function openOutputDir() {
    await api("/api/open-dir", {
      method: "POST",
      body: JSON.stringify({ path: $("outputDirInput").value.trim() }),
    });
  }

  function bindEvents() {
    // Auth tabs
    document.querySelectorAll("[data-auth-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const key = btn.dataset.authTab;
        document.querySelectorAll("[data-auth-tab]").forEach((b) => b.classList.toggle("active", b === btn));
        document.querySelectorAll(".auth-panel").forEach((p) => p.classList.toggle("hidden", p.id !== `authTab-${key}`));
        setAuthError("");
      });
    });

    // Preview tabs
    document.querySelectorAll("[data-preview-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.previewTab = btn.dataset.previewTab;
        document.querySelectorAll("[data-preview-tab]").forEach((b) => b.classList.toggle("active", b === btn));
        renderPreviewBody();
      });
    });

    // Login actions
    $("btnLoginOrca").addEventListener("click", async () => {
      setAuthError("");
      $("btnLoginOrca").disabled = true;
      try {
        const res = await api("/api/login/orca", { method: "POST", body: "{}" });
        state.authenticated = true;
        state.session = res.session;
        updateSessionUI();
        await loadSemestersAndCourses();
      } catch (err) {
        setAuthError(err.message);
      } finally {
        $("btnLoginOrca").disabled = false;
      }
    });

    $("btnLoginCookie").addEventListener("click", async () => {
      setAuthError("");
      $("btnLoginCookie").disabled = true;
      try {
        const res = await api("/api/login/cookie", {
          method: "POST",
          body: JSON.stringify({ raw: $("cookieInput").value }),
        });
        state.authenticated = true;
        state.session = res.session;
        updateSessionUI();
        await loadSemestersAndCourses();
      } catch (err) {
        setAuthError(err.message);
      } finally {
        $("btnLoginCookie").disabled = false;
      }
    });

    $("btnLoginCred").addEventListener("click", async () => {
      setAuthError("");
      $("btnLoginCred").disabled = true;
      try {
        const res = await api("/api/login/credentials", {
          method: "POST",
          body: JSON.stringify({ username: $("credUser").value, password: $("credPass").value }),
        });
        $("credPass").value = "";
        state.authenticated = true;
        state.session = res.session;
        updateSessionUI();
        await loadSemestersAndCourses();
      } catch (err) {
        setAuthError(err.message);
      } finally {
        $("btnLoginCred").disabled = false;
      }
    });

    $("btnLogout").addEventListener("click", async () => {
      await api("/api/logout", { method: "POST", body: "{}" });
      state.authenticated = false;
      state.session = null;
      state.courses = [];
      state.selectedIds.clear();
      updateSessionUI();
    });

    $("semesterSelect").addEventListener("change", (e) => {
      state.currentSemester = e.target.value;
      loadCourses(state.currentSemester);
    });
    $("optLanguage").addEventListener("change", (e) => {
      state.language = e.target.value;
      if (state.authenticated) {
        loadSemestersAndCourses();
      }
    });
    $("courseSearch").addEventListener("input", renderCourses);
    // Platform tabs (Web Learning vs Rain Classroom)
    document.querySelectorAll("[data-source-tab]").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.source = btn.dataset.sourceTab;
        document.querySelectorAll("[data-source-tab]").forEach((b) => b.classList.toggle("active", b === btn));
        $("semesterWrap").classList.toggle("hidden", state.source === "ykt");
        if (state.source === "ykt") loadYktCourses();
        else renderCourses();
      });
    });

    $("btnConnectYkt").addEventListener("click", async () => {
      $("btnConnectYkt").disabled = true;
      try {
        const res = await api("/api/ykt/login/orca", { method: "POST", body: "{}" });
        state.yktAuthenticated = true;
        state.yktSession = res.session;
        updateYktUI();
        if (state.source === "ykt") await loadYktCourses();
      } catch (err) {
        alert(`荷塘雨课堂会话导入失败：${err.message}`);
      } finally {
        $("btnConnectYkt").disabled = false;
      }
    });

    $("btnSelectAll").addEventListener("click", () => {
      if (state.source === "ykt") {
        state.yktCourses.forEach((c) => state.yktSelectedIds.add(c.classroom_id));
        renderYktCourses();
      } else {
        state.courses.forEach((c) => state.selectedIds.add(c.id));
        renderCourses();
      }
    });
    $("btnClearSel").addEventListener("click", () => {
      if (state.source === "ykt") {
        state.yktSelectedIds.clear();
        renderYktCourses();
      } else {
        state.selectedIds.clear();
        renderCourses();
      }
    });
    $("btnRefreshCourses").addEventListener("click", () => {
      if (state.source === "ykt") loadYktCourses();
      else loadCourses(state.currentSemester);
    });
    $("btnStartSync").addEventListener("click", startSync);
    $("btnOpenDir").addEventListener("click", openOutputDir);
    $("btnOpenDirTop").addEventListener("click", openOutputDir);
  }

  async function init() {
    bindEvents();
    try {
      const data = await api("/api/session");
      if (data.default_output_dir) $("outputDirInput").value = data.default_output_dir;
      state.authenticated = Boolean(data.authenticated);
      state.session = data.session || null;
      updateSessionUI();
      if (state.authenticated) {
        await loadSemestersAndCourses();
      }
      const yktData = await api("/api/ykt/session").catch(() => ({ authenticated: false }));
      state.yktAuthenticated = Boolean(yktData.authenticated);
      state.yktSession = yktData.session || null;
      updateYktUI();
    } catch (err) {
      setAuthError(err.message);
    }
  }

  init();
})();
