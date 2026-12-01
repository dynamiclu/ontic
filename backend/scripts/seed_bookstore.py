"""图书网店样例数据（10x 规模）：本体 + 实体 + 关系 + 双时态事实 + 决策因果链。

用法（在 backend 目录）：
    .venv/bin/python scripts/seed_bookstore.py

写入 tenant_id = "default"。可重复运行：先清空该租户再重建。
全部走领域服务（校验 + 溯源），不直接拼 SQL 绕过业务规则。
数据程序化生成、确定性（无随机），重跑结果一致。
"""

from __future__ import annotations

import asyncio
from datetime import datetime

from ontic.db import get_conn
from ontic.db_migrations import ensure_schema
from ontic.domain import actions as actions_svc
from ontic.domain import ontology as onto
from ontic.domain import ontology_lifecycle as lifecycle
from ontic.domain.actions import ActionParameter, ActionType, ActionValidation
from ontic.domain.decisions import (
    Decision,
    DecisionLink,
    DecisionLinkType,
    add_causal_relationship,
    record_decision,
)
from ontic.domain.entities import Fact, Term, TermSource, upsert_term, write_fact

TENANT = "default"

# ---- 本体定义（与核心样例一致）----

TERM_TYPES: dict[str, dict[str, str]] = {
    "User": {"name": "string", "email": "string", "level": "string"},
    "Book": {
        "title": "string",
        "isbn": "string",
        "price": "number",
        "stock": "integer",
        "promo_price": "number",
    },
    "Order": {"total_amount": "number", "status": "string", "placed_at": "string"},
    "Author": {"name": "string", "nationality": "string"},
    "Category": {"name": "string"},
}

RELATION_TYPES: dict[str, str] = {
    "PLACED": "下单",
    "CONTAINS": "包含",
    "WRITTEN_BY": "由…撰写",
    "BELONGS_TO": "属于",
    "BROWSED": "浏览了",
    "REVIEWED": "评价了",
}

CONSTRAINTS: list[tuple[str, str, str]] = [
    ("User", "PLACED", "Order"),
    ("Order", "CONTAINS", "Book"),
    ("Book", "WRITTEN_BY", "Author"),
    ("Book", "BELONGS_TO", "Category"),
    ("User", "BROWSED", "Book"),
    ("User", "REVIEWED", "Book"),
]

VOCABULARY: list[dict] = [
    {"concept": "图书", "alt_labels": ["书籍", "书"], "broader": None,
     "definition": "以传播知识为目的的出版物"},
    {"concept": "文学", "alt_labels": ["文艺"], "broader": "图书", "definition": "小说、散文等"},
    {"concept": "科技", "alt_labels": ["技术"], "broader": "图书",
     "definition": "计算机、工程技术等"},
    {"concept": "历史", "alt_labels": [], "broader": "图书", "definition": "历史读物"},
]

# ---- 规模参数 ----

N_AUTHORS = 25
N_CATEGORIES = 10
N_BOOKS = 60
N_USERS = 40
N_ORDERS = 40
N_DECISIONS = 20

AUTHORS: list[str] = [
    "刘慈欣", "余华", "莫言", "钱钟书", "王小波", "金庸", "古龙", "梁晓声", "迟子建",
    "麦家", "韩寒", "郭敬明", "冯唐", "三毛", "张爱玲", "鲁迅", "巴金", "老舍", "沈从文",
    "汪曾祺", "余秋雨", "易中天", "当年明月", "马伯庸", "刘同",
]

CATEGORIES: list[str] = [
    "文学", "科幻", "科技", "历史", "哲学", "经济", "心理", "传记", "儿童", "艺术",
]

BOOK_TITLES: list[str] = [
    "三体", "三体Ⅱ·黑暗森林", "三体Ⅲ·死神永生", "活着", "许三观卖血记", "兄弟",
    "平凡的世界", "白鹿原", "长恨歌", "蛙", "檀香刑", "红高粱", "尘埃落定", "狼图腾",
    "亮剑", "明朝那些事儿", "万历十五年", "中国大历史", "人类简史", "未来简史",
    "时间简史", "枪炮、病菌与钢铁", "乌合之众", "失控", "必然", "从0到1", "精益创业",
    "黑客与画家", "人月神话", "计算机程序设计艺术", "深入理解计算机系统", "算法导论",
    "编译原理", "计算机网络", "操作系统概念", "数据库系统概念", "设计模式", "代码大全",
    "重构", "代码整洁之道", "领域驱动设计", "企业应用架构模式", "程序员修炼之道",
    "编程珠玑", "数学之美", "上帝掷骰子吗", "费马大定理", "解忧杂货店", "白夜行",
    "嫌疑人X的献身", "恶意", "放学后", "苏菲的世界", "哲学的故事", "穷查理宝典",
    "思考，快与慢", "影响力", "曾国藩传", "乔布斯传", "小王子",
]

