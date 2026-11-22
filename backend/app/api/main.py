"""FastAPI 应用入口与统一应用工厂（Web 与桌面端共用）。

启动：uvicorn app.api.main:app --reload --port 8000
"""
from contextlib import asynccontextmanager
import pathlib
from typing import Optional

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .routes import router
from . import store

APP_VERSION = "0.5.0"

DEFAULT_WEB_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8000",
    "http://127.0.0.1:8000",
]

DEFAULT_DIST_DIR = pathlib.Path(__file__).resolve().parents[3] / "frontend" / "dist"


def _is_unsafe_path(raw_path: str) -> bool:
    if not raw_path:
        return False
    normalized = raw_path.replace("\\", "/")
    if normalized.startswith("/") or ".." in pathlib.PurePosixPath(normalized).parts:
        return True
    if "\\" in raw_path or "\x00" in raw_path:
        return True
    return False


def create_app(
    mode: str = "web",
    allowed_origins: Optional[list[str]] = None,
    serve_dist: bool = True,
    dist_dir: Optional[pathlib.Path] = None,
) -> FastAPI:
    """统一创建 FastAPI 应用实例（Web 开发/部署与桌面端共用同一安全配置与路由）。"""
    origins = list(allowed_origins) if allowed_origins is not None else list(DEFAULT_WEB_ORIGINS)
    # 严禁 allow_origins=["*"] 与 allow_credentials=True 组合
    allow_credentials = "*" not in origins

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        store.init_db()
        yield

    application = FastAPI(
        title="万能估值终端 API",
        description="上市公司多模型估值引擎：DCF + Comps + SOTP + 加权汇总",
        version=APP_VERSION,
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=allow_credentials,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["*"],
    )

    # 严格拦截跨站浏览器直接请求本地 API（防止非授权网页脚本读写本地数据）
    if mode == "desktop":
        allowed_set = set(origins)

        @application.middleware("http")
        async def enforce_desktop_origin(request: Request, call_next):
            origin = request.headers.get("origin")
            if origin and origin not in allowed_set:
                return JSONResponse(status_code=403, content={"detail": "Forbidden origin"})
            return await call_next(request)

    application.include_router(router)

    @application.get("/api/health")
    def health():
        return {"status": "ok", "mode": mode, "version": APP_VERSION}

    target_dist = pathlib.Path(dist_dir) if dist_dir is not None else DEFAULT_DIST_DIR
    if serve_dist and target_dist.exists():
        dist_root = target_dist.resolve()
        assets_dir = dist_root / "assets"
        if assets_dir.exists():
            application.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @application.get("/{full_path:path}")
        def serve_spa(full_path: str):
            # 1. 不存在的 /api/* 必须返回 404 JSON，不得回退 HTML
            if full_path == "api" or full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="API endpoint not found")
            # 2. 拦截任意路径穿越企图（含 URL 解码后的 .. 与反斜杠）
            if _is_unsafe_path(full_path):
                raise HTTPException(status_code=404, detail="Not Found")
            if full_path:
                candidate = (dist_root / full_path).resolve()
                if not candidate.is_relative_to(dist_root):
                    raise HTTPException(status_code=404, detail="Not Found")
                if candidate.is_file():
                    return FileResponse(str(candidate))
                # 带扩展名但不存在的静态资源直接 404，防止探测敏感文件
                if "." in pathlib.PurePosixPath(full_path).name:
                    raise HTTPException(status_code=404, detail="Not Found")
            index_file = dist_root / "index.html"
            if not index_file.is_file():
                raise HTTPException(status_code=404, detail="Frontend build missing")
            return FileResponse(str(index_file))

    return application


app = create_app(mode="web", serve_dist=True)

__all__ = ["app", "create_app", "APP_VERSION"]
