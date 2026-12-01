"""限流与分享链接治理的测试。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi import HTTPException

from ontic import rate_limit
from ontic.domain import apps as app_domain
from ontic.domain.apps import App


def test_rate_limiter_enforces(monkeypatch):
    # 用独立限流器，避免模块级单例状态跨测试串扰。
    monkeypatch.setattr(rate_limit, "_limiter", rate_limit.SlidingWindowLimiter())
    for _ in range(3):
        rate_limit.enforce("k", limit=3, window_seconds=60)
    with pytest.raises(HTTPException) as exc:
        rate_limit.enforce("k", limit=3, window_seconds=60)
    assert exc.value.status_code == 429


@pytest.mark.asyncio
async def test_share_expiry_and_disable(conn):
    tenant = "t-share"
    app = await app_domain.create_app(conn, App(tenant_id=tenant, name="a"))

    # 过期链接：过期时间设为过去 → 不可访问。
    past = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    app = await app_domain.enable_share(conn, tenant, app.id, expires_at=past)
    assert await app_domain.get_app_by_slug(conn, app.share_slug) is None

    # 永久链接：重新开启 → 可访问。
    app = await app_domain.enable_share(conn, tenant, app.id, expires_at=None)
    assert await app_domain.get_app_by_slug(conn, app.share_slug) is not None

    # 关闭分享 → 不可访问。
    await app_domain.disable_share(conn, tenant, app.id)
    assert await app_domain.get_app_by_slug(conn, app.share_slug) is None
