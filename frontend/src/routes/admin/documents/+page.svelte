<script lang="ts">
  import { onMount } from 'svelte';
  import { documentsApi, etlApi, extractionApi, type Document, type DocumentChunk } from '$lib/api';

  let documents = $state<Document[]>([]);
  let error = $state('');
  let notice = $state('');
  let loading = $state(true);
  let uploading = $state(false);

  // 分块查看
  let chunks = $state<DocumentChunk[]>([]);
  let selectedDoc = $state<Document | null>(null);

  // ETL 映射（针对 csv/xlsx）
  let etlJson = $state('');
  let etlResult = $state('');

  async function load() {
    loading = true;
    try {
      documents = (await documentsApi.list()).documents;
    } catch (err) {
      error = err instanceof Error ? err.message : '加载失败';
    } finally {
      loading = false;
    }
  }

  async function upload(e: SubmitEvent) {
    e.preventDefault();
    const form = e.currentTarget as HTMLFormElement;
    const fileInput = form.querySelector('input[type=file]') as HTMLInputElement;
    const titleInput = form.querySelector('input[name=title]') as HTMLInputElement;
    const file = fileInput.files?.[0];
    if (!file) return;
    uploading = true;
    error = '';
    notice = '';
    try {
      await documentsApi.upload(file, titleInput.value || file.name);
      notice = '已上传并解析';
      form.reset();
      await load();
    } catch (err) {
      error = err instanceof Error ? err.message : '上传失败';
    } finally {
      uploading = false;
    }
  }

  async function viewChunks(doc: Document) {
    selectedDoc = doc;
    etlResult = '';
    try {
      chunks = (await documentsApi.chunks(doc.id)).chunks;
    } catch (err) {
      error = err instanceof Error ? err.message : '加载分块失败';
    }
  }

  async function runEtl(doc: Document) {
    etlResult = '';
    error = '';
    try {
      const mapping = JSON.parse(etlJson || '{}');
      const saved = await etlApi.save({
        document_id: doc.id,
        column_mappings: mapping.column_mappings ?? {},
        node_key_template: mapping.node_key_template ?? null,
        sheet: mapping.sheet ?? null,
      });
      const result = await etlApi.run(saved.mapping.id);
      etlResult = `导入完成：${result.rows} 行 → ${result.entities_created} 实体，${result.facts_created} 事实`;
    } catch (err) {
      etlResult = err instanceof Error ? err.message : 'ETL 失败';
    }
  }

  async function extract(doc: Document) {
    error = '';
    notice = '';
    try {
      const result = await extractionApi.extract(doc.id);
      notice = `已触发抽取，生成 ${result.candidates} 条候选，请到「审核工作台」处理`;
    } catch (err) {
      error = err instanceof Error ? err.message : '抽取失败';
    }
  }

  async function remove(doc: Document) {
    if (!confirm(`删除文档「${doc.title}」？`)) return;
    try {
      await documentsApi.del(doc.id);
      await load();
      if (selectedDoc?.id === doc.id) {
        selectedDoc = null;
        chunks = [];
      }
    } catch (err) {
      error = err instanceof Error ? err.message : '删除失败';
    }
  }

  const statusLabel: Record<string, string> = {
    uploaded: '已上传', parsing: '解析中', chunking: '分块中', ready: '就绪', error: '错误',
  };

  const ETL_PH = '{"column_mappings": {"term_type": "Product", "standard_name_column": "名称", "property_columns": {"price": "价格"}}, "node_key_template": "{SKU}"}';

  onMount(load);
</script>

