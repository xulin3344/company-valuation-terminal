"""FastAPI Pydantic v2 强类型请求/响应契约定义。"""
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field


class AnalyzeRequest(BaseModel):
    ticker: str = Field(..., min_length=1, description="股票代码、名称或简拼")
    market: str = Field("HK", description="市场代码: HK, US 或 CN")
    overrides: Optional[Dict[str, float]] = Field(
        default=None,
        description="用户手工补录的缺失科目覆盖值（如 da, capex, cash, debt, shares_diluted, price）",
    )


class WACCInputsSchema(BaseModel):
    rf: float = Field(..., ge=-0.05, le=0.30)
    beta: float = Field(..., ge=0.0, le=6.0)
    erp: float = Field(..., ge=0.0, le=0.25)
    size_premium: float = Field(0.0, ge=-0.05, le=0.15)
    country_risk_premium: float = Field(0.0, ge=0.0, le=0.15)
    kd: float = Field(0.035, ge=0.0, le=0.30)
    tax_rate: float = Field(0.23, ge=0.0, lt=1.0)
    weight_equity: float = Field(0.98, ge=0.0, le=1.0)

    model_config = {"extra": "ignore"}


class ForecastAssumptionsSchema(BaseModel):
    base_revenue: float = Field(..., ge=0.0)
    growth: List[float] = Field(..., min_length=5, max_length=5)
    gross_margin: List[float] = Field(..., min_length=5, max_length=5)
    selling_ratio: List[float] = Field(..., min_length=5, max_length=5)
    admin_ratio: List[float] = Field(..., min_length=5, max_length=5)
    da_pct: List[float] = Field(..., min_length=5, max_length=5)
    capex_pct: List[float] = Field(..., min_length=5, max_length=5)
    nwc_pct_of_rev_delta: float = Field(0.03, ge=0.0)
    tax_rate: float = Field(0.23, ge=0.0, lt=1.0)
    ebit_margin: Optional[List[float]] = Field(default=None, min_length=5, max_length=5)
    other_opex_ratio: Optional[List[float]] = Field(default=None, min_length=5, max_length=5)

    model_config = {"extra": "ignore"}


class RecalculateRequest(BaseModel):
    wacc_inputs: WACCInputsSchema
    forecast_assumptions: ForecastAssumptionsSchema
    dcf_params: Optional[Dict[str, Any]] = None
    comps: Optional[Dict[str, Any]] = None
    sotp: Optional[Dict[str, Any]] = None
    summary: Optional[Dict[str, Any]] = None
    currency: Optional[str] = None


class SaveProjectRequest(BaseModel):
    name: str = Field(..., min_length=1)
    ticker: str = Field(..., min_length=1)
    market: str = Field(..., min_length=1)
    payload: Dict[str, Any]
    project_id: Optional[str] = None
    snapshot: Optional[Dict[str, Any]] = None


class DirectPDFExportReq(BaseModel):
    name: Optional[str] = None
    ticker: str
    market: str
    currency: Optional[str] = None
    assumptions: Dict[str, Any]
    result: Optional[Dict[str, Any]] = None
    data_verification: Optional[Dict[str, Any]] = None
