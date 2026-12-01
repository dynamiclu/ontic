<script lang="ts">
  import { onMount } from 'svelte';
  import {
    entitiesApi,
    graphApi,
    provenanceApi,
    type Fact,
    type ProvenanceRecord,
    type Term,
  } from '$lib/api';
  import {
    buildGraph,
    factsActiveAt,
    factsForNode,
    pathEdgeIds,
    temporalBounds,
    termTypeColor,
  } from '$lib/graph';
  import { CanvasGraph } from '$lib/canvas';
  import { to } from '$lib/route';

  let terms = $state<Term[]>([]);
  let relationFacts = $state<Fact[]>([]); // 图后端：拓扑边
  let facts = $state<Fact[]>([]); // 镜像：全部事实（含属性事实，供详情/溯源）
  let provMap = $state<Map<string, ProvenanceRecord>>(new Map());
  let error = $state('');
  let loading = $state(true);

  // 交互状态
  let query = $state('');
  let showLabels = $state(true);
  let selectedKey = $state<string | null>(null);
  let pathTarget = $state('');
  let temporalOn = $state(false);
  let scrubberMs = $state(0);
  let egoDepth = $state(0); // 0 = 全图

  // 画布
  let container = $state<HTMLDivElement | null>(null);
  let canvasGraph: CanvasGraph | null = null;

  // 全量图（节点全集 + 图后端的关系边，供详情与遍历）。
  const fullGraph = $derived.by(() => buildGraph(terms, relationFacts));

  // 时间过滤后的活动关系 → 活动图（节点不变，边随 time 变化）。
  const bounds = $derived.by(() => temporalBounds(relationFacts));
  const activeGraph = $derived.by(() => {
    const active = temporalOn ? factsActiveAt(relationFacts, scrubberMs) : relationFacts;
    return buildGraph(terms, active);
  });

  const termTypes = $derived.by(() => [...new Set(fullGraph.nodes.map((n) => n.termType))].sort());
  const colorFor = (type: string) => termTypeColor(type, termTypes);

  // 路径查找走图后端 /graph/path（服务端最短路径）。
  let pathKeys = $state<string[]>([]);
  $effect(() => {
    if (selectedKey && pathTarget && selectedKey !== pathTarget) {
      let cancelled = false;
      graphApi
        .path(selectedKey, pathTarget)
        .then((res) => {
          if (!cancelled) pathKeys = res.path ?? [];
        })
        .catch(() => {
          if (!cancelled) pathKeys = [];
        });
      return () => {
        cancelled = true;
      };
    }
    pathKeys = [];
  });

  // 下拉选中某个实体、但还没点过任何节点时：把该实体当作「定位选中」，高亮其邻居。
  $effect(() => {
    if (pathTarget && !selectedKey) {
      selectedKey = pathTarget;
    }
  });

  // 下拉选中目标时清空搜索词，保证目标/路径在图中可见（不被搜索过滤掉）。
  $effect(() => {
    if (pathTarget) {
      query = '';
    }
  });
  const pathEdgeIdSet = $derived.by(() => pathEdgeIds(activeGraph.edges, pathKeys));

  // ego 子图键集合（走图后端 /graph/neighbors，时间感知）。
  let egoKeys = $state<Set<string> | null>(null);
  $effect(() => {
    if (egoDepth > 0 && selectedKey) {
      let cancelled = false;
      const at = temporalOn ? new Date(scrubberMs).toISOString() : undefined;
      graphApi
        .neighbors(selectedKey, egoDepth, at)
        .then((res) => {
          if (!cancelled) egoKeys = new Set(res.neighbors);
        })
        .catch(() => {
          if (!cancelled) egoKeys = null;
        });
      return () => {
        cancelled = true;
      };
    }
    egoKeys = null;
  });

  // 可见节点：ego 优先，否则按搜索过滤，否则全量。
  const visibleNodes = $derived.by(() => {
    const ego = egoKeys;
    if (ego) {
      return activeGraph.nodes.filter((n) => ego.has(n.key));
    }
    const q = query.trim().toLowerCase();
    if (!q) return activeGraph.nodes;
    const matched = activeGraph.nodes.filter(
      (n) =>
        n.label.toLowerCase().includes(q) ||
        n.key.toLowerCase().includes(q) ||
        n.termType.toLowerCase().includes(q),
    );
    if (matched.length === 0) return [];
    const keep = new Set(matched.map((n) => n.key));
    for (const e of activeGraph.edges) {
      if (keep.has(e.source)) keep.add(e.target);
      if (keep.has(e.target)) keep.add(e.source);
    }
    return activeGraph.nodes.filter((n) => keep.has(n.key));
  });

  const visibleEdges = $derived.by(() => {
    const keys = new Set(visibleNodes.map((n) => n.key));
    return activeGraph.edges.filter((e) => keys.has(e.source) && keys.has(e.target));
  });

  const selected = $derived.by(() =>
    selectedKey ? (fullGraph.nodeMap.get(selectedKey) ?? null) : null,
  );

  // Canvas 渲染：数据变化时重建布局 + 适应视图；选中/路径变化时轻量重绘。
  $effect(() => {
    const el = container;
    if (!el) return;
    if (!canvasGraph) canvasGraph = new CanvasGraph(el);
    canvasGraph.setData(
      visibleNodes.map((n) => ({ key: n.key, label: n.label, type: n.termType })),
      visibleEdges.map((e) => ({
        source: e.source,
        target: e.target,
        predicate: e.predicate,
        factId: e.fact.id,
      })),
      colorFor,
      { onSelect: (key) => (selectedKey = key) },
    );
  });

  // 选中/路径变化时只做轻量高亮，不重排。
  $effect(() => {
    canvasGraph?.setHighlight(selectedKey, pathKeys, pathEdgeIdSet);
  });

  // 边标签开关。
  $effect(() => {
    canvasGraph?.setShowLabels(showLabels);
  });

  function zoomIn() {
    canvasGraph?.zoomIn();
  }
  function zoomOut() {
    canvasGraph?.zoomOut();
  }
  function fitView() {
    canvasGraph?.fitView();
  }

  async function refresh() {
    loading = true;
    error = '';
    try {
      const [t, g, f, p] = await Promise.all([
        graphApi.listTerms(),
        graphApi.listFacts(),
        entitiesApi.listFacts(),
        provenanceApi.list(),
      ]);
      terms = t.terms;
      relationFacts = g.facts;
      facts = f.facts;
      provMap = new Map(p.provenance.map((r) => [r.id, r]));
      if (selectedKey && !fullGraph.nodeMap.has(selectedKey)) selectedKey = null;
    } catch (e) {
      error = e instanceof Error ? e.message : String(e);
    } finally {
      loading = false;
    }
  }

  function handleResize() {
    canvasGraph?.fitView();
  }

  onMount(() => {
    window.addEventListener('resize', handleResize);
    refresh();
    return () => window.removeEventListener('resize', handleResize);
  });

  function resetFilters() {
    query = '';
    pathTarget = '';
    temporalOn = false;
    egoDepth = 0;
  }

  function toggleTemporal() {
    temporalOn = !temporalOn;
    if (temporalOn && bounds) {
      scrubberMs = bounds.max;
    }
  }

  // ---- 详情面板数据 ----
  const selectedFacts = $derived.by(() =>
    selectedKey ? factsForNode(selectedKey, facts) : [],
  );

  function provOf(f: Fact): ProvenanceRecord | undefined {
    return f.provenance_id ? provMap.get(f.provenance_id) : undefined;
  }

  function nodeLabel(key: string): string {
    const n = fullGraph.nodeMap.get(key);
    return n ? n.label : key;
  }

  function factObjectLabel(f: Fact): string {
    if (f.object === null || f.object === undefined) return '—';
    const node = fullGraph.nodeMap.get(String(f.object));
    return node ? `${node.label} (${node.termType})` : String(f.object);
  }

  function fmtTime(iso: string | null | undefined): string {
    if (!iso) return '—';
    return new Date(iso).toLocaleString();
  }

  function fmtShort(ms: number): string {
    return new Date(ms).toLocaleDateString();
  }
