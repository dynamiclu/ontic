<script lang="ts">
  import { onMount } from 'svelte';
  import { decisionsApi, getTenantId, type ChainView, type Decision } from '$lib/api';
  import { base } from '$app/paths';

  let decisions = $state<Decision[]>([]);
  let selectedId = $state<string | null>(null);
  let chain = $state<ChainView | null>(null);
  let impact = $state<ChainView | null>(null);
  let compliance = $state<{ compliant: boolean; violations: string[] } | null>(null);
  let message = $state('');
  let error = $state('');
  let busy = $state(false);

  let form = $state({ category: '', outcome: '', scenario: '', reasoning: '', confidence: '', decision_maker: '' });
  let linkForm = $state({ source: '', target: '', type: 'CAUSED' });

  const selected = $derived.by(() =>
    selectedId ? (decisions.find((d) => d.id === selectedId) ?? null) : null,
  );

  function label(id: string): string {
    const d = decisions.find((x) => x.id === id);
    return d ? `${d.category} · ${d.outcome}` : id;
  }

  async function refresh() {
    const r = await decisionsApi.list();
    decisions = r.decisions;
    if (selectedId && !decisions.some((d) => d.id === selectedId)) selectedId = null;
  }

  async function selectDecision(id: string) {
    selectedId = id;
    error = '';
    try {
      const [c, i] = await Promise.all([decisionsApi.chain(id), decisionsApi.impact(id)]);
      chain = c;
      impact = i;
      const d = decisions.find((x) => x.id === id);
      if (d) {
        compliance = await decisionsApi.checkRules({
          outcome: d.outcome,
          confidence: d.confidence,
          decision_maker: d.decision_maker,
        });
      }
    } catch (e) {
      error = e instanceof Error ? e.message : String(e);
    }
  }

  async function run(fn: () => Promise<unknown>, ok: string) {
    busy = true;
    error = '';
    message = '';
    try {
      await fn();
      await refresh();
      message = ok;
    } catch (e) {
      error = e instanceof Error ? e.message : String(e);
    } finally {
      busy = false;
    }
  }

  function record() {
    const confidence = form.confidence.trim() === '' ? null : Number(form.confidence);
    run(
      () =>
        decisionsApi.record({
          category: form.category,
          outcome: form.outcome,
          scenario: form.scenario || undefined,
          reasoning: form.reasoning || undefined,
          confidence,
          decision_maker: form.decision_maker || null,
        }),
      '已记录决策',
    );
    form = { category: '', outcome: '', scenario: '', reasoning: '', confidence: '', decision_maker: '' };
  }

  function addLink() {
    run(
      () =>
        decisionsApi.addLink({
          source_decision: linkForm.source,
          target_decision: linkForm.target,
          relationship_type: linkForm.type,
        }),
      '已添加因果链',
    );
    linkForm = { source: '', target: '', type: 'CAUSED' };
  }

  async function downloadProv() {
    try {
      const resp = await fetch(`${base}/api/decisions/export/prov`, {
        headers: { 'X-Tenant-Id': getTenantId() },
      });
      const text = await resp.text();
      const blob = new Blob([text], { type: 'text/turtle' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'decisions_prov.ttl';
      a.click();
      URL.revokeObjectURL(url);
    } catch (e) {
      error = e instanceof Error ? e.message : String(e);
    }
  }

  onMount(refresh);
</script>

<svelte:head>
  <title>决策智能 · Ontic</title>
</svelte:head>

<section>
  <header class="page-head">
    <h1>决策智能</h1>
    <p class="muted">
      决策是一等对象，不是日志行：记录「谁、为什么、什么结果、置信度」，用因果链连起来，
      追溯因果祖先、看下游影响，全部确定性计算，可导出 PROV-O 给监管。
    </p>
    <div class="toolbar">
      <button class="ghost" onclick={downloadProv}>导出 PROV-O</button>
      <span class="pill">{decisions.length} 条决策</span>
    </div>
  </header>

  {#if message}<p class="notice ok">{message}</p>{/if}
  {#if error}<p class="notice err">{error}</p>{/if}

  <div class="grid">
    <section class="panel">
      <h2>记录决策</h2>
      <form onsubmit={(e) => { e.preventDefault(); record(); }}>
        <input bind:value={form.category} placeholder="分类，如 vendor_selection" required />
        <input bind:value={form.outcome} placeholder="结果，如 selected_aws" required />
        <input bind:value={form.scenario} placeholder="场景（可选）" />
        <input bind:value={form.reasoning} placeholder="推理依据（可选）" />
        <div class="row">
          <input bind:value={form.confidence} type="number" min="0" max="1" step="0.01" placeholder="置信度 0~1（可选）" />
          <input bind:value={form.decision_maker} placeholder="决策人（可选）" />
        </div>
        <button class="primary" disabled={busy}>记录</button>
      </form>

      <h2>决策清单</h2>
      <ul>
        {#each decisions as d (d.id)}
          <li class:selected={d.id === selectedId}>
            <button class="item" onclick={() => selectDecision(d.id)}>
              <span class="name">{d.category}</span>
              <span class="outcome">{d.outcome}</span>
              {#if d.confidence !== null}<span class="muted small">{(d.confidence * 100).toFixed(0)}%</span>{/if}
            </button>
          </li>
        {/each}
      </ul>
      {#if decisions.length === 0}<p class="muted small">暂无决策。</p>{/if}
    </section>

    <section class="panel">
      {#if selected}
        <h2>{selected.category} · {selected.outcome}</h2>
        <dl class="kv">
          <dt>决策人</dt><dd>{selected.decision_maker ?? '—'}</dd>
          <dt>置信度</dt><dd>{selected.confidence !== null ? (selected.confidence * 100).toFixed(0) + '%' : '—'}</dd>
          <dt>场景</dt><dd>{selected.scenario || '—'}</dd>
          <dt>推理依据</dt><dd>{selected.reasoning || '—'}</dd>
        </dl>

        {#if compliance}
          <div class:ok={compliance.compliant} class:bad={!compliance.compliant} class="compliance">
            {#if compliance.compliant}
              合规 ✓
            {:else}
              不合规：{compliance.violations.join('；')}
            {/if}
          </div>
        {/if}

        <h2>因果链</h2>
        <div class="links">
          <h3>因果祖先（chain）</h3>
          {#if chain && chain.nodes.length > 1}
            <ul>
              {#each chain.nodes as n (n.id)}
                {#if n.id !== selected.id}
                  <li>{label(n.id)}</li>
                {/if}
              {/each}
            </ul>
            {#if chain.links.length > 0}
              <ul class="edge-list">
                {#each chain.links as link (link.source + link.target + link.relationship_type)}
                  <li class="edge">{label(link.source)} <span class="arrow">—{link.relationship_type}→</span> {label(link.target)}</li>
                {/each}
              </ul>
            {/if}
          {:else}
            <p class="muted small">无上游决策。</p>
          {/if}
        </div>

        <div class="links">
          <h3>下游影响（impact）</h3>
          {#if impact && impact.nodes.length > 1}
            <ul>
              {#each impact.nodes as n (n.id)}
                {#if n.id !== selected.id}
                  <li>{label(n.id)}</li>
                {/if}
              {/each}
            </ul>
          {:else}
            <p class="muted small">无下游影响。</p>
          {/if}
        </div>
      {:else}
        <p class="muted small">点选一条决策查看详情、因果链与合规状态。</p>
      {/if}
    </section>

    <section class="panel">
      <h2>添加因果链</h2>
      <form onsubmit={(e) => { e.preventDefault(); addLink(); }}>
        <select bind:value={linkForm.source} required>
          <option value="" disabled>源决策（因）</option>
          {#each decisions as d (d.id)}<option value={d.id}>{label(d.id)}</option>{/each}
        </select>
        <select bind:value={linkForm.target} required>
          <option value="" disabled>目标决策（果）</option>
          {#each decisions as d (d.id)}<option value={d.id}>{label(d.id)}</option>{/each}
        </select>
        <select bind:value={linkForm.type}>
          <option value="CAUSED">CAUSED · 导致</option>
          <option value="INFLUENCED">INFLUENCED · 影响</option>
          <option value="PRECEDENT_FOR">PRECEDENT_FOR · 先例</option>
        </select>
        <button class="primary" disabled={busy}>添加</button>
      </form>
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
  .toolbar {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    margin: 1rem 0;
    flex-wrap: wrap;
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
    grid-template-columns: 1fr 1fr 1fr;
    gap: 1rem;
    align-items: start;
  }
  @media (max-width: 900px) {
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
  .panel h3 {
    font-size: 0.85rem;
    color: #374151;
    margin: 0 0 0.4rem;
  }
  form {
    display: flex;
    flex-direction: column;
    gap: 0.5rem;
    margin-bottom: 0.75rem;
  }
  .row {
    display: flex;
    gap: 0.5rem;
  }
  input,
  select {
    padding: 0.4rem 0.5rem;
    border: 1px solid #d1d5db;
    border-radius: 6px;
    font-size: 0.85rem;
  }
  button {
    padding: 0.4rem 0.7rem;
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
  .ghost {
    background: #fff;
  }
  ul {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  li {
    padding: 0.4rem 0;
    border-top: 1px solid #f3f4f6;
    font-size: 0.88rem;
  }
  li.selected .item {
    outline: 2px solid #c7d2fe;
  }
  .item {
    display: flex;
    gap: 0.5rem;
    align-items: baseline;
    width: 100%;
    text-align: left;
    border: none;
    background: none;
    padding: 0.2rem 0.4rem;
    cursor: pointer;
    flex-wrap: wrap;
  }
  .name {
    font-weight: 600;
  }
  .outcome {
    color: #0f766e;
  }
  .kv {
    display: grid;
    grid-template-columns: auto 1fr;
    gap: 0.3rem 0.75rem;
    margin: 0 0 1rem;
    font-size: 0.85rem;
  }
  .kv dt {
    color: #6b7280;
    white-space: nowrap;
  }
  .kv dd {
    margin: 0;
    overflow-wrap: anywhere;
  }
  .compliance {
    padding: 0.5rem 0.75rem;
    border-radius: 8px;
    font-size: 0.85rem;
    margin-bottom: 1rem;
  }
  .compliance.ok {
    background: #ecfdf5;
    color: #065f46;
  }
  .compliance.bad {
    background: #fef2f2;
    color: #991b1b;
  }
  .links {
    margin-bottom: 1rem;
  }
  .edge-list {
    margin-top: 0.4rem;
  }
  .edge {
    color: #4b5563;
  }
  .arrow {
    color: #d97706;
  }
  .pill {
    display: inline-block;
    padding: 0.1rem 0.5rem;
    border-radius: 999px;
    background: #eef2ff;
    color: #4338ca;
    font-size: 0.75rem;
  }
</style>
