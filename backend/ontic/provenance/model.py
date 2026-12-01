"""溯源模型（PROV-O 语义）。

溯源是结构的一部分，不是事后补的审计日志——「为什么」的答案从数据模型直接掉出来。
P1 落地；当前模型形状即词汇，先行收口。
"""

from __future__ import annotations

import enum
from datetime import UTC, datetime

from pydantic import BaseModel, Field


class ProvenanceKind(enum.StrEnum):
    manual = "manual"        # 人工录入/编辑
    etl = "etl"              # 确定性 ETL 管道
    extraction = "extraction"  # LLM 抽取（经人工审核）
    reasoning = "reasoning"  # 确定性推理推导
    decision = "decision"    # 决策记录
    action = "action"        # 动作执行
    system = "system"        # 系统内部生成


class ProvenanceRecord(BaseModel):
    """对应 PROV-O 的 Entity/Activity/Agent。

    字段语义：
    - wasAttributedTo -> attributed_to（作者/来源）
    - wasGeneratedBy   -> generated_by（活动/管道步骤）
    - wasDerivedFrom   -> derived_from（上游数据）
    - wasInformedBy    -> informed_by（决策依据）
    """

    id: str
    tenant_id: str
    kind: ProvenanceKind
    attributed_to: str | None = None
    generated_by: str | None = None
    derived_from: list[str] = Field(default_factory=list)
    informed_by: list[str] = Field(default_factory=list)
    recorded_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
