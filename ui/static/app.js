(() => {
  "use strict";

  const state = {
    data: null,
    view: "chats",
    tab: "members",
    conversation: { kind: "group", id: "group" },
    search: "",
    unread: {},
    lastCounts: null,
    assetFilter: "all",
    connected: true,
    forceScroll: false,
  };

  const el = {};
  const ROLE_ORDER = ["lead", "specialist", "worker"];
  const ROLE_NAMES = { lead: "主控", specialist: "固定角色", worker: "Worker" };

  document.addEventListener("DOMContentLoaded", init);

  async function init() {
    for (const id of [
      "chat-list", "messages", "chat-scroll", "chat-title", "chat-subtitle",
      "chat-avatar", "typing", "typing-text", "composer-input", "send",
      "aside-body", "aside", "search", "sidebar-title", "sidebar-sub", "library",
      "mode-label", "mode-dot", "session-id", "goal-dialog", "goal-input",
      "goal-form", "goal-submit", "goal-hint", "goal-cancel", "toast",
      "context-dialog", "context-title", "context-subtitle",
      "context-usage", "context-fill", "context-sections",
      "context-note", "context-close",
    ]) el[id] = document.getElementById(id);
    bindEvents();
    await poll();
    window.setInterval(poll, 1200);
  }

  function bindEvents() {
    document.querySelectorAll(".rail-btn").forEach((button) => {
      button.addEventListener("click", () => {
        state.view = button.dataset.view;
        if (state.view === "assets") state.tab = "assets";
        if (state.view === "evolution") state.tab = "evolution";
        document.querySelectorAll(".rail-btn").forEach((item) => {
          item.classList.toggle("active", item === button);
        });
        if (state.view === "chats" && window.innerWidth <= 720) {
          document.querySelector(".sidebar").classList.add("mobile-open");
        }
        render();
      });
    });
    document.querySelectorAll(".aside-tab").forEach((button) => {
      button.addEventListener("click", () => {
        state.tab = button.dataset.tab;
        renderAside();
      });
    });
    el["chat-list"].addEventListener("click", (event) => {
      const row = event.target.closest("[data-conv]");
      if (!row) return;
      const value = row.dataset.conv;
      state.conversation = value === "group"
        ? { kind: "group", id: "group" }
        : { kind: "dm", id: value.slice(3) };
      delete state.unread[value];
      state.view = "chats";
      state.forceScroll = true;
      document.querySelector(".sidebar").classList.remove("mobile-open");
      document.querySelectorAll(".rail-btn").forEach((item) => {
        item.classList.toggle("active", item.dataset.view === "chats");
      });
      render();
    });
    el.search.addEventListener("input", () => {
      state.search = el.search.value.trim().toLowerCase();
      renderChatList();
    });
    document.querySelectorAll("#new-goal, #head-goal").forEach((button) => {
      button.addEventListener("click", openGoalDialog);
    });
    el["goal-cancel"].addEventListener("click", () => el["goal-dialog"].close());
    el["context-close"].addEventListener("click", () => el["context-dialog"].close());
    el["goal-form"].addEventListener("submit", submitGoal);
    document.querySelectorAll("#goal-examples button").forEach((button) => {
      button.addEventListener("click", () => {
        el["goal-input"].value = button.textContent;
        el["goal-input"].focus();
      });
    });
    el.send.addEventListener("click", sendMessage);
    el["composer-input"].addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey) {
        event.preventDefault();
        sendMessage();
      }
    });
    el["composer-input"].addEventListener("input", autoSize);
    document.getElementById("toggle-aside").addEventListener("click", () => {
      el.aside.classList.toggle("force-open");
      el.aside.classList.toggle("hidden");
    });
    document.getElementById("tool-asset").addEventListener("click", () => {
      state.tab = "assets";
      openAside();
    });
    document.getElementById("tool-task").addEventListener("click", () => {
      state.tab = "tasks";
      openAside();
    });
    el.messages.addEventListener("click", handleMessageAction);
    el.library.addEventListener("click", handleAssetFeedback);
    el["aside-body"].addEventListener("click", handleAsideAction);
    el.messages.addEventListener("click", (event) => {
      const example = event.target.closest("[data-example]");
      if (!example) return;
      el["goal-input"].value = example.dataset.example;
      openGoalDialog();
    });
  }

  async function api(path, options = {}) {
    const response = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      ...options,
      body: options.body ? JSON.stringify(options.body) : undefined,
    });
    const payload = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(payload.error || `HTTP ${response.status}`);
    return payload;
  }

  async function poll() {
    try {
      const data = await api("/api/state");
      countUnread(data);
      state.data = data;
      if (!state.connected) toast("已重新连接");
      state.connected = true;
      render();
    } catch (error) {
      if (state.connected) toast(`连接中断：${error.message}`);
      state.connected = false;
    }
  }

  function countUnread(data) {
    const counts = { group: data.group.messages.length };
    for (const dm of data.dms) counts[`dm:${dm.agent}`] = dm.messages.length;
    if (state.lastCounts) {
      for (const [key, count] of Object.entries(counts)) {
        const previous = state.lastCounts[key] || 0;
        const active = state.conversation.kind === "group"
          ? key === "group"
          : key === `dm:${state.conversation.id}`;
        if (count > previous && !active) {
          state.unread[key] = (state.unread[key] || 0) + (count - previous);
        }
      }
    }
    state.lastCounts = counts;
  }

  function render() {
    if (!state.data) return;
    const data = state.data;
    el["mode-label"].textContent = data.session.mode;
    el["mode-dot"].title = data.session.mode === "real" ? "HKGAI 模式" : "确定性演示模式";
    el["mode-dot"].style.background = data.session.mode === "real" ? "#07c160" : "#f0a020";
    el["session-id"].textContent = data.session.mode === "real" ? "HKGAI 实时会话" : "demo · mock 模型";
    const titles = {
      chats: ["聊天", "超级 Agent 工作台"],
      assets: ["资产库", "可复用的正确做法"],
      evolution: ["进化", "错误与成功留下的痕迹"],
    };
    el["sidebar-title"].textContent = titles[state.view][0];
    el["sidebar-sub"].textContent = titles[state.view][1];
    renderChatList();
    if (state.view === "chats") renderConversation();
    if (state.view === "assets") renderAssetLibrary();
    if (state.view === "evolution") renderEvolutionLibrary();
    renderAside();
  }

  function renderChatList() {
    const data = state.data;
    if (!data) return;
    const group = data.group;
    const rows = [];
    const search = state.search;
    const groupHit = !search || group.name.toLowerCase().includes(search) || "群聊".includes(search);
    if (groupHit) {
      const last = group.messages[group.messages.length - 1];
      rows.push(chatRow({
        key: "group",
        avatar: groupAvatar(),
        name: group.name,
        preview: last ? `${last.sender_title || last.sender}: ${cleanPreview(last.content)}` : "还没有消息，发起一个目标",
        time: last ? shortTime(last.at) : "",
        unread: state.unread.group || 0,
        active: state.conversation.kind === "group",
      }));
    }
    const dmRows = [];
    for (const dm of data.dms) {
      if (search && !dm.agent.toLowerCase().includes(search) && !dm.title.toLowerCase().includes(search)) continue;
      const last = dm.messages[dm.messages.length - 1];
      dmRows.push(chatRow({
        key: `dm:${dm.agent}`,
        avatar: avatar(dm.agent),
        name: dm.title,
        preview: dm.status === "thinking"
          ? "正在输入…"
          : last ? cleanPreview(last.text) : dmAgentPreview(dm.agent),
        time: last ? shortTime(last.at) : "",
        unread: state.unread[`dm:${dm.agent}`] || 0,
        active: state.conversation.kind === "dm" && state.conversation.id === dm.agent,
      }));
    }
    let html = "";
    if (rows.length) html += `<div class="list-label">群聊</div>${rows.join("")}`;
    if (dmRows.length) html += `<div class="list-label">私信</div>${dmRows.join("")}`;
    if (!html) html = `<div class="empty-panel">没有匹配的会话</div>`;
    el["chat-list"].innerHTML = html;
  }

  function chatRow({ key, avatar: avatarHtml, name, preview, time, unread, active }) {
    return `
      <button class="chat-row ${active ? "active" : ""}" data-conv="${escapeAttr(key)}">
        ${avatarHtml}
        <div class="chat-row-main">
          <div class="chat-row-top">
            <span class="chat-row-name">${escapeHtml(name)}</span>
            ${time ? `<span class="chat-row-time">${escapeHtml(time)}</span>` : ""}
          </div>
          <div class="chat-row-preview">${escapeHtml(preview)}</div>
        </div>
        ${unread ? `<span class="unread">${unread > 99 ? "99+" : unread}</span>` : ""}
      </button>`;
  }

  function renderConversation() {
    const data = state.data;
    const group = state.conversation.kind === "group";
    const dm = group ? null : data.dms.find((item) => item.agent === state.conversation.id);
    el.library.hidden = true;
    el.messages.hidden = false;
    const title = group ? data.group.name : dm ? dm.title : state.conversation.id;
    const subtitle = group
      ? `${data.group.member_count} 名成员 · ${data.tasks.filter((task) => task.status === "done").length}/${data.tasks.length || 0} 个任务完成`
      : dm ? "私信 · 角色提示 + 相关资产上下文" : "私信";
    el["chat-title"].textContent = title;
    el["chat-subtitle"].textContent = subtitle;
    el["chat-avatar"].innerHTML = group ? groupAvatarCompact() : avatarCompact(dm ? dm.agent : "");

    const scroll = el["chat-scroll"];
    const nearBottom = scroll.scrollHeight - scroll.scrollTop - scroll.clientHeight < 90;
    const rows = [];
    if (group) {
      for (const message of data.group.messages) rows.push(groupMessage(message));
      for (const question of data.questions.pending) rows.push(hitlCard(question));
      if (!data.group.messages.length) rows.push(emptyChat());
    } else if (dm) {
      for (const message of dm.messages) rows.push(dmMessage(message, dm.agent));
      if (!dm.messages.length) rows.push(emptyDm(dm));
    }
    el.messages.innerHTML = rows.join("");

    const run = data.run;
    let typing = false;
    let typingText = "";
    if (group && run && run.status === "running") {
      typing = true;
      const done = data.tasks.filter((task) => task.status === "done").length;
      typingText = `${data.agents.filter((agent) => agent.status === "running").length || 1} 个 Agent 正在工作` +
        (data.tasks.length ? ` · 任务 ${done}/${data.tasks.length}` : "");
    } else if (!group && dm && dm.status === "thinking") {
      typing = true;
      typingText = `${dm.title} 正在组织上下文`;
    }
    el.typing.classList.toggle("hidden", !typing);
    el["typing-text"].textContent = typingText;
    el["composer-input"].placeholder = group
      ? "发送消息，Enter 发送，Shift+Enter 换行"
      : `发消息给 ${title}（只影响这个角色的上下文）`;
    document.querySelector(".composer").hidden = false;
    if (state.forceScroll || nearBottom) {
      state.forceScroll = false;
      requestAnimationFrame(() => { scroll.scrollTop = scroll.scrollHeight; });
    }
  }

  function groupMessage(message) {
    if (message.kind === "system" || message.kind === "decision") {
      const cls = message.kind === "decision" ? "decision" : "";
      return `<div class="system-msg ${cls}">${escapeHtml(message.content)}</div>`;
    }
    const mine = message.sender === "human";
    const name = mine ? "我" : message.sender;
    return `
      <div class="msg-row ${mine ? "me" : ""}">
        ${mine ? `<span class="avatar avatar-human">我</span>` : avatar(message.sender)}
        <div class="msg-stack">
          <div class="msg-meta">
            <b>${escapeHtml(mine ? "我" : message.sender_title || name)}</b>
            ${mine ? "" : `<span class="role-chip">${escapeHtml(roleLabel(name))}</span>`}
          </div>
          <div class="bubble">${escapeHtml(message.content)}</div>
          <div class="msg-time">${escapeHtml(clockTime(message.at))}</div>
        </div>
      </div>`;
  }

  function dmMessage(message, agent) {
    const mine = message.from === "human";
    const context = message.context
      ? `<div class="msg-context"><span>${escapeHtml(message.context.role)}</span><span>·</span><span>${message.context.assets_considered} 条资产</span><span>·</span><span>${message.context.messages_considered} 条上下文</span></div>`
      : "";
    const recalled = Array.isArray(message.recalled) && message.recalled.length
      ? `<span class="asset-hit">🧩 召回 ${message.recalled.length} 条资产</span>`
      : "";
    return `
      <div class="msg-row ${mine ? "me" : ""}">
        ${mine ? `<span class="avatar avatar-human">我</span>` : avatar(agent)}
        <div class="msg-stack">
          <div class="msg-meta">
            <b>${escapeHtml(mine ? "我" : titleFor(agent))}</b>
            ${mine ? "" : `<span class="role-chip">${escapeHtml(roleLabel(agent))}</span>`}
          </div>
          <div class="bubble">${escapeHtml(message.text)}${recalled}</div>
          ${context}
          <div class="msg-time">${escapeHtml(clockTime(message.at))}</div>
        </div>
      </div>`;
  }

  function hitlCard(question) {
    const options = question.options && question.options.length ? question.options : ["yes", "no"];
    return `
      <div class="hitl-card" data-question="${escapeAttr(question.id)}">
        <h4>需要你确认 · ${escapeHtml(question.agent)}</h4>
        <p>${escapeHtml(question.text)}${question.reason ? `\n原因：${escapeHtml(question.reason)}` : ""}</p>
        <div class="hitl-actions">
          ${options.map((option, index) => `
            <button type="button" class="${index === 0 ? "yes" : "no"}" data-answer="${escapeAttr(option)}" data-qid="${escapeAttr(question.id)}">
              ${escapeHtml(index === 0 ? "同意" : option === "no" ? "拒绝" : option)}
            </button>`).join("")}
        </div>
      </div>`;
  }

  function emptyChat() {
    return `
      <div class="empty-chat">
        <div class="empty-icon">🌱</div>
        <h3>把目标交给超级 Agent 团队</h3>
        <p>Lead 会拆成任务图，固定角色负责调研、实现与审查，空白 Worker 只接手被指派的子任务。<br>每次验证通过的正确做法都会进入共享资产库。</p>
        <div class="empty-actions">
          <button type="button" data-example="调研 RAG 的评估方法，比较三种指标，并写一份带证据的报告">调研 RAG 评估</button>
          <button type="button" data-example="写一个可运行的文本清洗脚本，执行它并记录输出">写并运行脚本</button>
          <button type="button" data-example="总结最近的多智能体协作失败模式，给出三条可执行改进">总结失败模式</button>
        </div>
      </div>`;
  }

  function emptyDm(dm) {
    return `
      <div class="empty-chat">
        <div class="empty-icon">✉️</div>
        <h3>和 ${escapeHtml(dm.title)} 私聊</h3>
        <p>${escapeHtml(agentById(dm.agent)?.mission || "这个角色会按自己的上下文策略回复。")}<br>私信只把当前对话与相关共享资产放进这位角色的上下文。</p>
      </div>`;
  }

  function renderAside() {
    if (!state.data) return;
    document.querySelectorAll(".aside-tab").forEach((button) => {
      button.classList.toggle("active", button.dataset.tab === state.tab);
    });
    const renderer = {
      members: asideMembers,
      tasks: asideTasks,
      files: asideFiles,
      assets: asideAssets,
      evolution: asideEvolution,
    }[state.tab];
    el["aside-body"].innerHTML = renderer ? renderer() : "";
  }

  function asideMembers() {
    const data = state.data;
    const groups = { lead: [], specialist: [], worker: [] };
    for (const agent of data.agents) (groups[agent.kind] || groups.specialist).push(agent);
    let html = `
      <div class="panel-title">
        <h3>超级 Agent 团队</h3>
        <span>${data.agents.length} 人</span>
      </div>`;
    for (const kind of ROLE_ORDER) {
      if (!groups[kind].length) continue;
      html += `<div class="member-group-label">${ROLE_NAMES[kind]}</div>`;
      html += groups[kind].map(memberRow).join("");
    }
    html += `
      <div style="margin-top:12px;display:flex;justify-content:space-between;align-items:center;gap:8px;">
        <span style="color:#9b9b9b;font-size:9.5px;">Worker 由固定角色按需启用</span>
        <button class="text-btn" data-action="spawn-worker">＋ 新 Worker</button>
      </div>`;
    return html;
  }

  function memberRow(agent) {
    const tags = (agent.skills || []).slice(0, 3)
      .map((skill) => `<span class="skill-tag">${escapeHtml(skill)}</span>`).join("");
    const budget = agent.context_budget
      ? `<div class="msg-context"><span>上下文 ${(agent.context_budget.room_chars / 1000).toFixed(1)}k 字符</span><span>·</span><span>记忆 top ${agent.context_budget.memory_top_k}</span></div>`
      : "";
    return `
      <div class="member">
        ${avatar(agent.name)}
        <div class="member-main">
          <div class="member-top">
            <span class="member-name">${escapeHtml(agent.title)}</span>
            <span class="kind-badge ${agent.kind}">${ROLE_NAMES[agent.kind]}</span>
          </div>
          <div class="member-status">
            <span class="status-dot ${agent.status}"></span>${statusText(agent.status)}
            <span>·</span><span>${agent.episodes} 次经验</span>
          </div>
          <div class="context-policy">${escapeHtml(agent.context_policy)}</div>
          ${budget}
          <div class="skill-tags">${tags}</div>
          <button type="button" class="text-btn context-link" data-action="inspect-context" data-agent="${escapeAttr(agent.name)}">查看上下文预览</button>
        </div>
      </div>`;
  }

  function asideTasks() {
    const tasks = state.data.tasks;
    const active = tasks.filter((task) => task.status === "in_progress").length;
    let html = `
      <div class="panel-title">
        <h3>任务板</h3>
        <span>${tasks.length} 个任务 · ${active} 个执行中</span>
      </div>`;
    if (!tasks.length) return html + `<div class="empty-panel">还没有任务。<br>发起一个目标后，Lead 会在这里落下任务图。</div>`;
    html += tasks.map((task) => `
      <div class="task-card">
        <div class="task-top">
          <span class="task-id">${escapeHtml(task.task_id)}</span>
          <span class="task-status ${task.status}">${taskStatusText(task.status)}</span>
        </div>
        <div class="task-title">${escapeHtml(task.details || task.title || "未命名任务")}</div>
        <div class="task-meta">
          <span>${escapeHtml(task.task_id)}</span>
          <span>${escapeHtml(task.assignee_title || task.owner || "未分配")}</span>
          ${task.deps?.length ? `<span>依赖 ${escapeHtml(task.deps.join(", "))}</span>` : ""}
          ${Object.keys(task.result || {}).length ? `<span>${Object.keys(task.result).length} 个产物</span>` : ""}
        </div>
      </div>`).join("");
    return html;
  }

  function asideAssets() {
    const assets = state.data.assets;
    const skills = assets.skills || [];
    let html = `
      <div class="panel-title">
        <h3>共享资产</h3>
        <button class="text-btn" data-action="view-assets">查看全部</button>
      </div>
      <div class="count-grid">
        <div class="count"><strong>${skills.length}</strong><span>技能</span></div>
        <div class="count"><strong>${assets.lessons.length}</strong><span>教训</span></div>
        <div class="count"><strong>${assets.totals.shared_uses}</strong><span>复用次数</span></div>
      </div>`;
    if (!skills.length) {
      html += `<div class="empty-panel">还没有可复用技能。<br>完成一个通过验收的目标后，Curator 会把正确流程晋升到这里。</div>`;
    } else {
      html += skills.slice(0, 4).map((skill) => assetCard(skill, "skill")).join("");
    }
    if (assets.pending.length) {
      html += `<div class="member-group-label">待人工确认</div>`;
      html += assets.pending.slice(-3).map((item) => `
        <div class="asset-card pending">
          <div class="asset-head"><span class="asset-name">${escapeHtml(item.name)}</span><span class="asset-weight">${item.approved ? "已批准" : "待确认"}</span></div>
          <div class="asset-body">${escapeHtml(item.reason || "")}</div>
        </div>`).join("");
    }
    return html;
  }

  function asideFiles() {
    const files = state.data.artifacts || [];
    let html = `
      <div class="panel-title">
        <h3>运行产物</h3>
        <span>${files.length} 个文件</span>
      </div>`;
    if (!files.length) {
      return html + `<div class="empty-panel">这次运行还没有产物。<br>目标通过验收后，各任务写出的 Markdown / 文本会出现在这里。</div>`;
    }
    html += files.map((file) => `
      <details class="file-card">
        <summary>
          <span class="file-name">${escapeHtml(file.title || file.name)}</span>
          <span class="task-id">${escapeHtml(file.name)} · ${escapeHtml(file.task_id)}</span>
        </summary>
        <pre>${escapeHtml(file.content)}</pre>
      </details>`).join("");
    return html;
  }

  function asideEvolution() {
    const data = state.data;
    const recent = data.episodes.slice(0, 6);
    const promoted = data.run?.promoted || [];
    let html = `
      <div class="panel-title">
        <h3>进化轨迹</h3>
        <button class="text-btn" data-action="view-evolution">查看全部</button>
      </div>`;
    if (promoted.length) {
      html += `<div class="member-group-label">本轮晋升</div>`;
      html += promoted.slice(0, 3).map((item) => `
        <div class="asset-card">
          <div class="asset-head"><span class="asset-name">${escapeHtml(item.name)}</span><span class="asset-weight">+1</span></div>
          <div class="asset-meta"><span>${escapeHtml(item.kind === "skill" ? "可复用技能" : "已验证教训")}</span><span>${escapeHtml(item.agent)}</span></div>
        </div>`).join("");
    }
    if (!recent.length && !promoted.length) {
      return html + `<div class="empty-panel">还没有经验轨迹。<br>执行一次目标后，这里会记录成功、失败与资产晋升。</div>`;
    }
    html += `<div class="member-group-label">最近执行</div><div class="timeline">`;
    html += recent.map((episode) => `
      <div class="timeline-item ${episode.outcome}">
        <div class="timeline-head">
          <span class="timeline-title">${escapeHtml(episode.agent_title)} · ${episode.outcome === "success" ? "成功" : "失败"}</span>
          <span class="timeline-time">${escapeHtml(shortTime(episode.started_at))}</span>
        </div>
        <div class="timeline-text">${escapeHtml(episode.error || episode.task || episode.task_family)}</div>
        ${episode.recalled_skills?.length ? `<div class="timeline-tag">召回 ${episode.recalled_skills.length} 条技能</div>` : ""}
      </div>`).join("");
    html += `</div>`;
    return html;
  }

  function renderAssetLibrary() {
    const data = state.data;
    const assets = data.assets;
    const all = collectAssets(assets);
    const filtered = state.assetFilter === "all"
      ? all
      : all.filter((item) => item.category === state.assetFilter);
    document.querySelector(".composer").hidden = true;
    el.messages.hidden = true;
    el.typing.classList.add("hidden");
    el.library.hidden = false;
    el["chat-title"].textContent = "共享资产库";
    el["chat-subtitle"].textContent = "验证过的正确做法会跨角色复用；错误留在进化轨迹里";
    el["chat-avatar"].innerHTML = `<span style="font-size:18px;">🧩</span>`;
    el.typing.classList.add("hidden");
    el.library.innerHTML = `
      <div class="library-view">
        <div class="library-hero">
          <h3>不只是记住错误，也把正确做法变成资产</h3>
          <p>每次目标通过验收后，Curator 把成功流程写成 Skill 与 Lesson，放进团队共享记忆。固定角色和空白 Worker 在后续任务里都能检索到。</p>
          <div class="library-stats">
            <div class="library-stat"><strong>${assets.skills.length}</strong><span>共享技能</span></div>
            <div class="library-stat"><strong>${assets.lessons.length}</strong><span>共享教训</span></div>
            <div class="library-stat"><strong>${(assets.private || []).length}</strong><span>私有经验</span></div>
            <div class="library-stat"><strong>${assets.pending.length}</strong><span>能力审批记录</span></div>
          </div>
        </div>
        <div class="library-filters">
          ${[["all", "全部"], ["skill", "共享技能"], ["lesson", "共享教训"], ["private", "私有经验"], ["pending", "待确认"]]
            .map(([key, label]) => `<button class="filter-chip ${state.assetFilter === key ? "active" : ""}" data-filter="${key}">${label}</button>`).join("")}
        </div>
        <div class="library-list" id="asset-grid">
          ${filtered.length ? filtered.map((item) => libraryCard(item)).join("") : `<div class="empty-panel">这个分类暂时为空。</div>`}
        </div>
      </div>`;
    el.library.querySelectorAll("[data-filter]").forEach((button) => {
      button.addEventListener("click", () => {
        state.assetFilter = button.dataset.filter;
        renderAssetLibrary();
      });
    });
  }

  function collectAssets(assets) {
    const rows = [];
    for (const skill of assets.skills || []) rows.push({ ...skill, category: "skill", typeLabel: "共享技能" });
    for (const lesson of assets.lessons || []) rows.push({ ...lesson, category: "lesson", typeLabel: "共享教训" });
    for (const skill of assets.private || []) rows.push({ ...skill, category: "private", typeLabel: `私有 · ${skill.owner_title}` });
    for (const pending of assets.pending || []) rows.push({ ...pending, category: "pending", typeLabel: pending.approved ? "人工已批准" : "待人工确认" });
    return rows;
  }

  function libraryCard(item) {
    const body = item.body || item.statement || item.reason || "";
    const usages = item.use_count ?? 0;
    const success = item.success_count ?? 0;
    const weight = item.weight != null ? Number(item.weight).toFixed(2) : "";
    const status = item.status === "deprecated" ? "已退役" : "活跃";
    const feedback = item.category === "skill" || item.category === "lesson"
      ? `<div class="asset-actions">
           <button type="button" data-asset-kind="${item.category}" data-asset-id="${escapeAttr(item.skill_id || item.lesson_id)}" data-success="true">有效</button>
           <button type="button" data-asset-kind="${item.category}" data-asset-id="${escapeAttr(item.skill_id || item.lesson_id)}" data-success="false">无效</button>
         </div>`
      : "";
    return `
      <div class="library-card ${item.category === "pending" ? "pending" : ""}">
        <div class="asset-head">
          <span class="asset-name">${escapeHtml(item.name || item.typeLabel)}</span>
          <span class="asset-weight">${escapeHtml(item.typeLabel)}</span>
        </div>
        <div class="asset-body">${escapeHtml(body)}</div>
        <div class="asset-meta">
          <span>${escapeHtml(item.task_family || "")}</span>
          ${item.owner_title || item.agent ? `<span>${escapeHtml(item.owner_title || item.agent)}</span>` : ""}
          ${usages ? `<span>用过 ${usages} 次 / 成功 ${success}</span>` : ""}
          ${weight ? `<span>权重 ${weight}</span>` : ""}
          ${item.approved === false ? `<span>未批准</span>` : ""}
          ${item.status ? `<span>${escapeHtml(status)}</span>` : ""}
        </div>
        ${feedback}
      </div>`;
  }

  function renderEvolutionLibrary() {
    const data = state.data;
    const episodes = data.episodes;
    const skills = data.assets.skills.length;
    const failures = episodes.filter((episode) => episode.outcome !== "success").length;
    document.querySelector(".composer").hidden = true;
    el.messages.hidden = true;
    el.typing.classList.add("hidden");
    el.library.hidden = false;
    el["chat-title"].textContent = "进化轨迹";
    el["chat-subtitle"].textContent = "失败被记录，成功被提炼，下一次从资产库开始";
    el["chat-avatar"].innerHTML = `<span style="font-size:18px;">🌱</span>`;
    el.typing.classList.add("hidden");
    const promoted = data.run?.promoted || [];
    let timeline = "";
    if (promoted.length) {
      timeline += promoted.map((item) => `
        <div class="timeline-item success">
          <div class="timeline-head">
            <span class="timeline-title">晋升 · ${escapeHtml(item.name)}</span>
            <span class="timeline-time">刚刚</span>
          </div>
          <div class="timeline-text">${escapeHtml(item.kind === "skill" ? "已写入共享技能，所有角色可检索。" : "已写入共享教训，带成功证据。")}</div>
          <div class="timeline-tag">${escapeHtml(item.agent)} · ${escapeHtml(item.task_id)}</div>
        </div>`).join("");
    }
    timeline += episodes.map((episode) => `
      <div class="timeline-item ${episode.outcome}">
        <div class="timeline-head">
          <span class="timeline-title">${escapeHtml(episode.agent_title)} · ${episode.outcome === "success" ? "成功" : episode.outcome === "partial" ? "部分完成" : "失败"}</span>
          <span class="timeline-time">${escapeHtml(shortTime(episode.started_at))}</span>
        </div>
        <div class="timeline-text">${escapeHtml(episode.error || episode.task || episode.task_family)}</div>
        <div class="timeline-tag">
          ${escapeHtml(episode.task_family)}
          ${episode.recalled_skills?.length ? ` · 技能召回 ${episode.recalled_skills.length}` : ""}
          ${episode.recalled_lessons?.length ? ` · 教训召回 ${episode.recalled_lessons.length}` : ""}
        </div>
      </div>`).join("");
    el.library.innerHTML = `
      <div class="library-view">
        <div class="library-hero">
          <h3>每轮任务都在改变下一次的起点</h3>
          <p>失败留在私有 episode 里供归因；验证通过的做法进入共享资产。这样 Worker 不只“继承一段聊天”，而是继承经过验收的做事方法。</p>
          <div class="library-stats">
            <div class="library-stat"><strong>${data.metrics.runs}</strong><span>已记录任务</span></div>
            <div class="library-stat"><strong>${(data.metrics.completion_rate * 100).toFixed(0)}%</strong><span>完成率</span></div>
            <div class="library-stat"><strong>${skills}</strong><span>共享技能</span></div>
            <div class="library-stat"><strong>${failures}</strong><span>失败记录</span></div>
          </div>
        </div>
        <div class="library-hero">
          <div class="panel-title"><h3>时间线</h3><span>最近 ${episodes.length + promoted.length} 条</span></div>
          ${timeline ? `<div class="timeline">${timeline}</div>` : `<div class="empty-panel">还没有执行记录。<br>发起一个目标后，这里会显示每个角色的成功、失败和资产晋升。</div>`}
        </div>
      </div>`;
  }

  function assetCard(skill, type) {
    const weight = Number(skill.weight || 0).toFixed(2);
    return `
      <div class="asset-card">
        <div class="asset-head">
          <span class="asset-name">${escapeHtml(skill.name)}</span>
          <span class="asset-weight">${weight}</span>
        </div>
        <div class="asset-body">${escapeHtml(skill.body || skill.statement || "")}</div>
        <div class="asset-meta">
          <span>${type === "skill" ? "技能" : "教训"}</span>
          <span>用 ${skill.use_count || 0} / 成 ${skill.success_count || 0}</span>
        </div>
      </div>`;
  }

  async function sendMessage() {
    const text = el["composer-input"].value.trim();
    if (!text || !state.data) return;
    const target = state.conversation.kind === "group" ? "group" : state.conversation.id;
    el.send.disabled = true;
    try {
      await api("/api/messages", { method: "POST", body: { target, text } });
      el["composer-input"].value = "";
      autoSize();
      state.forceScroll = true;
      await poll();
    } catch (error) {
      toast(error.message);
    } finally {
      el.send.disabled = false;
      el["composer-input"].focus();
    }
  }

  async function submitGoal(event) {
    event.preventDefault();
    const goal = el["goal-input"].value.trim();
    if (!goal) {
      el["goal-input"].focus();
      return;
    }
    el["goal-submit"].disabled = true;
    try {
      await api("/api/runs", { method: "POST", body: { goal } });
      el["goal-dialog"].close();
      el["goal-input"].value = "";
      state.view = "chats";
      state.conversation = { kind: "group", id: "group" };
      document.querySelectorAll(".rail-btn").forEach((item) => {
        item.classList.toggle("active", item.dataset.view === "chats");
      });
      state.forceScroll = true;
      toast("目标已交给团队，执行过程会出现在群聊里");
      await poll();
    } catch (error) {
      toast(error.message);
    } finally {
      el["goal-submit"].disabled = false;
    }
  }

  function openGoalDialog() {
    if (!el["goal-dialog"].open) el["goal-dialog"].showModal();
    const mode = state.data?.session.mode === "real" ? "HKGAI 实时模型" : "demo 确定性模型";
    el["goal-hint"].textContent = `当前 ${mode} · 目标会进入群聊，执行过程实时可见`;
    el["goal-input"].focus();
  }

  function openAside() {
    el.aside.classList.remove("hidden");
    if (window.innerWidth <= 1020) el.aside.classList.add("force-open");
    renderAside();
  }

  async function handleMessageAction(event) {
    const button = event.target.closest("[data-answer]");
    if (!button) return;
    button.disabled = true;
    try {
      await api(`/api/questions/${encodeURIComponent(button.dataset.qid)}`, {
        method: "POST",
        body: { text: button.dataset.answer },
      });
      toast("已回复，Agent 继续执行");
      await poll();
    } catch (error) {
      toast(error.message);
      button.disabled = false;
    }
  }

  async function handleAssetFeedback(event) {
    const button = event.target.closest("[data-asset-id]");
    if (!button) return;
    button.disabled = true;
    try {
      const result = await api("/api/assets/feedback", {
        method: "POST",
        body: {
          kind: button.dataset.assetKind,
          id: button.dataset.assetId,
          success: button.dataset.success === "true",
        },
      });
      const item = result.item;
      toast(`资产已更新：权重 ${Number(item.weight || 0).toFixed(2)}${item.status === "deprecated" ? " · 已退役" : ""}`);
      await poll();
    } catch (error) {
      toast(error.message);
      button.disabled = false;
    }
  }

  async function handleAsideAction(event) {
    const button = event.target.closest("[data-action]");
    if (!button) return;
    if (button.dataset.action === "view-assets") {
      state.view = "assets";
      document.querySelectorAll(".rail-btn").forEach((item) => {
        item.classList.toggle("active", item.dataset.view === "assets");
      });
      render();
      return;
    }
    if (button.dataset.action === "view-evolution") {
      state.view = "evolution";
      document.querySelectorAll(".rail-btn").forEach((item) => {
        item.classList.toggle("active", item.dataset.view === "evolution");
      });
      render();
      return;
    }
    if (button.dataset.action === "spawn-worker") {
      button.disabled = true;
      try {
        const result = await api("/api/workers", { method: "POST", body: { parent: "lead" } });
        toast(`已启用 ${result.agent}`);
        await poll();
      } catch (error) {
        toast(error.message);
      } finally {
        button.disabled = false;
      }
    }
    if (button.dataset.action === "inspect-context") {
      openContext(button.dataset.agent);
    }
  }

  async function openContext(agent) {
    const dialog = el["context-dialog"];
    if (!dialog.open) dialog.showModal();
    el["context-title"].textContent = "读取上下文…";
    el["context-subtitle"].textContent = agent;
    el["context-sections"].innerHTML = "";
    el["context-note"].textContent = "";
    try {
      const data = await api(`/api/agents/${encodeURIComponent(agent)}/context`);
      el["context-title"].textContent = data.title;
      el["context-subtitle"].textContent = `${data.kind === "worker" ? "任务级空白 Worker" : data.kind === "lead" ? "固定主控" : "固定专家"} · 上下文约 ${data.used_chars} / ${data.budget_chars} 字符`;
      el["context-usage"].textContent = `${data.used_pct}%`;
      el["context-fill"].style.width = `${Math.min(100, data.used_pct)}%`;
      el["context-sections"].innerHTML = data.sections.map((section) => `
        <section class="context-section">
          <div class="context-section-head"><span>${escapeHtml(section.label)}</span><span>${section.chars} 字符</span></div>
          <pre>${escapeHtml(section.text)}</pre>
        </section>`).join("");
      el["context-note"].textContent = data.note;
    } catch (error) {
      el["context-title"].textContent = "上下文读取失败";
      el["context-subtitle"].textContent = "";
      el["context-note"].textContent = error.message;
    }
  }

  function avatar(name, extraClass = "") {
    const role = roleKey(name);
    const initials = name.startsWith("worker") ? "W" : name === "lead" ? "L" : escapeHtml(name.slice(0, 1).toUpperCase());
    return `<span class="avatar avatar-${role} ${extraClass}">${initials}</span>`;
  }

  function avatarCompact(name) {
    const role = roleKey(name);
    const initials = name.startsWith("worker") ? "W" : name === "lead" ? "L" : escapeHtml(name.slice(0, 1).toUpperCase());
    return `<span class="avatar avatar-${role}" style="width:34px;height:34px;font-size:12px;border-radius:7px;">${initials}</span>`;
  }

  function groupAvatar() {
    return `<span class="avatar avatar-group"><span>L</span><span>R</span><span>E</span><span>W</span></span>`;
  }

  function groupAvatarCompact() {
    return `<span class="avatar avatar-group" style="width:34px;height:34px;border-radius:7px;padding:2px;"><span>L</span><span>R</span><span>E</span><span>W</span></span>`;
  }

  function roleKey(name) {
    if (name === "lead") return "lead";
    if (name.startsWith("worker")) return "worker";
    const agent = agentById(name);
    if (agent?.role_key) return agent.role_key;
    return ["researcher", "engineer", "reviewer", "curator", "writer"].includes(name) ? name : "worker";
  }

  function roleLabel(name) {
    const agent = agentById(name);
    if (!agent) return "Agent";
    return agent.kind === "lead" ? "主控" : agent.kind === "worker" ? "Worker" : "固定角色";
  }

  function titleFor(name) {
    return agentById(name)?.title || name;
  }

  function agentById(name) {
    return state.data?.agents.find((agent) => agent.name === name);
  }

  function dmAgentPreview(name) {
    const agent = agentById(name);
    return agent ? agent.mission : "开始一段私聊";
  }

  function statusText(status) {
    return { idle: "空闲", running: "执行中", inactive: "离线", failed: "异常" }[status] || status;
  }

  function taskStatusText(status) {
    return { open: "待开始", in_progress: "执行中", done: "已完成", cancelled: "已取消" }[status] || status;
  }

  function cleanPreview(text) {
    return String(text || "").replace(/\s+/g, " ").slice(0, 80);
  }

  function shortTime(value) {
    if (!value) return "";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    const now = new Date();
    if (date.toDateString() === now.toDateString()) {
      return date.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });
    }
    return `${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
  }

  function clockTime(value) {
    if (!value) return "";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    return date.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", hour12: false });
  }

  function autoSize() {
    const input = el["composer-input"];
    input.style.height = "auto";
    input.style.height = `${Math.min(input.scrollHeight, 130)}px`;
  }

  function toast(message) {
    el.toast.textContent = message;
    el.toast.classList.add("show");
    window.clearTimeout(toast.timer);
    toast.timer = window.setTimeout(() => el.toast.classList.remove("show"), 2600);
  }

  function escapeHtml(value) {
    return String(value ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function escapeAttr(value) {
    return escapeHtml(value).replaceAll("`", "&#96;");
  }
})();
