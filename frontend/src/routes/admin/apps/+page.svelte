<script lang="ts">
  import { onMount } from 'svelte';
  import { appsApi, type App, type ChatSession, type ChatMessage } from '$lib/api';
  import { to } from '$lib/route';

  let apps = $state<App[]>([]);
  let error = $state('');
  let notice = $state('');
  let loading = $state(true);

  // 新建表单
  let name = $state('');
  let description = $state('');
  let creating = $state(false);

  // 会话查看
  let selectedApp = $state<App | null>(null);
  let sessions = $state<ChatSession[]>([]);
  let messages = $state<ChatMessage[]>([]);
  let selectedSession = $state<ChatSession | null>(null);

  async function load() {
    loading = true;
    try {
      apps = (await appsApi.list()).apps;
    } catch (err) {
      error = err instanceof Error ? err.message : '加载失败';
    } finally {
      loading = false;
    }
  }

  async function create(e: SubmitEvent) {
    e.preventDefault();
    creating = true;
    error = '';
    try {
      await appsApi.create({ name: name.trim(), description: description.trim() });
      name = '';
      description = '';
      notice = '已创建';
      await load();
    } catch (err) {
      error = err instanceof Error ? err.message : '创建失败';
    } finally {
      creating = false;
    }
  }

  async function share(app: App) {
    try {
      const r = await appsApi.share(app.id);
      notice = `分享链接：/s/${r.share_slug}`;
      await load();
    } catch (err) {
      error = err instanceof Error ? err.message : '分享失败';
    }
  }

  async function remove(app: App) {
    if (!confirm(`删除应用「${app.name}」？`)) return;
    try {
      await appsApi.del(app.id);
      await load();
    } catch (err) {
      error = err instanceof Error ? err.message : '删除失败';
    }
  }

  async function viewSessions(app: App) {
    selectedApp = app;
    messages = [];
    selectedSession = null;
    try {
      sessions = (await appsApi.sessions(app.id)).sessions;
    } catch (err) {
      error = err instanceof Error ? err.message : '加载会话失败';
    }
  }

  async function viewMessages(session: ChatSession) {
    selectedSession = session;
    try {
      messages = (await appsApi.messages(session.id)).messages;
    } catch (err) {
      error = err instanceof Error ? err.message : '加载消息失败';
    }
  }

  onMount(load);
</script>

