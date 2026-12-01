"""配置层。

本地零配置开发默认 SQLite + 内存图后端，生产切 PostgreSQL + Neo4j/AGE。
参照 customer_rag 的经验：本地开发机常装不了 PostgreSQL/pgvector，
所以治理/镜像库的默认值必须是 SQLite，而不是 PostgreSQL。
"""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="ONTIC_", env_file=".env", extra="ignore")

    app_name: str = "Ontic"
    api_prefix: str = "/api"
    # 整站统一挂载在 /ontic 下（反向代理/子路径部署），API 实际为 /ontic/api。
    base_path: str = "/ontic"

    # 治理/镜像库（aiosqlite 纯路径，非 SQLAlchemy URL）。默认 SQLite 零配置。
    db_path: str = "./data/ontic.db"

    # 图后端：memory（假实现，测试/零配置开发）/ neo4j / age。
    graph_backend: str = "memory"
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "password"
    age_dsn: str = "postgresql://postgres:postgres@localhost:5432/ontic"

    # 向量后端：none（跳过检索）/ pgvector / milvus。
    vector_backend: str = "none"

    # LLM provider（抽取/意图识别/归纳用）。OpenAI 兼容端点（阿里云百炼 DashScope）。
    # api_key 为空时不发起调用、明确报错；生产从 ONTIC_LLM_API_KEY 注入。
    llm_base_url: str = (
        "https://llm-2u70d1ogstt9rqsz.cn-beijing.maas.aliyuncs.com/compatible-mode/v1"
    )
    llm_api_key: str = ""
    llm_model: str = "qwen-plus"

    # 认证（R0）：JWT 会话 + 密码策略 + bootstrap 管理员。
    # 生产必须覆盖 secret；dev 用固定默认值，零配置也能跑。
    auth_jwt_secret: str = "dev-secret-change-me-in-production"
    auth_access_expire_seconds: int = 900  # 15 分钟
    auth_refresh_expire_seconds: int = 604800  # 7 天
    auth_password_min_length: int = 8
    auth_max_failed_attempts: int = 5
    auth_lockout_seconds: int = 300
    bootstrap_admin_email: str = "admin@ontic.local"
    bootstrap_admin_password: str = "admin123!"

    # 文档存储（R1）：本地磁盘 dev；生产切 S3/MinIO/OSS/COS。
    storage_driver: str = "local"
    storage_path: str = "./data/storage"

    log_level: str = "INFO"

    # 前端托管（单端口一体化）：SvelteKit 静态构建产物目录，相对后端 CWD 解析。
    # 存在 frontend/build/200.html 时，FastAPI 直接托管前端 + API，一个端口对外（参考 bayeragent）。
    frontend_dist: str = "../frontend/build"
    serve_frontend: bool = True


@lru_cache
def get_settings() -> Settings:
    return Settings()
