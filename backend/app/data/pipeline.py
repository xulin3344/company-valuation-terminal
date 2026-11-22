"""数据流水线：抓取、标准化、手动覆盖补录与纯函数引擎输入组装。

架构铁律：
- 仅 analyze() / fetch_with_fallback() 允许触网；
- build_engine_inputs() 与 build_forecast_assumptions() 严格保持纯函数零网络 IO，
  动态市场参数（Rf / Beta / FX / 资本结构）由调用方（服务层）一次性并发拉取后注入。
"""
import pathlib
from typing import Optional

import yaml

from ..engine.autoforecast import generate_forecast_assumptions
from .accounts import BALANCE_ACCOUNTS, INCOME_ACCOUNTS
from .mapper import AccountMapper
from .models import StandardFinancials
from .providers.akshare_provider import AkshareProvider
from .providers.base import ProviderError, fetch_with_fallback
from .providers.manual import ManualProvider
from .providers.market_data_provider import STATIC_FX_FALLBACK
from .providers.yfinance_provider import YFinanceProvider
from .quality import check_quality

CONFIG_DIR = pathlib.Path(__file__).resolve().parents[1] / "config"

# US 优先使用 yfinance；遇到 Yahoo 429 限流时自动回退至 AkShare 东方财富美股三表 + 新浪美股实时行情
PROVIDERS_BY_MARKET = {
    "HK": (AkshareProvider, YFinanceProvider),
    "US": (YFinanceProvider, AkshareProvider),
    "CN": (AkshareProvider, YFinanceProvider),
}

_WACC_FALLBACK = {
    "HK": {"rf": 0.042, "erp": 0.055, "country_risk_premium": 0.007, "size_premium": 0.0, "tax_rate": 0.165},
    "US": {"rf": 0.042, "erp": 0.050, "country_risk_premium": 0.0, "size_premium": 0.0, "tax_rate": 0.21},
    "CN": {"rf": 0.021, "erp": 0.053, "country_risk_premium": 0.007, "size_premium": 0.0, "tax_rate": 0.25},
}

DEFAULT_QUOTE_CURRENCY = {"HK": "HKD", "US": "USD", "CN": "CNY"}


def load_wacc_config(market: str) -> dict:
    """从 config/wacc_params.yaml（单一事实来源 SSOT）读取市场 WACC 基准配置。"""
    m = str(market).upper()
    path = CONFIG_DIR / "wacc_params.yaml"
    cfg = {}
    if path.exists():
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        cfg = dict(data.get(m, {}))
    fb = _WACC_FALLBACK.get(m, _WACC_FALLBACK["US"])
    return {
        "rf": cfg.get("default_rf", fb["rf"]),
        "erp": cfg.get("erp", fb["erp"]),
        "country_risk_premium": cfg.get("country_risk_premium", fb["country_risk_premium"]),
        "size_premium": cfg.get("size_premium", fb["size_premium"]),
        "tax_rate": cfg.get("default_tax_rate", fb["tax_rate"]),
        "rf_ticker": cfg.get("rf_ticker", ""),
        "beta_benchmark": cfg.get("beta_benchmark", ""),
    }


# 保持向后兼容常量（从 SSOT 推导）
DEFAULT_WACC_BY_MARKET = {m: load_wacc_config(m) for m in ("HK", "US", "CN")}


def load_mapper(market: str) -> AccountMapper:
    path = CONFIG_DIR / f"mapper_{str(market).lower()}.yaml"
    if not path.exists():
        raise ValueError(f"unsupported market: {market} (expected one of: hk, us, cn)")
    config = yaml.safe_load(path.read_text(encoding="utf-8"))
    return AccountMapper(config)


def build_providers(market: str) -> list:
    market = str(market).upper()
    if market not in PROVIDERS_BY_MARKET:
        raise ValueError(f"unsupported market: {market}")
    return [cls(market=market) for cls in PROVIDERS_BY_MARKET[market]]


def analyze(
    ticker: str,
    market: str,
    manual_data: dict = None,
    skip_resolve: bool = False,
) -> StandardFinancials:
    if manual_data is not None:
        raw = ManualProvider(manual_data).fetch(ticker)
    else:
        if not skip_resolve:
            from .stock_lookup import resolve_stock

            resolved = resolve_stock(ticker, preferred_market=market)
            if resolved:
                ticker = resolved.get("ticker") or ticker
                market = resolved.get("market") or market
        raw = fetch_with_fallback(build_providers(market), ticker, market=market)
    effective_market = raw.market or market
    mapper = load_mapper(effective_market)
    std = mapper.standardize(raw)
    if not std.quote_currency:
        std.quote_currency = DEFAULT_QUOTE_CURRENCY.get(str(effective_market).upper(), "")
    std.quality = check_quality(std)
    return std