USER_NAMES: list[str] = [
    "张伟", "王芳", "李娜", "刘洋", "陈静", "杨帆", "赵磊", "黄敏", "周杰", "吴婷",
    "徐强", "孙丽", "马超", "朱霞", "胡军", "郭娟", "何勇", "高媛", "林峰", "罗琳",
    "郑凯", "梁爽", "谢娜", "宋涛", "唐欣", "韩雪", "曹阳", "邓丽", "许飞", "冯晨",
    "彭辉", "曾琴", "萧然", "田甜", "董磊", "潘婷", "袁浩", "蔡静", "蒋文", "余梦",
]

ORDER_STATUS = ["待付款", "已付款", "已发货", "已完成", "已取消"]


def _props(row: dict) -> dict:
    """实体数据里除 node_key 外的字段作为 extra_properties。"""
    return {k: v for k, v in row.items() if k != "node_key"}


async def _write_property_facts(conn, node_key: str, props: dict) -> int:
    """把实体属性也写为双时态事实（谓词=属性名，对象=字面量）。返回写入条数。"""
    for key, value in props.items():
        await write_fact(conn, Fact(
            tenant_id=TENANT, subject=node_key, predicate=key, object=value,
        ))
    return len(props)


async def _clear(conn) -> None:
    tables = [
        "decision_links", "decisions", "term_merges", "facts", "terms",
        "vocabulary", "provenance", "term_type_relation_allowlist",
        "tenant_relation_types", "ontology_term_types", "ontology_change_log",
        "action_types", "action_runs",
    ]
    for table in tables:
        await conn.execute(f"DELETE FROM {table} WHERE tenant_id = ?", (TENANT,))
    await conn.execute("DELETE FROM ontology_draft_checkout_state WHERE tenant_id = ?", (TENANT,))
    await conn.commit()


