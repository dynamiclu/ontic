"""认证：登录 / 防枚举 / 锁定 / me / refresh / 租户隔离。"""

from __future__ import annotations

import pytest

from ontic.config import get_settings

BOOTSTRAP = get_settings().bootstrap_admin_email


@pytest.mark.asyncio
async def test_login_and_me(client):
    me = await client.get("/api/auth/me")
    assert me.status_code == 200
    body = me.json()
    assert body["account"]["email"] == BOOTSTRAP
    assert body["account"]["role"] == "admin"
    assert "default" in body["tenants"]  # bootstrap 播种的默认租户


@pytest.mark.asyncio
async def test_missing_token_is_401(client):
    # 不带 token 直接打业务端点应 401，而非落到「缺 tenant」。
    client.headers.pop("Authorization", None)
    r = await client.get("/api/terms")
    assert r.status_code == 401


@pytest.mark.asyncio
async def test_login_no_user_enumeration(client):
    # 邮箱不存在 vs 密码错误：同一条 401 文案，不泄露差异。
    r1 = await client.post(
        "/api/auth/login", json={"email": "nobody@example.com", "password": "x" * 8}
    )
    r2 = await client.post(
        "/api/auth/login", json={"email": BOOTSTRAP, "password": "wrong-pass"}
    )
    assert r1.status_code == r2.status_code == 401
    assert r1.json()["detail"] == r2.json()["detail"]


@pytest.mark.asyncio
async def test_login_locks_after_repeated_failures(client):
    settings = get_settings()
    for _ in range(settings.auth_max_failed_attempts):
        r = await client.post(
            "/api/auth/login", json={"email": BOOTSTRAP, "password": "wrong-pass"}
        )
        assert r.status_code == 401
    # 第 N+1 次即使密码正确也应锁定。
    locked = await client.post(
        "/api/auth/login",
        json={"email": BOOTSTRAP, "password": settings.bootstrap_admin_password},
    )
    assert locked.status_code == 423


@pytest.mark.asyncio
async def test_refresh_flow(client):
    settings = get_settings()
    login = await client.post(
        "/api/auth/login",
        json={"email": BOOTSTRAP, "password": settings.bootstrap_admin_password},
    )
    refresh_token = login.json()["refresh_token"]
    r = await client.post("/api/auth/refresh", json={"refresh_token": refresh_token})
    assert r.status_code == 200
    assert r.json()["access_token"]


@pytest.mark.asyncio
async def test_tenant_isolation_user_cannot_cross(client, conn):
    # 建一个 user，绑定 tenant-a。
    create = await client.post(
        "/api/accounts",
        json={"email": "alice@example.com", "password": "alice-pass-1", "name": "Alice"},
    )
    assert create.status_code == 201
    user_id = create.json()["id"]
    await client.post(
        f"/api/accounts/{user_id}/tenants", json={"tenant_id": "tenant-a"}
    )

    # 用 user 身份登录。
    login = await client.post(
        "/api/auth/login",
        json={"email": "alice@example.com", "password": "alice-pass-1"},
    )
    user_token = login.json()["access_token"]

    # 换成 user token，访问自己租户 → 通过；跨租户 → 403。
    client.headers["Authorization"] = f"Bearer {user_token}"
    ok = await client.get("/api/terms")  # X-Tenant-Id=tenant-a 仍挂着
    assert ok.status_code == 200

    client.headers["X-Tenant-Id"] = "tenant-b"
    forbidden = await client.get("/api/terms")
    assert forbidden.status_code == 403
