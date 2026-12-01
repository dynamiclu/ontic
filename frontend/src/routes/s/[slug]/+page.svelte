<script lang="ts">
  import { page } from '$app/stores';
  import { onMount } from 'svelte';
  import { appsApi, streamChat } from '$lib/api';

  interface Msg { role: 'user' | 'assistant'; content: string; }

  let slug = $derived($page.params.slug ?? '');
  let app = $state<{ id: string; name: string; description: string } | null>(null);
  let error = $state('');
  let messages = $state<Msg[]>([]);
  let input = $state('');
  let busy = $state(false);
  let sessionId = $state<string | null>(null);
  let messagesEl = $state<HTMLElement | undefined>(undefined);

  $effect(() => {
    messages;
    if (messagesEl) messagesEl.scrollTop = messagesEl.scrollHeight;
  });

  onMount(async () => {
    try {
      app = (await appsApi.shareInfo(slug)).app;
    } catch (err) {
      error = err instanceof Error ? err.message : '加载失败';
    }
  });

  async function send() {
    const text = input.trim();
    if (!text || busy) return;
    input = '';
    error = '';
    messages = [...messages, { role: 'user', content: text }];
    busy = true;
    let assistant = '';
    messages = [...messages, { role: 'assistant', content: '' }];
    try {
      await streamChat(`/s/${slug}/chat`, text, (name, data) => {
        if (name === 'session') {
          sessionId = String(data.session_id ?? '');
        } else if (name === 'answer_delta') {
          assistant += String(data.text ?? '');
          messages = [...messages.slice(0, -1), { role: 'assistant', content: assistant }];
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
</script>

<section class="share-page">
  {#if app}
    <header class="share-head">
      <div class="brand">✦ {app.name}</div>
      {#if app.description}<p class="desc">{app.description}</p>{/if}
    </header>

    <div class="chat-card">
      <div class="messages" bind:this={messagesEl}>
        {#if messages.length === 0}
          <div class="welcome">
            <div class="welcome-icon">✦</div>
            <h2>有什么可以帮你？</h2>
            <p>向「{app.name}」提问，知识来自已确认的本体与文档。</p>
          </div>
        {/if}

        {#each messages as m, i (i)}
          <div class="msg-row" class:user={m.role === 'user'}>
            <div class="avatar">{m.role === 'user' ? '我' : 'AI'}</div>
            <div class="bubble">{m.content || (busy ? '…' : '')}</div>
          </div>
        {/each}

        {#if error}<div class="error-bar">{error}</div>{/if}
      </div>

      <div class="input-area">
        <textarea
          bind:value={input}
          rows="1"
          placeholder="输入问题，Enter 发送，Shift+Enter 换行"
          disabled={busy}
          onkeydown={onKeydown}
        ></textarea>
        <button class="send-btn" onclick={send} disabled={busy || !input.trim()}>
          {busy ? '···' : '发送'}
        </button>
      </div>
    </div>
  {:else if error}
    <div class="unavailable">
      <div class="welcome-icon">✕</div>
      <h1>分享链接不可用</h1>
      <p class="desc">{error}</p>
    </div>
  {:else}
    <p class="loading">加载中…</p>
  {/if}
</section>

<style>
  :global(body) { background: #f7f8fa; }

  .share-page {
    min-height: 100vh;
    display: flex;
    flex-direction: column;
    align-items: center;
    padding: 2rem 1.25rem 1.5rem;
    box-sizing: border-box;
  }

  .share-head { text-align: center; margin-bottom: 1.25rem; }
  .brand { font-size: 1.4rem; font-weight: 800; color: #1e293b; }
  .desc { margin: 0.4rem 0 0; color: #6b7280; font-size: 0.9rem; }

  .chat-card {
    width: 100%;
    max-width: 760px;
    flex: 1;
    min-height: 60vh;
    display: flex;
    flex-direction: column;
    background: #fff;
    border: 1px solid #e5e7eb;
    border-radius: 14px;
    overflow: hidden;
    box-shadow: 0 10px 30px rgba(15, 23, 42, 0.06);
  }

  .messages {
    flex: 1;
    overflow-y: auto;
    padding: 1.5rem;
    display: flex;
    flex-direction: column;
    gap: 1rem;
  }

  .welcome { margin: auto; text-align: center; color: #94a3b8; }
  .welcome-icon { font-size: 2.2rem; color: #c7d2fe; }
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
  .bubble {
    max-width: 70%;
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
  .error-bar {
    align-self: center;
    color: #dc2626;
    background: #fef2f2;
    border: 1px solid #fecaca;
    border-radius: 8px;
    padding: 0.5rem 0.75rem;
    font-size: 0.85rem;
  }

  .input-area {
    display: flex;
    gap: 0.6rem;
    align-items: flex-end;
    padding: 1rem;
    border-top: 1px solid #e5e7eb;
    background: #fff;
  }
  textarea {
    flex: 1;
    resize: none;
    padding: 0.65rem 0.8rem;
    border: 1px solid #d1d5db;
    border-radius: 10px;
    font-size: 0.92rem;
    font-family: inherit;
    line-height: 1.5;
    max-height: 160px;
  }
  textarea:focus { outline: none; border-color: #4f46e5; box-shadow: 0 0 0 3px rgba(79, 70, 229, 0.12); }
  .send-btn {
    background: #4f46e5;
    color: #fff;
    border: none;
    border-radius: 10px;
    padding: 0.65rem 1.2rem;
    font-weight: 600;
    cursor: pointer;
    white-space: nowrap;
  }
  .send-btn:disabled { opacity: 0.5; cursor: not-allowed; }

  .unavailable { text-align: center; margin: auto; color: #64748b; }
  .unavailable h1 { font-size: 1.5rem; margin: 0.75rem 0 0.25rem; }
  .unavailable .desc { color: #94a3b8; }
  .loading { color: #9ca3af; margin: auto; }
</style>
