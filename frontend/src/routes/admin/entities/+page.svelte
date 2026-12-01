<script lang="ts">
  import { onMount } from 'svelte';
  import { entitiesApi, ontologyApi, type Fact, type Term, type TermType } from '$lib/api';

  let terms = $state<Term[]>([]);
  let facts = $state<Fact[]>([]);
  let termTypes = $state<TermType[]>([]);
  let termsTotal = $state(0);
  let factsTotal = $state(0);
  let termsPage = $state(0);
  let factsPage = $state(0);
  const PAGE = 50;
  let message = $state('');
  let error = $state('');
  let busy = $state(false);

  let newTerm = $state({ node_key: '', standard_name: '', term_type: '' });
  let newFact = $state({ subject: '', predicate: '', object: '' });

  const termsPages = $derived(Math.max(1, Math.ceil(termsTotal / PAGE)));
  const factsPages = $derived(Math.max(1, Math.ceil(factsTotal / PAGE)));

  async function refresh() {
    const [t, f, tt] = await Promise.all([
      entitiesApi.listTerms(undefined, PAGE, termsPage * PAGE),
      entitiesApi.listFacts(PAGE, factsPage * PAGE),
      ontologyApi.listTermTypes('confirmed'),
    ]);
    terms = t.terms;
    facts = f.facts;
    termsTotal = t.total;
    factsTotal = f.total;
    termTypes = tt.term_types;
  }

  function goTerms(p: number) {
    termsPage = Math.max(0, Math.min(p, termsPages - 1));
    refresh();
  }

  function goFacts(p: number) {
    factsPage = Math.max(0, Math.min(p, factsPages - 1));
    refresh();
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

  onMount(refresh);
</script>

<svelte:head>
  <title>实体浏览 · Ontic</title>
</svelte:head>

<section>
  <header class="page-head">
    <h1>实体浏览</h1>
    <p class="muted">实体用 node_key 作身份键；每条属性/关系是双时态事实，写操作自动落 PROV-O 溯源。</p>
  </header>

  {#if message}<p class="notice ok">{message}</p>{/if}
  {#if error}<p class="notice err">{error}</p>{/if}

  <div class="grid">
    <section class="panel">
      <h2>新建实体</h2>
      <form
        onsubmit={(e) => {
          e.preventDefault();
          run(
            () =>
              entitiesApi.upsertTerm({
                node_key: newTerm.node_key || undefined,
                standard_name: newTerm.standard_name,
                term_type: newTerm.term_type,
              }),
            '已保存实体',
          );
          newTerm = { node_key: '', standard_name: '', term_type: '' };
        }}
      >
        <input bind:value={newTerm.standard_name} placeholder="标准名，如 Alice" required />
        <input bind:value={newTerm.node_key} placeholder="node_key（留空则用标准名）" />
        <select bind:value={newTerm.term_type} required>
          <option value="" disabled>选择实体类型（已确认）</option>
          {#each termTypes as t (t.value)}
            <option value={t.value}>{t.value}</option>
          {/each}
        </select>
        <button class="primary" disabled={busy}>保存</button>
      </form>

      <h2>实体清单</h2>
      <ul>
        {#each terms as t (t.node_key)}
          <li>
            <span class="name">{t.standard_name}</span>
            <span class="muted small">{t.node_key}</span>
            <span class="pill small">{t.term_type}</span>
          </li>
        {/each}
      </ul>
      {#if terms.length === 0}<p class="muted small">暂无实体。</p>{/if}
      <div class="pager">
        <button class="pg" disabled={termsPage === 0} onclick={() => goTerms(termsPage - 1)}>‹ 上一页</button>
        <span class="muted small">{termsPage + 1} / {termsPages} · 共 {termsTotal} 条</span>
        <button class="pg" disabled={termsPage >= termsPages - 1} onclick={() => goTerms(termsPage + 1)}>下一页 ›</button>
      </div>
    </section>

    <section class="panel">
      <h2>新建事实</h2>
      <form
        onsubmit={(e) => {
          e.preventDefault();
          const parsed = newFact.object.trim() === '' ? null : Number.isNaN(Number(newFact.object)) ? newFact.object : Number(newFact.object);
          run(() => entitiesApi.writeFact({ subject: newFact.subject, predicate: newFact.predicate, object: parsed }), '已写事实');
          newFact = { subject: '', predicate: '', object: '' };
        }}
      >
        <input bind:value={newFact.subject} placeholder="主体 node_key" required />
        <input bind:value={newFact.predicate} placeholder="谓词 / 属性名" required />
        <input bind:value={newFact.object} placeholder="值（数字会自动当数值）" />
        <button class="primary" disabled={busy}>写入</button>
      </form>

      <h2>事实清单</h2>
      <ul>
        {#each facts as f (f.id)}
          <li>
            <span class="name">{f.subject}</span> · {f.predicate} = <code>{String(f.object)}</code>
            <span class="muted small">{new Date(f.recorded_at).toLocaleString()}</span>
          </li>
        {/each}
      </ul>
      {#if facts.length === 0}<p class="muted small">暂无事实。</p>{/if}
      <div class="pager">
        <button class="pg" disabled={factsPage === 0} onclick={() => goFacts(factsPage - 1)}>‹ 上一页</button>
        <span class="muted small">{factsPage + 1} / {factsPages} · 共 {factsTotal} 条</span>
        <button class="pg" disabled={factsPage >= factsPages - 1} onclick={() => goFacts(factsPage + 1)}>下一页 ›</button>
      </div>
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
  }
  @media (max-width: 760px) {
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
    margin: 1rem 0 0.75rem;
  }
  .pager {
    display: flex;
    align-items: center;
    gap: 0.6rem;
    margin-top: 0.75rem;
    padding-top: 0.6rem;
    border-top: 1px solid #f3f4f6;
  }
  .pg {
    padding: 0.25rem 0.6rem;
    border: 1px solid #e2e8f0;
    border-radius: 6px;
    background: #fff;
    font-size: 0.8rem;
    cursor: pointer;
  }
  .pg:disabled {
    opacity: 0.45;
    cursor: default;
  }
  .panel h2:first-child {
    margin-top: 0;
  }
  form {
    display: flex;
    gap: 0.5rem;
    margin-bottom: 0.75rem;
    flex-wrap: wrap;
  }
  input,
  select {
    flex: 1 1 120px;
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
    display: flex;
    align-items: center;
    gap: 0.5rem;
    padding: 0.4rem 0;
    border-top: 1px solid #f3f4f6;
    font-size: 0.9rem;
    flex-wrap: wrap;
  }
  .name {
    font-weight: 600;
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
</style>
