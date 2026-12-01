<script lang="ts">
  import { to } from '$lib/route';
  // 管理后台总入口：按数据依赖顺序排列——先本体，后数据。
</script>

<section>
  <h1>管理后台</h1>
  <p>
    这里是本体工作台、数据接入、审核与治理的入口。侧边栏按「数据依赖顺序」排列——
    先本体，后数据，再审核，最后查询（继承 customer_rag 的导航设计）。
  </p>

  <div class="links">
    <a class="card" href={to('/admin/ontology')}>
      <h2>本体工作台</h2>
      <p>实体类型 / 关系类型 / 约束 / 词汇表，草稿-确认两阶段 + 数据影响分析。</p>
    </a>
    <a class="card" href={to('/admin/entities')}>
      <h2>实体浏览</h2>
      <p>按已确认本体创建实体与双时态事实，全程带 PROV-O 溯源。</p>
    </a>
    <a class="card" href={to('/admin/explorer')}>
      <h2>知识浏览器</h2>
      <p>交互式图谱探索：路径追踪、双时态时间轴、ego 聚焦、点选看溯源。</p>
    </a>
    <a class="card" href={to('/admin/reasoning')}>
      <h2>推理工作台</h2>
      <p>确定性前向链推理：声明规则，物化推断并展开推导路径。</p>
    </a>
    <a class="card" href={to('/admin/decisions')}>
      <h2>决策智能</h2>
      <p>决策是一等对象：因果链、影响分析、合规门禁、PROV-O 导出。</p>
    </a>
    <a class="card" href={to('/admin/quality')}>
      <h2>冲突与消解</h2>
      <p>事实冲突标记、近似重复实体检测与保溯源合并。</p>
    </a>
    <a class="card" href={to('/admin/query')}>
      <h2>推理查询</h2>
      <p>Datalog 递归规则、SPARQL 查询、时间旅行快照 state_at。</p>
    </a>
    <a class="card" href={to('/admin/actions')}>
      <h2>动作工作台</h2>
      <p>本体 Action（动作类型）：定义参数、前置校验、执行与运行历史。</p>
    </a>
  </div>

  <p class="muted">P2 起接入：确定性推理工作台；P3 起接入：数据接入（ETL / LLM 抽取）。</p>
</section>

<style>
  h1 {
    font-size: 1.75rem;
    margin: 0 0 0.75rem;
  }

  p {
    max-width: 44rem;
    color: #4b5563;
    line-height: 1.6;
  }

  .links {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(240px, 1fr));
    gap: 1rem;
    margin: 1.5rem 0;
  }

  .card {
    display: block;
    background: #fff;
    border: 1px solid #e5e7eb;
    border-radius: 10px;
    padding: 1.1rem;
    text-decoration: none;
    color: #1a1a2e;
  }

  .card:hover {
    border-color: #c7d2fe;
  }

  .card h2 {
    font-size: 1rem;
    margin: 0 0 0.5rem;
  }

  .card p {
    margin: 0;
    font-size: 0.9rem;
    color: #4b5563;
  }

  .muted {
    color: #9ca3af;
    font-size: 0.9rem;
  }
</style>