def apply_manual_overrides(std: StandardFinancials, overrides: dict) -> StandardFinancials:
    """应用用户手工补录的缺失科目（方案决策 ①），重算推导科目与质量报告。"""
    if not overrides:
        return std
    income = {k: list(v) for k, v in std.income.items()}
    balance = dict(std.balance)
    price = std.price

    periods_len = max(len(std.periods), max((len(v) for v in income.values()), default=0), 1)

    for key, val in overrides.items():
        if val is None or val == "":
            continue
        num = float(val)
        if key == "price":
            price = num
        elif key in BALANCE_ACCOUNTS:
            balance[key] = num
        elif key in INCOME_ACCOUNTS:
            if key in income and income[key]:
                income[key][-1] = num
            else:
                series = [None] * (periods_len - 1) + [num]
                income[key] = series

    # 若补录了 da 且有 ebit 但缺 ebitda，联动补算最新期 ebitda
    if "da" in overrides and "ebit" in income and income["ebit"]:
        ebit_last = next((v for v in reversed(income["ebit"]) if v is not None), None)
        da_last = next((v for v in reversed(income["da"]) if v is not None), None)
        if ebit_last is not None and da_last is not None:
            if "ebitda" in income and income["ebitda"]:
                income["ebitda"][-1] = ebit_last + da_last
            else:
                income["ebitda"] = [None] * (periods_len - 1) + [ebit_last + da_last]

    updated = StandardFinancials(
        market=std.market,
        ticker=std.ticker,
        currency=std.currency,
        quote_currency=std.quote_currency,
        source=std.source,
        periods=list(std.periods),
        income=income,
        balance=balance,
        price=price,
        derived=list(std.derived),
        sector=std.sector,
        industry=std.industry,
        raw_market_cap=std.raw_market_cap,
        adr_ratio=std.adr_ratio,
    )
    updated.quality = check_quality(updated)
    return updated


def apply_fx_bridge(
    price: Optional[float],
    report_currency: str,
    quote_currency: str,
    fx_rate: Optional[float] = None,
    adr_ratio: float = 1.0,
) -> tuple[Optional[float], bool, float]:
    """将行情价格统一换算至财报主币种（含 ADR 每份对应普通股换股校准）。

    返回 (adjusted_price, fx_applied, effective_fx_rate)。
    """
    if price is None or price <= 0:
        return price, False, 1.0
    rc = str(report_currency or "").strip().upper()
    qc = str(quote_currency or "").strip().upper()
    ratio = adr_ratio if (adr_ratio and adr_ratio > 0) else 1.0
    if not rc or not qc or rc == qc:
        if ratio != 1.0:
            return round(price / ratio, 4), False, 1.0
        return price, False, 1.0

    rate = fx_rate
    if rate is None:
        if (qc, rc) in STATIC_FX_FALLBACK:
            rate = STATIC_FX_FALLBACK[(qc, rc)]
        elif (rc, qc) in STATIC_FX_FALLBACK:
            rate = 1.0 / STATIC_FX_FALLBACK[(rc, qc)]
        else:
            return price, False, 1.0

    adjusted = round((price * rate) / ratio, 4)
    return adjusted, True, rate


def estimate_effective_tax_rate(std: StandardFinancials, default_rate: float) -> tuple[float, str]:
    """从近 3 年盈利期财报推算历史有效税率（钳位 10%~35%），缺数据时回退法定税率。"""
    pretax = std.income.get("pretax_profit", [])
    tax = std.income.get("tax_expense", [])
    ratios = []
    for p, t in zip(pretax, tax):
        if p is not None and t is not None and p > 0 and t >= 0:
            r = t / p
            if 0.0 <= r <= 0.60:
                ratios.append(r)
    if ratios:
        recent = ratios[-min(3, len(ratios)):]
        avg = sum(recent) / len(recent)
        clamped = round(max(0.10, min(0.35, avg)), 4)
        return clamped, "historical_effective"
    return default_rate, "statutory_default"


def _estimate_capital_structure(std: StandardFinancials, adjusted_price: Optional[float] = None) -> dict:
    debt = std.balance.get("debt", 0.0) or 0.0
    equity_book = std.balance.get("total_equity", 0.0) or 0.0
    shares = std.balance.get("shares_diluted")
    px = adjusted_price if adjusted_price is not None else std.price
    if px and px > 0 and shares and shares > 0:
        equity_market = px * shares
    else:
        equity_market = equity_book if equity_book > 0 else 1.0
    total = equity_market + debt
    weight_equity = equity_market / total if total > 0 else 0.98
    weight_equity = max(0.30, min(0.99, round(weight_equity, 4)))

    # 优先从财报利息费用反推债务成本
    interest = std.latest("interest_expense")
    if interest and debt > 0:
        kd = round(max(0.01, min(0.15, abs(interest) / debt)), 4)
        kd_source = "financials_derived"
    else:
        kd = 0.035 if debt < equity_market * 0.5 else 0.045
        kd_source = "default_heuristic"

    return {"weight_equity": weight_equity, "kd": kd, "kd_source": kd_source, "beta": 1.0}


