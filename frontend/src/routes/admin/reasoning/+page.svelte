<script lang="ts">
  import { onMount } from 'svelte';
  import {
    entitiesApi,
    reasoningApi,
    type Derivation,
    type Fact,
    type ReasoningRule,
  } from '$lib/api';

  let rules = $state<ReasoningRule[]>([]);
  let derivations = $state<Derivation[]>([]);
  let factById = $state<Map<string, Fact>>(new Map());
  let message = $state('');
  let error = $state('');
  let busy = $state(false);

  let newRule = $state({ name: '', head: '', body: '', description: '' });

  function factLabel(id: string, fallback: string): string {
    const f = factById.get(id);
    return f ? `${f.subject} -[${f.predicate}]-> ${f.object}` : fallback;
  }

  async function refresh() {
    const [r, d, f] = await Promise.all([
      reasoningApi.listRules(),
      reasoningApi.listDerivations(),
      entitiesApi.listFacts(),
    ]);
    rules = r.rules;
    derivations = d.derivations;
    factById = new Map(f.facts.map((x) => [x.id, x]));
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

  function addRule() {
    const body = newRule.body
      .split(/[,，\s]+/)
      .map((s) => s.trim())
      .filter(Boolean);
    run(
      () =>
        reasoningApi.createRule({
          name: newRule.name,
          head: newRule.head,
          body,
          description: newRule.description || undefined,
        }),
      '已保存规则',
    );
    newRule = { name: '', head: '', body: '', description: '' };
  }

  onMount(refresh);
</script>

<svelte:head>
  <title>推理工作台 · Ontic</title>
</svelte:head>

<section>
  <header class="page-head">
    <h1>推理工作台</h1>
    <p class="muted">
      确定性前向链推理，LLM 不参与。规则形如「head ← body 关系链」：
      <code>IS_LOCATED_IN ← [IS_LOCATED_IN, IS_LOCATED_IN]</code> 表示传递闭包。
      每条推断物化进图（derived 标记）并带推导路径。
    </p>
    <div class="toolbar">
      <button class="primary" onclick={() => run(() => reasoningApi.run(), '推理已运行')} disabled={busy}>
        运行推理
      </button>
      <span class="pill">{rules.length} 条规则 · {derivations.length} 条派生事实</span>
    </div>
  </header>

  {#if message}<p class="notice ok">{message}</p>{/if}
  {#if error}<p class="notice err">{error}</p>{/if}

  <div class="grid">
    <section class="panel">
      <h2>规则</h2>
      <form onsubmit={(e) => { e.preventDefault(); addRule(); }}>
        <input bind:value={newRule.name} placeholder="规则名，如 loc_trans" required />
        <input bind:value={newRule.head} placeholder="结论谓词，如 IS_LOCATED_IN" required />
        <input bind:value={newRule.body} placeholder="前提关系链，逗号分隔，如 IS_LOCATED_IN, IS_LOCATED_IN" required />
        <input bind:value={newRule.description} placeholder="描述（可选）" />
        <button class="primary" disabled={busy}>添加规则</button>
      </form>

      <ul>
        {#each rules as r (r.name)}
          <li>
            <span class="name">{r.name}</span>
            <code class="rule">{r.head} ← [{r.body.join(', ')}]</code>
            {#if r.description}<span class="muted small">{r.description}</span>{/if}
            <button class="danger" onclick={() => run(() => reasoningApi.deleteRule(r.name), '已删除规则')}>删</button>
          </li>
        {/each}
      </ul>
      {#if rules.length === 0}<p class="muted small">暂无规则。先在本体工作台确认关系类型，再添加规则。</p>{/if}
    </section>

    <section class="panel">
      <h2>派生事实与推导路径</h2>
      <ul>
        {#each derivations as d (d.fact_id)}
          <li>
            <div class="fact">
              <span class="name">{d.subject}</span>
              <span class="predicate">{d.predicate}</span>
              <span class="object">{String(d.object)}</span>
              <span class="pill small">derived</span>
            </div>
            {#if d.valid_from || d.valid_to}
              <span class="meta">
                有效：{d.valid_from ? new Date(d.valid_from).toLocaleDateString() : '—'}
                → {d.valid_to ? new Date(d.valid_to).toLocaleDateString() : '—'}
              </span>
            {/if}
            <details>
              <summary>推导路径</summary>
              <p class="derivation">
                规则 <code>{d.rule_name}</code>：
                {#each d.premises as pid, i (pid + i)}
                  <span>{factLabel(pid, pid)}</span>{#if i < d.premises.length - 1}<span class="arrow"> → </span>{/if}
                {/each}
              </p>
            </details>
          </li>
        {/each}
      </ul>
      {#if derivations.length === 0}<p class="muted small">暂无派生事实。添加规则后点「运行推理」。</p>{/if}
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
  form {
    display: flex;
    flex-direction: column;
    gap: 0.5rem;
    margin-bottom: 0.75rem;
  }
  input {
    padding: 0.4rem 0.5rem;
    border: 1px solid #d1d5db;
    border-radius: 6px;
    font-size: 0.85rem;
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
    display: flex;
    flex-direction: column;
    gap: 0.35rem;
    align-items: flex-start;
  }
  .name {
    font-weight: 600;
  }
  .rule {
    background: #f3f4f6;
    padding: 0.1rem 0.4rem;
    border-radius: 4px;
    font-size: 0.8rem;
  }
  .fact {
    display: flex;
    gap: 0.4rem;
    flex-wrap: wrap;
    align-items: center;
  }
  .predicate {
    color: #4338ca;
  }
  .object {
    color: #0f766e;
    overflow-wrap: anywhere;
  }
  .derivation {
    margin: 0.3rem 0 0;
    color: #4b5563;
    font-size: 0.8rem;
  }
  .arrow {
    color: #d97706;
  }
  .meta {
    color: #9ca3af;
    font-size: 0.72rem;
  }
  .pill {
    display: inline-block;
    padding: 0.1rem 0.5rem;
    border-radius: 999px;
    background: #eef2ff;
    color: #4338ca;
    font-size: 0.75rem;
  }
  .pill.small {
    margin-left: 0.25rem;
  }
  code {
    background: #f3f4f6;
    padding: 0.05rem 0.35rem;
    border-radius: 4px;
    font-size: 0.82rem;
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
  .danger {
    color: #b91c1c;
    border-color: #fecaca;
  }
</style>
