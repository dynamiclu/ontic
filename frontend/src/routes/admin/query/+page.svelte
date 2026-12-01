<script lang="ts">
  import {
    queryApi,
    type DatalogDerivation,
    type Fact,
    type SparqlResult,
    type TemporalState,
  } from '$lib/api';

  let datalogProgram = $state(
    'IS_DESCENDANT_OF(?X, ?Y) :- IS_PARENT_OF(?X, ?Y)\n' +
      'IS_DESCENDANT_OF(?X, ?Z) :- IS_PARENT_OF(?X, ?Y), IS_DESCENDANT_OF(?Y, ?Z)\n',
  );
  let datalogOut = $state<DatalogDerivation[]>([]);

  let sparqlQuery = $state(
    'PREFIX ontokb: <urn:ontic:>\nSELECT ?s ?p ?o WHERE { ?s ?p ?o } LIMIT 50\n',
  );
  let sparqlOut = $state<SparqlResult | null>(null);

  let at = $state('2020-01-01T00:00:00');
  let temporalOut = $state<TemporalState | null>(null);

  let message = $state('');
  let error = $state('');
  let busy = $state(false);

  async function run<T>(fn: () => Promise<T>, ok: string, set: (v: T) => void) {
    busy = true;
    error = '';
    message = '';
    try {
      const r = await fn();
      set(r);
      message = ok;
    } catch (e) {
      error = e instanceof Error ? e.message : String(e);
    } finally {
      busy = false;
    }
  }

  function runDatalog() {
    run(
      () => queryApi.datalog(datalogProgram),
      'Datalog 已运行',
      (r) => (datalogOut = r.derivations),
    );
  }

  function runSparql() {
    run(() => queryApi.sparql(sparqlQuery), 'SPARQL 已运行', (r) => (sparqlOut = r));
  }

  function runTemporal() {
    const iso = at.includes('T') ? at : at + 'T00:00:00';
    run(() => queryApi.temporalState(iso), '已快照', (r) => (temporalOut = r));
  }

  function factLabel(f: Fact): string {
    return `${f.subject} -[${f.predicate}]-> ${f.object}`;
  }
</script>

<svelte:head>
  <title>推理查询 · Ontic</title>
</svelte:head>

<section>
  <header class="page-head">
    <h1>推理查询</h1>
    <p class="muted">
      确定性推理广度：Datalog 递归规则、SPARQL 标准查询、时间旅行快照（state_at）。
      都是纯计算，结果不落库。
    </p>
  </header>

  {#if message}<p class="notice ok">{message}</p>{/if}
  {#if error}<p class="notice err">{error}</p>{/if}

  <div class="grid">
    <section class="panel">
      <h2>Datalog</h2>
      <textarea bind:value={datalogProgram} rows={5} spellcheck="false"></textarea>
      <button class="primary" disabled={busy} onclick={runDatalog}>运行</button>
      <ul>
        {#each datalogOut as d (`${d.subject}|${d.predicate}|${d.object}`)}
          <li>
            <span class="name">{d.subject}</span> <span class="predicate">{d.predicate}</span>{' '}
            <span class="object">{String(d.object)}</span>
            <span class="muted small">（{d.rule_name}）</span>
          </li>
        {/each}
      </ul>
      {#if datalogOut.length === 0}<p class="muted small">无推导结果。</p>{/if}
    </section>

    <section class="panel">
      <h2>SPARQL</h2>
      <textarea bind:value={sparqlQuery} rows={5} spellcheck="false"></textarea>
      <button class="primary" disabled={busy} onclick={runSparql}>运行</button>
      {#if sparqlOut}
        {#if sparqlOut.type === 'ASK'}
          <p class="muted">{sparqlOut.answer ? 'true' : 'false'}</p>
        {:else}
          <div class="table-wrap">
            <table>
              <thead>
                <tr>{#each sparqlOut.vars ?? [] as v (v)}<th>{v}</th>{/each}</tr>
              </thead>
              <tbody>
                {#each sparqlOut.bindings ?? [] as row, i (i)}
                  <tr>
                    {#each sparqlOut.vars ?? [] as v (v)}<td>{String(row[v] ?? '')}</td>{/each}
                  </tr>
                {/each}
              </tbody>
            </table>
          </div>
        {/if}
      {/if}
    </section>

    <section class="panel">
      <h2>时间旅行（state_at）</h2>
      <input type="datetime-local" bind:value={at} />
      <button class="primary" disabled={busy} onclick={runTemporal}>快照</button>
      {#if temporalOut}
        <p class="muted small">截至 {temporalOut.at}，有效事实 {temporalOut.fact_count} 条。</p>
        <ul>
          {#each temporalOut.facts as f (f.id)}
            <li>{factLabel(f)}</li>
          {/each}
        </ul>
      {/if}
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
  textarea {
    width: 100%;
    box-sizing: border-box;
    padding: 0.5rem;
    border: 1px solid #d1d5db;
    border-radius: 6px;
    font-family: ui-monospace, monospace;
    font-size: 0.8rem;
    margin-bottom: 0.5rem;
    resize: vertical;
  }
  input {
    padding: 0.4rem 0.5rem;
    border: 1px solid #d1d5db;
    border-radius: 6px;
    font-size: 0.85rem;
    margin-bottom: 0.5rem;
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
  ul {
    list-style: none;
    margin: 0.5rem 0 0;
    padding: 0;
  }
  li {
    padding: 0.3rem 0;
    border-top: 1px solid #f3f4f6;
    font-size: 0.85rem;
  }
  .name {
    font-weight: 600;
  }
  .predicate {
    color: #4338ca;
  }
  .object {
    color: #0f766e;
  }
  .table-wrap {
    overflow-x: auto;
    margin-top: 0.5rem;
  }
  table {
    border-collapse: collapse;
    font-size: 0.8rem;
  }
  th,
  td {
    border: 1px solid #e5e7eb;
    padding: 0.3rem 0.5rem;
    text-align: left;
  }
</style>
