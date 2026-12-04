"""非遗文化传承保护平台 后端服务入口。

启动：uvicorn app.main:app --host 127.0.0.1 --port 8000
健康检查：GET /api/health
"""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.routers import ROUTERS
from app.routers.funding_control import router as funding_control_router
from app.store import store

app = FastAPI(title="非遗文化传承保护平台", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/api/health")
def health() -> dict[str, object]:
    """健康检查：确认服务已经监听、示例数据已经就绪。"""
    return {"ok": True, "app": settings.app_name, "modules": len(store.module_names())}


@app.get("/api/overview")
def overview() -> dict[str, object]:
    """运营概览：把各业务模块的待处理量汇总成看板卡片。"""
    return store.overview()


# 代办拨款核拨专用链路放在通用动态资源路由之前，避免 /funding-control/state
# 这类两段路径被 /{module}/{entry_id} 提前匹配。
for control_prefix in (
    "/api/funding-control",
    "/api/proxy-funding",
    "/api/funding-proxy",
    "/api/proxy_voucher",
):
    app.include_router(funding_control_router, prefix=control_prefix)

# 资源路由含 /api/{module}，必须放在 health / overview 之后注册，
# 否则固定路径会被动态路径抢先匹配。
for module in ROUTERS:
    app.include_router(module.router)
