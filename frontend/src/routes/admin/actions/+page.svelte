<script lang="ts">
  import { onMount } from 'svelte';
  import {
    actionsApi,
    type ActionParameter,
    type ActionRun,
    type ActionType,
    type ActionValidation,
  } from '$lib/api';

  let actionTypes = $state<ActionType[]>([]);
  let runs = $state<ActionRun[]>([]);
  let message = $state('');
  let error = $state('');
  let busy = $state(false);

  let form = $state({
    name: '',
    description: '',
    implementation: 'deterministic',
    result_type: 'none',
    parameters: '[]',
    validations: '[]',
  });

  let execForm = $state({ name: '', input: '{}' });

  const PARAM_PH = '[{"name":"subject","value_type":"entity_ref"},{"name":"object","value_type":"string"}]';
  const VALIDATION_PH = '[{"type":"entity_property","subject_param":"subject","property":"status","operator":"==","value":"pending"}]';
  const INPUT_PH = '{"subject":"Alice","predicate":"HAS_AGE","object":30}';

  const confirmed = $derived(actionTypes.filter((a) => a.status === 'confirmed'));

  async function refresh() {
    const [a, r] = await Promise.all([actionsApi.listActionTypes(), actionsApi.listRuns()]);
    actionTypes = a.action_types;
    runs = r.runs;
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

  function createAction() {
    let parameters: ActionParameter[];
    let validations: ActionValidation[];
    try {
      parameters = JSON.parse(form.parameters || '[]');
      validations = JSON.parse(form.validations || '[]');
    } catch {
      error = '参数/校验 JSON 格式错误';
      return;
    }
    run(
      () =>
        actionsApi.createActionType({
          name: form.name,
          description: form.description || undefined,
          parameters,
          validations,
          result_type: form.result_type,
          implementation: form.implementation,
        }),
      '已保存动作（草稿）',
    );
    form = { name: '', description: '', implementation: 'deterministic', result_type: 'none', parameters: '[]', validations: '[]' };
  }

  function execute() {
    let input: Record<string, unknown>;
    try {
      input = JSON.parse(execForm.input || '{}');
    } catch {
      error = '输入 JSON 格式错误';
      return;
    }
    run(
      async () => {
        const r = await actionsApi.execute(execForm.name, input);
        if (r.status === 'validation_failed') {
          error = '校验失败：' + (r as unknown as { violations?: string[] }).violations?.join('；');
        } else if (r.status === 'error') {
          error = '执行失败：' + (r.error ?? '');
        } else {
          message = '执行成功';
        }
      },
      '',
    );
  }

  onMount(refresh);
</script>

<svelte:head>
  <title>动作工作台 · Ontic</title>
</svelte:head>

<section>
  <header class="page-head">
    <h1>动作工作台</h1>
    <p class="muted">
      Action（动作类型）是本体里的一等可执行操作（Palantir 风格）：定义参数、前置校验与执行方式。
      走「草稿 → 确认」，确认后可在应用（Agent）里作为工具调用。
    </p>
  </header>

  {#if message}<p class="notice ok">{message}</p>{/if}
  {#if error}<p class="notice err">{error}</p>{/if}

  <div class="grid">
    <section class="panel">
      <h2>动作类型（{actionTypes.length}）</h2>
      <form onsubmit={(e) => { e.preventDefault(); createAction(); }}>
        <input bind:value={form.name} placeholder="动作名，如 SET_PROPERTY（大写）" required />
        <input bind:value={form.description} placeholder="描述（可选）" />
        <div class="row">
          <select bind:value={form.implementation}>
            <option value="deterministic">deterministic · 确定性</option>
            <option value="tool">tool · 外部工具</option>
            <option value="llm">llm · 大模型</option>
            <option value="agent">agent · 子流程</option>
          </select>
          <select bind:value={form.result_type}>
            <option value="none">返回 none</option>
            <option value="string">返回 string</option>
            <option value="number">返回 number</option>
            <option value="boolean">返回 boolean</option>
            <option value="object">返回 object</option>
          </select>
        </div>
        <textarea bind:value={form.parameters} rows={3} spellcheck="false"
          placeholder={PARAM_PH}></textarea>
        <textarea bind:value={form.validations} rows={2} spellcheck="false"
          placeholder={VALIDATION_PH}></textarea>
        <button class="primary" disabled={busy}>添加动作（草稿）</button>
      </form>

      <ul>
        {#each actionTypes as a (a.name + a.status)}
          <li>
            <span class="name">{a.name}</span>
            <span class="muted small">{a.implementation}</span>
            <span class="pill small">{a.status}</span>
            <button class="danger" onclick={() => run(() => actionsApi.deleteActionType(a.name), '已删除草稿')}>删</button>
          </li>
        {/each}
      </ul>
      {#if actionTypes.length === 0}<p class="muted small">暂无动作类型。</p>{/if}
    </section>

    <section class="panel">
      <h2>执行动作</h2>
      <form onsubmit={(e) => { e.preventDefault(); execute(); }}>
        <select bind:value={execForm.name} required>
          <option value="" disabled>选择已确认动作…</option>
          {#each confirmed as a (a.name)}<option value={a.name}>{a.name}</option>{/each}
        </select>
        <textarea bind:value={execForm.input} rows={4} spellcheck="false"
          placeholder={INPUT_PH}></textarea>
        <button class="primary" disabled={busy}>执行</button>
      </form>

      <h2>运行历史（{runs.length}）</h2>
      <ul>
        {#each runs as r (r.id)}
          <li>
            <span class="name">{r.action_name}</span>
            <span class="pill small" class:ok={r.status === 'success'} class:bad={r.status !== 'success'}>{r.status}</span>
            {#if r.latency_ms !== null}<span class="muted small">{r.latency_ms}ms</span>{/if}
            <div class="meta">in: {JSON.stringify(r.input)} → out: {JSON.stringify(r.output)}</div>
          </li>
        {/each}
      </ul>
      {#if runs.length === 0}<p class="muted small">暂无执行记录。</p>{/if}
    </section>
  </div>
</section>

<style>
  .page-head h1 { font-size: 1.75rem; margin: 0 0 0.5rem; }
  .muted { color: #6b7280; }
  .small { font-size: 0.75rem; }
  .notice { padding: 0.6rem 0.9rem; border-radius: 8px; font-size: 0.9rem; }
  .notice.ok { background: #ecfdf5; color: #065f46; }
  .notice.err { background: #fef2f2; color: #991b1b; }
  .grid { display: grid; grid-template-columns: 1fr 1fr; gap: 1rem; align-items: start; }
  @media (max-width: 800px) { .grid { grid-template-columns: 1fr; } }
  .panel { background: #fff; border: 1px solid #e5e7eb; border-radius: 10px; padding: 1.1rem; }
  .panel h2 { font-size: 1rem; margin: 0 0 0.75rem; }
  form { display: flex; flex-direction: column; gap: 0.5rem; margin-bottom: 0.75rem; }
  .row { display: flex; gap: 0.5rem; }
  input, select { padding: 0.4rem 0.5rem; border: 1px solid #d1d5db; border-radius: 6px; font-size: 0.85rem; }
  textarea { width: 100%; box-sizing: border-box; padding: 0.5rem; border: 1px solid #d1d5db; border-radius: 6px; font-family: ui-monospace, monospace; font-size: 0.8rem; resize: vertical; }
  button { padding: 0.4rem 0.7rem; border-radius: 6px; border: 1px solid #d1d5db; background: #fff; font-size: 0.85rem; cursor: pointer; }
  button:disabled { opacity: 0.5; cursor: default; }
  .primary { background: #1d4ed8; border-color: #1d4ed8; color: #fff; }
  .danger { color: #b91c1c; border-color: #fecaca; }
  ul { list-style: none; margin: 0; padding: 0; }
  li { padding: 0.5rem 0; border-top: 1px solid #f3f4f6; font-size: 0.88rem; display: flex; flex-wrap: wrap; gap: 0.4rem; align-items: center; }
  .name { font-weight: 600; }
  .pill { display: inline-block; padding: 0.1rem 0.5rem; border-radius: 999px; background: #eef2ff; color: #4338ca; font-size: 0.75rem; }
  .pill.ok { background: #dcfce7; color: #166534; }
  .pill.bad { background: #fee2e2; color: #991b1b; }
  .meta { width: 100%; color: #9ca3af; font-size: 0.72rem; overflow-wrap: anywhere; }
</style>