</script>

<svelte:head>
  <title>知识浏览器 · Ontic</title>
</svelte:head>

<section class="explorer">
  <header class="page-head">
    <h1>知识浏览器</h1>
    <p class="muted">
      以图为单位的探索视图：节点是实体（按类型着色），边是关系事实。点选节点看详情与溯源；
      悬停高亮邻居；支持路径追踪、双时态时间轴、ego 聚焦与搜索。
    </p>

    <div class="toolbar">
      <input
        class="search"
        bind:value={query}
        placeholder="搜索实体名 / node_key / 类型…"
        aria-label="搜索实体"
      />

      <select class="select" bind:value={pathTarget} aria-label="路径目标">
        <option value="">路径追踪：选择目标…</option>
        {#each fullGraph.nodes as n (n.key)}
          {#if n.key !== selectedKey}
            <option value={n.key}>{n.label}</option>
          {/if}
        {/each}
      </select>

      <label class="toggle">
        <input type="checkbox" bind:checked={showLabels} /> 边标签
      </label>

      <label class="toggle">
        <input type="checkbox" checked={temporalOn} onchange={toggleTemporal} /> 时间轴
      </label>

      <label class="stepper">
        聚焦深度
        <input type="number" min="0" max="5" bind:value={egoDepth} disabled={!selectedKey} />
      </label>

      <button class="ghost" onclick={resetFilters}>重置</button>
      <span class="pill">{fullGraph.nodes.length} 实体 · {activeGraph.edges.length} 关系</span>
    </div>

    {#if temporalOn}
      <div class="timeline">
        {#if bounds}
          <span class="tl-label">{fmtShort(scrubberMs)}</span>
          <input
            type="range"
            min={bounds.min}
            max={bounds.max}
            step={Math.max(1, Math.round((bounds.max - bounds.min) / 200))}
            bind:value={scrubberMs}
          />
          <span class="tl-label muted">显示该时刻仍有效的关系</span>
        {:else}
          <span class="muted small">暂无带 valid_time 的事实，无法做时间过滤。</span>
        {/if}
      </div>
    {/if}

    {#if termTypes.length > 0}
      <div class="legend">
        <span class="legend-label">类型配色</span>
        {#each termTypes as t (t)}
          <span class="legend-item">
            <span class="legend-dot" style:background={colorFor(t)}></span>{t}
          </span>
        {/each}
      </div>
    {/if}
  </header>

  {#if error}<p class="notice err">{error}</p>{/if}

  <div class="body">
    <div class="canvas">
      <div class="sigma" bind:this={container}></div>
      {#if loading}
        <p class="empty overlay">加载中…</p>
      {:else if fullGraph.nodes.length === 0}
        <p class="empty overlay">
          还没有实体。先在 <a href={to('/admin/ontology')}>本体工作台</a> 确认 schema，
          再到 <a href={to('/admin/entities')}>实体浏览</a> 创建实体与事实。
        </p>
      {:else if visibleNodes.length === 0}
        <p class="empty overlay">没有匹配「{query}」的实体。</p>
      {/if}

      <div class="zoom-controls">
        <button onclick={zoomIn} aria-label="放大">+</button>
        <button onclick={zoomOut} aria-label="缩小">−</button>
        <button onclick={fitView} aria-label="适应视图">⌖</button>
      </div>
    </div>

    <aside class="detail">
      {#if selected}
        <h2>{selected.label}</h2>
        <dl class="kv">
          <dt>类型</dt><dd><span class="dot" style:background={colorFor(selected.termType)}></span>{selected.termType}</dd>
          <dt>node_key</dt><dd><code>{selected.key}</code></dd>
          <dt>来源</dt><dd>{selected.term.source}</dd>
          <dt>创建时间</dt><dd>{fmtTime(selected.term.created_at)}</dd>
        </dl>

        {#if pathKeys.length >= 2}
          <h3>路径（{pathKeys.length - 1} 跳）</h3>
          <ol class="path">
            {#each pathKeys as key, i (key + i)}
              <li>
                <button class="path-chip" class:end={i === pathKeys.length - 1} onclick={() => (selectedKey = key)}>
                  {nodeLabel(key)}
                </button>
                {#if i < pathKeys.length - 1}<span class="arrow">→</span>{/if}
              </li>
            {/each}
          </ol>
        {/if}

        {#if Object.keys(selected.term.extra_properties ?? {}).length > 0}
          <h3>属性</h3>
          <dl class="kv">
            {#each Object.entries(selected.term.extra_properties) as [k, v] (k)}
              <dt>{k}</dt><dd>{String(v)}</dd>
            {/each}
          </dl>
        {/if}

        <h3>事实与溯源（{selectedFacts.length}）</h3>
        {#if selectedFacts.length === 0}
          <p class="muted small">暂无关联事实。</p>
        {:else}
          <ul class="facts">
            {#each selectedFacts as f (f.id)}
              {@const prov = provOf(f)}
              <li>
                <div class="fact">
                  <span class="subject">{f.subject === selectedKey ? selected.label : f.subject}</span>
                  <span class="predicate">{f.predicate}</span>
                  <span class="object">{factObjectLabel(f)}</span>
                </div>
                <div class="meta">
                  {#if f.valid_from || f.valid_to}
                    <span>有效：{fmtTime(f.valid_from)} → {fmtTime(f.valid_to)}</span>
                  {/if}
                  {#if prov}
                    <span>来源：{prov.attributed_to ?? '—'} · 活动：{prov.generated_by ?? '—'} · {prov.kind}</span>
                  {/if}
                </div>
              </li>
            {/each}
          </ul>
        {/if}
      {:else}
        <p class="muted small">
          点选一个实体节点查看详情：类型、身份键、属性，以及它的全部事实与 PROV-O 溯源。
          选中后可在上方「路径追踪」选择另一实体，画出两点间的最短路径。
        </p>
      {/if}
    </aside>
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
    font-size: 0.78rem;
  }
  .toolbar {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    margin: 1rem 0;
    flex-wrap: wrap;
  }
  .search {
    flex: 1 1 200px;
    max-width: 260px;
    padding: 0.45rem 0.6rem;
    border: 1px solid #d1d5db;
    border-radius: 6px;
    font-size: 0.85rem;
  }
  .select {
    padding: 0.45rem 0.6rem;
    border: 1px solid #d1d5db;
    border-radius: 6px;
    font-size: 0.85rem;
    max-width: 220px;
  }
  .toggle {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    font-size: 0.85rem;
    color: #4b5563;
  }
  .stepper {
    display: inline-flex;
    align-items: center;
    gap: 0.35rem;
    font-size: 0.85rem;
    color: #4b5563;
  }
  .stepper input {
    width: 52px;
    padding: 0.35rem;
    border: 1px solid #d1d5db;
    border-radius: 6px;
    font-size: 0.85rem;
  }
  .ghost {
    padding: 0.4rem 0.7rem;
    border-radius: 6px;
    border: 1px solid #d1d5db;
    background: #fff;
    font-size: 0.85rem;
    cursor: pointer;
  }
  .pill {
    display: inline-block;
    padding: 0.1rem 0.5rem;
    border-radius: 999px;
    background: #eef2ff;
    color: #4338ca;
    font-size: 0.75rem;
  }
  .timeline {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    padding: 0.5rem 0.75rem;
    background: #f8fafc;
    border: 1px solid #e5e7eb;
    border-radius: 8px;
    margin-bottom: 0.75rem;
  }
  .timeline input[type='range'] {
    flex: 1;
  }
  .tl-label {
    font-size: 0.8rem;
    color: #334155;
    white-space: nowrap;
  }
  .legend {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    flex-wrap: wrap;
    margin-bottom: 0.75rem;
    font-size: 0.8rem;
    color: #4b5563;
  }
  .legend-label {
    color: #6b7280;
    font-weight: 600;
  }
  .legend-item {
    display: inline-flex;
    align-items: center;
    gap: 0.3rem;
  }
  .legend-dot {
    width: 10px;
    height: 10px;
    border-radius: 50%;
    display: inline-block;
  }
  .notice.err {
    background: #fef2f2;
    color: #991b1b;
    padding: 0.6rem 0.9rem;
    border-radius: 8px;
    font-size: 0.9rem;
  }

  .body {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 360px;
    gap: 1rem;
    align-items: start;
  }
  @media (max-width: 900px) {
    .body {
      grid-template-columns: 1fr;
    }
  }

  .canvas {
    background: radial-gradient(ellipse at center, #ffffff 0%, #eef2f7 100%);
    border: 1px solid #e5e7eb;
    border-radius: 10px;
    height: 620px;
    position: relative;
    overflow: hidden;
  }
  .sigma {
    position: absolute;
    inset: 0;
  }
  .empty.overlay {
    position: absolute;
    inset: 0;
    margin: 0;
    display: flex;
    align-items: center;
    justify-content: center;
    text-align: center;
    background: rgba(247, 248, 250, 0.75);
    z-index: 5;
  }
  .zoom-controls {
    position: absolute;
    top: 10px;
    right: 10px;
    display: flex;
    flex-direction: column;
    gap: 4px;
    z-index: 10;
  }
  .zoom-controls button {
    width: 30px;
    height: 30px;
    border-radius: 6px;
    border: 1px solid #d1d5db;
    background: #fff;
    font-size: 1rem;
    line-height: 1;
    cursor: pointer;
  }
  .empty {
    color: #6b7280;
    padding: 2rem;
    font-size: 0.9rem;
    line-height: 1.6;
  }
  .empty a {
    color: #1d4ed8;
  }

  .detail {
    background: #fff;
    border: 1px solid #e5e7eb;
    border-radius: 10px;
    padding: 1.1rem;
    max-height: 620px;
    overflow: auto;
  }
  .detail h2 {
    font-size: 1.1rem;
    margin: 0 0 0.75rem;
  }
  .detail h3 {
    font-size: 0.85rem;
    margin: 1.1rem 0 0.5rem;
    color: #374151;
  }
  .kv {
    display: grid;
    grid-template-columns: auto 1fr;
    gap: 0.3rem 0.75rem;
    margin: 0;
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
  .dot {
    display: inline-block;
    width: 10px;
    height: 10px;
    border-radius: 50%;
    margin-right: 0.35rem;
  }
  code {
    background: #f3f4f6;
    padding: 0.05rem 0.35rem;
    border-radius: 4px;
    font-size: 0.82rem;
  }
  .facts {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  .facts li {
    padding: 0.5rem 0;
    border-top: 1px solid #f3f4f6;
    font-size: 0.82rem;
  }
  .fact {
    display: flex;
    gap: 0.4rem;
    flex-wrap: wrap;
  }
  .subject {
    font-weight: 600;
  }
  .predicate {
    color: #4338ca;
  }
  .object {
    color: #0f766e;
    overflow-wrap: anywhere;
  }
  .meta {
    margin-top: 0.25rem;
    color: #9ca3af;
    font-size: 0.72rem;
    display: flex;
    flex-direction: column;
    gap: 0.1rem;
  }
  .path {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0.25rem;
    font-size: 0.8rem;
  }
  .path li {
    display: inline-flex;
    align-items: center;
    gap: 0.25rem;
  }
  .path-chip {
    padding: 0.2rem 0.5rem;
    border-radius: 999px;
    border: 1px solid #fcd34d;
    background: #fffbeb;
    color: #92400e;
    font-size: 0.78rem;
    cursor: pointer;
  }
  .path-chip.end {
    background: #fef3c7;
    font-weight: 700;
  }
  .arrow {
    color: #d97706;
  }
</style>
