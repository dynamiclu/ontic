<script lang="ts">
  import { onMount } from 'svelte';
  import { auditApi, type AuditLog } from '$lib/api';

  let logs = $state<AuditLog[]>([]);
  let error = $state('');
  let loading = $state(true);

  async function load() {
    loading = true;
    try {
      logs = (await auditApi.list()).audit_logs;
    } catch (err) {
      error = err instanceof Error ? err.message : '加载失败';
    } finally {
      loading = false;
    }
  }

  function fmtDetail(detail: Record<string, unknown>): string {
    const entries = Object.entries(detail);
    if (entries.length === 0) return '—';
    return entries.map(([k, v]) => `${k}=${typeof v === 'object' ? JSON.stringify(v) : v}`).join(' ');
  }

  function fmtTime(t: string): string {
    return new Date(t).toLocaleString();
  }

  onMount(load);
</script>

<section>
  <h1>审计日志</h1>
  <p class="lede">账号操作、系统配置变更等管理动作痕迹，按时间倒序。</p>

  {#if error}<p class="error">{error}</p>{/if}

  {#if loading}
    <p class="muted">加载中…</p>
  {:else}
    <table>
      <thead>
        <tr><th>时间</th><th>动作</th><th>账号</th><th>租户</th><th>详情</th></tr>
      </thead>
      <tbody>
        {#each logs as log (log.id)}
          <tr>
            <td class="nowrap">{fmtTime(log.created_at)}</td>
            <td><span class="action">{log.action}</span></td>
            <td class="mono">{log.account_id ?? '—'}</td>
            <td class="mono">{log.tenant_id ?? '—'}</td>
            <td class="detail">{fmtDetail(log.detail)}</td>
          </tr>
        {/each}
      </tbody>
    </table>
  {/if}
</section>

<style>
  h1 { font-size: 1.75rem; margin: 0 0 0.5rem; }
  .lede { color: #4b5563; margin: 0 0 1.5rem; max-width: 44rem; }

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
  th, td { text-align: left; padding: 0.7rem 0.9rem; border-bottom: 1px solid #f1f5f9; vertical-align: top; }
  th { background: #f8fafc; color: #475569; font-weight: 600; font-size: 0.8rem; }
  .nowrap { white-space: nowrap; }
  .mono { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.78rem; color: #64748b; }
  .action { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.8rem; color: #4338ca; background: #e0e7ff; padding: 0.1rem 0.4rem; border-radius: 6px; }
  .detail { color: #475569; font-size: 0.82rem; }
  .muted { color: #9ca3af; font-size: 0.9rem; }
</style>
