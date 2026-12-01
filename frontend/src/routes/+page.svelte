<script lang="ts">
  // 脚手架阶段：静态总览页。真实数据接入在 P1 之后。
</script>

<section>
  <h1>基于本体技术的企业知识库平台</h1>
  <p class="lede">
    把「实体 / 关系 / 规则 / 决策」显式建模，带确定性推理、全程溯源与人工治理，
    让 LLM 检索与问答建在可解释的结构之上。
  </p>

  <div class="grid">
    <div class="card">
      <h2>本体建模</h2>
      <p>实体类型 · 关系类型 · 约束 · 词汇表，草稿/确认两阶段生命周期。</p>
      <span class="tag">P1</span>
    </div>
    <div class="card">
      <h2>确定性推理</h2>
      <p>Datalog 前向链推理，每条推断带可解释的推导路径，LLM 不参与。</p>
      <span class="tag">P2</span>
    </div>
    <div class="card">
      <h2>全程溯源</h2>
      <p>PROV-O 语义 + 双时态事实，监管问「为什么」时答案从结构里掉出来。</p>
      <span class="tag">P1</span>
    </div>
  </div>

  <p class="note">
    当前为早期脚手架——目录结构、领域接口与设计文档已就位，业务闭环按
    <code>docs/ROADMAP.md</code> 分阶段落地。
  </p>
</section>

<style>
  h1 {
    font-size: 2rem;
    margin: 0 0 0.75rem;
  }

  .lede {
    max-width: 42rem;
    color: #4b5563;
    line-height: 1.6;
    margin: 0 0 2rem;
  }

  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 1rem;
  }

  .card {
    background: #fff;
    border: 1px solid #e5e7eb;
    border-radius: 10px;
    padding: 1.25rem;
    position: relative;
  }

  .card h2 {
    font-size: 1.05rem;
    margin: 0 0 0.5rem;
  }

  .card p {
    color: #4b5563;
    font-size: 0.9rem;
    line-height: 1.5;
    margin: 0 0 1.5rem;
  }

  .tag {
    position: absolute;
    bottom: 1rem;
    right: 1.25rem;
    font-size: 0.75rem;
    color: #6b7280;
    background: #f3f4f6;
    padding: 0.15rem 0.5rem;
    border-radius: 999px;
  }

  .note {
    margin-top: 2rem;
    color: #6b7280;
    font-size: 0.9rem;
  }
</style>
