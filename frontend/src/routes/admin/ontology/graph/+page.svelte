<script lang="ts">
  import { onMount } from 'svelte';
  import {
    ontologyApi,
    type Constraint,
    type RelationType,
    type TermType,
    type VocabularyEntry,
  } from '$lib/api';
  import { forceLayout } from '$lib/graph';
  import { to } from '$lib/route';

  let termTypes = $state<TermType[]>([]);
  let constraints = $state<Constraint[]>([]);
  let relationTypes = $state<RelationType[]>([]);
  let vocabulary = $state<VocabularyEntry[]>([]);
  let selectedType = $state<string | null>(null);
  let hoverKey = $state<string | null>(null);

  const W = 900;
  const H = 600;

  const nodes = $derived(termTypes.map((t) => ({ key: t.value, status: t.status, term: t })));

  const edges = $derived.by(() => {
    const map = new Map<string, { source: string; target: string; labels: string[] }>();
    for (const c of constraints) {
      const k = `${c.subject_term_type}|${c.object_term_type}`;
      if (!map.has(k)) {
        map.set(k, { source: c.subject_term_type, target: c.object_term_type, labels: [] });
      }
      map.get(k)!.labels.push(c.relation_type);
    }
    return [...map.values()].map((e) => ({ ...e, label: e.labels.join(' / ') }));
  });

  const positions = $derived(
    forceLayout(
      nodes.map((n) => n.key),
      edges.map((e) => ({ source: e.source, target: e.target })),
      W,
      H,
    ),
  );

  const selected = $derived(
    selectedType ? (termTypes.find((t) => t.value === selectedType) ?? null) : null,
  );

  const constrainedRels = $derived(new Set(constraints.map((c) => c.relation_type)));
  const unconstrained = $derived(
    relationTypes.filter((r) => !constrainedRels.has(r.relation_type)),
  );

  const vocabItems = $derived.by(() => {
    const out: { concept: string; depth: number }[] = [];
    const visited = new Set<string>();
    const walk = (concept: string, depth: number) => {
      if (visited.has(concept)) return;
      visited.add(concept);
      out.push({ concept, depth });
      for (const v of vocabulary.filter((x) => x.broader === concept)) walk(v.concept, depth + 1);
    };
    for (const r of vocabulary.filter((v) => !v.broader)) walk(r.concept, 0);
    return out;
  });

  const neighborKeys = $derived.by(() => {
    const set = new Set<string>();
    const anchor = hoverKey ?? selectedType;
    if (!anchor) return set;
    for (const e of edges) {
      if (e.source === anchor) set.add(e.target);
      if (e.target === anchor) set.add(e.source);
    }
    return set;
  });

  onMount(async () => {
    const [tt, ct, rt, vt] = await Promise.all([
      ontologyApi.listTermTypes(),
      ontologyApi.listConstraints(),
      ontologyApi.listRelationTypes(),
      ontologyApi.listVocabulary(),
    ]);
    termTypes = tt.term_types;
    constraints = ct.constraints;
    relationTypes = rt.relation_types;
    vocabulary = vt.vocabulary;
  });
</script>

<svelte:head>
  <title>本体图谱 · Ontic</title>
</svelte:head>

