from dataclasses import dataclass, replace
from typing import Optional

from .errors import NoValuationError


@dataclass
class ModelOutput:
    key: str
    label: str
    price: float
    low: float
    high: float
    weight: float
    available: bool = True
    exclude_reason: str = ""
    effective_weight: float = 0.0


@dataclass
class ValuationSummary:
    fair_value: float
    weighted_low: float
    weighted_high: float
    full_low: float
    full_high: float
    upside: Optional[float]
    rating: str
    used_models: list


RATING_RULES = (
    (-0.10, "Overvalued 高估"),
    (0.15, "Fair 合理"),
    (0.50, "Undervalued 低估"),
    (float("inf"), "Significantly Undervalued 显著低估"),
)

UNRATED_LABEL = "Unrated 无法评级（缺少有效现价）"


def rate_upside(upside: Optional[float]) -> str:
    if upside is None:
        return UNRATED_LABEL
    for threshold, label in RATING_RULES:
        if upside < threshold:
            return label
    return RATING_RULES[-1][1]


DEGRADATION_RULES = (
    ("comps_pe", "net_income", 0.0, "net_income <= 0"),
    ("comps_ev_ebitda", "ebitda", 0.0, "ebitda <= 0"),
    ("sotp", "segment_count", 0, "no segments"),
)

# 质量报告缺失必需科目 → 对应模型必须降级（方案决策 ①：补录前不参与加权）
_CRITICAL_MISSING_BY_MODEL = {
    "dcf_gordon": ("dcf", {"revenue", "shares_diluted"}),
    "dcf_exit": ("dcf", {"revenue", "shares_diluted"}),
    "comps_pe": ("comps_pe", {"net_income"}),
    "comps_ev_ebitda": ("comps_ev_ebitda", {"ebitda"}),
}


def _exclude_model(models: list, key: str, reason: str) -> list:
    return [
        replace(m, available=False, exclude_reason=reason) if m.key == key and m.available else m
        for m in models
    ]


def apply_degradation(
    models: list,
    net_income: float = None,
    ebitda: float = None,
    segment_count: int = None,
    dcf_gordon_price: float = None,
    dcf_exit_price: float = None,
    shares: float = None,
    base_revenue: float = None,
    quality_missing: dict = None,
    comps_valid_counts: dict = None,
    min_peers: int = 1,
    audit_failed_models: list = None,
) -> list:
    context = {"net_income": net_income, "ebitda": ebitda, "segment_count": segment_count}
    out = list(models)

    # 1. 基础 PRD 自降级规则（净利<=0 / EBITDA<=0 / 零分部）
    for key, metric_name, floor, reason in DEGRADATION_RULES:
        value = context[metric_name]
        if value is None:
            continue
        if value <= floor:
            out = _exclude_model(out, key, reason)

    # 2. 缺失有效总股本：全部每股估值模型不可用，杜绝按 1.0 股兜底产出荒谬天价
    if shares is not None and shares <= 0:
        for m in list(out):
            out = _exclude_model(out, m.key, "missing or non-positive shares_diluted")

    # 3. 缺失有效基准营收：DCF 不可用
    if base_revenue is not None and base_revenue <= 0:
        out = _exclude_model(out, "dcf_gordon", "base_revenue <= 0")
        out = _exclude_model(out, "dcf_exit", "base_revenue <= 0")

    # 4. 亏损/现金流为负导致 DCF 隐含每股价值 <= 0：自降级剔除，避免负价污染综合中枢
    if dcf_gordon_price is not None and dcf_gordon_price <= 0:
        out = _exclude_model(out, "dcf_gordon", "implied_price <= 0 (亏损或现金流为负)")
    if dcf_exit_price is not None and dcf_exit_price <= 0:
        out = _exclude_model(out, "dcf_exit", "implied_price <= 0 (终值EBITDA为负)")
    for m in list(out):
        if m.key in ("dcf_gordon", "dcf_exit") and m.available and (m.price is None or m.price <= 0):
            out = _exclude_model(out, m.key, "implied_price <= 0 (亏损或现金流为负)")

    # 5. 数据质量报告中缺失关键科目：补录前不参与加权
    if quality_missing:
        for model_key, (q_key, critical_set) in _CRITICAL_MISSING_BY_MODEL.items():
            miss_list = quality_missing.get(q_key) or []
            hit = [acc for acc in miss_list if acc in critical_set]
            if hit:
                out = _exclude_model(out, model_key, f"missing required accounts: {', '.join(hit)}")

    # 6. 可比公司有效正样本不足
    if comps_valid_counts:
        if comps_valid_counts.get("pe") is not None and comps_valid_counts["pe"] < min_peers:
            out = _exclude_model(out, "comps_pe", f"insufficient valid peers ({comps_valid_counts['pe']})")
        if comps_valid_counts.get("ev_ebitda") is not None and comps_valid_counts["ev_ebitda"] < min_peers:
            out = _exclude_model(out, "comps_ev_ebitda", f"insufficient valid peers ({comps_valid_counts['ev_ebitda']})")

    # 7. 财务勾稽核验失败关联的模型降级
    if audit_failed_models:
        for model_key in audit_failed_models:
            out = _exclude_model(out, model_key, "financial audit check failed")

    return out


def summarize(models: list, current_price: Optional[float]) -> ValuationSummary:
    available = [m for m in models if m.available and m.weight > 0]
    if not available:
        raise NoValuationError("all valuation models are unavailable")
    weight_sum = sum(m.weight for m in available)
    if weight_sum <= 0:
        raise NoValuationError("total weight of available models must be positive")

    for m in models:
        if m.available and m.weight > 0:
            m.effective_weight = m.weight / weight_sum
        else:
            m.effective_weight = 0.0

    fair = sum(m.price * m.weight for m in available) / weight_sum
    weighted_low = sum(m.low * m.weight for m in available) / weight_sum
    weighted_high = sum(m.high * m.weight for m in available) / weight_sum
    full_low = min(m.low for m in available)
    full_high = max(m.high for m in available)

    if current_price is None or current_price <= 0:
        upside = None
        rating = UNRATED_LABEL
    else:
        upside = fair / current_price - 1.0
        rating = rate_upside(upside)

    return ValuationSummary(
        fair_value=fair,
        weighted_low=weighted_low,
        weighted_high=weighted_high,
        full_low=full_low,
        full_high=full_high,
        upside=upside,
        rating=rating,
        used_models=[m.key for m in available],
    )
