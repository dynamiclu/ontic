"""应用管理（数据层）：应用 CRUD / 会话 / 消息 / 分享链接。"""

from __future__ import annotations

import pytest

from ontic.domain import apps as app_domain
from ontic.domain.apps import ChatMessage


@pytest.mark.asyncio
async def test_create_and_list_apps(client):
    r = await client.post("/api/apps", json={"name": "客服助手", "description": "demo"})
    assert r.status_code == 201
    app_id = r.json()["app"]["id"]

    listing = await client.get("/api/apps")
    assert listing.status_code == 200
    assert [a["name"] for a in listing.json()["apps"]] == ["客服助手"]

    got = await client.get(f"/api/apps/{app_id}")
    assert got.json()["app"]["description"] == "demo"


@pytest.mark.asyncio
async def test_session_and_messages(client, conn):
    r = await client.post("/api/apps", json={"name": "App"})
    app_id = r.json()["app"]["id"]

    session = await client.post(f"/api/apps/{app_id}/sessions")
    session_id = session.json()["session"]["id"]

    for i in range(3):
        await app_domain.add_message(conn, ChatMessage(
            session_id=session_id, app_id=app_id, tenant_id="tenant-a",
            role="user", content=f"msg-{i}",
        ))

    msgs = await client.get(f"/api/sessions/{session_id}/messages")
    assert msgs.status_code == 200
    body = msgs.json()
    # 返回时按时间正序（最新在前翻转为旧在前）。
    assert [m["content"] for m in body["messages"]] == ["msg-0", "msg-1", "msg-2"]
    assert body["next_cursor"] is None


@pytest.mark.asyncio
async def test_share_link_anonymous(client):
    r = await client.post("/api/apps", json={"name": "公开助手"})
    app_id = r.json()["app"]["id"]

    share = await client.post(f"/api/apps/{app_id}/share")
    slug = share.json()["share_slug"]

    # 去掉认证头，模拟匿名访问分享落地页。
    client.headers.pop("Authorization", None)
    landing = await client.get(f"/api/share/{slug}")
    assert landing.status_code == 200
    assert landing.json()["app"]["name"] == "公开助手"


@pytest.mark.asyncio
async def test_share_disabled_404(client):
    landing = await client.get("/api/share/does-not-exist")
    assert landing.status_code == 404


@pytest.mark.asyncio
async def test_delete_app_cascades(client, conn):
    r = await client.post("/api/apps", json={"name": "App"})
    app_id = r.json()["app"]["id"]
    session = await client.post(f"/api/apps/{app_id}/sessions")
    session_id = session.json()["session"]["id"]
    await app_domain.add_message(conn, ChatMessage(
        session_id=session_id, app_id=app_id, tenant_id="tenant-a",
        role="user", content="hi",
    ))

    assert (await client.delete(f"/api/apps/{app_id}")).status_code == 204
    # 级联清理：会话消息接口应 404（会话已被删）。
    assert (await client.get(f"/api/sessions/{session_id}/messages")).status_code == 404