def build_engine_inputs(
    std: StandardFinancials,
    dynamic_wacc_params: Optional[dict] = None,
    fx_rate: Optional[float] = None,
    adr_ratio: Optional[float] = None,
    sector: Optional[str] = None,
) -> dict:
    """纯函数：将 StandardFinancials 组装为估值引擎输入（严禁内部发起任何网络请求）。"""
    market = str(std.market).upper()
    quote_ccy = std.quote_currency or DEFAULT_QUOTE_CURRENCY.get(market, "")
    eff_adr = adr_ratio if adr_ratio is not None else (std.adr_ratio or 1.0)
    price, fx_applied, used_fx = apply_fx_bridge(
        std.price, std.currency, quote_ccy, fx_rate=fx_rate, adr_ratio=eff_adr
    )

    wacc_cfg = load_wacc_config(market)
    eff_tax, tax_source = estimate_effective_tax_rate(std, wacc_cfg["tax_rate"])
    minority = std.balance.get("minority_equity", 0.0) or 0.0

    return {
        "history_revenue": std.history("revenue"),
        "history_gross_margin": _margin_history(std),
        "history_selling_ratio": _ratio_history(std, "selling_expense"),
        "history_admin_ratio": _ratio_history(std, "admin_expense"),
        "history_rd_ratio": _ratio_history(std, "rd_expense"),
        "history_ebit_margin": _ebit_margin_history(std),
        "history_da_ratio": _ratio_history(std, "da"),
        "history_capex_ratio": _ratio_history(std, "capex"),
        "base_revenue": std.latest("revenue"),
        "target": _build_target(std),
        "shares": std.balance.get("shares_diluted"),
        "price": price,
        "raw_price": std.price,
        "price_fx_applied": fx_applied,
        "fx_rate": used_fx,
        "adr_ratio": eff_adr,
        "cash": std.balance.get("cash"),
        "debt": std.balance.get("debt"),
        "minority_interest": minority,
        "net_debt": std.net_debt,
        "currency": std.currency,
        "quote_currency": quote_ccy,
        "sector": sector if sector is not None else std.sector,
        "default_wacc_inputs": wacc_cfg,
        "effective_tax_rate": eff_tax,
        "tax_rate_source": tax_source,
        "auto_wacc_params": _estimate_capital_structure(std, adjusted_price=price),
        "dynamic_wacc_params": dynamic_wacc_params or {},
        "wacc_config": wacc_cfg,
    }


def build_forecast_assumptions(
    std: StandardFinancials,
    inputs: Optional[dict] = None,
    use_effective_tax_rate: bool = False,
):
    """纯函数：根据历史财务生成初始 5 年预测假设（可复用已组装的 inputs 避免重复计算）。"""
    inp = inputs if inputs is not None else build_engine_inputs(std)
    tax_rate = inp["effective_tax_rate"] if use_effective_tax_rate else inp["default_wacc_inputs"]["tax_rate"]
    return generate_forecast_assumptions(
        history_revenue=inp["history_revenue"],
        history_gross_margin=inp["history_gross_margin"],
        history_selling_ratio=inp["history_selling_ratio"] or None,
        history_admin_ratio=inp["history_admin_ratio"] or None,
        history_rd_ratio=inp["history_rd_ratio"] or None,
        base_revenue=inp["base_revenue"],
        tax_rate=tax_rate,
        history_ebit_margin=inp["history_ebit_margin"] or None,
        history_da_ratio=inp["history_da_ratio"] or None,
        history_capex_ratio=inp["history_capex_ratio"] or None,
        sector=inp.get("sector", ""),
    )


def _build_target(std: StandardFinancials):
    from ..engine.comps import TargetFinancials

    return TargetFinancials(
        revenue=std.latest("revenue") or 0.0,
        ebitda=std.latest("ebitda") or 0.0,
        ebit=std.latest("ebit") or 0.0,
        net_income=std.latest("net_income") or 0.0,
        net_debt=std.net_debt,
        minority_interest=std.balance.get("minority_equity", 0.0) or 0.0,
    )


def _margin_history(std: StandardFinancials) -> list:
    revenue = std.income.get("revenue", [])
    gross = std.income.get("gross_profit", [])
    return [g / r for r, g in zip(revenue, gross) if r and g is not None]


def _ratio_history(std: StandardFinancials, account: str) -> list:
    revenue = std.income.get("revenue", [])
    expense = std.income.get(account, [])
    return [e / r for r, e in zip(revenue, expense) if r and e is not None]


def _ebit_margin_history(std: StandardFinancials) -> list:
    revenue = std.income.get("revenue", [])
    ebit = std.income.get("ebit", [])
    return [e / r for r, e in zip(revenue, ebit) if r and e is not None]


__all__ = [
    "analyze",
    "apply_manual_overrides",
    "apply_fx_bridge",
    "build_engine_inputs",
    "build_forecast_assumptions",
    "estimate_effective_tax_rate",
    "load_mapper",
    "load_wacc_config",
    "build_providers",
    "DEFAULT_WACC_BY_MARKET",
    "ProviderError",
]
