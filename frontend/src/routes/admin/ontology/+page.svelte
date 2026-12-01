<script lang="ts">
  import { onMount } from 'svelte';
  import {
    ontologyApi,
    type Constraint,
    type DataImpact,
    type RelationType,
    type TermType,
    type VocabularyEntry,
  } from '$lib/api';
  import { to } from '$lib/route';

  let termTypes = $state<TermType[]>([]);
  let relationTypes = $state<RelationType[]>([]);
  let constraints = $state<Constraint[]>([]);
  let vocabulary = $state<VocabularyEntry[]>([]);
  let impact = $state<DataImpact | null>(null);
  let confirmed = $state(false);
  let message = $state('');
  let error = $state('');
  let busy = $state(false);
  let showDiff = $state(false);

  // 表单草稿
  let newTermType = $state({ value: '', description: '' });
  let newRelation = $state({ relation_type: '', example_phrase: '' });
  let newConstraint = $state({ subject_term_type: '', relation_type: '', object_term_type: '' });
  let newVocab = $state({ concept: '', alt_labels: '', definition: '' });

  interface Diff<T> {
    added: T[];
    removed: T[];
    changed: { before: T; after: T }[];
  }

  function termTypeDiff(all: TermType[]): Diff<TermType> {
    const draft = all.filter((t) => t.status === 'draft');
    const confirmed = all.filter((t) => t.status === 'confirmed');
    const dMap = new Map(draft.map((t) => [t.value, t]));
    const cMap = new Map(confirmed.map((t) => [t.value, t]));
    const changed: { before: TermType; after: TermType }[] = [];
    for (const [value, d] of dMap) {
      const c = cMap.get(value);
      if (
        c &&
        (JSON.stringify(d.extra_fields) !== JSON.stringify(c.extra_fields) ||
          d.description !== c.description ||
          d.node_key_template !== c.node_key_template)
      ) {
        changed.push({ before: c, after: d });
      }
    }
    return {
      added: draft.filter((t) => !cMap.has(t.value)),
      removed: confirmed.filter((t) => !dMap.has(t.value)),
      changed,
    };
  }

  function relationTypeDiff(all: RelationType[]): Diff<RelationType> {
    const draft = all.filter((t) => t.status === 'draft');
    const confirmed = all.filter((t) => t.status === 'confirmed');
    const dMap = new Map(draft.map((t) => [t.relation_type, t]));
    const cMap = new Map(confirmed.map((t) => [t.relation_type, t]));
    const changed: { before: RelationType; after: RelationType }[] = [];
    for (const [name, d] of dMap) {
      const c = cMap.get(name);
      if (c && d.example_phrase !== c.example_phrase) changed.push({ before: c, after: d });
    }
    return {
      added: draft.filter((t) => !cMap.has(t.relation_type)),
      removed: confirmed.filter((t) => !dMap.has(t.relation_type)),
      changed,
    };
  }

  function constraintKey(c: Constraint) {
    return `${c.subject_term_type}|${c.relation_type}|${c.object_term_type}`;
  }

  function termTypeChange(c: { before: TermType; after: TermType }): string {
    const parts: string[] = [];
    if (JSON.stringify(c.before.extra_fields) !== JSON.stringify(c.after.extra_fields)) {
      parts.push('字段');
    }
    if (c.before.description !== c.after.description) parts.push('描述');
    if (c.before.node_key_template !== c.after.node_key_template) parts.push('node_key_template');
    return parts.length ? `变更：${parts.join('、')}` : '变更';
  }

  function constraintDiff(all: Constraint[]): Diff<Constraint> {
    const draft = all.filter((t) => t.status === 'draft');
    const confirmed = all.filter((t) => t.status === 'confirmed');
    const dKeys = new Set(draft.map(constraintKey));
    const cKeys = new Set(confirmed.map(constraintKey));
    return {
      added: draft.filter((c) => !cKeys.has(constraintKey(c))),
      removed: confirmed.filter((c) => !dKeys.has(constraintKey(c))),
      changed: [],
    };
  }

  const ttDiff = $derived(termTypeDiff(termTypes));
  const rtDiff = $derived(relationTypeDiff(relationTypes));
  const ctDiff = $derived(constraintDiff(constraints));

  async function refresh() {
    const [tt, rt, ct, vt, imp] = await Promise.all([
      ontologyApi.listTermTypes(),
      ontologyApi.listRelationTypes(),
      ontologyApi.listConstraints(),
      ontologyApi.listVocabulary(),
      ontologyApi.impact(),
    ]);
    termTypes = tt.term_types;
    relationTypes = rt.relation_types;
    constraints = ct.constraints;
    vocabulary = vt.vocabulary;
    impact = imp;
    confirmed = termTypes.some((t) => t.status === 'confirmed');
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

  async function checkout() {
    await run(() => ontologyApi.checkout(), '已检出草稿（若无草稿则从已确认版本复制）');
  }

  async function confirm() {
    await run(async () => {
      const res = await ontologyApi.confirm();
      const p = res.promoted;
      message = `已确认：实体类型 ${p.term_types} / 关系类型 ${p.relation_types} / 约束 ${p.constraints}`;
    }, '');
  }

  onMount(refresh);
</script>

<svelte:head>
  <title>本体工作台 · Ontic</title>
</svelte:head>

<section class="workbench">
  <header class="page-head">
    <h1>本体工作台</h1>
    <p class="muted">
      实体类型 / 关系类型 / 约束走「草稿 → 确认」两阶段；词汇表是常驻查找表。业务数据只引用已确认版本。
      <a href={to('/admin/ontology/graph')}>查看本体图谱 →</a>
    </p>
    <div class="toolbar">
      <button class="ghost" onclick={checkout} disabled={busy}>检出草稿</button>
      <button class="primary" onclick={confirm} disabled={busy}>确认 schema</button>
      <button class="ghost" onclick={() => (showDiff = !showDiff)}>
        {showDiff ? '收起 diff' : '查看 diff（草稿 vs 已确认）'}
      </button>
      <span class="pill">{confirmed ? '已确认' : '未确认'}</span>
    </div>
  </header>

  {#if message}
    <p class="notice ok">{message}</p>
  {/if}
  {#if error}
    <p class="notice err">{error}</p>
  {/if}

  {#if impact && impact.removed_term_types.length > 0}
    <div class="impact">
      <strong>本次确认将移除实体类型：</strong>{impact.removed_term_types.join('、')}，波及
      {impact.total_orphaned_terms} 条实体变为孤儿。
    </div>
  {/if}

  {#if showDiff}
    <div class="diff">
      <h2>草稿 vs 已确认</h2>

      <section class="diff-block">
        <h3>
          实体类型
          <span class="counts">+{ttDiff.added.length} / −{ttDiff.removed.length} / ~{ttDiff.changed.length}</span>
        </h3>
        {#if ttDiff.added.length === 0 && ttDiff.removed.length === 0 && ttDiff.changed.length === 0}
          <p class="muted small">无差异。</p>
        {/if}
        <ul>
          {#each ttDiff.added as t (t.value)}
            <li><span class="badge added">新增</span>{t.value}</li>
          {/each}
          {#each ttDiff.removed as t (t.value)}
            <li><span class="badge removed">移除</span>{t.value}</li>
          {/each}
          {#each ttDiff.changed as c (c.after.value)}
            <li><span class="badge changed">变更</span>{c.after.value}<span class="muted small">{termTypeChange(c)}</span></li>
          {/each}
        </ul>
      </section>

      <section class="diff-block">
        <h3>
          关系类型
          <span class="counts">+{rtDiff.added.length} / −{rtDiff.removed.length} / ~{rtDiff.changed.length}</span>
        </h3>
        {#if rtDiff.added.length === 0 && rtDiff.removed.length === 0 && rtDiff.changed.length === 0}
          <p class="muted small">无差异。</p>
        {/if}
        <ul>
          {#each rtDiff.added as r (r.relation_type)}
            <li><span class="badge added">新增</span>{r.relation_type}</li>
          {/each}
          {#each rtDiff.removed as r (r.relation_type)}
            <li><span class="badge removed">移除</span>{r.relation_type}</li>
          {/each}
          {#each rtDiff.changed as c (c.after.relation_type)}
            <li>
              <span class="badge changed">变更</span>{c.after.relation_type}
              <span class="muted small">示例短语：{c.before.example_phrase ?? '（空）'} → {c.after.example_phrase ?? '（空）'}</span>
            </li>
          {/each}
        </ul>
      </section>

      <section class="diff-block">
        <h3>
          约束
          <span class="counts">+{ctDiff.added.length} / −{ctDiff.removed.length}</span>
        </h3>
        {#if ctDiff.added.length === 0 && ctDiff.removed.length === 0}
          <p class="muted small">无差异。</p>
        {/if}
        <ul>
          {#each ctDiff.added as c (constraintKey(c))}
            <li><span class="badge added">新增</span>{c.subject_term_type} → {c.relation_type} → {c.object_term_type}</li>
          {/each}
          {#each ctDiff.removed as c (constraintKey(c))}
            <li><span class="badge removed">移除</span>{c.subject_term_type} → {c.relation_type} → {c.object_term_type}</li>
          {/each}
        </ul>
      </section>
    </div>
  {/if}

  <div class="panels">
    <section class="panel">
      <h2>实体类型</h2>
      <form
        onsubmit={(e) => {
          e.preventDefault();
          run(() => ontologyApi.createTermType({ value: newTermType.value, description: newTermType.description || undefined }), '已保存实体类型草稿');
          newTermType = { value: '', description: '' };
        }}
      >
        <input bind:value={newTermType.value} placeholder="类型名，如 Person" required />
        <input bind:value={newTermType.description} placeholder="描述（可选）" />
        <button class="primary" disabled={busy}>添加</button>
      </form>
      <ul>
        {#each termTypes as t (t.value + t.status)}
          <li>
            <span class="name">{t.value}</span>
            {#if t.description}<span class="muted small">{t.description}</span>{/if}
            <span class="pill small">{t.status}</span>
            <button class="danger" onclick={() => run(() => ontologyApi.deleteTermType(t.value), '已删除草稿')}>删</button>
          </li>
        {/each}
      </ul>
    </section>

    <section class="panel">
      <h2>关系类型</h2>
      <form
        onsubmit={(e) => {
          e.preventDefault();
          run(() => ontologyApi.createRelationType({ relation_type: newRelation.relation_type, example_phrase: newRelation.example_phrase || undefined }), '已保存关系类型草稿');
          newRelation = { relation_type: '', example_phrase: '' };
        }}
      >
        <input bind:value={newRelation.relation_type} placeholder="如 KNOWS" required />
        <input bind:value={newRelation.example_phrase} placeholder="示例短语（可选）" />
        <button class="primary" disabled={busy}>添加</button>
      </form>
      <ul>
        {#each relationTypes as r (r.relation_type + r.status)}
          <li>
            <span class="name">{r.relation_type}</span>
            {#if r.example_phrase}<span class="muted small">{r.example_phrase}</span>{/if}
            <span class="pill small">{r.status}</span>
            <button class="danger" onclick={() => run(() => ontologyApi.deleteRelationType(r.relation_type), '已删除草稿')}>删</button>
          </li>
        {/each}
      </ul>
    </section>

    <section class="panel">
      <h2>约束（允许组合）</h2>
      <form
        onsubmit={(e) => {
          e.preventDefault();
          run(() => ontologyApi.createConstraint(newConstraint), '已保存约束草稿');
          newConstraint = { subject_term_type: '', relation_type: '', object_term_type: '' };
        }}
      >
        <input bind:value={newConstraint.subject_term_type} placeholder="主体类型" required />
        <input bind:value={newConstraint.relation_type} placeholder="关系" required />
        <input bind:value={newConstraint.object_term_type} placeholder="客体类型" required />
        <button class="primary" disabled={busy}>添加</button>
      </form>
      <ul>
        {#each constraints as c (constraintKey(c) + c.status)}
          <li>
            <span class="name">{c.subject_term_type} → {c.relation_type} → {c.object_term_type}</span>
            <span class="pill small">{c.status}</span>
            <button class="danger" onclick={() => run(() => ontologyApi.deleteConstraint(c), '已删除草稿')}>删</button>
          </li>
        {/each}
      </ul>
    </section>

    <section class="panel">
      <h2>词汇表</h2>
      <form
        onsubmit={(e) => {
          e.preventDefault();
          const alt = newVocab.alt_labels ? newVocab.alt_labels.split(/[,，]/).map((s) => s.trim()).filter(Boolean) : [];
          run(() => ontologyApi.upsertVocabulary({ concept: newVocab.concept, alt_labels: alt, definition: newVocab.definition || undefined }), '已保存词汇');
          newVocab = { concept: '', alt_labels: '', definition: '' };
        }}
      >
        <input bind:value={newVocab.concept} placeholder="概念，如 组织" required />
        <input bind:value={newVocab.alt_labels} placeholder="同义词，逗号分隔（可选）" />
        <input bind:value={newVocab.definition} placeholder="定义（可选）" />
        <button class="primary" disabled={busy}>保存</button>
      </form>
      <ul>
        {#each vocabulary as v (v.concept)}
          <li>
            <span class="name">{v.concept}</span>
            {#if v.alt_labels.length}<span class="muted small">{v.alt_labels.join(' / ')}</span>{/if}
            <button class="danger" onclick={() => run(() => ontologyApi.deleteVocabulary(v.concept), '已删除词汇')}>删</button>
          </li>
        {/each}
      </ul>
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
  .impact {
    background: #fffbeb;
    border: 1px solid #fde68a;
    color: #92400e;
    padding: 0.6rem 0.9rem;
    border-radius: 8px;
    font-size: 0.9rem;
    margin-bottom: 1rem;
  }
  .diff {
    background: #fff;
    border: 1px solid #e5e7eb;
    border-radius: 10px;
    padding: 1.1rem;
    margin-bottom: 1rem;
  }
  .diff h2 {
    font-size: 1rem;
    margin: 0 0 0.75rem;
  }
  .diff-block {
    margin-bottom: 0.75rem;
  }
  .diff-block h3 {
    font-size: 0.9rem;
    margin: 0 0 0.4rem;
  }
  .counts {
    color: #6b7280;
    font-weight: 400;
    margin-left: 0.5rem;
  }
  .diff ul {
    list-style: none;
    margin: 0;
    padding: 0;
  }
  .diff li {
    display: flex;
    align-items: center;
    gap: 0.5rem;
    padding: 0.25rem 0;
    font-size: 0.9rem;
  }
  .badge {
    display: inline-block;
    min-width: 2.5rem;
    text-align: center;
    padding: 0.05rem 0.4rem;
    border-radius: 999px;
    font-size: 0.72rem;
  }
  .badge.added {
    background: #dcfce7;
    color: #166534;
  }
  .badge.removed {
    background: #fee2e2;
    color: #991b1b;
  }
  .badge.changed {
    background: #fef9c3;
    color: #854d0e;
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
    margin-left: 0.5rem;
  }
  .panels {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 1rem;
  }
  @media (max-width: 760px) {
    .panels {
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
    gap: 0.5rem;
    margin-bottom: 0.75rem;
    flex-wrap: wrap;
  }
  input {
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
  }
  .name {
    font-weight: 600;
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
  .danger {
    margin-left: auto;
    color: #b91c1c;
    border-color: #fecaca;
  }
</style>
