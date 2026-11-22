"""估值编排业务服务层（从 routes.py 抽离，集中管理并发采集、假设组装与核验）。"""
from concurrent.futures import ThreadPoolExecutor
import logging
import time
from typing import Optional

from ..config.sotp_presets import SOTP_PRESETS, get_sotp_preset
from ..data.audit import run_financial_audit
from ..data.pipeline import (
    analyze as fetch_and_standardize,
    apply_manual_overrides,
    build_engine_inputs,
    build_forecast_assumptions,
)
from ..data.providers.market_data_provider import (
    _fetch_single_peer,
    fetch_dynamic_peers,
    fetch_fx_rate,
    fetch_market_context,
    fetch_market_overview,
)
from ..data.stock_lookup import COMMON_STOCKS, clean_query_string, resolve_stock, search_stocks_remote
from ..engine.comps import Peer, filter_valid_multiples, peer_multiples, stats
from .orchestrator import run_full_valuation, sanitize_floats

logger = logging.getLogger(__name__)

# 预设静态可比公司池（仅作显式兜底或 /api/comps/pool 演示用，注明数据日期）
PEERS_BY_INDUSTRY = {
    "consumer_ip": [
        {"name": "三丽鸥 (Sanrio)", "ticker": "8136.T", "market_cap": 43000, "net_debt": -12000, "revenue": 6200, "ebitda": 2150, "ebit": 1900, "net_income": 1450},
        {"name": "万代南梦宫控股 (Bandai Namco)", "ticker": "7832.T", "market_cap": 115000, "net_debt": -28000, "revenue": 50000, "ebitda": 7400, "ebit": 6450, "net_income": 4800},
        {"name": "孩之宝与美泰同业组 (Hasbro & Mattel)", "ticker": "HAS/MAT", "market_cap": 65000, "net_debt": 18000, "revenue": 42000, "ebitda": 6800, "ebit": 4500, "net_income": 3200},
        {"name": "华特迪士尼公司 (Walt Disney)", "ticker": "DIS", "market_cap": 1450000, "net_debt": 290000, "revenue": 650000, "ebitda": 125000, "ebit": 95000, "net_income": 58000},
    ],
    "tech_internet": [
        {"name": "Alphabet (Google)", "ticker": "GOOGL", "market_cap": 2100000, "net_debt": -100000, "revenue": 350000, "ebitda": 115000, "ebit": 95000, "net_income": 80000},
        {"name": "Meta Platforms", "ticker": "META", "market_cap": 1500000, "net_debt": -58000, "revenue": 160000, "ebitda": 72000, "ebit": 56000, "net_income": 46000},
        {"name": "Microsoft", "ticker": "MSFT", "market_cap": 3200000, "net_debt": -40000, "revenue": 245000, "ebitda": 125000, "ebit": 110000, "net_income": 88000},
        {"name": "Apple", "ticker": "AAPL", "market_cap": 3400000, "net_debt": 50000, "revenue": 390000, "ebitda": 135000, "ebit": 120000, "net_income": 100000},
    ],
    "generic": [],
}

DEFAULT_PEERS_POOL = PEERS_BY_INDUSTRY["consumer_ip"]


def _select_static_fallback_peers(ticker: str, sector: str) -> tuple[list, str]:
    clean = str(ticker).upper().replace(".HK", "")
    if clean in ("09992", "9992"):
        return PEERS_BY_INDUSTRY["consumer_ip"], "static_consumer_ip"
    if sector in ("Technology", "Communication Services"):
        return PEERS_BY_INDUSTRY["tech_internet"], "static_tech_internet"
    return [], "none"


def _derive_default_exit_multiple(peers_list: list) -> tuple[float, str]:
    """退出乘数优先采用可比公司 EV/EBITDA 中位数（钳位 6x~35x），否则回退合理中性默认值 14.0x。"""
    if peers_list:
        try:
            peers = [
                Peer(
                    name=p["name"],
                    ticker=p.get("ticker", ""),
                    market_cap=float(p.get("market_cap") or 0.0),
                    net_debt=float(p.get("net_debt") or 0.0),
                    revenue=float(p.get("revenue") or 0.0),
                    ebitda=float(p.get("ebitda") or 0.0),
                    ebit=float(p.get("ebit") or 0.0),
                    net_income=float(p.get("net_income") or 0.0),
                )
                for p in peers_list
            ]
            mults = peer_multiples(peers)
            valid = filter_valid_multiples([m.ev_ebitda for m in mults], cap=150.0)
            if len(valid) >= 2:
                med = stats(valid).median
                return round(max(6.0, min(35.0, med)), 1), "comps_median_ev_ebitda"
        except Exception as exc:
            logger.debug("exit multiple derivation failed: %s", exc)
    return 14.0, "default_14x"