<section>
  <h1>文档库</h1>
  <p class="lede">上传 PDF / Word / Markdown / Excel / CSV，解析分块或走确定性 ETL 导入。</p>

  <form class="upload-card" onsubmit={upload}>
    <h2>上传文档</h2>
    <div class="fields">
      <input type="file" accept=".pdf,.docx,.xlsx,.md,.csv,.txt,.html" required />
      <input type="text" name="title" placeholder="标题（默认文件名）" />
      <button type="submit" disabled={uploading}>{uploading ? '上传中…' : '上传'}</button>
    </div>
  </form>

  {#if notice}<p class="notice">{notice}</p>{/if}
  {#if error}<p class="error">{error}</p>{/if}

  {#if loading}
    <p class="muted">加载中…</p>
  {:else}
    <table>
      <thead>
        <tr><th>标题</th><th>类型</th><th>状态</th><th>大小</th><th class="right">操作</th></tr>
      </thead>
      <tbody>
        {#each documents as doc (doc.id)}
          <tr>
            <td>{doc.title}</td>
            <td><span class="badge">{doc.file_type}</span></td>
            <td>{statusLabel[doc.status] ?? doc.status}</td>
            <td>{Math.round(doc.file_size / 1024)} KB</td>
            <td class="right">
              <button class="btn" onclick={() => viewChunks(doc)}>分块</button>
              {#if doc.file_type === 'csv' || doc.file_type === 'xlsx'}
                <button class="btn" onclick={() => { selectedDoc = doc; chunks = []; }}>ETL</button>
              {:else}
                <button class="btn" onclick={() => extract(doc)}>抽取</button>
              {/if}
              <button class="btn danger" onclick={() => remove(doc)}>删除</button>
            </td>
          </tr>
        {/each}
      </tbody>
    </table>
  {/if}

  {#if selectedDoc && chunks.length}
    <div class="chunks">
      <h2>分块预览 · {selectedDoc.title}</h2>
      {#each chunks as c (c.id)}
        <div class="chunk">
          <div class="chunk-meta">
            <span>#{c.chunk_index}</span>
            {#if c.heading_path.length}<span class="path">{c.heading_path.join(' / ')}</span>{/if}
            {#if c.page_num}<span>第 {c.page_num} 页</span>{/if}
          </div>
          <p>{c.content}</p>
        </div>
      {/each}
    </div>
  {/if}

  {#if selectedDoc && (selectedDoc.file_type === 'csv' || selectedDoc.file_type === 'xlsx')}
    <div class="etl-card">
      <h2>ETL 导入 · {selectedDoc.title}</h2>
      <p class="muted">粘贴列映射 JSON：<code>column_mappings</code>（term_type / standard_name_column / property_columns / relation_mappings）、<code>node_key_template</code>、<code>sheet</code>。</p>
      <textarea bind:value={etlJson} rows="6" placeholder={ETL_PH}></textarea>
      <button class="btn primary" onclick={() => runEtl(selectedDoc!)}>执行导入</button>
      {#if etlResult}<p class="notice">{etlResult}</p>{/if}
    </div>
  {/if}
</section>

<style>
  h1 { font-size: 1.75rem; margin: 0 0 0.5rem; }
  .lede { color: #4b5563; margin: 0 0 1.5rem; max-width: 44rem; }

  .upload-card, .etl-card { background: #fff; border: 1px solid #e5e7eb; border-radius: 10px; padding: 1.25rem; margin-bottom: 1.5rem; }
  .upload-card h2, .etl-card h2 { font-size: 1rem; margin: 0 0 0.75rem; }
  .fields { display: flex; flex-wrap: wrap; gap: 0.6rem; }
  input { padding: 0.55rem 0.7rem; border: 1px solid #d1d5db; border-radius: 8px; font-size: 0.9rem; font-family: inherit; }
  input[name=title] { min-width: 200px; }
  button { font-family: inherit; cursor: pointer; }
  .fields button, .btn.primary { background: #4f46e5; color: #fff; border: none; border-radius: 8px; padding: 0.55rem 1.1rem; font-weight: 600; }
  button:disabled { opacity: 0.6; cursor: not-allowed; }

  .notice { color: #047857; background: #ecfdf5; border: 1px solid #a7f3d0; border-radius: 8px; padding: 0.5rem 0.75rem; font-size: 0.85rem; }
  .error { color: #dc2626; background: #fef2f2; border: 1px solid #fecaca; border-radius: 8px; padding: 0.5rem 0.75rem; font-size: 0.85rem; }

  table { width: 100%; border-collapse: collapse; background: #fff; border: 1px solid #e5e7eb; border-radius: 10px; overflow: hidden; font-size: 0.9rem; margin-bottom: 1.5rem; }
  th, td { text-align: left; padding: 0.7rem 0.9rem; border-bottom: 1px solid #f1f5f9; }
  th { background: #f8fafc; color: #475569; font-weight: 600; font-size: 0.8rem; }
  .right { text-align: right; }
  .badge { display: inline-block; padding: 0.1rem 0.45rem; border-radius: 6px; font-size: 0.75rem; background: #e0e7ff; color: #4338ca; }
  .btn { background: #fff; border: 1px solid #e2e8f0; border-radius: 6px; padding: 0.3rem 0.6rem; font-size: 0.78rem; color: #334155; margin-left: 0.35rem; }
  .btn:hover { background: #f8fafc; }
  .btn.danger { color: #dc2626; border-color: #fecaca; }

  .chunks h2 { font-size: 1rem; margin: 1.5rem 0 0.75rem; }
  .chunk { background: #fff; border: 1px solid #e5e7eb; border-radius: 8px; padding: 0.9rem; margin-bottom: 0.6rem; }
  .chunk-meta { display: flex; gap: 0.6rem; font-size: 0.75rem; color: #64748b; margin-bottom: 0.4rem; }
  .chunk-meta .path { color: #4338ca; }
  .chunk p { margin: 0; font-size: 0.88rem; color: #334155; line-height: 1.6; white-space: pre-wrap; }

  textarea { width: 100%; box-sizing: border-box; border: 1px solid #d1d5db; border-radius: 8px; padding: 0.6rem; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.85rem; margin-bottom: 0.6rem; }
  .muted { color: #9ca3af; font-size: 0.85rem; }
</style>
