<script lang="ts">
  import { onMount } from 'svelte';
  import { owlApi, documentsApi, type OwlImport } from '$lib/api';

  let imports = $state<OwlImport[]>([]);
  let ttlDocs = $state<{ id: string; title: string; file_type: string }[]>([]);
  let error = $state('');
  let notice = $state('');

  async function load() {
    try {
      imports = (await owlApi.list()).imports;
      const docs = await documentsApi.list();
      ttlDocs = docs.documents
        .filter((d) => ['owl', 'ttl', 'rdf'].includes(d.file_type))
        .map((d) => ({ id: d.id, title: d.title, file_type: d.file_type }));
    } catch (err) {
      error = err instanceof Error ? err.message : '加载失败';
    }
  }

  async function exportTurtle() {
    try {
      const text = await owlApi.export('turtle');
      const blob = new Blob([text], { type: 'text/turtle' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = 'ontology.ttl';
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      error = err instanceof Error ? err.message : '导出失败';
    }
  }

  async function importDoc(docId: string) {
    error = '';
    notice = '';
    try {
      const result = await owlApi.import(docId);
      const diff = result.diff as Record<string, unknown>;
      notice = `已生成草稿（新实体类型 ${JSON.stringify(diff.new_term_types ?? [])}，新关系 ${JSON.stringify(diff.new_relation_types ?? [])}）`;
      await load();
    } catch (err) {
      error = err instanceof Error ? err.message : '导入失败';
    }
  }

  async function apply(id: string) {
    try {
      await owlApi.apply(id);
      notice = '已应用并确认';
      await load();
    } catch (err) {
      error = err instanceof Error ? err.message : '应用失败';
    }
  }

  onMount(load);
</script>

<section>
  <h1>本体 OWL 互操作</h1>
  <p class="lede">把已确认本体导出为 OWL 供第三方消费；把外部 OWL 文档导入为草稿，走确认生命周期。</p>

  <div class="actions">
    <button class="primary" onclick={exportTurtle}>导出 Turtle</button>
  </div>

  {#if notice}<p class="notice">{notice}</p>{/if}
  {#if error}<p class="error">{error}</p>{/if}

  <div class="panel">
    <h2>导入 OWL 文档（草稿）</h2>
    {#if ttlDocs.length === 0}
      <p class="muted">暂无 .owl/.ttl/.rdf 文档——请先在「文档库」上传。</p>
    {:else}
      <table>
        <thead><tr><th>文档</th><th>类型</th><th class="right">操作</th></tr></thead>
        <tbody>
          {#each ttlDocs as d (d.id)}
            <tr>
              <td>{d.title}</td>
              <td>{d.file_type}</td>
              <td class="right"><button class="btn" onclick={() => importDoc(d.id)}>导入为草稿</button></td>
            </tr>
          {/each}
        </tbody>
      </table>
    {/if}
  </div>

  <div class="panel">
    <h2>导入历史</h2>
    {#if imports.length === 0}
      <p class="muted">暂无导入记录。</p>
    {:else}
      <table>
        <thead><tr><th>时间</th><th>状态</th><th>实体类型</th><th>关系类型</th><th>约束</th><th class="right">操作</th></tr></thead>
        <tbody>
          {#each imports as imp (imp.id)}
            <tr>
              <td>{new Date(imp.created_at).toLocaleString()}</td>
              <td>{imp.status === 'applied' ? '已应用' : '待应用'}</td>
              <td>{imp.imported_term_types}</td>
              <td>{imp.imported_relation_types}</td>
              <td>{imp.imported_constraints}</td>
              <td class="right">
                {#if imp.status !== 'applied'}
                  <button class="btn primary" onclick={() => apply(imp.id)}>应用</button>
                {/if}
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
    {/if}
  </div>
</section>

<style>
  h1 { font-size: 1.75rem; margin: 0 0 0.5rem; }
  .lede { color: #4b5563; margin: 0 0 1.5rem; max-width: 44rem; }
  .actions { margin-bottom: 1.25rem; }
  .panel { background: #fff; border: 1px solid #e5e7eb; border-radius: 10px; padding: 1.25rem; margin-bottom: 1.25rem; }
  .panel h2 { font-size: 1rem; margin: 0 0 0.75rem; }
  button { font-family: inherit; cursor: pointer; }
  .primary { background: #4f46e5; color: #fff; border: none; border-radius: 8px; padding: 0.55rem 1.1rem; font-weight: 600; }
  .btn { background: #fff; border: 1px solid #e2e8f0; border-radius: 6px; padding: 0.3rem 0.6rem; font-size: 0.78rem; color: #334155; }
  .btn.primary { color: #fff; background: #4f46e5; border-color: #4f46e5; }
  .notice { color: #047857; background: #ecfdf5; border: 1px solid #a7f3d0; border-radius: 8px; padding: 0.5rem 0.75rem; font-size: 0.85rem; }
  .error { color: #dc2626; background: #fef2f2; border: 1px solid #fecaca; border-radius: 8px; padding: 0.5rem 0.75rem; font-size: 0.85rem; }
  table { width: 100%; border-collapse: collapse; font-size: 0.9rem; }
  th, td { text-align: left; padding: 0.6rem 0.8rem; border-bottom: 1px solid #f1f5f9; }
  th { background: #f8fafc; color: #475569; font-weight: 600; font-size: 0.8rem; }
  .right { text-align: right; }
  .muted { color: #9ca3af; font-size: 0.85rem; }
</style>
