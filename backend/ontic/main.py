"""FastAPI 入口。

启动时幂等建表；`uvicorn ontic.main:app --reload` 可启动并响应 `/ontic/healthz`。
单端口一体化：存在 frontend/build（SvelteKit adapter-static 产物）时，由本进程直接
托管前端静态资源 + SPA 兜底，与 API 共用一个端口（参考 bayeragent），整站挂在 /ontic 下。
业务路由按 `docs/ROADMAP.md` 分阶段接入（P1 本体+实体+溯源，P2 推理，...）。
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

import structlog
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from ontic.api.router import api_router
from ontic.bootstrap import seed_bootstrap
from ontic.config import get_settings
from ontic.db import get_conn
from ontic.db_migrations import ensure_schema
from ontic.domain.entities import UnknownTermTypeError
from ontic.domain.ontology import ValidationError
from ontic.graph import get_graph_backend
from ontic.graph.memory import MemoryGraphBackend

logger = structlog.get_logger()
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("Ontic starting", graph_backend=settings.graph_backend)
    conn = await get_conn()
    try:
        await ensure_schema(conn)
        await seed_bootstrap(conn)
        # 内存图后端进程重启即失，启动时从镜像回灌，保证读路径与真相源一致。
        backend = get_graph_backend()
        if isinstance(backend, MemoryGraphBackend):
            await backend.hydrate(conn)
    finally:
        await conn.close()
    yield
    logger.info("Ontic stopped")


def _mount_frontend(app: FastAPI, base: str) -> None:
    """单端口一体化：托管 SvelteKit 静态产物（adapter-static 输出 frontend/build）。

    - {base}/_app/...   SvelteKit 带 hash 的不可变资源（长缓存由文件名保证）
    - {base}/...        其余 GET 走 SPA 兜底 200.html
    - {base}/api、{base}/healthz 等已注册路由优先，不会被 catch-all 吞掉
    仅在 200.html 存在时启用；纯后端 dev（未构建前端）自动跳过。
    """
    dist_dir = Path(settings.frontend_dist).resolve()
    fallback = dist_dir / "200.html"
    if not settings.serve_frontend or not fallback.is_file():
        return

    app_assets = dist_dir / "_app"
    if app_assets.is_dir():
        app.mount(f"{base}/_app", StaticFiles(directory=str(app_assets)), name="sveltekit-assets")

    @app.get(f"{base}/{{full_path:path}}", include_in_schema=False)
    async def spa_fallback(full_path: str):
        # 不吞未匹配的 API 路径，让 /api/... 404 保持 JSON 而非返回前端页面
        if full_path == "api" or full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        # 优先返回 dist 根目录下的公开文件（favicon 等）
        if full_path:
            candidate = dist_dir / full_path
            if candidate.is_file():
                return FileResponse(str(candidate))
        # 其余一律返回 SPA 入口；no-store 让改版后无需清浏览器缓存
        return FileResponse(
            str(fallback),
            headers={"Cache-Control": "no-store, must-revalidate"},
        )

    logger.info("frontend mounted", dist=str(dist_dir), base=base)


def create_app() -> FastAPI:
    app = FastAPI(
        title=f"{settings.app_name}（知本）",
        description="基于本体技术的企业知识库管理平台",
        version="0.1.0",
        lifespan=lifespan,
    )
    base = settings.base_path.rstrip("/")

    @app.exception_handler(ValidationError)
    @app.exception_handler(UnknownTermTypeError)
    async def _domain_error(_request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=400, content={"detail": str(exc)})

    # 整站挂载在 /ontic 下：API -> /ontic/api，健康检查 -> /ontic/healthz，前端 -> /ontic/...
    app.include_router(api_router, prefix=f"{base}{settings.api_prefix}")

    @app.get(f"{base}/healthz", tags=["health"])
    async def healthz() -> dict[str, str]:
        return {"status": "ok", "service": settings.app_name, "name": "知本"}

    @app.get("/", include_in_schema=False)
    async def root_redirect() -> RedirectResponse:
        return RedirectResponse(url=f"{base}/")

    # /ontic（不带尾斜杠）也重定向到 /ontic/，避免 catch-all 匹配不到而 404
    @app.get(f"{base}", include_in_schema=False)
    async def base_redirect() -> RedirectResponse:
        return RedirectResponse(url=f"{base}/")

    _mount_frontend(app, base)
    return app


app = create_app()
