const GPTResearcher = (() => {
  let isResearchActive = false;
  let connectionTimeout = null;
  let conversationHistory = [];
  let isInitialLoad = true; // Flag to track initial page load
  let cookiesEnabled = true; // Flag to track if cookies are enabled
  let allReports = ''; // Store all reports cumulatively
  let currentReport = ''; // Store the current report (will be overwritten)
  let isFirstReport = true; // Flag to track if this is the first report
  let chatContainer = null; // Global reference to chat container
  let lastRequestData = null; // Store the last request data for reconnection

  // Add WebSocket monitoring variables
  let socket = null;
  let connectionStartTime = null;
  let lastActivityTime = null;
  let connectionAttempts = 0;
  let messagesReceived = 0;
  let websocketMonitorInterval = null;
  let dispose_socket = null; // Re-add dispose_socket
  let reconnectAttempts = 0;
  let maxReconnectAttempts = 5;
  let reconnectInterval = 2000; // Start with 2 seconds

  // 心跳定时器：后端支持收到 "ping" 回 "pong"（见 server_utils.py），
  // 但前端从来不发，导致空闲几分钟后连接被 Render / 反向代理掐断。
  let heartbeatTimer = null;
  // 重连期间暂存"待补发"的聊天消息。只在 onopen 里发一次，
  // 避免多个重连定时器同时 send 造成重复提问、重复回答。
  let pendingChatPayload = null;
  // 下载链接分两次到达（先 md/json，再 pdf/docx），历史只保存一次
  let historySaved = false;
  // 最近一次报告的 Markdown 正文。PDF/Word 导出把它随请求发给服务端，
  // 不再依赖 outputs/ 里的文件（容器重启就没了）。
  let lastReportMarkdown = '';
  let currentEvidence = null; // 本次研究的论断-证据结果（ 报告页内嵌面板）
  // 记录上一次 UI 状态：report_finished 与 path 都会调用 updateState('finished')，
  // 重复进入会重复 initChat()——清空聊天记录、重复绑定发送按钮（点一次发两次）。
  let lastUiState = null;
  // 本次运行收到的所有消息，用来在浏览器端生成 JSON 日志（不依赖服务端文件）
  let sessionLog = [];
  // 最近一次报告的导出链接（md/json/pdf/docx）。saveCurrentSession、loadSession
  // 和新会话重置都会读写它，因此必须位于研究报告与会话共用的外层作用域。
  let downloadLinkData = null;

  // 通过 POST 把正文交给服务端即时转换（无状态导出）
  // 统一的 blob 下载
  const downloadBlob = (content, filename, mime) => {
    const blob = new Blob([content], { type: mime });
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
  };

  // Markdown：纯前端生成，永远可用（不依赖服务端文件）
  const downloadMarkdown = () => {
    const markdown = lastReportMarkdown || '';
    if (!markdown.trim()) {
      showToast('报告正文还没准备好，请等报告生成完');
      return;
    }
    downloadBlob(markdown, 'report.md', 'text/markdown;charset=utf-8');
    showToast('Markdown 已下载');
  };

  // JSON 日志：用本次运行在前端累积的事件生成，永远可用
  const downloadJson = () => {
    if (!sessionLog.length) {
      showToast('本次运行还没有可导出的日志');
      return;
    }
    const payload = {
      timestamp: sessionLog[0].timestamp,
      events: sessionLog.map((item) => item.data),
    };
    downloadBlob(JSON.stringify(payload, null, 2), 'report.json', 'application/json;charset=utf-8');
    showToast('JSON 日志已下载');
  };

  // PDF / Word：提交后台任务 → 轮询 → 打开结果
  //   PDF  → 浏览器 PDF 阅读器（自带保存/打印按钮）
  //   Word → 网页预览页（顶部有"下载 Word"和"打印/另存为 PDF"）
  const exportReport = async (format, markdownOverride) => {
    const markdown = markdownOverride || lastReportMarkdown || '';
    if (!markdown || markdown.trim().length < 20) {
      showToast('报告正文还没准备好，请等报告生成完再试');
      return;
    }

    const label = format === 'pdf' ? 'PDF' : 'Word';
    // 必须在点击的同步阶段就把标签页开出来，否则会被弹窗拦截
    const previewWindow = window.open('', '_blank');
    if (previewWindow) {
      previewWindow.document.write(
        '<p style="font-family:-apple-system,\'Segoe UI\',sans-serif;padding:2rem;color:#333">'
        + '正在生成 ' + label + '，首次可能需要 1~3 分钟，请稍候…</p>'
      );
    }

    try {
      const submit = await fetch('/api/export', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ markdown: markdown, format: format }),
      });

      if (!submit.ok) {
        let detail = submit.status;
        try { detail = (await submit.json()).detail || detail; } catch (e) { /* 忽略 */ }
        if (previewWindow) previewWindow.close();
        showToast(`提交失败：${detail}`);
        return;
      }

      const { job_id: jobId } = await submit.json();

      const deadline = Date.now() + 5 * 60 * 1000;
      let status = 'running';
      let lastError = '';

      while (Date.now() < deadline) {
        await new Promise((resolve) => setTimeout(resolve, 2000));
        const poll = await fetch(`/api/export/job/${jobId}`);
        if (!poll.ok) break;
        const info = await poll.json();
        status = info.status;
        lastError = info.error || '';
        if (status !== 'running') break;
      }

      if (status !== 'done') {
        if (previewWindow) previewWindow.close();
        showToast(status === 'running'
          ? '生成超时，请稍后重试或改用 Markdown'
          : `生成失败：${lastError || '未知错误'}`);
        return;
      }

      const target = format === 'pdf'
        ? `/api/export/file/${jobId}`        // 浏览器 PDF 阅读器：可预览、可保存
        : `/api/export/preview/${jobId}`;    // Word 网页预览：可预览、可下载原件

      if (previewWindow) previewWindow.location = target;
      else window.open(target, '_blank');
    } catch (error) {
      console.error('导出失败:', error);
      if (previewWindow) previewWindow.close();
      showToast('导出请求失败，请检查网络后重试');
    }
  };

  // 把五个按钮全部解锁（报告结束时调用）
  const enableDownloadButtons = () => {
    const ids = [
      'copyToClipboard',
      'downloadLinkMd', 'downloadLinkMdTop',
      'downloadLinkJson', 'downloadLinkJsonTop',
      'downloadLink', 'downloadLinkTop',
      'downloadLinkWord', 'downloadLinkWordTop',
    ];
    ids.forEach((id) => {
      const el = document.getElementById(id);
      if (el) el.classList.remove('disabled');
    });
  };

  // 历史面板：PDF/Word 用事件委托，正文从 localStorage 取
  const bindHistoryExport = () => {
    const panel = document.getElementById('historyPanel');
    if (!panel || panel.dataset.exportBound === '1') return;
    panel.dataset.exportBound = '1';
    // 关键：第三个参数 true = **捕获阶段**。
    // 历史条目自身绑了 loadResearchEntry（点一下就把那条研究加载进表单并重置界面），
    // 它挂在条目元素上、在冒泡阶段先于面板执行——所以用户点导出按钮时，
    // 界面会先被"清零"，然后才轮到导出。捕获阶段先拦截并 stopPropagation，
    // 条目自身的处理器就不会再触发。
    panel.addEventListener('click', (event) => {
      const target = event.target.closest('[data-format][data-md-key]');
      if (!target) return;
      event.preventDefault();
      event.stopPropagation();

      const format = target.dataset.format;
      const mdKey = target.dataset.mdKey;
      let markdown = '';
      if (mdKey) {
        try { markdown = localStorage.getItem(mdKey) || ''; } catch (e) { /* 忽略 */ }
      }
      if (!markdown) {
        showToast('这条记录的正文已不在本地，请重新研究后再导出');
        return;
      }
      exportReport(format, markdown);
    }, true);
  };

  // 接管五个按钮
  const bindExportButtons = () => {
    const bindings = [
      ['downloadLink', () => exportReport('pdf')],
      ['downloadLinkTop', () => exportReport('pdf')],
      ['downloadLinkWord', () => exportReport('docx')],
      ['downloadLinkWordTop', () => exportReport('docx')],
      ['downloadLinkMd', downloadMarkdown],
      ['downloadLinkMdTop', downloadMarkdown],
      ['downloadLinkJson', downloadJson],
      ['downloadLinkJsonTop', downloadJson],
    ];
    bindings.forEach(([id, handler]) => {
      const el = document.getElementById(id);
      if (!el || el.dataset.exportBound === '1') return;
      el.dataset.exportBound = '1';
      el.addEventListener('click', (event) => {
        event.preventDefault();
        if (el.classList.contains('disabled')) return;
        handler();
      });
    });
  };

  // ================================================================
  // 会话侧边栏：新建对话 / 会话列表 / 点击切回 / 删除
  // 对齐原版 Next.js 的 ResearchSidebar 交互。
  // 会话存在浏览器 localStorage：容器重建、重新部署都不会丢。
  // ================================================================
  const SESSIONS_KEY = 'gptr_sessions_v1';
  let chatSessions = [];
  let currentSessionId = null;

  const loadSessions = () => {
    try {
      const raw = localStorage.getItem(SESSIONS_KEY);
      const parsed = raw ? JSON.parse(raw) : [];
      chatSessions = Array.isArray(parsed) ? parsed : [];
    } catch (e) {
      console.warn('读取会话列表失败:', e);
      chatSessions = [];
    }
  };

  const persistSessions = () => {
    try {
      localStorage.setItem(SESSIONS_KEY, JSON.stringify(chatSessions));
    } catch (e) {
      console.warn('保存会话失败（可能存储已满）:', e);
      showToast('本地存储已满，较早的对话可能无法保存');
    }
  };

  const makeSessionTitle = (text) => {
    const clean = (text || '').replace(/\s+/g, ' ').trim();
    if (!clean) return '未命名研究';
    return clean.length > 36 ? clean.slice(0, 36) + '…' : clean;
  };

  const renderSessionList = () => {
    const list = document.getElementById('sessionList');
    const empty = document.getElementById('sessionEmpty');
    if (!list) return;

    const searchEl = document.getElementById('sessionSearch');
    const keyword = (searchEl ? searchEl.value : '').trim().toLowerCase();
    const items = chatSessions.filter(
      (s) => !keyword || (s.title || '').toLowerCase().includes(keyword)
    );

    list.innerHTML = '';
    if (empty) empty.style.display = chatSessions.length ? 'none' : 'block';

    items.forEach((session) => {
      const el = document.createElement('div');
      el.className = 'session-item' + (session.id === currentSessionId ? ' active' : '');
      el.dataset.id = session.id;

      const titleEl = document.createElement('div');
      titleEl.className = 'session-item-title';
      titleEl.textContent = session.title || '未命名研究';

      const metaEl = document.createElement('div');
      metaEl.className = 'session-item-meta';
      const when = new Date(session.updatedAt || session.createdAt || Date.now());
      metaEl.textContent = isNaN(when.getTime()) ? '' : when.toLocaleString();

      const delBtn = document.createElement('button');
      delBtn.className = 'session-item-delete';
      delBtn.title = '删除这个对话';
      delBtn.innerHTML = '<i class="fas fa-trash-alt"></i>';

      el.appendChild(titleEl);
      el.appendChild(metaEl);
      el.appendChild(delBtn);

      el.addEventListener('click', (event) => {
        if (event.target.closest('.session-item-delete')) return;
        loadSession(session.id);
      });
      delBtn.addEventListener('click', (event) => {
        event.stopPropagation();
        deleteSession(session.id);
      });

      list.appendChild(el);
    });
  };

  // 研究完成时保存/更新当前会话（正文 + 下载链接 + 时间）
  const saveCurrentSession = () => {
    const markdown = lastReportMarkdown || '';
    if (!markdown.trim()) return;

    const taskEl = document.getElementById('task');
    const title = makeSessionTitle(taskEl ? taskEl.value : '');

    let session = chatSessions.find((s) => s.id === currentSessionId);
    if (!session) {
      session = {
        id: 's_' + Date.now(),
        title,
        report: '',
        messages: [],
        links: {},
        createdAt: new Date().toISOString(),
      };
      chatSessions.unshift(session);
      currentSessionId = session.id;
    }

    session.title = title || session.title;
    session.report = markdown;
    session.links = Object.assign({}, session.links || {}, downloadLinkData || {});
    session.researchId = currentEvidence?.research_id || '';
    delete session.evidence; // The server owns annotations. Do not cache evidence as report state.
    session.updatedAt = new Date().toISOString();

    persistSessions();
    renderSessionList();
    pushSessionsToServer();
  };

  // 追问的每条消息也记进当前会话，切回来能看到完整对话
  const appendSessionMessage = (role, content) => {
    if (!currentSessionId || !content) return;
    const session = chatSessions.find((s) => s.id === currentSessionId);
    if (!session) return;

    if (!Array.isArray(session.messages)) session.messages = [];
    session.messages.push({ role, content, time: new Date().toISOString() });
    session.updatedAt = new Date().toISOString();

    persistSessions();
  };

  const loadSession = (id) => {
    const session = chatSessions.find((s) => s.id === id);
    if (!session) return;

    dispose_socket?.();
    dispose_socket = null;
    lastRequestData = null;
    currentSessionId = id;
    lastReportMarkdown = session.report || '';
    downloadLinkData = session.links || {};
    const rid = session.researchId || session.evidence?.research_id;
    currentEvidence = {claims: [], notice: rid ? '正在读取本次证据…' : '该历史会话没有研究编号，无法关联证据。'};
    if (rid && lastReportMarkdown.trim()) refreshEvidence(rid, id, lastReportMarkdown);
    else if (rid) currentEvidence.notice = '历史会话缺少报告正文，无法确认对应证据。';

    // 把问题填回输入框
    const taskEl = document.getElementById('task');
    if (taskEl && session.title) taskEl.value = session.title.replace(/…$/, '');

    // 渲染报告正文
    const converter = new showdown.Converter({
      ghCodeBlocks: true,
      tables: true,
      tasklists: true,
      openLinksInNewWindow: true,
    });
    writeReport({ output: session.report || '', type: 'report' }, converter, true, false);

    // 显示报告、聊天、下载条
    const reportContainerEl = document.getElementById('reportContainer');
    if (reportContainerEl) reportContainerEl.style.display = 'block';
    const chatContainerEl = document.getElementById('chatContainer');
    if (chatContainerEl) chatContainerEl.style.display = 'block';

    // 恢复聊天记录（先清空，避免和上一份混在一起）
    const chatMessagesEl = document.getElementById('chatMessages');
    if (chatMessagesEl) chatMessagesEl.innerHTML = '';
    (session.messages || []).forEach((m) => addChatMessage(m.content, m.role === 'user'));

    renderEvidencePanel();
    showDownloadPanels();
    enableDownloadButtons();
    renderSessionList();
    closeSessionSidebar();
    reportContainerEl?.closest('.report-container')?.scrollIntoView({block: 'start', behavior: 'instant'});
    if (reportContainerEl) reportContainerEl.scrollTop = 0;
  };

  const newSession = () => {
    evidenceRevision++;
    currentSessionId = null;
    lastReportMarkdown = '';
    downloadLinkData = null;
    currentEvidence = null;
    renderEvidencePanel();
    sessionLog = [];

    // 彻底复位运行态：否则上一次研究残留的连接/标记会让新研究"卡住"
    isResearchActive = false;
    lastRequestData = null;
    historySaved = false;
    if (typeof dispose_socket === 'function') {
      try { dispose_socket(); } catch (e) { /* 忽略关闭异常 */ }
    }
    dispose_socket = null;

    const taskEl = document.getElementById('task');
    if (taskEl) taskEl.value = '';

    const outputEl = document.getElementById('output');
    if (outputEl) outputEl.innerHTML = '';

    const reportContainerEl = document.getElementById('reportContainer');
    if (reportContainerEl) reportContainerEl.innerHTML = '';

    const chatMessagesEl = document.getElementById('chatMessages');
    if (chatMessagesEl) chatMessagesEl.innerHTML = '';

    const chatContainerEl = document.getElementById('chatContainer');
    if (chatContainerEl) chatContainerEl.style.display = 'none';

    // 允许重新进入 initial 状态
    lastUiState = null;
    updateState('initial');

    renderSessionList();
    closeSessionSidebar();

    if (taskEl) taskEl.focus();
    window.scrollTo({ top: 0, behavior: 'smooth' });
  };

  const deleteSession = (id) => {
    const session = chatSessions.find((s) => s.id === id);
    if (!session) return;
    if (!window.confirm(`确定删除对话「${session.title}」吗？`)) return;

    chatSessions = chatSessions.filter((s) => s.id !== id);
    if (currentSessionId === id) {
      newSession();
    }
    persistSessions();
    renderSessionList();
    pushSessionsToServer();
  };

  const openSessionSidebar = () => {
    const sidebar = document.getElementById('sessionSidebar');
    const backdrop = document.getElementById('sessionBackdrop');
    if (sidebar) sidebar.classList.add('open');
    if (backdrop) backdrop.classList.add('show');
    document.body.classList.add('session-open');
  };

  const closeSessionSidebar = () => {
    const sidebar = document.getElementById('sessionSidebar');
    const backdrop = document.getElementById('sessionBackdrop');
    if (sidebar) sidebar.classList.remove('open');
    if (backdrop) backdrop.classList.remove('show');
    document.body.classList.remove('session-open');
  };

  // 把会话同步到服务端（localStorage 仍是主存储，服务端是备份）
  const pushSessionsToServer = () => {
    fetch('/api/sessions', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sessions: chatSessions }),
    }).catch((e) => console.warn('会话同步到服务端失败:', e));
  };

  // 启动时把服务端会话合并进来（按 id 去重，更新时间新的优先）
  const pullSessionsFromServer = async () => {
    try {
      const response = await fetch('/api/sessions');
      if (!response.ok) return;
      const data = await response.json();
      const remote = Array.isArray(data.sessions) ? data.sessions : [];
      if (!remote.length) return;

      const merged = new Map();
      [...chatSessions, ...remote].forEach((s) => {
        if (!s || !s.id) return;
        const prev = merged.get(s.id);
        const newer = !prev || new Date(s.updatedAt || 0) > new Date(prev.updatedAt || 0);
        if (newer) merged.set(s.id, s);
      });

      chatSessions = Array.from(merged.values()).sort(
        (a, b) => new Date(b.updatedAt || 0) - new Date(a.updatedAt || 0)
      );
      persistSessions();
      renderSessionList();
    } catch (e) {
      console.warn('从服务端拉取会话失败:', e);
    }
  };

  const initSessionSidebar = () => {
    loadSessions();
    renderSessionList();
    pullSessionsFromServer();

    const openBtn = document.getElementById('sessionOpenBtn');
    const collapseBtn = document.getElementById('sessionCollapseBtn');
    const newBtn = document.getElementById('sessionNewBtn');
    const backdrop = document.getElementById('sessionBackdrop');
    const searchEl = document.getElementById('sessionSearch');

    if (openBtn) openBtn.addEventListener('click', openSessionSidebar);
    if (collapseBtn) collapseBtn.addEventListener('click', closeSessionSidebar);
    if (backdrop) backdrop.addEventListener('click', closeSessionSidebar);
    if (newBtn) newBtn.addEventListener('click', newSession);
    if (searchEl) searchEl.addEventListener('input', renderSessionList);
  };

  const init = () => {
    // Check if cookies are enabled
    checkCookiesEnabled();

    // Load history immediately on page load
    loadConversationHistory();

    // After a short delay, mark initial load as complete
    setTimeout(() => {
      isInitialLoad = false;
    }, 1000);

    // Setup form submission
    document.getElementById('researchForm').addEventListener('submit', (e) => {
      e.preventDefault();
      startResearch();
      return false;
    });

    document
      .getElementById('copyToClipboard')
      .addEventListener('click', copyToClipboard)

    // Add event listener for the top copy button
    const topCopyButton = document.getElementById('copyToClipboardTop');
    if (topCopyButton) {
      topCopyButton.addEventListener('click', copyToClipboard);
    }

    // Initialize expand buttons
    initExpandButtons();

    // Initialize history panel functionality
    initHistoryPanel();

    // Initialize WebSocket monitoring panel
    initWebSocketPanel();

    // Initialize MCP functionality
    initMCPSection();

    // 接管 PDF / Word 下载按钮（改为无状态 POST 导出）
    bindExportButtons();
    bindHistoryExport();

    // 会话侧边栏（新建对话 / 会话列表 / 切换）
    initSessionSidebar();

    // The download bar is now fixed in place with CSS
    // No need to set display property here

    updateState('initial');

    // Initialize research icon to not spinning
    updateResearchIcon(false);

    // Hide loading overlay if it exists
    const loadingOverlay = document.getElementById('loadingOverlay');
    if (loadingOverlay) {
      loadingOverlay.classList.add('loading-hidden');
    }
  }

  // Check if cookies are enabled
  const checkCookiesEnabled = () => {
    try {
      // Try to set a test cookie
      document.cookie = "testcookie=1; path=/";
      const cookieEnabled = document.cookie.indexOf("testcookie") !== -1;

      if (!cookieEnabled) {
        console.warn("Cookies are disabled in this browser");
        cookiesEnabled = false;
        showToast("浏览器禁用了 Cookie，历史记录将改用 localStorage 保存。", 5000);
      } else {
        // Clean up test cookie
        document.cookie = "testcookie=; expires=Thu, 01 Jan 1970 00:00:00 UTC; path=/;";
        cookiesEnabled = true;
      }

      return cookieEnabled;
    } catch (e) {
      console.error("Error checking cookies:", e);
      cookiesEnabled = false;
      return false;
    }
  }

  // Initialize conversation history panel functionality
  const initHistoryPanel = () => {
    // Load history from cookie
    loadConversationHistory();

    // Setup history panel toggle button
    const historyPanelOpenBtn = document.getElementById('historyPanelOpenBtn');
    const historyPanel = document.getElementById('historyPanel');
    const historyPanelToggle = document.getElementById('historyPanelToggle');

    if (historyPanelOpenBtn) {
      historyPanelOpenBtn.addEventListener('click', () => {
        loadConversationHistory(); // Reload history when opening panel
        historyPanel.classList.add('open');
      });
    }

    if (historyPanelToggle) {
      historyPanelToggle.addEventListener('click', () => {
        historyPanel.classList.remove('open');
      });
    }

    // Close panel when clicking outside
    document.addEventListener('click', (e) => {
      // If the panel is open and the click is outside the panel and not on the toggle button
      if (historyPanel.classList.contains('open') &&
        !historyPanel.contains(e.target) &&
        e.target !== historyPanelOpenBtn &&
        !historyPanelOpenBtn?.contains(e.target)) {
        historyPanel.classList.remove('open');
      }
    });

    // Setup search functionality
    const historySearch = document.getElementById('historySearch');
    const historySearchBtn = document.getElementById('historySearchBtn');

    if (historySearch && historySearchBtn) {
      historySearch.addEventListener('input', filterHistoryEntries);
      historySearchBtn.addEventListener('click', () => filterHistoryEntries());
    }

    // Setup sort functionality
    const historySortOrder = document.getElementById('historySortOrder');
    if (historySortOrder) {
      historySortOrder.addEventListener('change', () => {
        sortHistoryEntries(historySortOrder.value);
        renderHistoryEntries();
      });
    }

    // Setup clear history button
    const historyClearBtn = document.getElementById('historyClearBtn');
    if (historyClearBtn) {
      historyClearBtn.addEventListener('click', clearConversationHistory);
    }

    // Add action buttons to history panel
    const historyFilters = document.querySelector('.history-panel-filters');
    if (historyFilters) {
      // Create a container for the buttons
      const actionsContainer = document.createElement('div');
      actionsContainer.className = 'history-actions-container';

      // Add export history button with enhanced styling and tooltip
      const exportBtn = document.createElement('button');
      exportBtn.className = 'history-action-btn';
      exportBtn.title = '导出研究历史到文件';
      exportBtn.innerHTML = '<i class="fas fa-file-export"></i>';
      exportBtn.addEventListener('click', exportHistory);

      // Add import history button with enhanced styling and tooltip
      const importBtn = document.createElement('button');
      importBtn.className = 'history-action-btn';
      importBtn.title = '从文件导入研究历史';
      importBtn.innerHTML = '<i class="fas fa-file-import"></i>';
      importBtn.addEventListener('click', triggerImportHistory);

      // Add cookie debug button with enhanced styling and tooltip
      const debugBtn = document.createElement('button');
      debugBtn.className = 'history-action-btn';
      debugBtn.title = '检查存储状态';
      debugBtn.innerHTML = '<i class="fas fa-database"></i>';
      debugBtn.addEventListener('click', checkCookieStatus);

      // Add buttons to container in a logical order
      actionsContainer.appendChild(importBtn);
      actionsContainer.appendChild(exportBtn);
      actionsContainer.appendChild(debugBtn);

      // Create a hidden file input for importing
      const fileInput = document.createElement('input');
      fileInput.type = 'file';
      fileInput.id = 'historyFileInput';
      fileInput.accept = '.json';
      fileInput.style.display = 'none';
      fileInput.addEventListener('change', handleFileImport);

      // Add container and file input to filters
      historyFilters.appendChild(actionsContainer);
      historyFilters.appendChild(fileInput);
    }

    // Initial render of history entries
    renderHistoryEntries();
  }

  // Initialize WebSocket monitoring panel
  const initWebSocketPanel = () => {
    const websocketPanel = document.getElementById('websocketPanel');
    const websocketPanelOpenBtn = document.getElementById('websocketPanelOpenBtn');
    const websocketPanelToggle = document.getElementById('websocketPanelToggle');

    if (!websocketPanel || !websocketPanelOpenBtn || !websocketPanelToggle) {
      console.error("WebSocket panel elements not found");
      return;
    }

    console.log("Initializing WebSocket panel");

    // Ensure it starts hidden
    websocketPanel.classList.remove('open');

    websocketPanelOpenBtn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      console.log("Opening WebSocket panel");
      websocketPanel.classList.add('open');
    });

    websocketPanelToggle.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      console.log("Closing WebSocket panel");
      websocketPanel.classList.remove('open');
    });

    // Close panel when clicking outside
    document.addEventListener('click', (e) => {
      // If the panel is open and the click is outside the panel and not on the toggle button
      if (websocketPanel.classList.contains('open') &&
        !websocketPanel.contains(e.target) &&
        e.target !== websocketPanelOpenBtn &&
        !websocketPanelOpenBtn.contains(e.target)) {
        websocketPanel.classList.remove('open');
      }
    });

    // Start periodic WebSocket status updates
    startWebSocketMonitoring();
  }

  // Start WebSocket monitoring
  const startWebSocketMonitoring = () => {
    console.log("Starting WebSocket monitoring");

    // Update status immediately
    updateWebSocketStatus();

    // Clear any existing interval
    if (websocketMonitorInterval) {
      clearInterval(websocketMonitorInterval);
    }

    // Update status every 2 seconds
    websocketMonitorInterval = setInterval(updateWebSocketStatus, 2000);
  }

  // Update WebSocket status in the panel
  const updateWebSocketStatus = () => {
    // Only proceed if the necessary elements exist
    const connectionStatusEl = document.getElementById('connectionStatus');
    const connectionIndicatorEl = document.getElementById('connectionIndicator');
    const researchStatusEl = document.getElementById('researchStatus');
    const connectionDurationEl = document.getElementById('connectionDuration');
    const lastActivityEl = document.getElementById('lastActivity');
    const readyStateEl = document.getElementById('readyState');
    const connectionAttemptsEl = document.getElementById('connectionAttempts');
    const messagesReceivedEl = document.getElementById('messagesReceived');
    const currentTaskEl = document.getElementById('currentTask');

    if (!connectionStatusEl || !connectionIndicatorEl) return;

    // Update connection status
    const socketStatus = getSocketStatus();
    connectionStatusEl.textContent = socketStatus.statusText;

    // Update indicator class
    connectionIndicatorEl.className = 'status-indicator';
    connectionIndicatorEl.classList.add(socketStatus.indicatorClass);

    // Update research status
    if (researchStatusEl) {
      researchStatusEl.textContent = isResearchActive ? 'Active' : 'Inactive';
    }

    // Update connection duration
    if (connectionDurationEl && connectionStartTime) {
      const duration = Math.floor((Date.now() - connectionStartTime) / 1000);
      connectionDurationEl.textContent = formatDuration(duration);
    } else if (connectionDurationEl) {
      connectionDurationEl.textContent = '-';
    }

    // Update last activity
    if (lastActivityEl && lastActivityTime) {
      const elapsed = Math.floor((Date.now() - lastActivityTime) / 1000);
      lastActivityEl.textContent = elapsed < 60 ? `${elapsed} sec ago` : formatDuration(elapsed) + ' ago';
    } else if (lastActivityEl) {
      lastActivityEl.textContent = '-';
    }

    // Update ReadyState
    if (readyStateEl && socket) {
      readyStateEl.textContent = getReadyStateText(socket.readyState);
    } else if (readyStateEl) {
      readyStateEl.textContent = '-';
    }

    // Update connection attempts
    if (connectionAttemptsEl) {
      connectionAttemptsEl.textContent = connectionAttempts.toString();
    }

    // Update messages received
    if (messagesReceivedEl) {
      messagesReceivedEl.textContent = messagesReceived.toString();
    }

    // Update current task
    if (currentTaskEl) {
      const taskInput = document.getElementById('task');
      currentTaskEl.textContent = isResearchActive && taskInput && taskInput.value ?
        (taskInput.value.length > 30 ? taskInput.value.substring(0, 27) + '...' : taskInput.value) :
        '-';
    }
  }

  // Get socket status object
  const getSocketStatus = () => {
    if (!socket) {
      return {
        statusText: 'Disconnected',
        indicatorClass: 'disconnected'
      };
    }

    switch (socket.readyState) {
      case WebSocket.CONNECTING:
        return {
          statusText: 'Connecting',
          indicatorClass: 'connecting'
        };
      case WebSocket.OPEN:
        return {
          statusText: 'Connected',
          indicatorClass: 'connected'
        };
      case WebSocket.CLOSING:
        return {
          statusText: 'Closing',
          indicatorClass: 'connecting'
        };
      case WebSocket.CLOSED:
      default:
        return {
          statusText: 'Disconnected',
          indicatorClass: 'disconnected'
        };
    }
  }

  // Get readable text for WebSocket readyState
  const getReadyStateText = (readyState) => {
    switch (readyState) {
      case WebSocket.CONNECTING:
        return '0 (Connecting)';
      case WebSocket.OPEN:
        return '1 (Open)';
      case WebSocket.CLOSING:
        return '2 (Closing)';
      case WebSocket.CLOSED:
        return '3 (Closed)';
      default:
        return `${readyState} (Unknown)`;
    }
  }

  // Format duration in seconds to human-readable string
  const formatDuration = (seconds) => {
    if (seconds < 60) {
      return `${seconds} sec`;
    } else if (seconds < 3600) {
      return `${Math.floor(seconds / 60)} min ${seconds % 60} sec`;
    } else {
      const hours = Math.floor(seconds / 3600);
      const minutes = Math.floor((seconds % 3600) / 60);
      return `${hours} hr ${minutes} min`;
    }
  }

  // Load conversation history from cookie
  const loadConversationHistory = () => {
    try {
      const storedHistory = getCookie('conversationHistory');
      if (storedHistory && storedHistory.trim() !== '') {
        try {
          const parsedHistory = JSON.parse(storedHistory);
          if (Array.isArray(parsedHistory)) {
            conversationHistory = parsedHistory;
            console.debug('Loaded research history from storage:', conversationHistory);
            console.log('Loaded research history:', conversationHistory.length, 'items');
          } else {
            console.warn('History storage does not contain an array');
            conversationHistory = [];
            deleteCookie('conversationHistory');
          }
        } catch (jsonError) {
          console.error('Invalid JSON in history storage:', jsonError);
          conversationHistory = [];
          deleteCookie('conversationHistory');
        }
      } else {
        console.log('No research history found in storage');
        conversationHistory = [];
      }
    } catch (error) {
      console.error('Error loading research history from storage:', error);
      conversationHistory = [];
      // If JSON parsing fails, delete the corrupt cookie
      deleteCookie('conversationHistory');
    }

    // Force render after loading
    renderHistoryEntries();
  }

  // Save conversation history to cookie
  const saveConversationHistory = () => {
    try {
      if (conversationHistory.length === 0) {
        deleteCookie('conversationHistory');
        console.debug('No history to save, deleted storage');
        return;
      }

      // Only keep the last 20 entries
      let storageHistory = [...conversationHistory];
      if (storageHistory.length > 20) {
        storageHistory = storageHistory.slice(0, 20);
        console.debug('Trimmed history to last 20 entries');
      }

      // Only keep minimal fields: prompt, links and timestamp
      storageHistory = storageHistory.map(entry => ({
        prompt: entry.prompt || '',
        links: entry.links || {},
        timestamp: entry.timestamp || new Date().toISOString()
      }));

      const jsonString = JSON.stringify(storageHistory);
      console.debug('History JSON size:', jsonString.length, 'characters');

      setCookie('conversationHistory', jsonString, 30);

      if (storageHistory.length > 0 && !isInitialLoad) {
        showToast('研究历史已保存');
      }
    } catch (error) {
      console.error('Error saving research history:', error);
      showToast('保存历史出错，部分记录可能未保存');
    }
  }

  // Delete a history entry
  const deleteHistoryEntry = (index) => {
    if (confirm('确定要删除这条研究记录吗？')) {
      conversationHistory.splice(index, 1);
      saveConversationHistory();
      renderHistoryEntries();
      showToast('已删除该记录');
    }
  }

  // Clear all conversation history
  const clearConversationHistory = () => {
    if (confirm('确定要清空全部研究历史吗？此操作不可撤销。')) {
      conversationHistory = [];
      saveConversationHistory();
      renderHistoryEntries();
      showToast('研究历史已清空');
    }
  }

  // Filter history entries based on search term
  const filterHistoryEntries = () => {
    const searchTerm = document.getElementById('historySearch').value.toLowerCase();
    const historyEntries = document.getElementById('historyEntries');

    if (!historyEntries) return;

    const entries = historyEntries.querySelectorAll('.history-entry');

    entries.forEach(entry => {
      const title = entry.querySelector('.history-entry-title').textContent.toLowerCase();
      // Search only in the title since we no longer have preview text
      if (title.includes(searchTerm)) {
        entry.style.display = 'block';
      } else {
        entry.style.display = 'none';
      }
    });
  }

  // Sort history entries by timestamp
  const sortHistoryEntries = (order) => {
    conversationHistory.sort((a, b) => {
      // Default to newest first if timestamps don't exist
      if (!a.timestamp || !b.timestamp) return 0;

      if (order === 'newest') {
        return new Date(b.timestamp) - new Date(a.timestamp);
      } else {
        return new Date(a.timestamp) - new Date(b.timestamp);
      }
    });
  }

  // Render history entries in the panel
  const renderHistoryEntries = () => {
    const historyEntries = document.getElementById('historyEntries');
    if (!historyEntries) return;

    historyEntries.innerHTML = '';

    if (!conversationHistory || conversationHistory.length === 0) {
      historyEntries.innerHTML = '<p class="text-center mt-4 text-muted">No research history yet.</p>';
      return;
    }

    // Sort by the current selection
    const sortOrder = document.getElementById('historySortOrder')?.value || 'newest';
    sortHistoryEntries(sortOrder);
    console.debug('Sorted history entries:', sortOrder);

    conversationHistory.forEach((entry, index) => {
      const entryElement = document.createElement('div');
      entryElement.className = 'history-entry';
      entryElement.setAttribute('data-id', index);

      // Make the entire entry clickable to load it
      entryElement.addEventListener('click', () => {
        loadResearchEntry(index);
      });

      // Format timestamp if available
      let timestampHTML = '';
      if (entry.timestamp) {
        try {
          const timestamp = new Date(entry.timestamp);
          const formattedDate = timestamp.toLocaleDateString();
          const formattedTime = timestamp.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
          timestampHTML = `<span class="history-entry-timestamp">${formattedDate} ${formattedTime}</span>`;
        } catch (e) {
          console.error('Error formatting timestamp:', e);
        }
      }

      // Make sure links object exists
      const links = entry.links || {};

      // Build the HTML for the entry with enhanced formatting
      entryElement.innerHTML = `
        <div class="history-entry-header">
          <h4 class="history-entry-title">${entry.prompt || '未命名研究'}</h4>
          ${timestampHTML}
        </div>
        <div class="history-entry-format">
          ${links.pdf && entry.mdKey ? `<a href="#" data-md-key="${entry.mdKey}" data-format="pdf" class="history-entry-action" title="生成并预览 PDF"><i class="fas fa-file-pdf"></i> PDF</a>` : ''}
          ${links.docx && entry.mdKey ? `<a href="#" data-md-key="${entry.mdKey}" data-format="docx" class="history-entry-action" title="生成并下载 Word"><i class="fas fa-file-word"></i> Word</a>` : ''}
          ${links.md ? `<a href="${links.md}" class="history-entry-action" target="_blank" title="打开 Markdown 文件"><i class="fas fa-file-lines"></i> MD</a>` : ''}
          ${links.json ? `<a href="${links.json}" class="history-entry-action" target="_blank" title="打开 JSON 数据"><i class="fas fa-file-code"></i> JSON</a>` : ''}
        </div>
        <div class="history-entry-actions">
          <button class="history-entry-action delete-entry" title="删除这条研究记录"><i class="fas fa-trash-alt"></i></button>
        </div>
      `;

      // Add action button handlers
      const deleteBtn = entryElement.querySelector('.delete-entry');
      if (deleteBtn) {
        deleteBtn.addEventListener('click', (e) => {
          e.stopPropagation();
          deleteHistoryEntry(index);
        });
      }

      historyEntries.appendChild(entryElement);
      setTimeout(() => {
        entryElement.style.animationDelay = `${index * 50}ms`;
      }, 0);
    });
  }

  // Load a research entry from history
  const loadResearchEntry = (index) => {
    const entry = conversationHistory[index];
    if (!entry) return;

    newSession();
    // Fill form with the entry data
    document.getElementById('task').value = entry.prompt; // Changed from entry.task for consistency
    
    // Check if report_type, report_source, and tone are in entry, otherwise use defaults or skip
    const reportTypeSelect = document.querySelector('select[name="report_type"]');
    if (reportTypeSelect && entry.reportType) {
        reportTypeSelect.value = entry.reportType;
    } else if (reportTypeSelect) {
        reportTypeSelect.value = reportTypeSelect.options[0].value; // Default to first option
    }

    const reportSourceSelect = document.querySelector('select[name="report_source"]');
    if (reportSourceSelect && entry.reportSource) {
        reportSourceSelect.value = entry.reportSource;
    } else if (reportSourceSelect) {
        reportSourceSelect.value = reportSourceSelect.options[0].value; // Default to first option
    }

    const toneSelect = document.querySelector('select[name="tone"]');
    if (toneSelect && entry.tone) {
        toneSelect.value = entry.tone;
    } else if (toneSelect) {
        toneSelect.value = toneSelect.options[0].value; // Default to first option
    }

    const queryDomainsInput = document.querySelector('input[name="query_domains"]');
    if (queryDomainsInput) {
        if (entry.queryDomains && Array.isArray(entry.queryDomains) && entry.queryDomains.length > 0) {
            queryDomainsInput.value = entry.queryDomains.join(', ');
        } else {
            queryDomainsInput.value = ''; // Clear if not present
        }
    }

    // An older history entry resets the report, so drop its predecessor's review links too.
    evidenceRevision++;
    currentEvidence = null;
    renderEvidencePanel();
    // Clear current research/report areas
    document.getElementById('output').innerHTML = '';
    document.getElementById('reportContainer').innerHTML = '';
    document.getElementById('selectedImagesContainer').innerHTML = '';
    document.getElementById('selectedImagesContainer').style.display = 'none';

    // Hide download bar and chat
    const stickyDownloadsBar = document.getElementById('stickyDownloadsBar');
    if (stickyDownloadsBar) {
        stickyDownloadsBar.classList.remove('visible');
    }
    const chatContainer = document.getElementById('chatContainer');
    if (chatContainer) {
        chatContainer.style.display = 'none';
    }

    // Reset UI state and report-specific buttons
    updateState('initial'); // This will hide copy buttons etc.

    // Close the history panel
    const historyPanel = document.getElementById('historyPanel');
    if (historyPanel) {
        historyPanel.classList.remove('open');
    }

    // Scroll to the form
    const formElement = document.getElementById('form');
    if (formElement) {
        formElement.scrollIntoView({ behavior: 'smooth' });
    }

    // Inform user
    showToast('研究参数已载入，可以重新开始研究');
  }

  // Copy entry content to clipboard
  const copyEntryToClipboard = (index) => {
    const entry = conversationHistory[index];
    if (!entry || !entry.content) return;

    const textarea = document.createElement('textarea');
    textarea.value = entry.content;
    document.body.appendChild(textarea);
    textarea.select();
    document.execCommand('copy');
    document.body.removeChild(textarea);

    // Show a toast notification
    showToast('研究内容已复制到剪贴板');
  }

  // Show a toast notification
  const showToast = (message, duration = 3000) => {
    // Create toast element if it doesn't exist
    let toast = document.getElementById('toast-notification');
    if (!toast) {
      toast = document.createElement('div');
      toast.id = 'toast-notification';
      toast.className = 'toast-notification';
      document.body.appendChild(toast);
    }

    // Set message and show
    toast.textContent = message;
    toast.classList.add('show');

    // Hide after specified duration
    setTimeout(() => {
      toast.classList.remove('show');
    }, duration);
  }

  // Save current research to history (minimal: prompt and links only)
  // 第二次 path 消息到达时，把新补齐的下载链接合并进最近一条历史记录
  const updateLatestHistoryLinks = (links) => {
    if (!conversationHistory || conversationHistory.length === 0) return;
    const latest = conversationHistory[0];
    if (!latest || !latest.links) return;

    let changed = false;
    ['pdf', 'docx', 'md', 'json'].forEach((key) => {
      if (links[key] && latest.links[key] !== links[key]) {
        latest.links[key] = links[key];
        changed = true;
      }
    });

    if (changed) {
      saveConversationHistory();
      renderHistoryEntries();
    }
  }

  const saveToHistory = (report, downloadLinks) => {
    if (!downloadLinks) {
      console.error('No download links provided');
      showToast('保存失败：无法写入研究历史');
      return;
    }

    const prompt = document.getElementById('task').value;

    // Create links object with proper structure
    const links = {
      pdf: downloadLinks.pdf || '',
      docx: downloadLinks.docx || '',
      md: downloadLinks.md || '',
      json: downloadLinks.json || ''
    };

    console.debug('Saving history with links:', links);

    // Create history entry with timestamp
    // 报告正文单独存 localStorage：cookie 只有 4KB，存不下十几 KB 的正文。
    // 这样历史里的 PDF/Word 也能按需重新生成，而不是指向早已失效的服务端文件。
    let mdKey = '';
    try {
      mdKey = 'gptr_md_' + Date.now();
      localStorage.setItem(mdKey, report);
    } catch (e) {
      console.warn('保存报告正文失败（可能存储已满）:', e);
      mdKey = '';
    }

    const historyEntry = {
      prompt,
      links,
      mdKey,
      timestamp: new Date().toISOString()
    };

    // Add to beginning of array if it's not empty
    if (!conversationHistory) {
      conversationHistory = [];
    }

    conversationHistory.unshift(historyEntry);
    saveConversationHistory();
    renderHistoryEntries();
    // Keep the report visible; history is available from the session sidebar.

    // Prompt user about storage method
    if (cookiesEnabled) {
      showToast('研究已保存（存储在浏览器 Cookie 中）');
    } else {
      showToast('研究已保存（存储在 localStorage 中）');
    }
  }

  // Function to update the research icon spinning state
  const updateResearchIcon = (isSpinning) => {
    const modernSpinner = document.getElementById('modernSpinner');
    if (modernSpinner) {
      if (isSpinning) {
        modernSpinner.classList.add('spinning');
      } else {
        modernSpinner.classList.remove('spinning');
      }
    }
  };

  const startResearch = () => {
    document.getElementById('output').innerHTML = ''
    document.getElementById('reportContainer').innerHTML = ''
    dispose_socket?.() // Call previous dispose function if it exists

    evidenceRevision++;
    currentSessionId = null;
    lastReportMarkdown = '';
    document.getElementById('chatMessages')?.replaceChildren();
    // Reset report variables
    allReports = '';
    currentReport = '';
    isFirstReport = true;

    // Hide the download bar
    const stickyDownloadsBar = document.getElementById('stickyDownloadsBar');
    if (stickyDownloadsBar) {
      stickyDownloadsBar.classList.remove('visible');
    }

    // Hide the chat container
    chatContainer = document.getElementById('chatContainer');
    if (chatContainer) {
      chatContainer.style.display = 'none';
    }

    const imageContainer = document.getElementById('selectedImagesContainer')
    imageContainer.innerHTML = ''
    imageContainer.style.display = 'none'

    historySaved = false;
    sessionLog = [];
    currentEvidence = null;
    downloadLinkData = null;
    renderEvidencePanel();

    // 关键：清掉上一次的请求数据。
    // 连接建立时有一段"重连保护"（isResearchActive && lastRequestData 就不发 start），
    // 而 updateState('in_progress') 会把 isResearchActive 置 true。
    // 同一页面里第二次研究时，残留的 lastRequestData 会让保护误判为"重连"，
    // start 永远不发 —— 表现就是卡在 "Gathering information..."。
    lastRequestData = null;

    updateState('in_progress')

    addAgentResponse({
      output: '正在收集资料，分析研究问题…',
    })

    // Scroll to the "Research Progress" section
    const researchOutputContainer = document.querySelector('.research-output-container');
    if (researchOutputContainer) {
        researchOutputContainer.scrollIntoView({
            behavior: 'smooth',
            block: 'start'
        });
    }

    dispose_socket = listenToSockEvents() // Assign the new dispose function
  }

  const listenToSockEvents = () => {
    const { protocol, host, pathname } = window.location
    const ws_uri = `${protocol === 'https:' ? 'wss:' : 'ws:'
      }//${host}${pathname}ws`

    // Set a timeout for connection - if it takes too long, stop the spinner
    connectionTimeout = setTimeout(() => {
      updateResearchIcon(false);
      console.log("WebSocket connection timed out");
    }, 10000); // 10 seconds timeout

    // Configure Showdown converter to properly handle code blocks
    const converter = new showdown.Converter({
      ghCodeBlocks: true,         // GitHub style code blocks
      tables: true,               // Enable tables
      tasklists: true,            // Enable task lists
      smartIndentationFix: true,  // Fix weird indentation
      simpleLineBreaks: true,     // Treat newlines as <br>
      openLinksInNewWindow: true, // Open links in new tab
      parseImgDimensions: true    // Parse image dimensions from markdown
    });

    // Fix issues with code block formatting
    converter.setOption('literalMidWordUnderscores', true);

    // Increment connection attempts counter
    connectionAttempts++;

    // Update WebSocket status
    updateWebSocketStatus();

    const thisSocket = new WebSocket(ws_uri)
    socket = thisSocket
    let reportContent = ''; // Store the report content for history

    socket.onmessage = (event) => {
      if (socket !== thisSocket) return;
      // Reset reconnect attempts on successful message
      reconnectAttempts = 0;

      // 心跳回包 "pong" 是纯文本，不是 JSON。
      // 原来直接 JSON.parse 会抛异常，整个 onmessage 中断。
      if (event.data === 'pong') {
        return;
      }

      let data;
      try {
        data = JSON.parse(event.data);
      } catch (e) {
        console.warn('收到非 JSON 消息，已忽略:', event.data);
        return;
      }
      console.log("Received message:", data);  // Debug log

      // 累积本次运行的事件，JSON 按钮用它在前端生成文件
      if (sessionLog.length < 3000) {
        sessionLog.push({ timestamp: new Date().toISOString(), data: data });
      }

      // Update WebSocket metrics
      messagesReceived++;
      lastActivityTime = Date.now();
      updateWebSocketStatus();

      if (data.type === 'logs') {
        if (data.content === 'subqueries' && data.metadata && Array.isArray(data.metadata)) {
          displaySubQuestions(data.metadata)
        }
        addAgentResponse(data)
      } else if (data.type === 'images') {
        console.log("Received images:", data);  // Debug log
        displaySelectedImages(data)
      } else if (data.type === 'evidence') {
        // ：研究完成后的论断-证据校验结果（来源落库 + 词级重叠判定）
        evidenceRevision++;
        currentEvidence = data;
        renderEvidencePanel();
      } else if (data.type === 'report') {
        // Add to reportContent for history
        reportContent += data.output;

        // Get the current report_type
        const report_type = document.querySelector('select[name="report_type"]').value;

        // Determine if we're using detailed_report
        const isDetailedReport = report_type === 'detailed_report';

        if (isDetailedReport) {
          allReports += data.output; // Accumulate raw markdown
          // Always render the HTML of *all accumulated markdown* for detailed reports during streaming.
          // writeReport will replace the container's content.
          writeReport({ output: allReports, type: 'report' }, converter, false, false);
        } else {
          // For all other report types, append HTML of current chunk to the container.
          writeReport({ output: data.output, type: 'report' }, converter, false, true); // append = true
        }
      } else if (data.type === 'report_finished') {
        // The final Markdown may include references not sent in streaming fragments.
        if (data.markdown) {
          reportContent = data.markdown;
          allReports = '';
          writeReport({output: reportContent}, converter, true, false);
        }
        // 后端报告正文一结束就推这条，不等 PDF/Word 生成完。
        // 否则在免费实例上（0.1 CPU）PDF 要渲染几分钟，页面会一直卡在
        // "研究进行中"：转圈、聊天框不显示、下载条不出来。
        updateState('finished');
        // 报告正文此时已经收完，先存一份给导出/预览用；
        // 不依赖后面的 path 消息（那条要等文件生成，可能晚几十秒）。
        lastReportMarkdown = reportContent || lastReportMarkdown;
        showDownloadPanels();
        // 五个按钮全部可用：MD/JSON 由前端生成，PDF/Word 走任务式导出
        enableDownloadButtons();
        // 把这个研究保存成一个会话（侧边栏里能看到、能点回来）
        saveCurrentSession();
      } else if (data.type === 'path') {
        updateState('finished')
        // 两次 path 消息：第一次只有 md/json，第二次补齐 pdf/docx。
        // 用 Object.assign 合并，避免后到的消息把先到的链接覆盖成 undefined。
        downloadLinkData = Object.assign({}, downloadLinkData || {}, updateDownloadLink(data))
        isResearchActive = false;
        // 链接到手后再落一次会话，保证侧边栏里的导出按钮可用
        saveCurrentSession();

        // Get the current report_type
        const report_type = document.querySelector('select[name="report_type"]').value;

        // Only for detailed_report, show the complete accumulated report at the end
        if (report_type === 'detailed_report' && allReports) {
          const finalData = { output: allReports, type: 'report' };
          writeReport(finalData, converter, true, false); // isFinal=true, append=false
        }

        // Save to history now that research is complete
        // 两次 path 消息只保存一次历史（否则同一条研究会进两条历史记录）
        if (data.output) {
          if (!historySaved && reportContent && downloadLinkData) {
            historySaved = true;

            // 正文先留一份给导出和会话，再清空本轮累积变量。
            // 不清空的话，下一轮研究会把上一轮的正文一起带上：
            // 历史重复、会话串台、正文越积越大导致后续操作变慢。
            lastReportMarkdown = reportContent;
            saveToHistory(reportContent, downloadLinkData);

            reportContent = '';
            allReports = '';
            currentReport = '';
            isFirstReport = true;
          } else if (historySaved) {
            // 后续 path（补齐链接）只更新历史条目里的链接
            updateLatestHistoryLinks(data.output);
          }
        }

        // Update WebSocket status
        updateWebSocketStatus();
      } else if (data.type === 'chat') {
        // Handle chat messages from the AI
        // Remove loading indicator and add AI's response
        const loadingElements = document.querySelectorAll('.chat-loading');
        if (loadingElements.length > 0) {
          loadingElements[loadingElements.length - 1].remove();
        }

        // Add AI message to chat（逐字渲染，模拟流式）
        if (data.content) {
          addChatMessageTyping(data.content);
          // AI 回答也记进当前会话，切回来能看到完整对话
          appendSessionMessage('assistant', data.content);
        }
      }
    }

    socket.onopen = (event) => {
      if (socket !== thisSocket) return;
      // Clear the connection timeout
      clearTimeout(connectionTimeout);

      // 启动心跳：每 25 秒一次，防止空闲时被中间层判定超时。
      clearInterval(heartbeatTimer);
      heartbeatTimer = setInterval(() => {
        if (socket && socket.readyState === WebSocket.OPEN) {
          socket.send('ping');
        }
      }, 25000);

      // 重连成功后补发一次等待中的聊天消息（只发一次）
      if (pendingChatPayload) {
        const payload = pendingChatPayload;
        pendingChatPayload = null;
        try {
          socket.send(payload);
          console.log('连接恢复，已补发等待中的消息');
        } catch (e) {
          console.error('补发消息失败:', e);
        }
      }

      // Update WebSocket metrics
      connectionStartTime = Date.now();
      lastActivityTime = Date.now();
      updateWebSocketStatus();

      // Reset reconnect attempts on successful connection
      reconnectAttempts = 0;

      // Ensure the research icon is spinning when connection is established
      updateResearchIcon(true);

      // If this is a reconnection and we're in research mode, don't send a new start command
      if (isResearchActive && lastRequestData) {
        console.log("Reconnected during active research, not sending new start command");
        return;
      }

      const task = document.getElementById('task').value
      const report_type = document.querySelector(
        'select[name="report_type"]'
      ).value
      const report_source = document.querySelector(
        'select[name="report_source"]'
      ).value
      const tone = document.querySelector('select[name="tone"]').value
      const agent = document.querySelector('input[name="agent"]:checked').value
      let source_urls = tags

      if (report_source !== 'sources' && source_urls.length > 0) {
        source_urls = source_urls.slice(0, source_urls.length - 1)
      }

      const query_domains_str = document.querySelector('input[name="query_domains"]').value
      let query_domains = []
      if (query_domains_str) {
        query_domains = query_domains_str.split(',')
          .map((domain) => domain.trim())
          .filter((domain) => domain.length > 0);
      }

      const requestData = {
        task: task,
        report_type: report_type,
        report_source: report_source,
        source_urls: source_urls,
        tone: tone,
        agent: agent,
        query_domains: query_domains,
        max_search_results: parseInt(document.getElementById('maxSearchResults').value, 10) || 5,
      }

      // Add MCP configuration if enabled
      const mcpData = collectMCPData();
      if (mcpData) {
        Object.assign(requestData, mcpData);
        console.log('Including MCP configuration:', mcpData);
      }

      // Store the request data for potential reconnection
      lastRequestData = requestData;

      socket.send(`start ${JSON.stringify(requestData)}`)
    }

    socket.onclose = (event) => {
      // 连接关了就别再发心跳了，否则 setInterval 会一直空转
      clearInterval(heartbeatTimer);
      heartbeatTimer = null;

      // Update metrics and status when connection closes
      connectionStartTime = null;
      updateWebSocketStatus();

      console.log("WebSocket connection closed", event);

      // Only reconnect if this is still the live socket. A socket replaced by a
      // new research run closes after that run has set isResearchActive, and
      // reconnecting it would open a second connection competing for the run.
      if (isResearchActive && thisSocket === socket) {
        reconnectWebSocket();
      }
    }

    socket.onerror = (error) => {
      console.error("WebSocket error:", error);
      updateWebSocketStatus();
    }

    // return dispose function
    return () => {
      try {
        isResearchActive = false; // Mark research as inactive
        thisSocket.onclose = thisSocket.onmessage = thisSocket.onopen = null;
        if (socket === thisSocket) {
          clearTimeout(connectionTimeout);
          clearInterval(heartbeatTimer);
          socket = null;
        }
        if (thisSocket.readyState !== WebSocket.CLOSED && thisSocket.readyState !== WebSocket.CLOSING) {
          thisSocket.close();
        }

        // Update metrics on socket disposal
        connectionStartTime = null;
        updateWebSocketStatus();
      } catch (e) {
        console.error('Error closing socket:', e)
      }
    };
  }

  // Sanitize HTML before inserting it into the DOM. Report and agent content is
  // derived from untrusted sources (scraped web pages and LLM output), so it
  // must be sanitized to prevent cross-site scripting (XSS).
  const sanitizeHtml = (html) => {
    if (typeof DOMPurify !== 'undefined') {
      return DOMPurify.sanitize(html, { ADD_ATTR: ['target'] });
    }
    // Defensive fallback if DOMPurify failed to load: escape everything.
    console.warn('DOMPurify not loaded; escaping content as a fallback.');
    const tmp = document.createElement('div');
    tmp.textContent = html;
    return tmp.innerHTML;
  };

  const addAgentResponse = (data) => {
    const output = document.getElementById('output');
    const responseDiv = document.createElement('div');
    responseDiv.className = 'agent_response';
    responseDiv.innerHTML = sanitizeHtml(data.output);
    output.appendChild(responseDiv);
    output.scrollTop = output.scrollHeight;
    output.style.display = 'block';
  }

  const displaySubQuestions = (questions) => {
    const output = document.getElementById('output');
    const container = document.createElement('div');
    container.className = 'sub-questions';

    const heading = document.createElement('p');
    heading.className = 'sub-questions-heading';
    heading.textContent = '🤔 正在从多个角度理解你的问题';
    container.appendChild(heading);

    const list = document.createElement('div');
    list.className = 'sub-questions-list';
    questions.forEach((q) => {
      const pill = document.createElement('span');
      pill.className = 'sub-question-pill';
      pill.textContent = q;
      list.appendChild(pill);
    });
    container.appendChild(list);

    output.appendChild(container);
    output.scrollTop = output.scrollHeight;
    output.style.display = 'block';
  }

  const writeReport = (data, converter, isFinal = false, append = false) => {
    const reportContainer = document.getElementById('reportContainer');

    // Convert markdown to HTML, then sanitize to prevent XSS from untrusted
    // report content (scraped pages / LLM output).
    const markdownOutput = sanitizeHtml(converter.makeHtml(data.output));

    // If this is the final report or we should append
    if (isFinal) {
      // For final reports, always replace content
      reportContainer.innerHTML = markdownOutput;
    } else if (append) {
      // Append mode - add to existing content
      reportContainer.innerHTML += markdownOutput;
    } else {
      // Replace mode - overwrite existing content
      reportContainer.innerHTML = markdownOutput;
    }

    // Auto-scroll to the bottom of the container
    reportContainer.scrollTop = reportContainer.scrollHeight;
  }

  // 报告内的论断与证据
  const evidenceEscape = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));

  const evidenceStatusLabel = {
    needs_review: '需复核',
    supported: '文本匹配',
    unsupported: '未找到支持来源',
    unverifiable: '无可校验来源',
  };
  const evidenceManualLabel = { support: '人工:支持', contradict: '人工:矛盾', irrelevant: '人工:无关' };

  let evidenceRevision = 0;

  async function refreshEvidence(rid, sessionId, expectedReport) {
    const revision = ++evidenceRevision;
    try {
      const base = '/api/reports/' + encodeURIComponent(rid);
      if (expectedReport != null) {
        // A legacy session can carry another run's ID. Never display it blindly.
        const reportResponse = await fetch(base, {cache: 'no-store'});
        if (!reportResponse.ok) throw new Error('未找到可访问的历史报告，无法加载证据。');
        const {report} = await reportResponse.json();
        if (!report || (report.answer || '').trim() !== expectedReport.trim()) {
          throw new Error('历史会话与报告正文不一致，已停止加载旧证据。');
        }
      }
      const r = await fetch(base + '/evidence', {cache: 'no-store'});
      if (!r.ok) throw new Error('证据暂不可用，请检查会话权限或重新打开报告。');
      const result = await r.json();
      if (result.research_id !== rid) throw new Error('报告编号不匹配，已停止加载证据。');
      if (revision !== evidenceRevision || currentSessionId !== sessionId) return;
      currentEvidence = result;
    } catch (err) {
      if (revision !== evidenceRevision || currentSessionId !== sessionId) return;
      currentEvidence = {claims: [], notice: err.message};
    }
    renderEvidencePanel();
  }

  window.addEventListener('focus', () => {
    if (currentSessionId && currentEvidence?.research_id) {
      refreshEvidence(currentEvidence.research_id, currentSessionId);
    }
  });

  async function annotateEvidenceClaim(researchId, claimId, label) {
    if (!researchId || !claimId || currentEvidence?.research_id !== researchId) return;
    const sessionId = currentSessionId;
    try {
      const r = await fetch('/api/research/' + encodeURIComponent(researchId) + '/claims/' +
        encodeURIComponent(claimId) + '/label', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ label, note: '' }),
      });
      if (!r.ok) {
        const err = await r.json().catch(() => ({}));
        throw new Error(err.detail || '保存失败，请刷新后重试。');
      }
      if (currentSessionId === sessionId && currentEvidence?.research_id === researchId) {
        await refreshEvidence(researchId, sessionId);
      }
    } catch (err) {
      if (currentEvidence?.research_id !== researchId) return;
      currentEvidence.notice = '标注未保存：' + err.message;
      renderEvidencePanel();
    }
  }

  const evidenceHref = (url) => /^https?:\/\//i.test(url) ? evidenceEscape(url) : '#';

  function renderEvidenceSummary(ev) {
    const box = document.getElementById('evidenceSummary');
    box.replaceChildren();
    box.hidden = !Array.isArray(ev?.claims);
    if (box.hidden) return;
    if (!ev.research_id) {
      box.textContent = ev.notice || '本次研究没有可查看的证据。';
      return;
    }
    const total = ev.claims.length;
    const covered = ev.claims.filter(c => c.evidence?.some(e => e.snippet?.trim())).length;
    const reviewed = new Set((ev.annotations || []).map(a => a.claim_id));
    const pending = ev.claims.filter(c => c.status === 'needs_review' && !reviewed.has(c.claim_id)).length;
    const coverage = total ? (covered / total * 100).toFixed(1).replace(/\.0$/, '') + '%' : '—';
    const link = document.createElement('a');
    link.className = 'evidence-primary';
    link.href = '/evidence/' + encodeURIComponent(ev.research_id);
    link.target = '_blank';
    link.rel = 'noopener';
    link.textContent = '查看本次研究证据';
    box.append(link);
    const metrics = document.createElement('div');
    metrics.className = 'review-metrics';
    for (const [title, value] of [
      ['来源', ev.source_count ?? ev.sources?.length ?? 0],
      ['待复核', pending],
      ['证据覆盖率', coverage],
    ]) {
      const metric = document.createElement('span');
      const number = document.createElement('b');
      number.textContent = value;
      metric.append(title, number);
      metrics.append(metric);
    }
    const note = document.createElement('div');
    note.className = 'review-caption';
    note.textContent = (ev.can_annotate === false ? '只读预览 · ' : '') +
      (total ? '已提取 ' + total + ' 条论断，其中 ' + covered + ' 条可查看原文。覆盖率仅表示有原文片段，仍需核对内容。'
             : '本次未提取到论断，暂不计算覆盖率。');
    box.append(metrics, note);
  }

  const renderEvidencePanel = () => {
    renderEvidenceSummary(currentEvidence);
    const panel = document.getElementById('evidencePanel');
    if (!panel) return;
    const ev = currentEvidence;
    if (!ev || !Array.isArray(ev.claims)) {
      panel.style.display = 'none';
      panel.innerHTML = '';
      return;
    }
    const latest = {};
    (ev.annotations || []).forEach((a) => { latest[a.claim_id] = a; });
    const researchId = ev.research_id || '';
    let html = '<h3>论断证据校验' +
      '<span class="evidence-count">' + ev.claims.length + ' 条论断 / ' + (ev.source_count || 0) + ' 个来源</span>' +
      '<span class="evidence-note">逐句匹配来源，提示数字、日期和否定差异。人工标注保存在服务端。</span>' +
      (researchId ? '<a class="evidence-open" href="/evidence/' + encodeURIComponent(researchId) +
        '" target="_blank" rel="noopener">在新页面打开完整证据</a>' : '') +
      '</h3>';
    if (ev.notice) html += '<p role="status">' + evidenceEscape(ev.notice) + '</p>';
    if (!ev.claims.length && !ev.notice) {
      html += '<div class="evidence-note">本次没有可校验的论断或来源。</div>';
    } else {
      html += ev.claims.map((c) => {
        const evItems = (c.evidence && c.evidence.length)
          ? c.evidence.map((e) => '<details><summary>' + evidenceEscape(e.title || e.url) + '</summary>' +
              '<div class="evidence-note"><a href="' + evidenceHref(e.url) + '" target="_blank" rel="noopener noreferrer">' +
              evidenceEscape(e.url) + '</a></div><pre>' + evidenceEscape(e.snippet || '该来源没有保存原文，请打开链接核对。') + '</pre></details>').join('')
          : '<div class="evidence-note">未找到支持来源</div>';
        const a = latest[c.claim_id];
        const manual = a ? '<span class="evidence-manual">' + (evidenceManualLabel[a.label] || evidenceEscape(a.label)) + '</span>' : '';
        const buttons = !researchId || !c.claim_id || ev.can_annotate === false ? '' : ['support', 'contradict', 'irrelevant'].map((l) =>
          '<button type="button" data-claim-id="' + evidenceEscape(c.claim_id) + '" data-label="' + l + '">' +
          ({ support: '标为支持', contradict: '标为矛盾', irrelevant: '标为无关' }[l]) + '</button>').join('');
        return '<div class="evidence-claim status-' + evidenceEscape(c.status) + '">' +
          '<span class="evidence-tag">' + evidenceEscape(evidenceStatusLabel[c.status] || c.status) + '</span>' +
          evidenceEscape(c.claim) + manual +
          (c.review_reason ? '<div class="evidence-note">' + evidenceEscape(c.review_reason) + '</div>' : '') +
          '<details><summary>证据片段 / 来源</summary>' + evItems + '</details>' +
          '<div class="evidence-actions">' + buttons + '</div>' +
          '</div>';
      }).join('');
    }
    if (Array.isArray(ev.sources) && ev.sources.length) {
      html += '<details class="evidence-sources"><summary>查看本次来源（' + ev.sources.length + '）</summary>' +
        ev.sources.map((src) => '<div><span class="' + (src.status === 'ok' ? 'evidence-src-ok' : 'evidence-src-failed') +
          '">[' + evidenceEscape(src.status) + ']</span> <a href="' + evidenceHref(src.url) +
          '" target="_blank" rel="noopener noreferrer">' + evidenceEscape(src.title || src.url) + '</a></div>').join('') +
        '</details>';
    }
    panel.innerHTML = html;
    panel.style.display = 'block';
    panel.querySelectorAll('button[data-claim-id]').forEach((btn) => {
      btn.addEventListener('click', () => {
        annotateEvidenceClaim(researchId, btn.dataset.claimId, btn.dataset.label);
      });
    });
  };

  const updateDownloadLink = (data) => {
    if (!data.output) {
      console.error('No output data received');
      return;
    }

    const { pdf, docx, md, json } = data.output;
    console.log('Received paths:', { pdf, docx, md, json });

    // Store these links for history
    const currentLinks = { pdf, docx, md, json };

    // Helper function to safely update link
    const updateLink = (id, path) => {
      const element = document.getElementById(id);
      if (element && path) {
        console.log(`Setting ${id} href to:`, path);
        element.setAttribute('href', path);
        element.classList.remove('disabled');
      } else {
        console.warn(`Either element ${id} not found or path not provided`);
      }
    };

    // Update links in sticky download bar
    updateLink('downloadLink', pdf);
    updateLink('downloadLinkWord', docx);
    updateLink('downloadLinkMd', md);
    updateLink('downloadLinkJson', json);

    // Update duplicate buttons above the report
    updateLink('downloadLinkTop', pdf);
    updateLink('downloadLinkWordTop', docx);
    updateLink('downloadLinkMdTop', md);
    updateLink('downloadLinkJsonTop', json);

    // 某一格式明确生成失败（空字符串）时，把对应按钮藏起来，
    // 而不是留一个永远灰着、点了没反应的按钮。
    const hideBtn = (id) => {
      const el = document.getElementById(id);
      if (el) el.style.display = 'none';
    };
    if (pdf === '') { hideBtn('downloadLink'); hideBtn('downloadLinkTop'); }
    if (docx === '') { hideBtn('downloadLinkWord'); hideBtn('downloadLinkWordTop'); }
    if (md === '') { hideBtn('downloadLinkMd'); hideBtn('downloadLinkMdTop'); }
    if (json === '') { hideBtn('downloadLinkJson'); hideBtn('downloadLinkJsonTop'); }

    // Make sure download buttons are visible when download links are ready
    showDownloadPanels();

    // Return links for history saving
    return currentLinks;
  }

  const copyToClipboard = () => {
    const textarea = document.createElement('textarea')
    textarea.id = 'temp_element'
    textarea.style.height = 0
    document.body.appendChild(textarea)
    textarea.value = document.getElementById('reportContainer').innerText
    const selector = document.querySelector('#temp_element')
    selector.select()
    document.execCommand('copy')
    document.body.removeChild(textarea)

    // Show a temporary success message with icon change and toast notification
    const copyBtn = document.getElementById('copyToClipboard');
    const copyBtnTop = document.getElementById('copyToClipboardTop');

    // Function to reset the icon for both buttons
    const resetIcons = () => {
      if (copyBtn) {
        copyBtn.innerHTML = '<i class="fas fa-copy"></i> Copy';
      }
      if (copyBtnTop) {
        copyBtnTop.innerHTML = '<i class="fas fa-copy"></i>';
      }
    };

    // Change to green check mark
    if (copyBtn) {
      copyBtn.innerHTML = '<i class="fas fa-check" style="color: green;"></i> Copied!';
    }
    if (copyBtnTop) {
      copyBtnTop.innerHTML = '<i class="fas fa-check" style="color: green;"></i>';
    }

    // Show toast notification
    showToast('已复制到剪贴板');

    // Reset the button after 3 seconds
    setTimeout(resetIcons, 3000);
  }

  const updateState = (state) => {
    // 同一个状态重复进入直接返回（只有 finished 会重复到达）
    if (state === 'finished' && lastUiState === 'finished') {
      return;
    }
    lastUiState = state;

    var status = ''
    switch (state) {
      case 'in_progress':
        status = '研究进行中……'
        setReportActionsStatus('disabled')
        isResearchActive = true;
        // Make the research icon spin
        updateResearchIcon(true);
        // Hide chat container during research
        chatContainer = document.getElementById('chatContainer');
        if (chatContainer) {
          chatContainer.style.display = 'none';
        }
        // Hide the copy button in the header
        const copyBtnTop = document.getElementById('copyToClipboardTop');
        if (copyBtnTop) {
          copyBtnTop.style.display = 'none';
        }
        // Hide the JSON button container
        const jsonContainer = document.getElementById('jsonButtonContainer');
        if (jsonContainer) {
          jsonContainer.style.display = 'none';
        }
        break
      case 'finished':
        status = '研究已完成！'
        setReportActionsStatus('enabled')
        isResearchActive = false;
        // Stop the research icon spinning
        updateResearchIcon(false);

        // Show download panels and hide feature panels when research is finished
        showDownloadPanels();

        // Enable the copy button
        const copyButton = document.getElementById('copyToClipboard');
        if (copyButton) {
          copyButton.classList.remove('disabled');
        }

        // Show copy button in the header
        const topCopyButton = document.getElementById('copyToClipboardTop');
        if (topCopyButton) {
          topCopyButton.style.display = 'inline-block';
          topCopyButton.addEventListener('click', copyToClipboard);
        }

        // Show JSON button container
        const jsonButtonContainer = document.getElementById('jsonButtonContainer');
        if (jsonButtonContainer) {
          jsonButtonContainer.style.display = 'block';
        }

        // Show chat container when research is finished
        chatContainer = document.getElementById('chatContainer');
        if (chatContainer) {
          chatContainer.style.display = 'block';
          // Initialize chat if not already initialized
          initChat();
        }
        break
      case 'error':
        status = '研究失败'
        setReportActionsStatus('disabled')
        isResearchActive = false;
        // Stop the research icon spinning
        updateResearchIcon(false);
        break
      case 'initial':
        status = ''
        setReportActionsStatus('hidden')
        isResearchActive = false;
        // Make sure the research icon is not spinning initially
        updateResearchIcon(false);
        // Hide the copy button in the header
        const initialCopyBtnTop = document.getElementById('copyToClipboardTop');
        if (initialCopyBtnTop) {
          initialCopyBtnTop.style.display = 'none';
        }
        // Hide the JSON button container
        const initialJsonContainer = document.getElementById('jsonButtonContainer');
        if (initialJsonContainer) {
          initialJsonContainer.style.display = 'none';
        }
        break
      default:
        setReportActionsStatus('disabled')
    }
    document.getElementById('status').innerHTML = status
    if (document.getElementById('status').innerHTML == '') {
      document.getElementById('status').style.display = 'none'
    } else {
      document.getElementById('status').style.display = 'block'
    }
  }

  /**
   * Shows or hides the download and copy buttons
   * @param {str} status Kind of hacky. Takes "enabled", "disabled", or "hidden". "Hidden is same as disabled but also hides the div"
   */
  const setReportActionsStatus = (status) => {
    const reportActions = document.getElementById('reportActions')
    // Disable everything in reportActions until research is finished

    if (status == 'enabled') {
      reportActions.querySelectorAll('a').forEach((link) => {
        link.classList.remove('disabled')
        link.removeAttribute('onclick')
      })
      reportActions.style.display = 'block'
    } else {
      reportActions.querySelectorAll('a').forEach((link) => {
        link.classList.add('disabled')
        link.setAttribute('onclick', 'return false;')
      })
      if (status == 'hidden') {
        reportActions.style.display = 'none'
      }
    }
  }

  const tagsInput = document.getElementById('tags-input');
  const input = document.getElementById('custom_source');

  const tags = [];

  const addTag = (url) => {
    if (tags.includes(url)) return;
    tags.push(url);

    const tagElement = document.createElement('span');
    tagElement.className = 'tag';
    tagElement.textContent = url;

    const removeButton = document.createElement('span');
    removeButton.className = 'remove-tag';
    removeButton.textContent = 'x';
    removeButton.onclick = function () {
      tagsInput.removeChild(tagElement);
      tags.splice(tags.indexOf(url), 1);
    };

    tagElement.appendChild(removeButton);
    tagsInput.insertBefore(tagElement, input);
  }

  const displaySelectedImages = (data) => {
    const imageContainer = document.getElementById('selectedImagesContainer')
    //imageContainer.innerHTML = '<h3>Selected Images</h3>'
    const images = JSON.parse(data.output)
    console.log("Received images:", images);  // Debug log
    if (images && images.length > 0) {
      images.forEach(imageUrl => {
        const imgElement = document.createElement('img')
        imgElement.src = imageUrl
        imgElement.alt = 'Research Image'
        imgElement.style.maxWidth = '200px'
        imgElement.style.margin = '5px'
        imgElement.style.cursor = 'pointer'
        imgElement.onclick = () => showImageDialog(imageUrl)
        imageContainer.appendChild(imgElement)
      })
      imageContainer.style.display = 'block'
    } else {
      imageContainer.innerHTML += '<p>No images found for this research.</p>'
    }
  }

  const showImageDialog = (imageUrl) => {
    let dialog = document.querySelector('.image-dialog');
    if (!dialog) {
        dialog = document.createElement('div');
        dialog.className = 'image-dialog';

        const img = document.createElement('img');
        img.alt = '研究配图（原图）';

        const closeBtn = document.createElement('button');
        closeBtn.textContent = '关闭';
        closeBtn.className = 'close-btn'; // Added class for styling

        dialog.appendChild(img);
        dialog.appendChild(closeBtn);
        document.body.appendChild(dialog);

        closeBtn.onclick = () => {
            dialog.classList.remove('visible');
        };
        // Close on clicking backdrop
        dialog.addEventListener('click', (e) => {
            if (e.target === dialog) {
                dialog.classList.remove('visible');
            }
        });
    }

    const imgElement = dialog.querySelector('img');
    imgElement.src = imageUrl;
    dialog.classList.add('visible');

    // Close with Escape key
    const escapeKeyListener = (e) => {
        if (e.key === 'Escape') {
            dialog.classList.remove('visible');
            document.removeEventListener('keydown', escapeKeyListener);
        }
    };
    document.addEventListener('keydown', escapeKeyListener);
}

  // Function to show download bar and enable buttons
  const showDownloadPanels = () => {
    // Show the bar by adding the visible class
    const stickyDownloadsBar = document.getElementById('stickyDownloadsBar');
    if (stickyDownloadsBar) {
      stickyDownloadsBar.classList.add('visible');
    }

    // 只显示下载条，**不要**无条件解锁按钮。
    // 原来这里把所有按钮的 disabled 类都去掉了：此时路径还没到、href 还是 "#"，
    // 用户一点就变成"把当前页面下载成 .htm"。只解锁真正拿到链接的按钮。
    const downloadButtons = document.querySelectorAll('.download-option-btn, .report-action-btn');
    downloadButtons.forEach(button => {
      const href = button.getAttribute('href');
      if (href && href !== '#') {
        button.classList.remove('disabled');
      }
    });

    // Make top buttons report-actions section visible
    const reportActions = document.querySelector('.report-actions');
    if (reportActions) {
      reportActions.style.display = 'flex';
    }
  }

  // --- Storage Helpers (Cookies or LocalStorage) ---
  function setCookie(name, value, days) {
    // Maximum cookie size is around 4KB (4096 bytes)
    const MAX_COOKIE_SIZE = 4000;

    // If cookies are disabled, use localStorage instead
    if (!cookiesEnabled) {
      try {
        localStorage.setItem(name, value);
        console.debug(`Data saved to localStorage: ${name}`);
        return true;
      } catch (e) {
        console.error("Error saving to localStorage:", e);
        return false;
      }
    }

    let expires = '';
    if (days) {
      const date = new Date();
      date.setTime(date.getTime() + (days * 24 * 60 * 60 * 1000));
      expires = '; expires=' + date.toUTCString();
    }

    // Encode the value
    const encodedValue = encodeURIComponent(value);

    // Calculate cookie size
    const cookieSize = (name + '=' + encodedValue + expires + '; path=/').length;
    console.debug(`Setting cookie: ${name}, size: ${cookieSize} bytes`);

    // If cookie is too large, display warning and truncate history
    if (cookieSize > MAX_COOKIE_SIZE) {
      console.warn(`Cookie size (${cookieSize} bytes) exceeds the ${MAX_COOKIE_SIZE} bytes limit!`);
      showToast('警告：历史记录超出 Cookie 容量，将移除最早的记录');

      if (name === 'conversationHistory') {
        try {
          // Parse, reduce entries, and try again
          const historyData = JSON.parse(value);
          if (Array.isArray(historyData) && historyData.length > 1) {
            // Remove the last entry and try again recursively
            const reducedHistory = historyData.slice(0, -1);
            console.debug(`Reducing history from ${historyData.length} to ${reducedHistory.length} entries`);
            setCookie(name, JSON.stringify(reducedHistory), days);
            return; // Exit after recursive call
          }
        } catch (e) {
          console.error('Could not parse history to reduce size:', e);
        }
      }

      return false; // Indicate failure
    }

    // Set the cookie
    document.cookie = name + '=' + encodedValue + expires + '; path=/';
    console.debug(`Cookie set: ${name}`);
    return true; // Indicate success
  }

  function getCookie(name) {
    console.debug(`Getting data: ${name}`);

    // If cookies are disabled, use localStorage instead
    if (!cookiesEnabled) {
      try {
        const value = localStorage.getItem(name);
        if (value) {
          console.debug(`Data found in localStorage: ${name}, length: ${value.length} chars`);
          return value;
        }
        console.debug(`Data not found in localStorage: ${name}`);
        return null;
      } catch (e) {
        console.error("Error retrieving from localStorage:", e);
        return null;
      }
    }

    const nameEQ = name + '=';
    const ca = document.cookie.split(';');
    for (let i = 0; i < ca.length; i++) {
      let c = ca[i];
      while (c.charAt(0) == ' ') c = c.substring(1, c.length);
      if (c.indexOf(nameEQ) == 0) {
        const value = decodeURIComponent(c.substring(nameEQ.length, c.length));
        console.debug(`Found cookie: ${name}, length: ${value.length} chars`);
        return value;
      }
    }
    console.debug(`Cookie not found: ${name}`);
    return null;
  }

  function deleteCookie(name) {
    console.debug(`Deleting storage: ${name}`);

    // If cookies are disabled, use localStorage instead
    if (!cookiesEnabled) {
      try {
        localStorage.removeItem(name);
        return;
      } catch (e) {
        console.error("Error removing from localStorage:", e);
        return;
      }
    }

    document.cookie = name + '=; expires=Thu, 01 Jan 1970 00:00:00 UTC; path=/;';
  }
  // --- End Storage Helpers ---

  // Debug Helper - check cookie status
  const checkCookieStatus = () => {
    if (!cookiesEnabled) {
      const storageData = localStorage.getItem('conversationHistory');
      if (storageData) {
        const byteSize = new Blob([storageData]).size;
        const kilobyteSize = (byteSize / 1024).toFixed(2);

        try {
          const parsed = JSON.parse(storageData);
          const entryCount = Array.isArray(parsed) ? parsed.length : 0;

          showToast(`当前使用 localStorage：${kilobyteSize}KB，共 ${entryCount} 条`);
          console.debug(`LocalStorage size: ${byteSize} bytes, ${kilobyteSize}KB`);
          console.debug(`LocalStorage entries: ${entryCount}`);
        } catch (e) {
          showToast(`localStorage 数据无效：${kilobyteSize}KB`);
          console.error('LocalStorage parse error:', e);
        }
      } else {
        showToast('localStorage 中没有研究历史');
      }
      return;
    }

    const allCookies = document.cookie;
    console.debug('All cookies:', allCookies);

    const conversationCookie = getCookie('conversationHistory');
    if (conversationCookie) {
      const byteSize = new Blob([conversationCookie]).size;
      const kilobyteSize = (byteSize / 1024).toFixed(2);

      try {
        const parsed = JSON.parse(conversationCookie);
        const entryCount = Array.isArray(parsed) ? parsed.length : 0;

        showToast(`找到 Cookie：${kilobyteSize}KB，共 ${entryCount} 条记录`);
        console.debug(`Cookie size: ${byteSize} bytes, ${kilobyteSize}KB`);
        console.debug(`Cookie entries: ${entryCount}`);
      } catch (e) {
        showToast(`Cookie 存在但数据无效：${kilobyteSize}KB`);
        console.error('Cookie parse error:', e);
      }
    } else {
      showToast('没有找到研究历史的 Cookie');
    }
  }

  // Export history to a downloadable JSON file
  const exportHistory = () => {
    try {
      if (!conversationHistory || conversationHistory.length === 0) {
        showToast('没有可导出的研究历史');
        return;
      }

      // Create a formatted JSON string with pretty-printing
      const historyJson = JSON.stringify(conversationHistory, null, 2);

      // Create a Blob containing the data
      const blob = new Blob([historyJson], { type: 'application/json' });

      // Create an object URL for the blob
      const url = URL.createObjectURL(blob);

      // Create a temporary link element
      const link = document.createElement('a');
      link.href = url;

      // Set download attribute with filename
      const timestamp = new Date().toISOString().replace(/[:.]/g, '-');
      link.download = `research-history-${timestamp}.json`;

      // Append to the document
      document.body.appendChild(link);

      // Programmatically click the link to trigger the download
      link.click();

      // Clean up
      document.body.removeChild(link);
      URL.revokeObjectURL(url);

      showToast('研究历史已导出为 JSON 文件');
      console.debug('History exported, entries:', conversationHistory.length);
    } catch (error) {
      console.error('Error exporting history:', error);
      showToast('导出研究历史失败');
    }
  }

  // Trigger the file input for importing history
  const triggerImportHistory = () => {
    const fileInput = document.getElementById('historyFileInput');
    if (fileInput) {
      fileInput.click();
    } else {
      showToast('当前环境不支持导入功能');
    }
  }

  // Handle the file import for history
  const handleFileImport = (event) => {
    const file = event.target.files[0];
    if (!file) {
      return;
    }

    const reader = new FileReader();

    reader.onload = (e) => {
      try {
        const content = e.target.result;
        const importedData = JSON.parse(content);

        // Validate the imported data
        if (!Array.isArray(importedData)) {
          throw new Error('Imported data is not an array');
        }

        // Check if each entry has the required fields
        const validEntries = importedData.filter(entry => {
          return entry &&
            typeof entry === 'object' &&
            (entry.prompt || entry.task) && // Allow both prompt and legacy task field
            (entry.links || entry.downloadLinks); // Allow both links and legacy downloadLinks
        });

        if (validEntries.length === 0) {
          showToast('导入的文件里没有有效的研究记录');
          return;
        }

        // Map the entries to the current structure if needed
        const mappedEntries = validEntries.map(entry => {
          return {
            prompt: entry.prompt || entry.task || '',
            links: entry.links || entry.downloadLinks || {},
            timestamp: entry.timestamp || new Date().toISOString()
          };
        });

        // Confirm before overwriting existing history
        if (conversationHistory && conversationHistory.length > 0) {
          if (confirm(`当前已有 ${conversationHistory.length} 条研究记录，请选择：
- 点「确定」：把导入的记录与现有记录合并
- 点「取消」：用导入的数据替换全部现有记录`)) {
            // Merge with existing history
            conversationHistory = [...mappedEntries, ...conversationHistory];
          } else {
            // Replace existing history
            conversationHistory = mappedEntries;
          }
        } else {
          // No existing history, just set the imported data
          conversationHistory = mappedEntries;
        }

        // Save the new history and update the UI
        saveConversationHistory();
        renderHistoryEntries();

        showToast(`成功导入 ${validEntries.length} 条研究记录`);
        console.debug('Research history imported, valid entries:', validEntries.length);

      } catch (error) {
        console.error('Error importing history:', error);
        showToast('导入失败：文件格式不正确');
      }

      // Reset the file input so the same file can be selected again
      event.target.value = '';
    };

    reader.onerror = () => {
      console.error('Error reading file');
      showToast('读取文件失败');
      event.target.value = '';
    };

    reader.readAsText(file);
  }

  // Initialize chat functionality
  const initChat = () => {
    const chatInput = document.getElementById('chatInput');
    const sendChatBtn = document.getElementById('sendChatBtn');
    const voiceInputBtn = document.getElementById('voiceInputBtn');

    if (!chatInput || !sendChatBtn) return;

    // Clear previous messages
    const chatMessages = document.getElementById('chatMessages');
    if (chatMessages) {
      chatMessages.innerHTML = '';
    }

    // Add event listeners for chat input
    chatInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter' && !e.shiftKey) {
        e.preventDefault();
        sendChatMessage();
      }
    });

    sendChatBtn.addEventListener('click', sendChatMessage);

    // Initialize speech recognition if supported
    if (voiceInputBtn) {
      initSpeechRecognition(voiceInputBtn, chatInput);
    }

    // Auto-resize textarea as content grows
    chatInput.addEventListener('input', () => {
      chatInput.style.height = 'auto';
      chatInput.style.height = (chatInput.scrollHeight) + 'px';
    });

    // Add welcome message
    addChatMessage('我可以回答关于这份报告的问题，你想了解什么？', false);
  }

  // Initialize speech recognition
  const initSpeechRecognition = (button, inputElement) => {
    // Check if browser supports speech recognition
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;

    if (!SpeechRecognition) {
      console.warn('Speech recognition not supported in this browser');
      button.style.display = 'none';
      return;
    }

    const recognition = new SpeechRecognition();

    // Configure speech recognition
    recognition.continuous = false;
    recognition.lang = 'en-US';
    recognition.interimResults = true;
    recognition.maxAlternatives = 1;

    let isListening = false;
    let finalTranscript = '';

    // Add event listeners for speech recognition
    recognition.onstart = () => {
      isListening = true;
      finalTranscript = '';
      button.classList.add('listening');
      button.innerHTML = '<i class="fas fa-microphone-slash"></i>';
      button.title = '停止聆听';

      // Show visual feedback
      showToast('正在聆听……', 1000);
    };

    recognition.onresult = (event) => {
      let interimTranscript = '';

      // Loop through the results
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const transcript = event.results[i][0].transcript;

        if (event.results[i].isFinal) {
          finalTranscript += transcript;
        } else {
          interimTranscript += transcript;
        }
      }

      // Update the input element with the transcription
      inputElement.value = finalTranscript + interimTranscript;

      // Trigger input event to resize textarea
      const inputEvent = new Event('input', { bubbles: true });
      inputElement.dispatchEvent(inputEvent);
    };

    recognition.onerror = (event) => {
      console.error('Speech recognition error', event.error);
      resetRecognition();

      if (event.error === 'not-allowed') {
        showToast('麦克风权限被拒绝，请在浏览器设置中允许访问麦克风', 3000);
      } else {
        showToast('语音识别出错：' + event.error, 3000);
      }
    };

    recognition.onend = () => {
      resetRecognition();
    };

    // Reset the recognition state
    const resetRecognition = () => {
      isListening = false;
      button.classList.remove('listening');
      button.innerHTML = '<i class="fas fa-microphone"></i>';
      button.title = '语音输入';
    };

    // Toggle speech recognition on button click
    button.addEventListener('click', () => {
      if (isListening) {
        recognition.stop();
      } else {
        recognition.start();
      }
    });
  };

  // Create a new function to handle WebSocket reconnection
  const reconnectWebSocket = (message = null) => {
    // Don't attempt too many reconnections
    if (reconnectAttempts >= maxReconnectAttempts) {
      console.error(`Failed to reconnect after ${maxReconnectAttempts} attempts`);
      addChatMessage(`重连 ${maxReconnectAttempts} 次仍失败，请刷新页面`, false);
      return false;
    }

    reconnectAttempts++;

    // 把待发的消息暂存起来，由 onopen 统一补发一次。
    //
    // 原来这里是"每次重连各起一个 setInterval 轮询，socket 一开就 send"。
    // 问题是重连可能被触发多次（onclose + 用户点发送），于是有 N 个轮询
    // 同时等待；socket 一恢复，N 个定时器各发一遍同一条提问，
    // 用户看到的就是"同一个问题出现 5 次、同一个回答出现 5 次"。
    if (message) {
      pendingChatPayload = message;
    }

    // Calculate backoff time (exponential backoff)
    const backoff = reconnectInterval * Math.pow(1.5, reconnectAttempts - 1);
    console.log(`Attempting to reconnect (${reconnectAttempts}/${maxReconnectAttempts}) in ${backoff}ms...`);

    // 只在第一次重连时提示用户，避免聊天区被 5 条通知刷屏
    if (reconnectAttempts === 1) {
      addChatMessage('连接已断开，正在重连……', false);
    }

    // Try to reconnect after delay
    setTimeout(() => {
      try {
        // Setup new WebSocket connection
        dispose_socket = listenToSockEvents();
        return true;
      } catch (e) {
        console.error("Error during reconnection:", e);
        return false;
      }
    }, backoff);

    return true;
  };

  // Send a chat message
  const sendChatMessage = () => {
    const chatInput = document.getElementById('chatInput');
    if (!chatInput || !chatInput.value.trim()) return;

    const message = chatInput.value.trim();

    // Add user message to chat
    addChatMessage(message, true);
    // 用户提问也记进当前会话
    appendSessionMessage('user', message);

    // Clear input
    chatInput.value = '';
    chatInput.style.height = 'auto';

    // Add loading indicator
    const loadingId = addLoadingIndicator();

    // Prepare the message to send
    // 带上当前会话的正文与历史：
    //   report   —— 后端据此限定回答范围（原来只发 message，模型只能瞎猜/联网）
    //   messages —— 多轮上下文，切回旧会话也能接着问，不用重复前面的内容
    const activeSession = chatSessions.find((s) => s.id === currentSessionId);
    const historyMessages = ((activeSession && activeSession.messages) || [])
      .map((m) => ({ role: m.role, content: m.content }));

    const messageToSend = `chat ${JSON.stringify({
      message: message,
      report: lastReportMarkdown || '',
      messages: historyMessages.length ? historyMessages : undefined,
    })}`;

    // Send message through WebSocket
    if (socket && socket.readyState === WebSocket.OPEN) {
      socket.send(messageToSend);
    } else {
      // If socket is closed, try to reconnect
      removeLoadingIndicator(loadingId);

      // Reset reconnect attempts if this is a new chat session
      if (reconnectAttempts >= maxReconnectAttempts) {
        reconnectAttempts = 0;
      }

      // Attempt to reconnect and queue the message to be sent after reconnection
      if (!reconnectWebSocket(messageToSend)) {
        // If reconnection fails or max attempts reached
        addChatMessage('无法发送消息：连接不可用', false);
      }
    }
  }

  // Add a chat message to the UI
  const addChatMessage = (message, isUser = false) => {
    const chatMessages = document.getElementById('chatMessages');
    if (!chatMessages) return;

    const messageEl = document.createElement('div');
    messageEl.className = `chat-message ${isUser ? 'user-message' : 'ai-message'}`;

    // Process message for AI responses (convert markdown to HTML for AI messages)
    let processedMessage = message;
    if (!isUser) {
      // Use showdown for markdown conversion
      const converter = new showdown.Converter({
        ghCodeBlocks: true,
        tables: true,
        tasklists: true,
        openLinksInNewWindow: true
      });
      processedMessage = converter.makeHtml(message);
    }

    // Set message content
    messageEl.innerHTML = isUser ? escapeHtml(processedMessage) : processedMessage;

    // Add timestamp
    const timestampEl = document.createElement('div');
    timestampEl.className = 'chat-timestamp';
    const now = new Date();
    timestampEl.textContent = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    messageEl.appendChild(timestampEl);

    // Add to chat container
    chatMessages.appendChild(messageEl);

    // Scroll to bottom
    chatMessages.scrollTop = chatMessages.scrollHeight;
  }

  // 逐字渲染 AI 回复（模拟流式输出）。
  //
  // 为什么不在后端做真流式：后端的 chat 走 process_chat_completion 的工具调用
  // 链路，改成真流式要重写那部分（会动到已经稳定工作的代码）。这里在渲染层
  // 做渐进显示，视觉一致、零风险：先按纯文本逐字出，结束后替换成渲染好的 HTML。
  const addChatMessageTyping = (message) => {
    const chatMessages = document.getElementById('chatMessages');
    if (!chatMessages) return;

    const messageEl = document.createElement('div');
    messageEl.className = 'chat-message ai-message';

    const bodyEl = document.createElement('div');
    messageEl.appendChild(bodyEl);

    const timestampEl = document.createElement('div');
    timestampEl.className = 'chat-timestamp';
    timestampEl.textContent = new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    messageEl.appendChild(timestampEl);

    chatMessages.appendChild(messageEl);

    const converter = new showdown.Converter({
      ghCodeBlocks: true,
      tables: true,
      tasklists: true,
      openLinksInNewWindow: true,
    });
    const fullHtml = converter.makeHtml(message);

    const cursor = document.createElement('span');
    cursor.textContent = '▌';
    cursor.style.opacity = '0.65';

    // 约 2 秒播完：按消息长度动态算每帧字符数
    const step = Math.max(1, Math.ceil(message.length / 120));
    let index = 0;

    const tick = () => {
      index = Math.min(message.length, index + step);
      bodyEl.textContent = message.slice(0, index);
      bodyEl.appendChild(cursor);
      chatMessages.scrollTop = chatMessages.scrollHeight;

      if (index < message.length) {
        setTimeout(tick, 16);
      } else {
        cursor.remove();
        bodyEl.innerHTML = fullHtml;
        chatMessages.scrollTop = chatMessages.scrollHeight;
      }
    };
    tick();
  };

  // Add a loading indicator
  const addLoadingIndicator = () => {
    const chatMessages = document.getElementById('chatMessages');
    if (!chatMessages) return null;

    const loadingId = 'loading-' + Date.now();
    const loadingEl = document.createElement('div');
    loadingEl.className = 'chat-message ai-message chat-loading';
    loadingEl.id = loadingId;

    // Create the dots
    for (let i = 0; i < 3; i++) {
      const dot = document.createElement('div');
      dot.className = 'chat-dot';
      loadingEl.appendChild(dot);
    }

    chatMessages.appendChild(loadingEl);
    chatMessages.scrollTop = chatMessages.scrollHeight;

    return loadingId;
  }

  // Remove loading indicator
  const removeLoadingIndicator = (loadingId) => {
    if (!loadingId) return;

    const loadingEl = document.getElementById(loadingId);
    if (loadingEl) {
      loadingEl.remove();
    }
  }

  // Escape HTML to prevent XSS in user messages
  const escapeHtml = (text) => {
    const div = document.createElement('div');
    div.textContent = text;
    return div.innerHTML;
  }

  // Initialize expand buttons
  const initExpandButtons = () => {
    // Report container expand button
    const expandReportBtn = document.getElementById('expandReportBtn');
    if (expandReportBtn) {
      expandReportBtn.addEventListener('click', () => {
        const reportContainer = document.querySelector('.report-container');
        toggleExpand(reportContainer);
      });
    }

    // Chat container expand button
    const expandChatBtn = document.getElementById('expandChatBtn');
    if (expandChatBtn) {
      expandChatBtn.addEventListener('click', () => {
        const chatContainer = document.getElementById('chatContainer');
        toggleExpand(chatContainer);
      });
    }

    // Output container expand button
    const expandOutputBtn = document.getElementById('expandOutputBtn');
    if (expandOutputBtn) {
      expandOutputBtn.addEventListener('click', () => {
        const outputContainer = document.querySelector('.research-output-container');
        toggleExpand(outputContainer);
      });
    }

    // Close expanded view when ESC key is pressed
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        const expandedElements = document.querySelectorAll('.expanded-view');
        expandedElements.forEach(el => {
          // Reset the button icon
          const button = el.querySelector('.expand-button i');
          if (button) {
            button.classList.remove('fa-compress-alt');
            button.classList.add('fa-expand-alt');
          }

          // Reset content container styles
          const contentContainers = el.querySelectorAll('#reportContainer, #output, #chatMessages');
          contentContainers.forEach(container => {
            if (container) {
              container.style.maxHeight = '';
            }
          });

          // Remove expanded-view class
          el.classList.remove('expanded-view');
        });
      }
    });
  }

  // Toggle expand mode for an element
  const toggleExpand = (element) => {
    if (!element) return;

    // Toggle expanded-view class
    element.classList.toggle('expanded-view');

    // Change button icon and title based on state
    const buttonIcon = element.querySelector('.expand-button i');
    const button = element.querySelector('.expand-button');

    if (buttonIcon && button) {
      if (element.classList.contains('expanded-view')) {
        buttonIcon.classList.remove('fa-compress-alt');
        buttonIcon.classList.add('fa-compress-alt');
        button.title = '收起'; // Update title to Collapse

        // Find content containers and expand their height
        const contentContainers = element.querySelectorAll('#reportContainer, #output, #chatMessages');
        contentContainers.forEach(container => {
          if (container) {
            // Set expanded heights - no positioning changes
            if (container.id === 'reportContainer') {
              container.style.maxHeight = '800px'; // Fixed expanded height for report
            } else {
              container.style.maxHeight = '600px'; // Fixed expanded height for other content
            }
          }
        });
      } else {
        buttonIcon.classList.remove('fa-compress-alt');
        buttonIcon.classList.add('fa-expand-alt');
        button.title = '展开'; // Update title to Expand

        // Reset heights back to original when collapsed
        const contentContainers = element.querySelectorAll('#reportContainer, #output, #chatMessages');
        contentContainers.forEach(container => {
          if (container) {
            container.style.maxHeight = '';
          }
        });
      }
    }
  }

  // MCP Configuration Management
  
  // Initialize MCP functionality
  const initMCPSection = () => {
    const mcpEnabled = document.getElementById('mcpEnabled');
    const mcpConfigSection = document.getElementById('mcpConfigSection');
    const mcpInfoBtn = document.getElementById('mcpInfoBtn');
    const mcpConfig = document.getElementById('mcpConfig');
    const mcpFormatBtn = document.getElementById('mcpFormatBtn');
    const mcpExampleLink = document.getElementById('mcpExampleLink');

    if (!mcpEnabled || !mcpConfigSection) {
      console.warn('MCP elements not found');
      return;
    }

    // Toggle MCP config section
    mcpEnabled.addEventListener('change', () => {
      if (mcpEnabled.checked) {
        mcpConfigSection.style.display = 'block';
        updateRetrieverForMCP(true);
      } else {
        mcpConfigSection.style.display = 'none';
        updateRetrieverForMCP(false);
      }
    });

    // MCP info modal
    if (mcpInfoBtn) {
      mcpInfoBtn.addEventListener('click', showMCPInfo);
    }

    // JSON validation and formatting
    if (mcpConfig) {
      mcpConfig.addEventListener('input', validateMCPConfig);
      mcpConfig.addEventListener('blur', validateMCPConfig);
    }

    if (mcpFormatBtn) {
      mcpFormatBtn.addEventListener('click', formatMCPConfig);
    }

    if (mcpExampleLink) {
      mcpExampleLink.addEventListener('click', (e) => {
        e.preventDefault();
        showMCPExample();
      });
    }

    // Preset buttons
    const presetButtons = document.querySelectorAll('.preset-btn');
    presetButtons.forEach(btn => {
      btn.addEventListener('click', (e) => {
        const preset = e.currentTarget.dataset.preset;
        addMCPPreset(preset);
      });
    });

    // Create MCP info modal
    createMCPInfoModal();

    // Initial validation
    validateMCPConfig();
  };

  // Validate MCP JSON configuration
  const validateMCPConfig = () => {
    const mcpConfig = document.getElementById('mcpConfig');
    const mcpConfigStatus = document.getElementById('mcpConfigStatus');
    
    if (!mcpConfig || !mcpConfigStatus) return;

    const configText = mcpConfig.value.trim();
    
    if (!configText || configText === '[]') {
      mcpConfig.className = 'form-control mcp-config-textarea';
      mcpConfigStatus.textContent = '配置为空';
      mcpConfigStatus.className = 'mcp-status-text';
      return true;
    }

    try {
      const parsed = JSON.parse(configText);
      
      if (!Array.isArray(parsed)) {
        throw new Error('配置必须是一个 JSON 数组');
      }

      // Validate each server config
      const errors = [];
      parsed.forEach((server, index) => {
        if (!server.name) {
          errors.push(`第 ${index + 1} 个服务器缺少 name`);
        }
        if (!server.command && !server.connection_url) {
          errors.push(`第 ${index + 1} 个服务器缺少 command 或 connection_url`);
        }
      });

      if (errors.length > 0) {
        throw new Error(errors.join('; '));
      }

      mcpConfig.className = 'form-control mcp-config-textarea valid';
      mcpConfigStatus.textContent = `JSON 格式正确 ✓（${parsed.length} 个服务器）`;
      mcpConfigStatus.className = 'mcp-status-text valid';
      return true;

    } catch (error) {
      mcpConfig.className = 'form-control mcp-config-textarea invalid';
      mcpConfigStatus.textContent = `JSON 格式错误：${error.message}`;
      mcpConfigStatus.className = 'mcp-status-text invalid';
      return false;
    }
  };

  // Format MCP JSON configuration
  const formatMCPConfig = () => {
    const mcpConfig = document.getElementById('mcpConfig');
    if (!mcpConfig) return;

    try {
      const parsed = JSON.parse(mcpConfig.value.trim() || '[]');
      mcpConfig.value = JSON.stringify(parsed, null, 2);
      validateMCPConfig();
      showToast('JSON 格式化成功');
    } catch (error) {
      showToast('JSON 无效，无法格式化');
    }
  };

  // Show MCP configuration example
  const showMCPExample = () => {
    const exampleConfig = [
      {
        "name": "github",
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-github"],
        "env": {
          "GITHUB_PERSONAL_ACCESS_TOKEN": "your_github_token_here"
        }
      },
      {
        "name": "filesystem",
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-filesystem", "/path/to/allowed/directory"],
        "env": {}
      }
    ];

    const mcpConfig = document.getElementById('mcpConfig');
    if (mcpConfig) {
      mcpConfig.value = JSON.stringify(exampleConfig, null, 2);
      validateMCPConfig();
      showToast('示例配置已载入');
    }
  };

  // Update retriever configuration for MCP
  const updateRetrieverForMCP = (enableMCP) => {
    if (enableMCP) {
      showToast('已启用 MCP，将参与研究流程');
    } else {
      showToast('已关闭 MCP，仅使用网页搜索');
    }
  };

  // Show MCP information modal
  const showMCPInfo = () => {
    const modal = document.getElementById('mcpInfoModal');
    if (modal) {
      modal.classList.add('visible');
    }
  };

  // Create MCP info modal
  const createMCPInfoModal = () => {
    if (document.getElementById('mcpInfoModal')) return;

    const modal = document.createElement('div');
    modal.id = 'mcpInfoModal';
    modal.className = 'mcp-info-modal';
    
    modal.innerHTML = `
      <div class="mcp-info-content">
        <button class="mcp-info-close" onclick="closeMCPInfo()">
          <i class="fas fa-times"></i>
        </button>
        <h3>Model Context Protocol (MCP)</h3>
        <p>MCP enables GPT Researcher to connect with external tools and data sources through a standardized protocol.</p>
        
        <h4 class="highlight">Benefits:</h4>
        <ul>
          <li><span class="highlight">Access Local Data:</span> Connect to databases, file systems, and APIs</li>
          <li><span class="highlight">Use External Tools:</span> Integrate with web services and third-party tools</li>
          <li><span class="highlight">Extend Capabilities:</span> Add custom functionality through MCP servers</li>
          <li><span class="highlight">Maintain Security:</span> Controlled access with proper authentication</li>
        </ul>

        <h4 class="highlight">Quick Start:</h4>
        <ul>
          <li>Enable MCP using the checkbox above</li>
          <li>Click a preset to add pre-configured servers to the JSON</li>
          <li>Or paste your own MCP configuration as a JSON array</li>
          <li>Start your research - MCP will run with optimal settings</li>
        </ul>

        <h4 class="highlight">Configuration Format:</h4>
        <p>Each MCP server should be a JSON object with these properties:</p>
        <ul>
          <li><span class="highlight">name:</span> Unique identifier (e.g., "github", "filesystem")</li>
          <li><span class="highlight">command:</span> Command to run the server (e.g., "npx", "python")</li>
          <li><span class="highlight">args:</span> Array of arguments (e.g., ["-y", "@modelcontextprotocol/server-github"])</li>
          <li><span class="highlight">env:</span> Object with environment variables (e.g., {"API_KEY": "your_key"})</li>
        </ul>
      </div>
    `;

    document.body.appendChild(modal);

    // Close modal when clicking outside
    modal.addEventListener('click', (e) => {
      if (e.target === modal) {
        modal.classList.remove('visible');
      }
    });

    // Close with Escape key
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && modal.classList.contains('visible')) {
        modal.classList.remove('visible');
      }
    });
  };

  // Close MCP info modal
  window.closeMCPInfo = () => {
    const modal = document.getElementById('mcpInfoModal');
    if (modal) {
      modal.classList.remove('visible');
    }
  };

  // Add MCP preset configurations
  const addMCPPreset = (preset) => {
    const presets = {
      github: {
        "name": "github",
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-github"],
        "env": {
          "GITHUB_PERSONAL_ACCESS_TOKEN": "your_github_token_here"
        }
      },
      tavily: {
        "name": "tavily",
        "command": "npx",
        "args": ["-y", "tavily-mcp@0.1.2"],
        "env": {
          "TAVILY_API_KEY": "your_tavily_api_key_here"
        }
      },
      filesystem: {
        "name": "filesystem",
        "command": "npx",
        "args": ["-y", "@modelcontextprotocol/server-filesystem", "/path/to/allowed/directory"],
        "env": {}
      }
    };

    const config = presets[preset];
    if (!config) return;

    const mcpConfig = document.getElementById('mcpConfig');
    if (!mcpConfig) return;

    try {
      let currentConfig = [];
      const currentText = mcpConfig.value.trim();
      
      if (currentText && currentText !== '[]') {
        currentConfig = JSON.parse(currentText);
      }

      // Check if server already exists
      const existingIndex = currentConfig.findIndex(server => server.name === config.name);
      
      if (existingIndex !== -1) {
        // Replace existing server
        currentConfig[existingIndex] = config;
        showToast(`已更新 ${preset} 的 MCP 服务器配置`);
      } else {
        // Add new server
        currentConfig.push(config);
        showToast(`已添加 ${preset} 的 MCP 服务器配置`);
      }

      mcpConfig.value = JSON.stringify(currentConfig, null, 2);
      validateMCPConfig();

    } catch (error) {
      console.error('Error adding preset:', error);
      showToast('添加预设配置失败');
    }
  };

  // Collect MCP configuration data
  const collectMCPData = () => {
    const mcpEnabled = document.getElementById('mcpEnabled');
    if (!mcpEnabled || !mcpEnabled.checked) {
      return null;
    }

    const mcpConfig = document.getElementById('mcpConfig');
    
    if (!mcpConfig) {
      console.warn('MCP config element not found for data collection');
      return null;
    }

    // Validate configuration before collecting
    if (!validateMCPConfig()) {
      showToast('MCP 配置有误，请先修正再提交');
      return null;
    }

    try {
      const configText = mcpConfig.value.trim();
      const mcpConfigs = configText && configText !== '[]' ? JSON.parse(configText) : [];

      return {
        mcp_enabled: true,
        mcp_strategy: "fast", // Always use "fast" strategy as default
        mcp_configs: mcpConfigs
      };
    } catch (error) {
      console.error('Error collecting MCP data:', error);
      showToast('处理 MCP 配置失败');
      return null;
    }
  };

  return {
    init,
    startResearch,
    addTag,
    copyToClipboard,
    displaySelectedImages,
    showImageDialog,
    checkCookieStatus,
    exportHistory,
    importHistory: triggerImportHistory,  // Add import function to return object
    initChat,
    sendChatMessage,
    addChatMessage
  }
})()

window.addEventListener('DOMContentLoaded', GPTResearcher.init)