def search_stocks_service(query: str, market: Optional[str] = None) -> list:
    q = (query or "").strip()
    if not q:
        return []
    clean_q, inferred_mkt = clean_query_string(q)
    target_market = inferred_mkt or market

    results = []
    seen = set()
    q_lower = clean_q.lower()
    for item in COMMON_STOCKS:
        if (
            q_lower in item["name"].lower()
            or q_lower in item["ticker"].lower()
            or q_lower in item["pinyin"].lower()
            or (clean_q.isdigit() and item["ticker"].lstrip("0") == clean_q.lstrip("0"))
        ):
            key = f"{item['market']}:{item['ticker']}"
            if key not in seen:
                seen.add(key)
                results.append(item)

    try:
        remote = search_stocks_remote(clean_q, limit=10)
        for item in remote:
            key = f"{item['market']}:{item['ticker']}"
            if key not in seen:
                seen.add(key)
                results.append(item)
    except Exception as exc:
        logger.debug("remote stock search failed: %s", exc)

    if target_market:
        m = target_market.upper()
        results.sort(key=lambda x: 0 if x.get("market") == m else 1)
    return results[:10]


def fetch_single_peer_service(ticker: str) -> Optional[dict]:
    return _fetch_single_peer(ticker)


def list_sotp_presets_service() -> list:
    out = []
    for pid, preset in SOTP_PRESETS.items():
        out.append({
            "id": pid,
            "ticker": pid,
            "name": preset["name"],
            "weight": preset.get("weight", 0.2),
            "segments": preset["segments"],
            "description": " + ".join(s["name"].split(" ")[0] for s in preset["segments"][:3]),
        })
    return out


