"""共享 fixture：单个内存 SQLite 连接 + 走依赖覆盖的 ASGI 客户端。

R0 起认证落地：fixture 播种 bootstrap 管理员 → 走真实登录端点拿 token → 注入
`Authorization: Bearer` + `X-Tenant-Id`。既有业务测试无需改动，透明拿到 admin 身份。
"""

from __future__ import annotations

import aiosqlite
import pytest
from httpx import ASGITransport, AsyncClient

import ontic.graph as graph_mod
from ontic.api.deps import get_db, get_graph
from ontic.bootstrap import seed_bootstrap
from ontic.config import get_settings
from ontic.db_migrations import ensure_schema
from ontic.graph.memory import MemoryGraphBackend
from ontic.main import app
from ontic.storage import LocalStorageBackend, set_storage_backend

TENANT = "tenant-a"


def _bootstrap_credentials() -> tuple[str, str]:
    settings = get_settings()
    return settings.bootstrap_admin_email, settings.bootstrap_admin_password


@pytest.fixture
async def conn():
    c = await aiosqlite.connect(":memory:")
    c.row_factory = aiosqlite.Row
    await c.execute("PRAGMA foreign_keys = ON")
    await ensure_schema(c)
    await seed_bootstrap(c)
    yield c
    await c.close()


@pytest.fixture
def graph_backend() -> MemoryGraphBackend:
    """每个测试一个独立的内存图后端：清掉单例缓存后重建，使域层写通镜像与断言同实例。"""
    graph_mod.get_graph_backend.cache_clear()
    return graph_mod.get_graph_backend()


@pytest.fixture
def storage(tmp_path) -> LocalStorageBackend:
    """每个测试一个独立临时目录的对象存储，避免污染工作区。"""
    backend = LocalStorageBackend(str(tmp_path))
    set_storage_backend(backend)
    return backend


async def _login(client: AsyncClient, email: str, password: str) -> str:
    """走真实登录端点拿 access token，返回 Bearer token 字符串。"""
    resp = await client.post("/api/auth/login", json={"email": email, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()["access_token"]


@pytest.fixture
async def client(conn, graph_backend, storage):
    async def override_get_db():
        yield conn

    async def override_get_graph():
        return graph_backend

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_graph] = override_get_graph
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        email, password = _bootstrap_credentials()
        token = await _login(c, email, password)
        c.headers["Authorization"] = f"Bearer {token}"
        c.headers["X-Tenant-Id"] = TENANT
        yield c
    app.dependency_overrides.clear()
