<script lang="ts">
  import { page } from '$app/stores';
  import { onMount } from 'svelte';
  import { streamChat, appsApi, sttApi, type ChatSession } from '$lib/api';
  import { to } from '$lib/route';

  interface Citation { fact_id: string; provenance_id: string | null; text: string; }
  interface Msg { role: 'user' | 'assistant'; content: string; citations?: Citation[]; grounded?: boolean; }

  let appName = $state('');
  let sessions = $state<ChatSession[]>([]);
  let messages = $state<Msg[]>([]);
  let input = $state('');
  let busy = $state(false);
  let error = $state('');
  let sessionId = $state<string | null>(null);
  let messagesEl: HTMLElement | undefined;
  let appId = $derived($page.params.appId ?? '');

  // 历史侧栏：PC 折叠 + 宽度拖拽；移动端滑出。
  let historyCollapsed = $state(false);
  let historyWidth = $state(260);
  let historyOpen = $state(false);

  // 语音输入。
  let recording = $state(false);
  let mediaRecorder: MediaRecorder | null = null;
  let audioChunks: Blob[] = [];

  const hasInput = $derived(input.trim().length > 0);

  $effect(() => {
    messages;
    if (messagesEl) messagesEl.scrollTop = messagesEl.scrollHeight;
  });

  async function loadApp() {
    try {
      appName = (await appsApi.get(appId)).app.name;
    } catch {
      appName = '应用对话';
    }
  }

  async function loadSessions() {
    try {
      sessions = (await appsApi.sessions(appId)).sessions;
      if (sessions.length && !sessionId) {
        await openSession(sessions[0]);
      }
    } catch (err) {
      error = err instanceof Error ? err.message : '加载会话失败';
    }
  }

  async function openSession(session: ChatSession) {
    sessionId = session.id;
    historyOpen = false;
    error = '';
    try {
      const body = await appsApi.messages(session.id);
      messages = body.messages.map((m) => ({
        role: m.role as 'user' | 'assistant',
        content: m.content,
      }));
    } catch (err) {
      error = err instanceof Error ? err.message : '加载消息失败';
    }
  }

  function newSession() {
    sessionId = null;
    messages = [];
    historyOpen = false;
    error = '';
    input = '';
  }

  function formatTime(iso: string): string {
    const d = new Date(iso);
    const now = new Date();
    const sameDay = d.toDateString() === now.toDateString();
    return sameDay
      ? d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })
      : d.toLocaleDateString([], { month: 'numeric', day: 'numeric' });
  }

  async function send() {
    const text = input.trim();
    if (!text || busy) return;
    input = '';
    error = '';
    messages = [...messages, { role: 'user', content: text }];
    busy = true;
    let assistant = '';
    let citations: Citation[] = [];
    messages = [...messages, { role: 'assistant', content: '' }];
    try {
      await streamChat(`/apps/${appId}/chat`, text, (name, data) => {
        if (name === 'session') {
          sessionId = String(data.session_id ?? '');
          loadSessions();
        } else if (name === 'answer_delta') {
          assistant += String(data.text ?? '');
          messages = [...messages.slice(0, -1), { role: 'assistant', content: assistant }];
        } else if (name === 'answer_done') {
          citations = (data.citations ?? []) as Citation[];
          const grounded = data.grounded as boolean | undefined;
          messages = [...messages.slice(0, -1), { role: 'assistant', content: assistant, citations, grounded }];
        } else if (name === 'error') {
          assistant += `\n[错误] ${data.message ?? ''}`;
          messages = [...messages.slice(0, -1), { role: 'assistant', content: assistant }];
        }
      }, sessionId);
    } catch (err) {
      error = err instanceof Error ? err.message : '请求失败';
    } finally {
      busy = false;
    }
  }

  function onKeydown(e: KeyboardEvent) {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault();
      send();
    }
  }

  function toggleHistory() {
    if (window.innerWidth <= 768) historyOpen = !historyOpen;
    else historyCollapsed = !historyCollapsed;
  }

  function onHistoryDrag(e: PointerEvent) {
    e.preventDefault();
    const startX = e.clientX;
    const startW = historyWidth;
    const move = (ev: PointerEvent) => {
      historyWidth = Math.min(420, Math.max(200, startW + (ev.clientX - startX)));
    };
    const up = () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
    };
    window.addEventListener('pointermove', move);
    window.addEventListener('pointerup', up);
  }

  function onActionClick() {
    if (busy) return;
    if (hasInput) send();
    else toggleVoice();
  }

  async function toggleVoice() {
    if (recording) {
      mediaRecorder?.stop();
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const rec = new MediaRecorder(stream);
      mediaRecorder = rec;
      audioChunks = [];
      rec.ondataavailable = (e) => {
        if (e.data.size > 0) audioChunks.push(e.data);
      };
      rec.onstop = async () => {
        recording = false;
        stream.getTracks().forEach((t) => t.stop());
        const type = rec.mimeType || 'audio/webm';
        const blob = new Blob(audioChunks, { type });
        try {
          const ext = type.includes('mp4') ? 'audio.mp4' : type.includes('ogg') ? 'audio.ogg' : 'audio.webm';
          const { text } = await sttApi.transcribe(blob, ext);
          input = text;
        } catch (err) {
          error = err instanceof Error ? err.message : '语音识别失败';
        }
      };
      rec.start();
      recording = true;
    } catch (err) {
      error = err instanceof Error ? err.message : '无法访问麦克风';
    }
  }

  onMount(() => {
    loadApp();
    loadSessions();
  });