def analyze_company_service(
    ticker: str,
    market: str,
    overrides: Optional[dict] = None,
    manual_data: Optional[dict] = None,
    skip_market_network: bool = False,
) -> dict:
    """并发抓取财报与市场上下文 → 标准化/补录 → 真实五维审计 → 自动假设 → 五模型引擎全跑。"""
    t0 = time.perf_counter()

    # 1. 单次标的解析（不再在 routes 和 pipeline 中重复调用）
    company_name = ""
    if manual_data is None:
        resolved = resolve_stock(ticker, preferred_market=market)
        if resolved:
            company_name = resolved.get("name", "")
            ticker = resolved.get("ticker", ticker)
            market = resolved.get("market", market)

    # 2. 并发拉取主财报 + 市场上下文（标的 info 单次共享缓存）
    ctx = {}
    if manual_data is not None or skip_market_network:
        std = fetch_and_standardize(ticker, market, manual_data=manual_data, skip_resolve=True)
    else:
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_std = pool.submit(fetch_and_standardize, ticker, market, None, True)
            f_ctx = pool.submit(fetch_market_context, ticker, market)
            std = f_std.result()
            try:
                ctx = f_ctx.result()
            except Exception as exc:
                logger.warning("fetch_market_context failed for %s: %s", ticker, exc)
                ctx = {}

    # 补齐数据源未带的权威币种/行业/市值信息
    if ctx:
        if not std.currency and ctx.get("financial_currency"):
            std.currency = ctx["financial_currency"]
        if not std.quote_currency and ctx.get("quote_currency"):
            std.quote_currency = ctx["quote_currency"]
        if not std.sector and ctx.get("sector"):
            std.sector = ctx["sector"]
        if not std.industry and ctx.get("industry"):
            std.industry = ctx["industry"]
        if std.raw_market_cap is None and ctx.get("raw_market_cap"):
            std.raw_market_cap = ctx["raw_market_cap"]
        if ctx.get("adr_ratio"):
            std.adr_ratio = ctx["adr_ratio"]
        # 港股/A股若缺失稀释股本，可用 yfinance sharesOutstanding 作为非零补强（标注推导）
        if not std.balance.get("shares_diluted") and ctx.get("shares_outstanding"):
            std.balance["shares_diluted"] = ctx["shares_outstanding"]
            std.derived.append("shares_diluted_from_market")

    # 3. 应用用户手工补录覆盖（方案决策 ①）
    if overrides:
        std = apply_manual_overrides(std, overrides)

    # 4. 动态 FX 汇率（仅当跨币种时查询，带日级缓存）
    fx_rate = None
    fx_source = "identity"
    if std.currency and std.quote_currency and std.currency.upper() != std.quote_currency.upper():
        if not skip_market_network and manual_data is None:
            fx_rate, fx_source = fetch_fx_rate(std.quote_currency, std.currency)

    # 5. 纯函数单次组装输入与预测假设（零网络 IO）
    dynamic_wacc = ctx.get("dynamic_wacc", {})
    inputs = build_engine_inputs(
        std,
        dynamic_wacc_params=dynamic_wacc,
        fx_rate=fx_rate,
        adr_ratio=std.adr_ratio,
        sector=std.sector,
    )
    fa = build_forecast_assumptions(std, inputs=inputs, use_effective_tax_rate=True)

    # 6. 合并 WACC 参数（来自 SSOT wacc_params.yaml + 动态市场 + 历史有效税率）
    wacc_cfg = inputs["wacc_config"]
    auto_wacc = inputs["auto_wacc_params"]
    wacc_inputs = {
        "rf": dynamic_wacc.get("rf", wacc_cfg["rf"]),
        "beta": dynamic_wacc.get("beta", auto_wacc["beta"]),
        "erp": wacc_cfg["erp"],
        "country_risk_premium": wacc_cfg.get("country_risk_premium", 0.0),
        "size_premium": wacc_cfg.get("size_premium", 0.0),
        "kd": dynamic_wacc.get("kd") if dynamic_wacc.get("kd_source") == "dynamic_yfinance" else auto_wacc["kd"],
        "weight_equity": (
            dynamic_wacc["weight_equity"]
            if dynamic_wacc.get("cap_structure_source") == "dynamic_yfinance"
            else auto_wacc["weight_equity"]
        ),
        "tax_rate": inputs["effective_tax_rate"],
    }

    forecast_assumptions = {
        "base_revenue": fa.base_revenue or 0.0,
        "growth": fa.growth,
        "gross_margin": fa.gross_margin,
        "selling_ratio": fa.selling_ratio,
        "admin_ratio": fa.admin_ratio,
        "da_pct": fa.da_pct,
        "capex_pct": fa.capex_pct,
        "nwc_pct_of_rev_delta": fa.nwc_pct_of_rev_delta,
        "tax_rate": fa.tax_rate,
        "ebit_margin": fa.ebit_margin,
        "other_opex_ratio": fa.other_opex_ratio,
    }

    # 杜绝用 1.0 伪装缺失的股本或现价！
    shares = inputs.get("shares")
    valid_shares = shares if (shares is not None and shares > 0) else None
    cash = inputs.get("cash") or 0.0
    debt = inputs.get("debt") or 0.0
    minority = inputs.get("minority_interest") or 0.0
    price = inputs.get("price")
    valid_price = price if (price is not None and price > 0) else None

    # 7. 动态同行可比池（复用 ctx["info"]，线程池并发拉取）
    peers_list = []
    peers_source = "none"
    target = inputs.get("target")
    if target and valid_shares:
        if not skip_market_network and manual_data is None:
            try:
                peers_list = fetch_dynamic_peers(
                    std.ticker, max_peers=6, market=std.market, target_info=ctx.get("info")
                )
                if peers_list:
                    peers_source = "dynamic"
            except Exception as exc:
                logger.warning("fetch_dynamic_peers failed for %s: %s", std.ticker, exc)
        if not peers_list:
            peers_list, peers_source = _select_static_fallback_peers(std.ticker, std.sector)

    exit_mult, exit_mult_source = _derive_default_exit_multiple(peers_list)

    dcf_params = {
        "g": 0.03,
        "exit_multiple": exit_mult,
        "cash": cash,
        "debt": debt,
        "minority_interest": minority,
        "shares": valid_shares,
        "sensitivity": {"auto": True},
    }

    comps = None
    if target and valid_shares:
        comps = {
            "peers": peers_list,
            "peers_source": peers_source,
            "target": {
                "revenue": target.revenue,
                "ebitda": target.ebitda,
                "ebit": target.ebit,
                "net_income": target.net_income,
                "net_debt": target.net_debt,
                "minority_interest": minority,
            },
            "shares": valid_shares,
        }

    sotp_preset = get_sotp_preset(std.ticker)
    sotp_segments = sotp_preset["segments"] if sotp_preset else []
    sotp_params = None
    sotp_weight = sotp_preset.get("weight", 0.2) if sotp_preset else 0.2
    rem_weight = round((1.0 - sotp_weight) / 4.0, 4) if sotp_preset else 0.2
    if sotp_preset and valid_shares:
        sotp_params = {
            "segments": sotp_segments,
            "cash": cash,
            "debt": debt,
            "minority_interest": minority,
            "shares": valid_shares,
        }

    # 8. 真实五维财报勾稽审计（核验失败将联动降级受影响模型）
    pre_params = {
        "wacc_inputs": wacc_inputs,
        "forecast_assumptions": forecast_assumptions,
        "dcf_params": dcf_params,
        "comps": comps,
        "sotp": sotp_params,
        "currency": std.currency,
    }
    verification = run_financial_audit(
        std=std,
        company_name=company_name or std.ticker,
        params=pre_params,
        adjusted_price=valid_price,
        fx_rate=inputs["fx_rate"],
        fx_applied=inputs["price_fx_applied"],
        raw_market_cap=std.raw_market_cap,
    )

    summary = {
        "models": [
            {"key": "dcf_gordon", "label": "DCF 永续增长法", "weight": rem_weight},
            {"key": "dcf_exit", "label": "DCF 退出乘数法", "weight": rem_weight},
            {"key": "comps_pe", "label": "可比公司 P/E 乘数法", "weight": rem_weight},
            {"key": "comps_ev_ebitda", "label": "可比公司 EV/EBITDA 乘数法", "weight": rem_weight},
            {"key": "sotp", "label": "分部加总估值法 (SOTP)", "weight": sotp_weight},
        ],
        "current_price": valid_price,
        "shares": valid_shares,
        "target_net_income": target.net_income if target else None,
        "target_ebitda": target.ebitda if target else None,
        "sotp_segments": sotp_segments,
        "quality_missing": std.quality.missing if std.quality else {},
        "audit_failed_models": verification.get("failed_models", []),
        "enforce_strict_degradation": True,
        "min_peers": 3,
        "allow_empty": True,
    }

    params = {**pre_params, "summary": summary}

    # 9. 运行纯函数估值引擎
    result = run_full_valuation(params)
    market_overview = fetch_market_overview(std.ticker, std.market, info=ctx.get("info", {})) if ctx else {}

    elapsed = round(time.perf_counter() - t0, 2)
    verification["elapsed_seconds"] = elapsed

    return sanitize_floats({
        "ticker": std.ticker,
        "company_name": company_name or std.ticker,
        "market": std.market,
        "source": std.source,
        "currency": std.currency,
        "quote_currency": std.quote_currency,
        "fx_rate": inputs["fx_rate"],
        "price_fx_applied": inputs["price_fx_applied"],
        "adr_ratio": std.adr_ratio,
        "health": std.quality.health if std.quality else None,
        "market_overview": market_overview,
        "param_sources": {
            "rf_source": dynamic_wacc.get("rf_source", "wacc_params.yaml"),
            "beta_source": dynamic_wacc.get("beta_source", "fallback"),
            "cap_structure_source": dynamic_wacc.get("cap_structure_source", "balance_sheet"),
            "tax_rate_source": inputs["tax_rate_source"],
            "exit_multiple_source": exit_mult_source,
            "fx_source": fx_source,
            "peers_source": peers_source,
        },
        "wacc_sources": {
            "rf_source": dynamic_wacc.get("rf_source", "fallback"),
            "beta_source": dynamic_wacc.get("beta_source", "fallback"),
            "cap_structure_source": dynamic_wacc.get("cap_structure_source", "fallback"),
        },
        "quality": {
            "missing": std.quality.missing if std.quality else {},
            "degraded_models": std.quality.degraded_models if std.quality else [],
            "derived_accounts": std.quality.derived_accounts if std.quality else [],
            "warnings": std.quality.warnings if std.quality else [],
        },
        "standard_financials": {
            "periods": std.periods,
            "income": std.income,
            "balance": std.balance,
            "price": valid_price,
            "raw_price": std.price,
            "net_debt": std.net_debt,
            "minority_interest": minority,
        },
        "data_verification": verification,
        "assumptions": params,
        "result": result,
        "elapsed_seconds": elapsed,
    })
