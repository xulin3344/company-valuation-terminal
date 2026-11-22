"""FastAPI 薄路由层（<200 行）：仅负责参数契约校验与 HTTP 响应映射，业务逻辑收归 services.py。"""
import io
import time
from typing import Optional
import zipfile

from fastapi import APIRouter, Body, HTTPException, Response

from ..data.providers.market_data_provider import fetch_analyst_estimates, fetch_market_overview
from ..engine.errors import EngineError
from . import store
from .orchestrator import run_full_valuation
from .pdf_export import generate_pdf, safe_filename_stem
from .schemas import AnalyzeRequest, DirectPDFExportReq, RecalculateRequest, SaveProjectRequest
from .services import (
    DEFAULT_PEERS_POOL,
    PEERS_BY_INDUSTRY,
    analyze_company_service,
    fetch_single_peer_service,
    list_sotp_presets_service,
    search_stocks_service,
)

router = APIRouter(prefix="/api")


@router.get("/search")
def search_endpoint(q: str = "", market: Optional[str] = None):
    return {"results": search_stocks_service(q, market=market)}


@router.post("/analyze")
def analyze_endpoint(req: AnalyzeRequest):
    try:
        return analyze_company_service(req.ticker, req.market, overrides=req.overrides)
    except EngineError as exc:
        raise HTTPException(status_code=422, detail=f"valuation engine failed: {exc}")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"invalid input: {exc}")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"data fetch failed: {exc}")


@router.post("/recalculate")
def recalculate_endpoint(req: RecalculateRequest):
    try:
        return run_full_valuation(req.model_dump())
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"valuation engine failed: {exc}")


@router.get("/market/extras")
def market_extras_endpoint(ticker: str, market: str = "US"):
    """按需异步拉取分析师一致预期与行情概览，不阻塞 /api/analyze 首屏耗时。"""
    return {
        "analyst_estimates": fetch_analyst_estimates(ticker, market=market),
        "market_overview": fetch_market_overview(ticker, market=market),
    }


@router.get("/comps/pool")
def comps_pool_endpoint(industry: Optional[str] = None):
    if industry and industry in PEERS_BY_INDUSTRY:
        return {"peers": PEERS_BY_INDUSTRY[industry], "industry": industry}
    return {"peers": DEFAULT_PEERS_POOL, "industry": "consumer_ip"}


@router.get("/comps/peer")
def fetch_single_peer_endpoint(ticker: str):
    """按股票代码实时拉取单家可比公司财务与估值指标（供前端可比池动态新增）。"""
    peer = fetch_single_peer_service(ticker.strip())
    if not peer:
        raise HTTPException(status_code=404, detail=f"unable to fetch peer data for {ticker}")
    return {"peer": peer}


@router.get("/sotp/presets")
def sotp_presets_endpoint():
    """SOTP 预设模板唯一事实来源（SSOT）。"""
    return {"presets": list_sotp_presets_service()}


@router.post("/projects")
def save_project_endpoint(req: SaveProjectRequest):
    return store.save_project(
        req.name, req.ticker, req.market, req.payload, req.project_id, snapshot=req.snapshot
    )


@router.get("/projects")
def list_projects_endpoint():
    return {"projects": store.list_projects()}


@router.get("/projects/export-all")
def export_all_projects_endpoint():
    projects = store.list_projects()
    out = []
    for proj in projects:
        try:
            result = run_full_valuation(proj["payload"])
        except Exception:
            result = None
        out.append({
            "project": {k: proj[k] for k in ("id", "name", "ticker", "market", "created_at", "updated_at")},
            "assumptions": proj["payload"],
            "result": result,
        })
    return {"projects": out}


def _build_pdf_zip(projects: list) -> bytes:
    zip_buffer = io.BytesIO()
    with zipfile.ZipFile(zip_buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for proj in projects:
            try:
                result = run_full_valuation(proj["payload"])
            except Exception:
                continue
            pdf_bytes = generate_pdf(
                {
                    "name": proj["name"],
                    "ticker": proj["ticker"],
                    "market": proj["market"],
                    "updated_at": proj["updated_at"],
                    "currency": proj["payload"].get("currency"),
                },
                proj["payload"],
                result,
            )
            stem = safe_filename_stem(proj["ticker"])
            short_id = safe_filename_stem(proj["id"])[:8]
            zf.writestr(f"{stem}_{short_id}_valuation.pdf", pdf_bytes)
    zip_buffer.seek(0)
    return zip_buffer.getvalue()


@router.get("/projects/export-all/pdf")
def export_all_projects_pdf_endpoint():
    content = _build_pdf_zip(store.list_projects())
    return Response(
        content=content,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="all_valuations.zip"'},
    )


@router.post("/projects/export-selected")
def export_selected_projects_endpoint(ids: list = Body(...)):
    projects = [p for pid in ids if (p := store.load_project(pid))]
    content = _build_pdf_zip(projects)
    return Response(
        content=content,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="selected_valuations.zip"'},
    )


@router.get("/projects/{project_id}")
def load_project_endpoint(project_id: str):
    proj = store.load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="project not found")
    return proj


@router.delete("/projects/{project_id}")
def delete_project_endpoint(project_id: str):
    if not store.delete_project(project_id):
        raise HTTPException(status_code=404, detail="project not found")
    return {"deleted": True, "id": project_id}


@router.get("/projects/{project_id}/export")
def export_project_endpoint(project_id: str):
    proj = store.load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="project not found")
    try:
        result = run_full_valuation(proj["payload"])
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"valuation engine failed: {exc}")
    return {
        "project": {k: proj[k] for k in ("id", "name", "ticker", "market", "created_at", "updated_at")},
        "assumptions": proj["payload"],
        "result": result,
    }


@router.get("/projects/{project_id}/export/pdf")
def export_project_pdf_endpoint(project_id: str):
    proj = store.load_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="project not found")
    try:
        result = run_full_valuation(proj["payload"])
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"valuation engine failed: {exc}")
    pdf_bytes = generate_pdf(
        {
            "name": proj["name"],
            "ticker": proj["ticker"],
            "market": proj["market"],
            "updated_at": proj["updated_at"],
            "currency": proj["payload"].get("currency"),
        },
        proj["payload"],
        result,
    )
    stem = safe_filename_stem(proj["ticker"])
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{stem}_valuation.pdf"'},
    )


@router.post("/export/pdf")
def direct_export_pdf_endpoint(req: DirectPDFExportReq):
    try:
        val_result = req.result or run_full_valuation(req.assumptions)
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"valuation engine failed: {exc}")

    pdf_bytes = generate_pdf(
        {
            "name": req.name or f"{req.ticker} 上市公司",
            "ticker": req.ticker,
            "market": req.market,
            "currency": req.currency or req.assumptions.get("currency"),
            "updated_at": time.strftime("%Y-%m-%d"),
        },
        req.assumptions,
        val_result,
        data_verification=req.data_verification,
    )
    stem = safe_filename_stem(req.ticker)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{stem}_valuation_report.pdf"'},
    )
