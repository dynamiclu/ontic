<script lang="ts">
  import { onMount } from 'svelte';
  import { extractionApi, type ExtractionCandidate } from '$lib/api';

  let candidates = $state<ExtractionCandidate[]>([]);
  let error = $state('');
  let notice = $state('');
  let loading = $state(true);

  async function load() {
    loading = true;
    try {
      candidates = (await extractionApi.candidates()).candidates;
    } catch (err) {
      error = err instanceof Error ? err.message : '加载失败';
    } finally {
      loading = false;
    }
  }

  async function approve(c: ExtractionCandidate) {
    error = '';
    notice = '';
    try {
      await extractionApi.approve(c.id);
      notice = `已通过 ${c.kind === 'entity' ? '实体' : '关系'}：${c.subject_name}`;
      await load();
    } catch (err) {
      error = err instanceof Error ? err.message : '通过失败';
    }
  }

  async function reject(c: ExtractionCandidate) {
    try {
      await extractionApi.reject(c.id);
      await load();
    } catch (err) {
      error = err instanceof Error ? err.message : '拒绝失败';
    }
  }

  onMount(load);
</script>

<section>
  <h1>审核工作台</h1>
  <p class="lede">LLM 抽取候选，写入前必须人工审核；证据档位由确定性代码计算。通过后写图并打溯源。</p>

  {#if notice}<p class="notice">{notice}</p>{/if}
  {#if error}<p class="error">{error}</p>{/if}

  {#if loading}
    <p class="muted">加载中…</p>
  {:else if candidates.length === 0}
    <p class="muted">暂无待审核候选。请在「文档库」触发抽取。</p>
  {:else}
    <table>
      <thead>
        <tr><th>类型</th><th>候选</th><th>证据档位</th><th>置信度</th><th>原文引用</th><th class="right">操作</th></tr>
      </thead>
      <tbody>
        {#each candidates as c (c.id)}
          <tr>
            <td><span class:rel={c.kind === 'relation'} class="badge">{c.kind === 'entity' ? '实体' : '关系'}</span></td>
            <td>
              {#if c.kind === 'entity'}
                <strong>{c.subject_name}</strong> <span class="muted">→ {c.term_type}</span>
              {:else}
                <strong>{c.subject_name}</strong> -[{c.relation_type}]→ {c.object_name}
              {/if}
            </td>
            <td>{c.evidence_tier}</td>
            <td>{c.confidence != null ? Math.round(c.confidence * 100) + '%' : '—'}</td>
            <td class="quote">“{c.source_text ?? ''}”</td>
            <td class="right">
              {#if c.status === 'pending'}
                <button class="btn primary" onclick={() => approve(c)}>通过</button>
                <button class="btn" onclick={() => reject(c)}>拒绝</button>
              {/if}
            </td>
          </tr>
        {/each}
      </tbody>
    </table>
  {/if}
</section>

<style>
  h1 { font-size: 1.75rem; margin: 0 0 0.5rem; }
  .lede { color: #4b5563; margin: 0 0 1.5rem; max-width: 44rem; }
  .notice { color: #047857; background: #ecfdf5; border: 1px solid #a7f3d0; border-radius: 8px; padding: 0.5rem 0.75rem; font-size: 0.85rem; }
  .error { color: #dc2626; background: #fef2f2; border: 1px solid #fecaca; border-radius: 8px; padding: 0.5rem 0.75rem; font-size: 0.85rem; }
  table { width: 100%; border-collapse: collapse; background: #fff; border: 1px solid #e5e7eb; border-radius: 10px; overflow: hidden; font-size: 0.9rem; }
  th, td { text-align: left; padding: 0.7rem 0.9rem; border-bottom: 1px solid #f1f5f9; vertical-align: top; }
  th { background: #f8fafc; color: #475569; font-weight: 600; font-size: 0.8rem; }
  .right { text-align: right; white-space: nowrap; }
  .badge { display: inline-block; padding: 0.1rem 0.45rem; border-radius: 6px; font-size: 0.75rem; background: #e0e7ff; color: #4338ca; }
  .badge.rel { background: #fef3c7; color: #b45309; }
  .quote { color: #64748b; font-size: 0.82rem; max-width: 240px; }
  .muted { color: #9ca3af; }
  .btn { background: #fff; border: 1px solid #e2e8f0; border-radius: 6px; padding: 0.3rem 0.6rem; font-size: 0.78rem; color: #334155; margin-left: 0.35rem; cursor: pointer; }
  .btn.primary { background: #4f46e5; color: #fff; border-color: #4f46e5; }
</style>