<section>
  <header class="page-head">
    <h1>本体图谱</h1>
    <p class="muted">
      实体类型为节点，约束为带关系标签的边（subject → object）。实线 = 已确认，虚线描边 =
      草稿。悬停高亮邻居，点选看字段与描述。
    </p>
  </header>

  <div class="body">
    <div class="canvas">
      {#if nodes.length === 0}
        <p class="empty">还没有实体类型。先到<a href={to('/admin/ontology')}>本体工作台</a>定义并确认。</p>
      {:else}
        <svg viewBox="0 0 {W} {H}" preserveAspectRatio="none" style="width:100%;height:100%">
          {#each edges as e (`${e.source}|${e.target}`)}
            {@const a = positions[e.source]}
            {@const b = positions[e.target]}
            {#if a && b}
              <line
                x1={a.x} y1={a.y} x2={b.x} y2={b.y}
                stroke="#cbd5e1" stroke-width="1.5"
                marker-end="url(#arrow)"
              />
              <text class="edge-label" x={(a.x + b.x) / 2} y={(a.y + b.y) / 2} dy="-4"
                    text-anchor="middle">{e.label}</text>
            {/if}
          {/each}

          <defs>
            <marker id="arrow" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">
              <path d="M0,0 L0,6 L7,3 z" fill="#94a3b8" />
            </marker>
          </defs>

          {#each nodes as n (n.key)}
            {@const p = positions[n.key]}
            {#if p}
              {@const confirmed = n.status === 'confirmed'}
              {@const isSel = selectedType === n.key}
              {@const isNeighbor = neighborKeys.has(n.key)}
              <g
                class="node"
                class:dim={!!hoverKey && !isNeighbor && !isSel}
                onclick={() => (selectedType = n.key)}
                onkeydown={(e) => {
                  if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    selectedType = n.key;
                  }
                }}
                onpointerenter={() => (hoverKey = n.key)}
                onpointerleave={() => (hoverKey = null)}
                role="button" tabindex="0" aria-label={n.key}
              >
                <circle
                  cx={p.x} cy={p.y} r={isSel ? 16 : 12}
                  fill={confirmed ? '#6366f1' : '#fbbf24'}
                  stroke={confirmed ? '#111827' : '#f59e0b'}
                  stroke-width={isSel ? 2.5 : confirmed ? 1.5 : 2}
                  stroke-dasharray={confirmed ? undefined : '4 3'}
                />
                <text class="node-label" class:active={isSel} x={p.x} y={p.y - 20}
                      text-anchor="middle">{n.key}</text>
              </g>
            {/if}
          {/each}
        </svg>
      {/if}
    </div>

    <aside class="detail">
      {#if selected}
        <h2>{selected.value}</h2>
        <span class="pill" class:draft={selected.status === 'draft'}>{selected.status}</span>
        {#if selected.description}<p class="muted small">{selected.description}</p>{/if}
        {#if Object.keys(selected.extra_fields ?? {}).length > 0}
          <h3>字段</h3>
          <dl class="kv">
            {#each Object.entries(selected.extra_fields) as [k, v] (k)}
              <dt>{k}</dt><dd>{v}</dd>
            {/each}
          </dl>
        {/if}
        {#if selected.node_key_template}
          <h3>node_key 模板</h3>
          <code>{selected.node_key_template}</code>
        {/if}
      {:else}
        <p class="muted small">点选一个实体类型节点查看字段与描述。</p>
      {/if}

      <h3>无约束关系类型</h3>
      {#if unconstrained.length > 0}
        <ul>
          {#each unconstrained as r (r.relation_type)}
            <li><code>{r.relation_type}</code></li>
          {/each}
        </ul>
      {:else}
        <p class="muted small">全部关系类型都已有约束。</p>
      {/if}

      <h3>词汇表层级</h3>
      {#if vocabItems.length > 0}
        <ul class="vocab">
          {#each vocabItems as item (item.concept)}
            <li style:padding-left={`${item.depth * 12}px`}>{item.concept}</li>
          {/each}
        </ul>
      {:else}
        <p class="muted small">暂无词汇表。</p>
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
    font-size: 0.75rem;
  }
  .body {
    display: grid;
    grid-template-columns: minmax(0, 1fr) 320px;
    gap: 1rem;
    align-items: start;
  }
  @media (max-width: 900px) {
    .body {
      grid-template-columns: 1fr;
    }
  }
  .canvas {
    background: #fff;
    border: 1px solid #e5e7eb;
    border-radius: 10px;
    height: 620px;
    overflow: hidden;
  }
  .empty {
    color: #6b7280;
    padding: 2rem;
    font-size: 0.9rem;
  }
  .empty a {
    color: #1d4ed8;
  }
  .node {
    cursor: pointer;
  }
  .node-label {
    font-size: 12px;
    fill: #334155;
    pointer-events: none;
    user-select: none;
  }
  .node-label.active {
    fill: #111827;
    font-weight: 700;
  }
  .edge-label {
    font-size: 10px;
    fill: #94a3b8;
    pointer-events: none;
    user-select: none;
  }
  .dim {
    opacity: 0.2;
  }
  .detail {
    background: #fff;
    border: 1px solid #e5e7eb;
    border-radius: 10px;
    padding: 1.1rem;
  }
  .detail h2 {
    font-size: 1.1rem;
    margin: 0 0 0.5rem;
  }
  .detail h3 {
    font-size: 0.85rem;
    color: #374151;
    margin: 1rem 0 0.5rem;
  }
  .pill {
    display: inline-block;
    padding: 0.1rem 0.5rem;
    border-radius: 999px;
    background: #e0e7ff;
    color: #3730a3;
    font-size: 0.75rem;
  }
  .pill.draft {
    background: #fef3c7;
    color: #92400e;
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
  }
  .kv dd {
    margin: 0;
  }
  ul {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  li {
    padding: 0.3rem 0;
    font-size: 0.85rem;
  }
  .vocab li {
    border-left: 1px solid #e5e7eb;
    padding-left: 8px;
    margin-left: 2px;
  }
  code {
    background: #f3f4f6;
    padding: 0.05rem 0.35rem;
    border-radius: 4px;
    font-size: 0.82rem;
  }
</style>