<section>
  <h1>应用管理</h1>
  <p class="lede">一个租户多个问答应用；开启分享链接可匿名只读访问（Agent 对话在后续阶段接入）。</p>

  <form class="create-card" onsubmit={create}>
    <h2>新建应用</h2>
    <div class="fields">
      <input type="text" bind:value={name} placeholder="应用名称" required />
      <input type="text" bind:value={description} placeholder="描述" />
      <button type="submit" disabled={creating}>{creating ? '创建中…' : '创建'}</button>
    </div>
  </form>

  {#if notice}<p class="notice">{notice}</p>{/if}
  {#if error}<p class="error">{error}</p>{/if}

  {#if loading}
    <p class="muted">加载中…</p>
  {:else}
    <table>
      <thead>
        <tr><th>名称</th><th>描述</th><th>分享</th><th class="right">操作</th></tr>
      </thead>
      <tbody>
        {#each apps as app (app.id)}
          <tr>
            <td>{app.name}</td>
            <td>{app.description}</td>
            <td>{app.share_enabled ? `/s/${app.share_slug}` : '未开启'}</td>
            <td class="right">
              <a class="btn" href={to(`/chat/${app.id}`)}>对话</a>
              <button class="btn" onclick={() => viewSessions(app)}>会话</button>
              <button class="btn" onclick={() => share(app)}>{app.share_enabled ? '重新分享' : '分享'}</button>
              <button class="btn danger" onclick={() => remove(app)}>删除</button>
            </td>
          </tr>
        {/each}
      </tbody>
    </table>
  {/if}

  {#if selectedApp}
    <div class="panel">
      <h2>会话 · {selectedApp.name}</h2>
      {#if sessions.length === 0}
        <p class="muted">暂无会话。</p>
      {:else}
        <div class="session-list">
          {#each sessions as s (s.id)}
            <button class="session" class:active={selectedSession?.id === s.id} onclick={() => viewMessages(s)}>
              <span>{s.title ?? s.id.slice(0, 8)}</span>
              <span class="time">{new Date(s.updated_at).toLocaleString()}</span>
            </button>
          {/each}
        </div>
      {/if}

      {#if selectedSession && messages.length}
        <div class="messages">
          {#each messages as m (m.id)}
            <div class="msg" class:assistant={m.role === 'assistant'}>
              <div class="role">{m.role}</div>
              <p>{m.content}</p>
            </div>
          {/each}
        </div>
      {/if}
    </div>
  {/if}
</section>

<style>
  h1 { font-size: 1.75rem; margin: 0 0 0.5rem; }
  .lede { color: #4b5563; margin: 0 0 1.5rem; max-width: 44rem; }
  .create-card, .panel { background: #fff; border: 1px solid #e5e7eb; border-radius: 10px; padding: 1.25rem; margin-bottom: 1.25rem; }
  .create-card h2, .panel h2 { font-size: 1rem; margin: 0 0 0.75rem; }
  .fields { display: flex; flex-wrap: wrap; gap: 0.6rem; }
  input { padding: 0.55rem 0.7rem; border: 1px solid #d1d5db; border-radius: 8px; font-size: 0.9rem; font-family: inherit; min-width: 180px; }
  button { font-family: inherit; cursor: pointer; }
  .fields button { background: #4f46e5; color: #fff; border: none; border-radius: 8px; padding: 0.55rem 1.1rem; font-weight: 600; }
  button:disabled { opacity: 0.6; cursor: not-allowed; }
  .notice { color: #047857; background: #ecfdf5; border: 1px solid #a7f3d0; border-radius: 8px; padding: 0.5rem 0.75rem; font-size: 0.85rem; }
  .error { color: #dc2626; background: #fef2f2; border: 1px solid #fecaca; border-radius: 8px; padding: 0.5rem 0.75rem; font-size: 0.85rem; }
  table { width: 100%; border-collapse: collapse; background: #fff; border: 1px solid #e5e7eb; border-radius: 10px; overflow: hidden; font-size: 0.9rem; }
  th, td { text-align: left; padding: 0.7rem 0.9rem; border-bottom: 1px solid #f1f5f9; }
  th { background: #f8fafc; color: #475569; font-weight: 600; font-size: 0.8rem; }
  .right { text-align: right; }
  .btn { background: #fff; border: 1px solid #e2e8f0; border-radius: 6px; padding: 0.3rem 0.6rem; font-size: 0.78rem; color: #334155; margin-left: 0.35rem; text-decoration: none; display: inline-block; cursor: pointer; }
  .btn.danger { color: #dc2626; border-color: #fecaca; }
  .session-list { display: flex; flex-direction: column; gap: 0.4rem; margin-bottom: 1rem; }
  .session { display: flex; justify-content: space-between; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 8px; padding: 0.55rem 0.8rem; font-size: 0.88rem; color: #334155; }
  .session.active { border-color: #4f46e5; }
  .time { color: #94a3b8; font-size: 0.78rem; }
  .messages { display: flex; flex-direction: column; gap: 0.5rem; }
  .msg { background: #f1f5f9; border-radius: 8px; padding: 0.6rem 0.8rem; }
  .msg.assistant { background: #eef2ff; }
  .role { font-size: 0.7rem; text-transform: uppercase; color: #64748b; margin-bottom: 0.2rem; }
  .msg p { margin: 0; font-size: 0.9rem; }
  .muted { color: #9ca3af; font-size: 0.85rem; }
</style>