</script>

<div class="chat-shell">
  <aside
    class="history"
    class:open={historyOpen}
    style:width="{historyCollapsed ? '0px' : `${historyWidth}px`}"
  >
    <div class="sidebar-head">
      <a href={to('/admin/apps')} class="back-link">← 应用管理</a>
      <div class="app-name" title={appName}>{appName || '应用'}</div>
      <button class="new-btn" onclick={newSession}>＋ 新对话</button>
    </div>

    <div class="session-list">
      {#each sessions as s (s.id)}
        <button
          class="session"
          class:active={s.id === sessionId}
          onclick={() => openSession(s)}
        >
          <span class="session-title">{s.title || '新对话'}</span>
          <span class="session-time">{formatTime(s.updated_at)}</span>
        </button>
      {:else}
        <p class="empty-hint">暂无历史对话</p>
      {/each}
    </div>
  </aside>

  {#if !historyCollapsed}
    <div class="resizer" onpointerdown={onHistoryDrag} aria-hidden="true"></div>
  {/if}

  <div class="main">
    <div class="main-head">
      <button class="history-toggle" onclick={toggleHistory} aria-label="历史">
        <svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor"><path d="M3 5h18v2H3V5zm0 6h18v2H3v-2zm0 6h18v2H3v-2z"/></svg>
      </button>
      <span class="main-title">
        {sessionId ? (sessions.find((s) => s.id === sessionId)?.title || '新对话') : '新对话'}
      </span>
      <button class="new-session-btn" onclick={newSession} aria-label="新对话">
        <svg xmlns="http://www.w3.org/2000/svg" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#555555" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"></path><line x1="12.5" y1="8.5" x2="12.5" y2="14.5" stroke="#555555" stroke-width="1.5"></line><line x1="9.5" y1="11.5" x2="15.5" y2="11.5" stroke="#555555" stroke-width="1.5"></line></svg>
      </button>
    </div>

    <div class="messages" bind:this={messagesEl}>
      {#if messages.length === 0}
        <div class="welcome">
          <div class="welcome-icon">✦</div>
          <h2>有什么可以帮你？</h2>
          <p>向「{appName}」提问，知识来自已确认的本体与文档。</p>
        </div>
      {/if}

      {#each messages as m, i (i)}
        <div class="msg-row" class:user={m.role === 'user'}>
          <div class="avatar">{m.role === 'user' ? '我' : 'AI'}</div>
          <div class="msg-body">
            <div class="bubble">{m.content || (busy ? '…' : '')}</div>
            {#if m.grounded === false}
              <div class="ground-warning">⚠️ 该回答未标注来源事实，请谨慎采信</div>
            {/if}
            {#if m.citations?.length}
              <div class="citations">
                <span class="cite-label">基于本体事实：</span>
                {#each m.citations as c}
                  <span class="cite" title={c.fact_id}>{c.text}</span>
                {/each}
              </div>
            {/if}
          </div>
        </div>
      {/each}

      {#if error}
        <div class="error-bar">{error}</div>
      {/if}
    </div>

    <div class="composer-wrap">
      <div class="composer" class:recording>
        <textarea
          bind:value={input}
          rows="1"
          placeholder={recording ? '正在聆听…' : '输入问题，或点击右侧语音输入'}
          disabled={busy}
          onkeydown={onKeydown}
        ></textarea>
        <button class="action-btn" class:recording={recording} class:sendable={hasInput} onclick={onActionClick} aria-label={hasInput ? '发送' : '语音输入'}>
          {#if busy}
            <span class="spinner"></span>
          {:else if hasInput}
            <svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor"><path d="M4 12l1.41 1.41L11 7.83V20h2V7.83l5.58 5.59L20 12l-8-8-8 8z"/></svg>
          {:else}
            <svg viewBox="0 0 24 24" width="20" height="20" fill="currentColor"><path d="M12 14a3 3 0 0 0 3-3V6a3 3 0 1 0-6 0v5a3 3 0 0 0 3 3zm5-3a5 5 0 0 1-10 0H5a7 7 0 0 0 6 6.92V21h2v-3.08A7 7 0 0 0 19 11h-2z"/></svg>
          {/if}
        </button>
      </div>
    </div>
  </div>

  {#if historyOpen}
    <button class="overlay" onclick={() => (historyOpen = false)} aria-label="关闭历史"></button>
  {/if}
</div>

<style>
  .chat-shell {
    display: flex;
    height: 100vh;
    background: #fff;
    overflow: hidden;
  }

  .history {
    width: 260px;
    flex-shrink: 0;
    background: #f8fafc;
    border-right: 1px solid #e5e7eb;
    display: flex;
    flex-direction: column;
    overflow: hidden;
    transition: width 0.15s ease;
  }
  .sidebar-head {
    padding: 1rem;
    display: flex;
    flex-direction: column;
    gap: 0.6rem;
    border-bottom: 1px solid #e5e7eb;
    min-width: 200px;
  }
  .back-link { font-size: 0.8rem; color: #4f46e5; text-decoration: none; }
  .back-link:hover { text-decoration: underline; }
  .app-name {
    font-weight: 700;
    font-size: 1rem;
    color: #1e293b;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .new-btn {
    background: #4f46e5;
    color: #fff;
    border: none;
    border-radius: 8px;
    padding: 0.5rem;
    font-weight: 600;
    font-size: 0.9rem;
    cursor: pointer;
  }
  .new-btn:hover { background: #4338ca; }
  .session-list {
    flex: 1;
    overflow-y: auto;
    padding: 0.5rem;
    display: flex;
    flex-direction: column;
    gap: 2px;
    min-width: 200px;
  }
  .session {
    display: flex;
    flex-direction: column;
    gap: 2px;
    padding: 0.6rem 0.7rem;
    border: none;
    border-radius: 8px;
    background: transparent;
    text-align: left;
    cursor: pointer;
  }
  .session:hover { background: #eef2ff; }
  .session.active { background: #e0e7ff; }
  .session-title {
    font-size: 0.88rem;
    color: #334155;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .session.active .session-title { color: #4338ca; font-weight: 600; }
  .session-time { font-size: 0.72rem; color: #94a3b8; }
  .empty-hint { color: #9ca3af; font-size: 0.85rem; padding: 0.6rem; }

  .resizer {
    width: 5px;
    flex-shrink: 0;
    cursor: col-resize;
    background: transparent;
    transition: background 0.15s ease;
  }
  .resizer:hover { background: #e2e8f0; }

  .main {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
  }
  .main-head {
    padding: 0.8rem 1.2rem;
    background: #fff;
    display: flex;
    align-items: center;
    gap: 0.6rem;
  }
  .history-toggle {
    display: flex;
    align-items: center;
    justify-content: center;
    width: 34px;
    height: 34px;
    border: none;
    border-radius: 8px;
    background: transparent;
    color: #64748b;
    cursor: pointer;
  }
  .history-toggle:hover { background: #f1f5f9; color: #334155; }
  .main-title { font-weight: 600; color: #334155; font-size: 0.95rem; flex: 1; }
  .new-session-btn {
    display: none;
    align-items: center;
    justify-content: center;
    width: 36px;
    height: 36px;
    border: none;
    border-radius: 8px;
    background: transparent;
    color: #555555;
    cursor: pointer;
  }
  .new-session-btn:hover { background: #f1f5f9; }

  .messages {
    flex: 1;
    overflow-y: auto;
    padding: 1.5rem;
    display: flex;
    flex-direction: column;
    gap: 1rem;
    background: #fff;
  }
  .welcome { margin: auto; text-align: center; color: #94a3b8; }
  .welcome-icon { font-size: 2rem; color: #c7d2fe; }
  .welcome h2 { margin: 0.5rem 0 0.25rem; font-size: 1.1rem; color: #64748b; }
  .welcome p { margin: 0; font-size: 0.85rem; }

  .msg-row { display: flex; gap: 0.6rem; align-items: flex-start; }
  .msg-row.user { flex-direction: row-reverse; }
  .avatar {
    width: 30px;
    height: 30px;
    border-radius: 8px;
    flex-shrink: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 0.75rem;
    font-weight: 700;
    background: #f1f5f9;
    color: #64748b;
  }
  .msg-row.user .avatar { background: #4f46e5; color: #fff; }
  .msg-body { display: flex; flex-direction: column; gap: 0.3rem; max-width: 70%; }
  .msg-row.user .msg-body { align-items: flex-end; }
  .bubble {
    padding: 0.7rem 0.9rem;
    border-radius: 12px;
    font-size: 0.92rem;
    line-height: 1.6;
    white-space: pre-wrap;
    background: #f1f5f9;
    color: #1e293b;
  }
  .msg-row.user .bubble {
    background: #4f46e5;
    color: #fff;
    border-top-right-radius: 4px;
  }
  .msg-row:not(.user) .bubble { border-top-left-radius: 4px; }
  .citations { display: flex; flex-wrap: wrap; gap: 0.35rem; align-items: center; }
  .cite-label { font-size: 0.72rem; color: #94a3b8; }
  .ground-warning {
    font-size: 0.72rem;
    color: #b45309;
    background: #fffbeb;
    border: 1px solid #fde68a;
    border-radius: 6px;
    padding: 0.15rem 0.5rem;
  }
  .cite {
    font-size: 0.72rem;
    font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
    color: #4338ca;
    background: #e0e7ff;
    padding: 0.1rem 0.45rem;
    border-radius: 6px;
  }
  .error-bar {
    align-self: center;
    color: #dc2626;
    background: #fef2f2;
    border: 1px solid #fecaca;
    border-radius: 8px;
    padding: 0.5rem 0.75rem;
    font-size: 0.85rem;
  }

  /* 输入区：豆包式无边框 + 淡背景；飞书式圆形按钮。 */
  .composer-wrap {
    padding: 0.9rem 1.2rem 1.1rem;
    background: #fff;
  }
  .composer {
    display: flex;
    align-items: flex-end;
    gap: 0.5rem;
    background: #f1f5f9;
    border: 1px solid #e2e8f0;
    border-radius: 14px;
    padding: 0.5rem 0.5rem 0.5rem 0.9rem;
    transition: background 0.15s ease, border-color 0.15s ease;
  }
  .composer:focus-within { background: #eef2ff; border-color: #c7d2fe; }
  .composer.recording { background: #fef2f2; }
  textarea {
    flex: 1;
    resize: none;
    border: none;
    background: transparent;
    padding: 0.45rem 0;
    font-size: 0.92rem;
    font-family: inherit;
    line-height: 1.5;
    max-height: 160px;
    color: #1e293b;
  }
  textarea:focus { outline: none; }
  .action-btn {
    width: 36px;
    height: 36px;
    flex-shrink: 0;
    border: none;
    border-radius: 50%;
    display: flex;
    align-items: center;
    justify-content: center;
    cursor: pointer;
    background: #cbd5e1;
    color: #64748b;
    transition: background 0.15s ease, color 0.15s ease;
  }
  .action-btn.sendable {
    background: #4f46e5;
    color: #fff;
  }
  .action-btn.sendable:hover { background: #4338ca; }
  .action-btn.recording { background: #ef4444; color: #fff; }
  .spinner {
    width: 16px;
    height: 16px;
    border: 2px solid rgba(255, 255, 255, 0.5);
    border-top-color: #fff;
    border-radius: 50%;
    animation: spin 0.8s linear infinite;
  }
  @keyframes spin { to { transform: rotate(360deg); } }

  .overlay { display: none; }

  @media (max-width: 768px) {
    .history {
      position: fixed;
      left: 0;
      top: 0;
      bottom: 0;
      width: 280px !important;
      z-index: 40;
      transform: translateX(-100%);
      transition: transform 0.2s ease;
      box-shadow: 2px 0 12px rgba(0, 0, 0, 0.1);
    }
    .history.open { transform: translateX(0); }
    .resizer { display: none; }
    .overlay {
      display: block;
      position: fixed;
      inset: 0;
      z-index: 35;
      background: rgba(15, 23, 42, 0.45);
      border: none;
      cursor: pointer;
    }
    .msg-body { max-width: 85%; }
    .composer-wrap { padding: 0.7rem 0.8rem 0.9rem; }
    .new-session-btn { display: flex; }
  }
</style>
