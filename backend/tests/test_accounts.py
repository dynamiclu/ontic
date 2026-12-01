"""账号管理（admin）+ 系统配置 + 审计日志。"""

from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_create_and_list_accounts(client):
    r = await client.post(
        "/api/accounts",
        json={"email": "bob@example.com", "password": "bob-pass-123", "name": "Bob"},
    )
    assert r.status_code == 201
    assert r.json()["email"] == "bob@example.com"
    assert r.json()["role"] == "user"

    listing = await client.get("/api/accounts")
    assert listing.status_code == 200
    emails = [a["email"] for a in listing.json()["accounts"]]
    assert "bob@example.com" in emails


@pytest.mark.asyncio
async def test_duplicate_email_conflict(client):
    await client.post(
        "/api/accounts",
        json={"email": "dup@example.com", "password": "dup-pass-123", "name": "Dup"},
    )
    r = await client.post(
        "/api/accounts",
        json={"email": "dup@example.com", "password": "other-pass", "name": "Dup2"},
    )
    assert r.status_code == 409


@pytest.mark.asyncio
async def test_disable_account_blocks_login(client):
    created = await client.post(
        "/api/accounts",
        json={"email": "carol@example.com", "password": "carol-pass-1", "name": "Carol"},
    )
    account_id = created.json()["id"]
    r = await client.patch(
        f"/api/accounts/{account_id}", json={"status": "disabled"}
    )
    assert r.status_code == 200

    login = await client.post(
        "/api/auth/login",
        json={"email": "carol@example.com", "password": "carol-pass-1"},
    )
    assert login.status_code == 401


@pytest.mark.asyncio
async def test_password_policy_rejected(client):
    r = await client.post(
        "/api/accounts",
        json={"email": "weak@example.com", "password": "short", "name": "Weak"},
    )
    assert r.status_code == 422


@pytest.mark.asyncio
async def test_system_config_masks_secret(client):
    await client.put("/api/system/config", json={"key": "llm.api_key", "value": "sk-secret"})
    r = await client.get("/api/system/config")
    assert r.status_code == 200
    assert r.json()["config"]["llm.api_key"] == "****"


@pytest.mark.asyncio
async def test_audit_logs_record_admin_actions(client):
    await client.post(
        "/api/accounts",
        json={"email": "audit@example.com", "password": "audit-pass-1", "name": "Audit"},
    )
    r = await client.get("/api/audit-logs")
    assert r.status_code == 200
    actions = [log["action"] for log in r.json()["audit_logs"]]
    assert "account.create" in actions


@pytest.mark.asyncio
async def test_tenants_list_for_admin(client):
    r = await client.get("/api/tenants")
    assert r.status_code == 200
    tenant_ids = [t["tenant_id"] for t in r.json()["tenants"]]
    assert "default" in tenant_ids
