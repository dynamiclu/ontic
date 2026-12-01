"""健康检查与 app 启动的冒烟测试。"""

from __future__ import annotations

import pytest
from httpx import ASGITransport, AsyncClient

from ontic.main import app


@pytest.mark.asyncio
async def test_healthz():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


@pytest.mark.asyncio
async def test_tenants_list_requires_auth():
    # R0 起 /api/tenants 需要认证；未带 token 应 401。
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get("/api/tenants")
    assert resp.status_code == 401
