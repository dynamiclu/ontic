<script lang="ts">
  import { onMount } from 'svelte';
  import {
    conflictsApi,
    resolutionApi,
    type DuplicateGroup,
    type FactConflict,
  } from '$lib/api';

  let conflicts = $state<FactConflict[]>([]);
  let duplicates = $state<DuplicateGroup[]>([]);
  let message = $state('');
  let error = $state('');
  let busy = $state(false);

  async function refresh() {
    const [c, d] = await Promise.all([
      conflictsApi.factConflicts(),
      resolutionApi.duplicates(),
    ]);
    conflicts = c.conflicts;
    duplicates = d.duplicates;
  }

  async function mergeGroup(group: DuplicateGroup) {
    if (group.node_keys.length < 2) return;
    busy = true;
    error = '';
    message = '';
    try {
      const canonical = group.node_keys[0];
      const rest = group.node_keys.slice(1);
      const r = await resolutionApi.merge(canonical, rest);
      message = `已合并 ${r.count} 个实体到 ${r.canonical}`;
      await refresh();
    } catch (e) {
      error = e instanceof Error ? e.message : String(e);
    } finally {
      busy = false;
    }
  }

  onMount(refresh);
</script>

<svelte:head>
  <title>冲突与消解 · Ontic</title>
</svelte:head>

<section>
  <header class="page-head">
    <h1>冲突检测与实体消解</h1>
    <p class="muted">
      多源数据里，同一事实给出不同值会被<strong>标记</strong>而非静默覆盖；近似重复实体按
      归一化标准名分组，一键合并并保留溯源审计。
    </p>
  </header>

  {#if message}<p class="notice ok">{message}</p>{/if}
  {#if error}<p class="notice err">{error}</p>{/if}

  <div class="grid">
    <section class="panel">
      <h2>事实冲突（{conflicts.length}）</h2>
      <ul>
        {#each conflicts as c (`${c.subject}|${c.predicate}`)}
          <li>
            <div class="fact-line">
              <span class="name">{c.subject}</span>
              <span class="predicate">{c.predicate}</span>
            </div>
            <ul class="values">
              {#each c.values as v (v.provenance_id ?? String(v.object))}
                <li>
                  <code>{String(v.object)}</code>
                  {#if v.source}<span class="muted small">来自 {v.source}</span>{/if}
                </li>
              {/each}
            </ul>
          </li>
        {/each}
      </ul>
      {#if conflicts.length === 0}<p class="muted small">无冲突。</p>{/if}
    </section>

    <section class="panel">
      <h2>重复实体（{duplicates.length}）</h2>
      <ul>
        {#each duplicates as d (d.standard_name)}
          <li>
            <div class="fact-line">
              <span class="name">{d.standard_name}</span>
              <span class="muted small">{d.term_types.join(' / ')}</span>
            </div>
            <div class="keys">
              {#each d.node_keys as key, i (key)}
                <span class="pill small" class:canonical={i === 0}>{key}</span>
              {/each}
            </div>
            <button class="primary" disabled={busy} onclick={() => mergeGroup(d)}>
              合并到 {d.node_keys[0]}
            </button>
          </li>
        {/each}
      </ul>
      {#if duplicates.length === 0}<p class="muted small">无重复实体。</p>{/if}
    </section>
  </div>
</section>

<style>
  .page-head h1 {
    font-size: 1.75rem;
    margin: 0 0 0.5rem;
  }
  .muted {
    color: #6b7280;
  }
  .small {
    font-size: 0.75rem;
  }
  .notice {
    padding: 0.6rem 0.9rem;
    border-radius: 8px;
    font-size: 0.9rem;
  }
  .notice.ok {
    background: #ecfdf5;
    color: #065f46;
  }
  .notice.err {
    background: #fef2f2;
    color: #991b1b;
  }
  .grid {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 1rem;
    align-items: start;
  }
  @media (max-width: 800px) {
    .grid {
      grid-template-columns: 1fr;
    }
  }
  .panel {
    background: #fff;
    border: 1px solid #e5e7eb;
    border-radius: 10px;
    padding: 1.1rem;
  }
  .panel h2 {
    font-size: 1rem;
    margin: 0 0 0.75rem;
  }
  ul {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  li {
    padding: 0.5rem 0;
    border-top: 1px solid #f3f4f6;
    font-size: 0.88rem;
  }
  .fact-line {
    display: flex;
    gap: 0.5rem;
    align-items: baseline;
    flex-wrap: wrap;
  }
  .name {
    font-weight: 600;
  }
  .predicate {
    color: #4338ca;
  }
  .values {
    margin-top: 0.25rem;
  }
  .values li {
    border-top: none;
    padding: 0.1rem 0;
  }
  .keys {
    display: flex;
    gap: 0.35rem;
    flex-wrap: wrap;
    margin: 0.35rem 0;
  }
  .pill {
    display: inline-block;
    padding: 0.1rem 0.5rem;
    border-radius: 999px;
    background: #eef2ff;
    color: #4338ca;
    font-size: 0.75rem;
  }
  .pill.canonical {
    background: #fef3c7;
    color: #92400e;
    font-weight: 700;
  }
  code {
    background: #f3f4f6;
    padding: 0.05rem 0.35rem;
    border-radius: 4px;
    font-size: 0.82rem;
  }
  button {
    padding: 0.35rem 0.7rem;
    border-radius: 6px;
    border: 1px solid #d1d5db;
    background: #fff;
    font-size: 0.85rem;
    cursor: pointer;
  }
  button:disabled {
    opacity: 0.5;
    cursor: default;
  }
  .primary {
    background: #1d4ed8;
    border-color: #1d4ed8;
    color: #fff;
  }
</style>