async def seed() -> None:
    conn = await get_conn()
    try:
        await ensure_schema(conn)
        await _clear(conn)

        # 1. 本体。
        for value, fields in TERM_TYPES.items():
            await onto.create_term_type(
                conn, onto.TermType(tenant_id=TENANT, value=value, extra_fields=fields)
            )
        for relation, phrase in RELATION_TYPES.items():
            await onto.create_relation_type(
                conn, onto.RelationType(tenant_id=TENANT, relation_type=relation,
                                        example_phrase=phrase)
            )
        for subject, relation, obj in CONSTRAINTS:
            await onto.create_constraint(
                conn, onto.Constraint(tenant_id=TENANT, subject_term_type=subject,
                                      relation_type=relation, object_term_type=obj)
            )
        for entry in VOCABULARY:
            await onto.upsert_vocabulary(conn, onto.VocabularyEntry(tenant_id=TENANT, **entry))
        await lifecycle.confirm_ontology(conn, TENANT, actor="seed")

        # 2. 实体：属性既写 extra_properties（冗余快照），也写为双时态属性事实。
        n_prop_facts = 0
        for i in range(N_AUTHORS):
            node_key = f"author_{i:02d}"
            name = AUTHORS[i]
            props = {"name": name, "nationality": "中国"}
            await upsert_term(conn, Term(
                tenant_id=TENANT, node_key=node_key, standard_name=name, term_type="Author",
                source=TermSource.etl, extra_properties=props,
            ))
            n_prop_facts += await _write_property_facts(conn, node_key, props)

        for i in range(N_CATEGORIES):
            node_key = f"cat_{i:02d}"
            name = CATEGORIES[i]
            props = {"name": name}
            await upsert_term(conn, Term(
                tenant_id=TENANT, node_key=node_key, standard_name=name, term_type="Category",
                source=TermSource.etl, extra_properties=props,
            ))
            n_prop_facts += await _write_property_facts(conn, node_key, props)

        for i in range(N_BOOKS):
            node_key = f"book_{i:03d}"
            title = BOOK_TITLES[i % len(BOOK_TITLES)]
            props = {
                "title": title,
                "isbn": f"9787{i:09d}",
                "price": 20.0 + (i * 7) % 80,
                "stock": 50 + (i * 13) % 200,
            }
            await upsert_term(conn, Term(
                tenant_id=TENANT, node_key=node_key, standard_name=title, term_type="Book",
                source=TermSource.etl, extra_properties=props,
            ))
            n_prop_facts += await _write_property_facts(conn, node_key, props)

        for i in range(N_USERS):
            node_key = f"user_{i:03d}"
            name = USER_NAMES[i]
            props = {
                "name": name,
                "email": f"user{i + 1}@example.com",
                "level": "黄金会员" if i % 2 == 0 else "普通会员",
            }
            await upsert_term(conn, Term(
                tenant_id=TENANT, node_key=node_key, standard_name=name, term_type="User",
                source=TermSource.manual, extra_properties=props,
            ))
            n_prop_facts += await _write_property_facts(conn, node_key, props)

        for i in range(N_ORDERS):
            node_key = f"order_{2001 + i}"
            props = {
                "total_amount": 50.0 + (i * 17) % 200,
                "status": ORDER_STATUS[i % len(ORDER_STATUS)],
                "placed_at": f"2024-{(i % 12) + 1:02d}-{(i % 28) + 1:02d}",
            }
            await upsert_term(conn, Term(
                tenant_id=TENANT, node_key=node_key, standard_name=node_key, term_type="Order",
                source=TermSource.manual, extra_properties=props,
            ))
            n_prop_facts += await _write_property_facts(conn, node_key, props)

        # 3. 关系事实。
        for i in range(N_BOOKS):
            await write_fact(conn, Fact(
                tenant_id=TENANT, subject=f"book_{i:03d}", predicate="WRITTEN_BY",
                object=f"author_{i % N_AUTHORS:02d}",
            ))
            await write_fact(conn, Fact(
                tenant_id=TENANT, subject=f"book_{i:03d}", predicate="BELONGS_TO",
                object=f"cat_{i % N_CATEGORIES:02d}",
            ))

        for i in range(N_USERS):
            user = f"user_{i:03d}"
            order = f"order_{2001 + i}"
            await write_fact(conn, Fact(
                tenant_id=TENANT, subject=user, predicate="PLACED", object=order,
            ))
            # 每个订单包含 2 本书。
            for j in range(2):
                await write_fact(conn, Fact(
                    tenant_id=TENANT, subject=order, predicate="CONTAINS",
                    object=f"book_{(i * 2 + j) % N_BOOKS:03d}",
                ))
            # 每个用户浏览 1 本书。
            await write_fact(conn, Fact(
                tenant_id=TENANT, subject=user, predicate="BROWSED",
                object=f"book_{(i * 3) % N_BOOKS:03d}",
            ))
            # 半数用户评价 1 本书。
            if i % 2 == 0:
                await write_fact(conn, Fact(
                    tenant_id=TENANT, subject=user, predicate="REVIEWED",
                    object=f"book_{(i * 5) % N_BOOKS:03d}",
                ))

        # 4. 双时态属性事实：618 促销价（book_000、book_005、…）。
        promo = 0
        for i in range(0, N_BOOKS, 5):
            price = 20.0 + (i * 7) % 80
            await write_fact(conn, Fact(
                tenant_id=TENANT, subject=f"book_{i:03d}", predicate="promo_price",
                object=round(price * 0.85, 2),
                valid_from=datetime.fromisoformat("2024-06-01T00:00:00+00:00"),
                valid_to=datetime.fromisoformat("2024-06-18T00:00:00+00:00"),
            ))
            promo += 1

        # 5. 决策（行动）+ 因果链：一条长链 d0 → d1 → … → d19，加几条交叉影响。
        for i in range(N_DECISIONS):
            await record_decision(conn, Decision(
                tenant_id=TENANT, id=f"d{i}",
                category=["分析", "推荐", "促销", "订单", "售后"][i % 5],
                scenario=f"场景 {i + 1}",
                reasoning=f"决策依据 {i + 1}",
                outcome=f"action_{i}",
                confidence=0.6 + (i % 40) / 100,
                decision_maker="系统" if i % 3 else "运营",
            ))
        for i in range(N_DECISIONS - 1):
            await add_causal_relationship(conn, DecisionLink(
                tenant_id=TENANT, source_decision=f"d{i}", target_decision=f"d{i + 1}",
                relationship_type=DecisionLinkType.caused,
            ))
        for i in range(0, N_DECISIONS - 3, 3):
            await add_causal_relationship(conn, DecisionLink(
                tenant_id=TENANT, source_decision=f"d{i}", target_decision=f"d{i + 3}",
                relationship_type=DecisionLinkType.influenced,
            ))

        # 6. 动作（Action）+ 执行历史（贴合图书网店本体）。
        seed_actions = [
            ActionType(
                tenant_id=TENANT, name="SET_PROPERTY",
                description="设置实体属性（通用）",
                parameters=[
                    ActionParameter(name="subject", value_type="entity_ref"),
                    ActionParameter(name="predicate", value_type="string"),
                    ActionParameter(name="object", value_type="string"),
                ],
            ),
            ActionType(
                tenant_id=TENANT, name="LINK_ENTITIES",
                description="建立实体关系（通用）",
                parameters=[
                    ActionParameter(name="subject", value_type="entity_ref"),
                    ActionParameter(name="relation", value_type="string"),
                    ActionParameter(name="object", value_type="entity_ref"),
                ],
            ),
            ActionType(
                tenant_id=TENANT, name="ECHO",
                description="回显消息（调试）",
                parameters=[ActionParameter(name="message", value_type="string")],
            ),
            ActionType(
                tenant_id=TENANT, name="SET_ORDER_STATUS",
                description="订单状态流转（已完成订单不可再改）",
                parameters=[
                    ActionParameter(name="order_id", value_type="entity_ref"),
                    ActionParameter(name="status", value_type="string"),
                ],
                validations=[
                    ActionValidation(type="entity_property", subject_param="order_id",
                                     property="status", operator="!=", value="已完成"),
                ],
            ),
            ActionType(
                tenant_id=TENANT, name="ADD_STOCK",
                description="增加图书库存",
                parameters=[
                    ActionParameter(name="book_id", value_type="entity_ref"),
                    ActionParameter(name="quantity", value_type="integer"),
                ],
            ),
            ActionType(
                tenant_id=TENANT, name="RATE_BOOK",
                description="用户评价图书",
                parameters=[
                    ActionParameter(name="user_id", value_type="entity_ref"),
                    ActionParameter(name="book_id", value_type="entity_ref"),
                ],
            ),
        ]
        for action in seed_actions:
            await actions_svc.create_action_type(conn, action)
        await lifecycle.confirm_ontology(conn, TENANT, actor="seed")

        # 执行几条，填充运行历史（含成功 + 校验失败）。
        seed_executions = [
            ("SET_ORDER_STATUS", {"order_id": "order_2001", "status": "已付款"}),
            ("ADD_STOCK", {"book_id": "book_000", "quantity": 20}),
            ("RATE_BOOK", {"user_id": "user_001", "book_id": "book_005"}),
            ("ECHO", {"message": "动作演示"}),
            # order_2004 状态为「已完成」→ 校验失败示例。
            ("SET_ORDER_STATUS", {"order_id": "order_2004", "status": "已发货"}),
        ]
        for name, payload in seed_executions:
            await actions_svc.execute_action(conn, TENANT, name, payload)

        print("已写入图书网店样例数据（10x 规模）：")
        print(f"  本体：实体类型 {len(TERM_TYPES)} · 关系 {len(RELATION_TYPES)} · "
              f"约束 {len(CONSTRAINTS)} · 词汇 {len(VOCABULARY)}")
        print(f"  实体：作者 {N_AUTHORS} · 分类 {N_CATEGORIES} · 图书 {N_BOOKS} · "
              f"用户 {N_USERS} · 订单 {N_ORDERS}")
        print(f"  关系：{N_BOOKS * 2 + N_USERS * 4 + N_USERS // 2} 条 · "
              f"属性事实 {n_prop_facts} 条 · 促销事实 {promo} 条 · "
              f"决策 {N_DECISIONS} · 因果链 "
              f"{N_DECISIONS - 1 + (N_DECISIONS - 2) // 3 + 1} 条")
        print(f"  动作：{len(seed_actions)} 种 · 执行 {len(seed_executions)} 次")
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(seed())
