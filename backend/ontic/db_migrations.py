"""幂等建表（P1 阶段用 `CREATE TABLE IF NOT EXISTS`，不做增量迁移）。

表清单与语义见 `CONTEXT.md` / `docs/ARCHITECTURE.md` §4：

- 三类 schema 对象（实体类型 / 关系类型 / 约束）走草稿-确认两态：复合主键带 `status`。
- `vocabulary` 是常驻查找表（SKOS 式同义词/层级），**不参与**草稿/确认。
- `terms` 是实体唯一存储，`node_key` 是身份键。
- `facts` 是双时态事实；`provenance` 是 PROV-O 溯源。
- `ontology_draft_checkout_state` 记录「确认后是否又检出过草稿」。
"""

from __future__ import annotations

import json

import aiosqlite

_SCHEMA_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS tenants (
        tenant_id  TEXT PRIMARY KEY,
        name       TEXT,
        status     TEXT NOT NULL DEFAULT 'active',
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS ontology_term_types (
        tenant_id         TEXT NOT NULL,
        value             TEXT NOT NULL,
        status            TEXT NOT NULL,
        extra_fields      TEXT NOT NULL DEFAULT '{}',
        node_key_template TEXT,
        description       TEXT,
        updated_at        TEXT NOT NULL,
        PRIMARY KEY (tenant_id, value, status)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS tenant_relation_types (
        tenant_id      TEXT NOT NULL,
        relation_type  TEXT NOT NULL,
        status         TEXT NOT NULL,
        example_phrase TEXT,
        updated_at     TEXT NOT NULL,
        PRIMARY KEY (tenant_id, relation_type, status)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS term_type_relation_allowlist (
        tenant_id          TEXT NOT NULL,
        subject_term_type  TEXT NOT NULL,
        relation_type      TEXT NOT NULL,
        object_term_type   TEXT NOT NULL,
        status             TEXT NOT NULL,
        PRIMARY KEY (tenant_id, subject_term_type, relation_type, object_term_type, status)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS vocabulary (
        tenant_id  TEXT NOT NULL,
        concept    TEXT NOT NULL,
        alt_labels TEXT NOT NULL DEFAULT '[]',
        broader    TEXT,
        definition TEXT,
        PRIMARY KEY (tenant_id, concept)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS terms (
        tenant_id        TEXT NOT NULL,
        node_key         TEXT NOT NULL,
        standard_name    TEXT NOT NULL,
        term_type        TEXT NOT NULL,
        source           TEXT NOT NULL DEFAULT 'unknown',
        extra_properties TEXT NOT NULL DEFAULT '{}',
        created_at       TEXT NOT NULL,
        PRIMARY KEY (tenant_id, node_key)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS facts (
        id            TEXT PRIMARY KEY,
        tenant_id     TEXT NOT NULL,
        subject       TEXT NOT NULL,
        predicate     TEXT NOT NULL,
        object        TEXT,
        valid_from    TEXT,
        valid_to      TEXT,
        recorded_at   TEXT NOT NULL,
        provenance_id TEXT,
        derived       INTEGER NOT NULL DEFAULT 0
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS reasoning_rules (
        tenant_id   TEXT NOT NULL,
        name        TEXT NOT NULL,
        head        TEXT NOT NULL,
        body        TEXT NOT NULL DEFAULT '[]',
        description TEXT,
        created_at  TEXT NOT NULL,
        PRIMARY KEY (tenant_id, name)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS decisions (
        id             TEXT PRIMARY KEY,
        tenant_id      TEXT NOT NULL,
        category       TEXT NOT NULL,
        scenario       TEXT NOT NULL DEFAULT '',
        reasoning      TEXT NOT NULL DEFAULT '',
        outcome        TEXT NOT NULL,
        confidence     REAL,
        decision_maker TEXT,
        metadata       TEXT NOT NULL DEFAULT '{}',
        recorded_at    TEXT NOT NULL,
        provenance_id  TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS decision_links (
        id                TEXT PRIMARY KEY,
        tenant_id         TEXT NOT NULL,
        source_decision   TEXT NOT NULL,
        target_decision   TEXT NOT NULL,
        relationship_type TEXT NOT NULL,
        recorded_at       TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS term_merges (
        id          TEXT PRIMARY KEY,
        tenant_id   TEXT NOT NULL,
        merged_from TEXT NOT NULL,
        merged_into TEXT NOT NULL,
        recorded_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS action_types (
        tenant_id      TEXT NOT NULL,
        name           TEXT NOT NULL,
        status         TEXT NOT NULL,
        description    TEXT NOT NULL DEFAULT '',
        parameters     TEXT NOT NULL DEFAULT '[]',
        result_type    TEXT NOT NULL DEFAULT 'none',
        implementation TEXT NOT NULL DEFAULT 'deterministic',
        validations    TEXT NOT NULL DEFAULT '[]',
        created_at     TEXT NOT NULL,
        updated_at     TEXT NOT NULL,
        PRIMARY KEY (tenant_id, name, status)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS action_runs (
        id            TEXT PRIMARY KEY,
        tenant_id     TEXT NOT NULL,
        action_name   TEXT NOT NULL,
        app_id        TEXT,
        session_id    TEXT,
        account_id    TEXT,
        input         TEXT NOT NULL DEFAULT '{}',
        output        TEXT,
        status        TEXT NOT NULL,
        error         TEXT,
        latency_ms    INTEGER,
        provenance_id TEXT,
        started_at    TEXT NOT NULL,
        finished_at   TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS provenance (
        id            TEXT PRIMARY KEY,
        tenant_id     TEXT NOT NULL,
        kind          TEXT NOT NULL,
        attributed_to TEXT,
        generated_by  TEXT,
        derived_from  TEXT NOT NULL DEFAULT '[]',
        informed_by   TEXT NOT NULL DEFAULT '[]',
        recorded_at   TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS ontology_change_log (
        id         INTEGER PRIMARY KEY AUTOINCREMENT,
        tenant_id  TEXT NOT NULL,
        action     TEXT NOT NULL,
        detail     TEXT NOT NULL DEFAULT '{}',
        actor      TEXT,
        created_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS ontology_draft_checkout_state (
        tenant_id TEXT PRIMARY KEY
    )
    """,
    # --- R0 账号/认证/审计/系统配置 ---
    """
    CREATE TABLE IF NOT EXISTS accounts (
        id             TEXT PRIMARY KEY,
        email          TEXT NOT NULL UNIQUE,
        password_hash  TEXT NOT NULL,
        name           TEXT NOT NULL,
        role           TEXT NOT NULL DEFAULT 'user',
        status         TEXT NOT NULL DEFAULT 'active',
        failed_attempts INTEGER NOT NULL DEFAULT 0,
        locked_until   TEXT,
        created_at     TEXT NOT NULL,
        updated_at     TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS account_tenants (
        account_id TEXT NOT NULL,
        tenant_id  TEXT NOT NULL,
        role       TEXT NOT NULL DEFAULT 'member',
        PRIMARY KEY (account_id, tenant_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS system_configs (
        key        TEXT PRIMARY KEY,
        value      TEXT NOT NULL DEFAULT 'null',
        is_secret  INTEGER NOT NULL DEFAULT 0,
        updated_by TEXT,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS audit_logs (
        id         TEXT PRIMARY KEY,
        tenant_id  TEXT,
        account_id TEXT,
        action     TEXT NOT NULL,
        detail     TEXT NOT NULL DEFAULT '{}',
        ip         TEXT,
        created_at TEXT NOT NULL
    )
    """,
    # --- R1 文档管理 ---
    """
    CREATE TABLE IF NOT EXISTS documents (
        id          TEXT PRIMARY KEY,
        tenant_id   TEXT NOT NULL,
        app_id      TEXT,
        title       TEXT NOT NULL,
        file_name   TEXT NOT NULL,
        file_type   TEXT NOT NULL,
        file_size   INTEGER NOT NULL DEFAULT 0,
        mime_type   TEXT,
        storage_key TEXT,
        checksum    TEXT,
        status      TEXT NOT NULL DEFAULT 'uploaded',
        version     INTEGER NOT NULL DEFAULT 1,
        uploaded_by TEXT,
        created_at  TEXT NOT NULL,
        updated_at  TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS document_chunks (
        id              TEXT PRIMARY KEY,
        document_id     TEXT NOT NULL,
        tenant_id       TEXT NOT NULL,
        chunk_index     INTEGER NOT NULL,
        content         TEXT NOT NULL,
        start_offset    INTEGER,
        end_offset      INTEGER,
        page_num        INTEGER,
        heading_path    TEXT NOT NULL DEFAULT '[]',
        token_count     INTEGER,
        parent_chunk_id TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS ingestion_jobs (
        id          TEXT PRIMARY KEY,
        tenant_id   TEXT NOT NULL,
        document_id TEXT NOT NULL,
        type        TEXT NOT NULL,
        steps       TEXT NOT NULL DEFAULT '[]',
        status      TEXT NOT NULL,
        error       TEXT,
        started_at  TEXT,
        finished_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS etl_mappings (
        id                TEXT PRIMARY KEY,
        tenant_id         TEXT NOT NULL,
        document_id       TEXT NOT NULL,
        sheet             TEXT,
        column_mappings   TEXT NOT NULL DEFAULT '{}',
        node_key_template TEXT,
        created_at        TEXT NOT NULL
    )
    """,
    # --- R2 本体 OWL 互操作 ---
    """
    CREATE TABLE IF NOT EXISTS ontology_imports (
        id                      TEXT PRIMARY KEY,
        tenant_id               TEXT NOT NULL,
        document_id             TEXT,
        imported_term_types     INTEGER NOT NULL DEFAULT 0,
        imported_relation_types INTEGER NOT NULL DEFAULT 0,
        imported_constraints    INTEGER NOT NULL DEFAULT 0,
        status                  TEXT NOT NULL DEFAULT 'pending',
        error                   TEXT,
        imported_by             TEXT,
        created_at              TEXT NOT NULL
    )
    """,
    # --- R3 LLM 抽取 + 审核 ---
    """
    CREATE TABLE IF NOT EXISTS extraction_batches (
        id          TEXT PRIMARY KEY,
        tenant_id   TEXT NOT NULL,
        document_id TEXT NOT NULL,
        status      TEXT NOT NULL DEFAULT 'pending',
        created_at  TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS extraction_candidates (
        id           TEXT PRIMARY KEY,
        batch_id     TEXT NOT NULL,
        tenant_id    TEXT NOT NULL,
        kind         TEXT NOT NULL,
        subject_name TEXT NOT NULL,
        term_type    TEXT,
        relation_type TEXT,
        object_name  TEXT,
        confidence   REAL,
        source_text  TEXT,
        page_chunk_ref TEXT,
        evidence_tier TEXT NOT NULL DEFAULT 'located',
        status       TEXT NOT NULL DEFAULT 'pending',
        reviewed_by  TEXT,
        reviewed_at  TEXT,
        created_at   TEXT NOT NULL
    )
    """,
    # --- R4 应用管理（数据层） ---
    """
    CREATE TABLE IF NOT EXISTS apps (
        id             TEXT PRIMARY KEY,
        tenant_id      TEXT NOT NULL,
        name           TEXT NOT NULL,
        description    TEXT NOT NULL DEFAULT '',
        system_prompt  TEXT NOT NULL DEFAULT '',
        model_config   TEXT NOT NULL DEFAULT '{}',
        tools          TEXT NOT NULL DEFAULT '[]',
        knowledge_scope TEXT NOT NULL DEFAULT '{}',
        visibility     TEXT NOT NULL DEFAULT 'private',
        share_slug     TEXT,
        share_enabled  INTEGER NOT NULL DEFAULT 0,
        created_by     TEXT,
        created_at     TEXT NOT NULL,
        updated_at     TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS chat_sessions (
        id         TEXT PRIMARY KEY,
        app_id     TEXT NOT NULL,
        tenant_id  TEXT NOT NULL,
        account_id TEXT,
        title      TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS chat_messages (
        id           TEXT PRIMARY KEY,
        session_id   TEXT NOT NULL,
        run_id       TEXT,
        app_id       TEXT NOT NULL,
        tenant_id    TEXT NOT NULL,
        role         TEXT NOT NULL,
        content_type TEXT NOT NULL DEFAULT 'text',
        content      TEXT NOT NULL,
        meta         TEXT NOT NULL DEFAULT '{}',
        tokens       INTEGER,
        created_at   TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS agent_runs (
        id          TEXT PRIMARY KEY,
        app_id      TEXT NOT NULL,
        session_id  TEXT NOT NULL,
        tenant_id   TEXT NOT NULL,
        account_id  TEXT,
        input       TEXT NOT NULL DEFAULT '{}',
        steps       TEXT NOT NULL DEFAULT '[]',
        output      TEXT,
        status      TEXT NOT NULL,
        latency_ms  INTEGER,
        token_usage TEXT NOT NULL DEFAULT '{}',
        error       TEXT,
        started_at  TEXT NOT NULL,
        finished_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS app_usage_events (
        id         TEXT PRIMARY KEY,
        app_id     TEXT NOT NULL,
        tenant_id  TEXT NOT NULL,
        event_type TEXT NOT NULL,
        detail     TEXT NOT NULL DEFAULT '{}',
        created_at TEXT NOT NULL
    )
    """,
)


_INDEX_STATEMENTS: tuple[str, ...] = (
    "CREATE INDEX IF NOT EXISTS idx_facts_tenant_subject ON facts (tenant_id, subject)",
    "CREATE INDEX IF NOT EXISTS idx_facts_tenant_object_text ON facts (tenant_id, object_text)",
    "CREATE INDEX IF NOT EXISTS idx_terms_tenant_type ON terms (tenant_id, term_type)",
    "CREATE INDEX IF NOT EXISTS idx_decisions_tenant_category ON decisions (tenant_id, category)",
    "CREATE INDEX IF NOT EXISTS idx_decision_links_tenant ON decision_links (tenant_id)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_decision_links_unique "
    "ON decision_links (tenant_id, source_decision, target_decision, relationship_type)",
    "CREATE INDEX IF NOT EXISTS idx_term_merges_tenant ON term_merges (tenant_id)",
    "CREATE INDEX IF NOT EXISTS idx_action_runs_tenant ON action_runs (tenant_id, action_name)",
    "CREATE INDEX IF NOT EXISTS idx_account_tenants_tenant ON account_tenants (tenant_id)",
    "CREATE INDEX IF NOT EXISTS idx_audit_logs_tenant ON audit_logs (tenant_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_audit_logs_account ON audit_logs (account_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_documents_tenant ON documents (tenant_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_document_chunks_doc "
    "ON document_chunks (document_id, chunk_index)",
    "CREATE INDEX IF NOT EXISTS idx_ingestion_jobs_doc ON ingestion_jobs (document_id)",
    "CREATE INDEX IF NOT EXISTS idx_etl_mappings_doc ON etl_mappings (document_id)",
    "CREATE INDEX IF NOT EXISTS idx_apps_tenant ON apps (tenant_id, created_at)",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_apps_share_slug "
    "ON apps (share_slug) WHERE share_slug IS NOT NULL",
    "CREATE INDEX IF NOT EXISTS idx_chat_sessions_app ON chat_sessions (app_id, updated_at)",
    "CREATE INDEX IF NOT EXISTS idx_chat_messages_session "
    "ON chat_messages (session_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_agent_runs_session ON agent_runs (session_id, started_at)",
    "CREATE INDEX IF NOT EXISTS idx_usage_events_app ON app_usage_events (app_id, created_at)",
    "CREATE INDEX IF NOT EXISTS idx_extraction_candidates_batch "
    "ON extraction_candidates (batch_id, status)",
    "CREATE INDEX IF NOT EXISTS idx_extraction_candidates_tenant "
    "ON extraction_candidates (tenant_id, status)",
)


async def _ensure_column(
    conn: aiosqlite.Connection, table: str, column: str, declaration: str
) -> None:
    """幂等加列：P1 用 CREATE TABLE IF NOT EXISTS，既有 dev 库需要轻量补列。"""
    rows = await conn.execute_fetchall(f"PRAGMA table_info({table})")
    if not any(r["name"] == column for r in rows):
        await conn.execute(f"ALTER TABLE {table} ADD COLUMN {declaration}")


async def ensure_schema(conn: aiosqlite.Connection) -> None:
    for stmt in _SCHEMA_STATEMENTS:
        await conn.execute(stmt)
    # P2 引入 facts.derived；对既有库做幂等补列。
    await _ensure_column(conn, "facts", "derived", "derived INTEGER NOT NULL DEFAULT 0")
    # R0 引入 tenants.owner_account_id。
    await _ensure_column(conn, "tenants", "owner_account_id", "owner_account_id TEXT")
    # R5 引入 facts.object_text（字符串对象明文，用于按 node_key 高效索引关系）；数值对象仍走
    # object JSON 以维持 int/float 类型边界。
    await _ensure_column(conn, "facts", "object_text", "object_text TEXT")
    # R5 引入 terms.provenance_id，让实体也能指回溯源记录（不再孤儿）。
    await _ensure_column(conn, "terms", "provenance_id", "provenance_id TEXT")
    # R6 引入 apps.share_expires_at（分享链接过期时间）。
    await _ensure_column(conn, "apps", "share_expires_at", "share_expires_at TEXT")
    for stmt in _INDEX_STATEMENTS:
        await conn.execute(stmt)
    # 一次性回填 object_text：字符串对象（关系/字符串属性）明文复制，幂等。
    cols = {r["name"] for r in await conn.execute_fetchall("PRAGMA table_info(facts)")}
    if "object" in cols:
        rows = await conn.execute_fetchall(
            "SELECT id, object FROM facts WHERE object_text IS NULL AND object IS NOT NULL"
        )
        for r in rows:
            value = json.loads(r["object"]) if r["object"] else None
            if isinstance(value, str):
                await conn.execute(
                    "UPDATE facts SET object_text = ? WHERE id = ?", (value, r["id"])
                )
    await conn.commit()
