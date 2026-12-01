<script lang="ts">
  import { onMount } from 'svelte';
  import { systemApi } from '$lib/api';

  let config = $state<Record<string, unknown>>({});
  let error = $state('');
  let notice = $state('');
  let loading = $state(true);

  // 新增配置表单
  let key = $state('');
  let value = $state('');
  let saving = $state(false);

  async function load() {
    loading = true;
    try {
      config = (await systemApi.get()).config;
    } catch (err) {
      error = err instanceof Error ? err.message : '加载失败';
    } finally {
      loading = false;
    }
  }

  async function save(e: SubmitEvent) {
    e.preventDefault();
    saving = true;
    error = '';
    notice = '';
    try {
      let parsed: unknown = value;
      try {
        parsed = JSON.parse(value);
      } catch {
        // 非 JSON 按字符串存。
      }
      await systemApi.put({ key: key.trim(), value: parsed });
      key = '';
      value = '';
      notice = '已保存';
      await load();
    } catch (err) {
      error = err instanceof Error ? err.message : '保存失败';
    } finally {
      saving = false;
    }
  }

  function fmt(v: unknown): string {
    if (v === null) return '—';
    if (typeof v === 'object') return JSON.stringify(v);
    return String(v);
  }

  onMount(load);
</script>

<section>
  <h1>系统配置</h1>
  <p class="lede">LLM / STT / 存储 / 安全等全局配置。敏感值（api_key、password、secret 结尾）掩码回显。</p>

  <form class="create-card" onsubmit={save}>
    <h2>新增配置</h2>
    <div class="fields">
      <input type="text" bind:value={key} placeholder="键，如 llm.base_url" required />
      <input type="text" bind:value={value} placeholder="值（可填 JSON）" required />
      <button type="submit" disabled={saving}>{saving ? '保存中…' : '保存'}</button>
    </div>
  </form>

  {#if notice}<p class="notice">{notice}</p>{/if}
  {#if error}<p class="error">{error}</p>{/if}

  {#if loading}
    <p class="muted">加载中…</p>
  {:else}
    <table>
      <thead>
        <tr><th>键</th><th>值</th></tr>
      </thead>
      <tbody>
        {#each Object.entries(config) as [k, v] (k)}
          <tr>
            <td><code>{k}</code></td>
            <td><code class="mono">{fmt(v)}</code></td>
          </tr>
        {/each}
      </tbody>
    </table>
  {/if}
</section>

<style>
  h1 { font-size: 1.75rem; margin: 0 0 0.5rem; }
  .lede { color: #4b5563; margin: 0 0 1.5rem; max-width: 44rem; }

  .create-card {
    background: #fff;
    border: 1px solid #e5e7eb;
    border-radius: 10px;
    padding: 1.25rem;
    margin-bottom: 1.25rem;
  }
  .create-card h2 { font-size: 1rem; margin: 0 0 0.75rem; }
  .fields { display: flex; flex-wrap: wrap; gap: 0.6rem; }
  input {
    padding: 0.55rem 0.7rem;
    border: 1px solid #d1d5db;
    border-radius: 8px;
    font-size: 0.9rem;
    font-family: inherit;
    min-width: 220px;
  }
  button {
    font-family: inherit;
    background: #4f46e5;
    color: #fff;
    border: none;
    border-radius: 8px;
    padding: 0.55rem 1.1rem;
    font-weight: 600;
    cursor: pointer;
  }
  button:disabled { opacity: 0.6; cursor: not-allowed; }

  .notice { color: #047857; background: #ecfdf5; border: 1px solid #a7f3d0; border-radius: 8px; padding: 0.5rem 0.75rem; font-size: 0.85rem; }
  .error { color: #dc2626; background: #fef2f2; border: 1px solid #fecaca; border-radius: 8px; padding: 0.5rem 0.75rem; font-size: 0.85rem; }

  table {
    width: 100%;
    border-collapse: collapse;
    background: #fff;
    border: 1px solid #e5e7eb;
    border-radius: 10px;
    overflow: hidden;
    font-size: 0.9rem;
  }
  th, td { text-align: left; padding: 0.75rem 1rem; border-bottom: 1px solid #f1f5f9; }
  th { background: #f8fafc; color: #475569; font-weight: 600; font-size: 0.8rem; }
  .mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.85rem; color: #334155; }
  .muted { color: #9ca3af; font-size: 0.9rem; }
</style>
