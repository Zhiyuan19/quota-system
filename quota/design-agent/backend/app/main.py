# -*- coding: utf-8 -*-
"""FastAPI 入口：设计图纸辅助生成智能体（P1 后端骨架）。

启动:
    cd design-agent/backend
    python3 -m uvicorn app.main:app --host 0.0.0.0 --port 8010 --reload
"""
import os
import tempfile
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import assistant, changesets, chat, files, projects, rules
from .config import DEFAULT_DATA_DIR, DEFAULT_MANIFEST, DEFAULT_TEMPLATE
from .db import Database
from .services.lo_recalc import soffice_info

STATIC_DIR = Path(__file__).resolve().parent / "static"


def _resolve_data_dir(data_dir: Path | str | None) -> Path:
    raw = Path(data_dir or os.environ.get("DESIGN_AGENT_DATA_DIR", DEFAULT_DATA_DIR))
    # Windows 进程经 \\wsl.localhost 访问 SQLite 会因 9p 文件锁报 database is locked，
    # 开发时（Git Bash/Windows Python）自动回退到本机临时目录；WSL/Linux 下仍用项目内 data/。
    if os.name == "nt":
        norm = str(raw).replace("/", "\\").lower()
        if norm.startswith("\\\\wsl.localhost") or norm.startswith("//wsl.localhost"):
            raw = Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "design-agent-data"
    return raw


def create_app(data_dir: Path | str | None = None, manifest_path: Path | str | None = None) -> FastAPI:
    app = FastAPI(title="设计图纸辅助生成智能体", version="0.1.0")
    app.state.data_dir = _resolve_data_dir(data_dir)
    app.state.data_dir.mkdir(parents=True, exist_ok=True)
    app.state.db = Database(app.state.data_dir)
    app.state.manifest_path = Path(manifest_path or os.environ.get("DESIGN_AGENT_MANIFEST", DEFAULT_MANIFEST))
    app.state.template_path = Path(os.environ.get("DESIGN_AGENT_TEMPLATE", DEFAULT_TEMPLATE))

    app.add_middleware(
        CORSMiddleware, allow_origins=["*"], allow_credentials=True,
        allow_methods=["*"], allow_headers=["*"],
    )
    app.include_router(projects.router, prefix="/api")
    app.include_router(files.router, prefix="/api")
    app.include_router(changesets.router, prefix="/api")
    app.include_router(assistant.router, prefix="/api")
    app.include_router(chat.router, prefix="/api")
    app.include_router(rules.router, prefix="/api")

    @app.get("/api/health")
    def health():
        return {"status": "ok", "service": "design-agent", "version": "0.1.0"}

    @app.get("/api/system/libreoffice")
    def libreoffice_status():
        return soffice_info()

    @app.get("/api/system/dwg-converter")
    def dwg_converter_status():
        from .services.cad_extract import converter_status
        return converter_status()

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/")
    def index():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/rules")
    @app.get("/rules/")
    def rules_page():
        # 规则库只读可视化页面（浅色极简风格，数据来自 /api/rulepack/*）
        return FileResponse(STATIC_DIR / "rules.html")

    @app.get("/editor")
    @app.get("/editor/")
    def univer_editor():
        # Univer 在线编辑页（Vite 构建产物在 static/editor/，base=/static/editor/）
        return FileResponse(STATIC_DIR / "editor" / "index.html")

    return app


app = create_app()
