"""估值引擎全跑编排器：把 M1 纯函数各模块串联为一次完整估值。

升级要点：
- 贯穿 minority_interest（少数股东权益）至 DCF / Comps / SOTP 三大估值桥；
- DCF 自动生成以当前 (WACC, g) 为中心的敏感性网格及 Gordon/Exit 足球场上下限区间；
- SOTP 在 ≥2 分部时自动生成双变量敏感性矩阵；
- 统一降级（融合亏损/负DCF/缺股本/缺营收/质量缺失/同行样本不足/核验失败）并输出归一化 effective_weight；
- 全量输出经 _sanitize_floats 清洗，杜绝 NaN/Inf 引发 HTTP 500。
"""
import dataclasses
import math
from typing import Optional

from ..engine.comps import (
    Peer,
    TargetFinancials,
    comps_valuation,
    filter_valid_multiples,
    peer_multiples,
    stats,
)
from ..engine.dcf import dcf_sensitivity, run_dcf
from ..engine.errors import InvalidAssumptionError, NoValuationError
from ..engine.forecast import ForecastAssumptions, run_forecast
from ..engine.sotp import Segment, sotp_sensitivity, sotp_valuation
from ..engine.summary import ModelOutput, apply_degradation, summarize
from ..engine.wacc import WACCInputs, compute_wacc


def sanitize_floats(obj):
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return obj
    if isinstance(obj, dict):
        return {k: sanitize_floats(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [sanitize_floats(v) for v in obj]
    return obj


def _filter_dataclass_kwargs(cls, data: dict) -> dict:
    valid_fields = {f.name for f in dataclasses.fields(cls)}
    return {k: v for k, v in (data or {}).items() if k in valid_fields}


def _to_peer(p: dict) -> Peer:
    return Peer(
        name=p["name"],
        ticker=p.get("ticker", ""),
        market_cap=float(p.get("market_cap", 0.0) or 0.0),
        net_debt=float(p.get("net_debt", 0.0) or 0.0),
        revenue=float(p.get("revenue", 0.0) or 0.0),
        ebitda=float(p.get("ebitda", 0.0) or 0.0),
        ebit=float(p.get("ebit", 0.0) or 0.0),
        net_income=float(p.get("net_income", 0.0) or 0.0),
    )


def _to_segment(s: dict) -> Segment:
    return Segment(
        name=s["name"],
        ebit=float(s["ebit"]),
        bear_mult=float(s["bear_mult"]),
        base_mult=float(s["base_mult"]),
        bull_mult=float(s["bull_mult"]),
    )


def _run_wacc(inp: dict) -> dict:
    kwargs = _filter_dataclass_kwargs(WACCInputs, inp)
    res = compute_wacc(WACCInputs(**kwargs))
    return {
        "cost_of_equity": res.cost_of_equity,
        "after_tax_cost_of_debt": res.after_tax_cost_of_debt,
        "wacc": res.wacc,
        "weight_equity": res.weight_equity,
        "weight_debt": res.weight_debt,
    }


def _run_forecast(a: dict) -> dict:
    kwargs = _filter_dataclass_kwargs(ForecastAssumptions, a)
    fa = ForecastAssumptions(**kwargs)
    fr = run_forecast(fa)
    return {
        "revenue": fr.revenue,
        "gross_profit": fr.gross_profit,
        "selling_expense": fr.selling_expense,
        "admin_expense": fr.admin_expense,
        "other_opex": fr.other_opex,
        "ebit": fr.ebit,
        "ebit_driver": fr.ebit_driver,
        "nopat": fr.nopat,
        "da": fr.da,
        "capex": fr.capex,
        "nwc_delta": fr.nwc_delta,
        "ufcf": fr.ufcf,
        "ebit_terminal": fr.ebit_terminal,
        "ebitda_terminal": fr.ebitda_terminal,
    }


def _build_dynamic_sensitivity_axes(wacc_val: float, g_val: float) -> tuple[list, list]:
    """以实际 (WACC, g) 为中心生成 7×5 敏感性网格，确保中心格等于当前 DCF 价。"""
    wacc_offsets = (-0.015, -0.010, -0.005, 0.0, 0.005, 0.010, 0.015)
    g_offsets = (-0.010, -0.005, 0.0, 0.005, 0.010)
    wacc_list = [round(max(0.02, wacc_val + d), 4) for d in wacc_offsets]
    g_list = [round(max(0.0, g_val + d), 4) for d in g_offsets]
    return wacc_list, g_list


def _run_dcf(dcf_params: dict, forecast: dict, wacc: dict) -> Optional[dict]:
    shares = dcf_params.get("shares")
    if shares is None or shares <= 0:
        return None
    ufcf = dcf_params.get("ufcf") if dcf_params.get("ufcf") is not None else forecast["ufcf"]
    wacc_val = dcf_params.get("wacc") if dcf_params.get("wacc") is not None else wacc["wacc"]
    ebitda_terminal = (
        dcf_params.get("ebitda_terminal")
        if dcf_params.get("ebitda_terminal") is not None
        else forecast["ebitda_terminal"]
    )
    g_val = float(dcf_params["g"])
    exit_mult = float(dcf_params["exit_multiple"])
    cash = float(dcf_params.get("cash") or 0.0)
    debt = float(dcf_params.get("debt") or 0.0)
    minority = float(dcf_params.get("minority_interest") or 0.0)

    res = run_dcf(
        ufcf=ufcf,
        wacc=wacc_val,
        g=g_val,
        exit_multiple=exit_mult,
        ebitda_terminal=ebitda_terminal,
        cash=cash,
        debt=debt,
        minority_interest=minority,
        shares=shares,
    )

    # 计算 DCF Gordon / Exit 合理上下限区间（供足球场图展示区间柱）
    w_hi = wacc_val + 0.005
    g_lo = max(0.0, g_val - 0.005)
    w_lo = max(g_val + 0.01, wacc_val - 0.005)
    g_hi = min(w_lo - 0.005, g_val + 0.005)

    try:
        gordon_low = run_dcf(ufcf, w_hi, g_lo, exit_mult, ebitda_terminal, cash, debt, minority, shares).gordon.implied_price
        gordon_high = run_dcf(ufcf, w_lo, g_hi, exit_mult, ebitda_terminal, cash, debt, minority, shares).gordon.implied_price
        if gordon_low > gordon_high:
            gordon_low, gordon_high = gordon_high, gordon_low
    except InvalidAssumptionError:
        gordon_low = gordon_high = res.gordon.implied_price

    exit_low = run_dcf(ufcf, wacc_val, g_val, max(1.0, exit_mult * 0.85), ebitda_terminal, cash, debt, minority, shares).exit.implied_price
    exit_high = run_dcf(ufcf, wacc_val, g_val, exit_mult * 1.15, ebitda_terminal, cash, debt, minority, shares).exit.implied_price
    if exit_low > exit_high:
        exit_low, exit_high = exit_high, exit_low

    sens = None
    sens_cfg = dcf_params.get("sensitivity")
    if sens_cfg is not None:
        if isinstance(sens_cfg, dict) and sens_cfg.get("wacc_list") and sens_cfg.get("g_list") and not sens_cfg.get("auto"):
            w_list = sens_cfg["wacc_list"]
            g_list = sens_cfg["g_list"]
        else:
            w_list, g_list = _build_dynamic_sensitivity_axes(wacc_val, g_val)
        sens_matrix = dcf_sensitivity(
            ufcf=ufcf,
            wacc_list=w_list,
            g_list=g_list,
            cash=cash,
            debt=debt,
            minority_interest=minority,
            shares=shares,
        )
        sens = {"wacc_list": w_list, "g_list": g_list, "matrix": sens_matrix}

    return {
        "pv_forecast_cashflows": res.pv_forecast_cashflows,
        "discount_factors": res.discount_factors,
        "pv_of_ufcf": res.pv_of_ufcf,
        "gordon": {
            "terminal_value": res.gordon.terminal_value,
            "pv_terminal_value": res.gordon.pv_terminal_value,
            "enterprise_value": res.gordon.enterprise_value,
            "equity_value": res.gordon.equity_value,
            "implied_price": res.gordon.implied_price,
            "low_price": gordon_low,
            "high_price": gordon_high,
        },
        "exit": {
            "terminal_value": res.exit.terminal_value,
            "pv_terminal_value": res.exit.pv_terminal_value,
            "enterprise_value": res.exit.enterprise_value,
            "equity_value": res.exit.equity_value,
            "implied_price": res.exit.implied_price,
            "low_price": exit_low,
            "high_price": exit_high,
        },
        "sensitivity": sens,
    }


def _run_comps(comps_params: dict) -> Optional[dict]:
    shares = comps_params.get("shares")
    peers_raw = comps_params.get("peers") or []
    if not peers_raw or shares is None or shares <= 0:
        return None
    peers = [_to_peer(p) for p in peers_raw]
    target_kwargs = _filter_dataclass_kwargs(TargetFinancials, comps_params["target"])
    target = TargetFinancials(**target_kwargs)
    res = comps_valuation(peers, target, shares)

    multiples = peer_multiples(peers)
    multiples_out = {}
    caps = {"pe": 300.0, "ev_ebitda": 150.0, "ev_ebit": 200.0, "ev_sales": 80.0}
    for attr in ("ev_sales", "ev_ebitda", "ev_ebit", "pe"):
        valid_vals = filter_valid_multiples([getattr(m, attr) for m in multiples], cap=caps[attr])
        if valid_vals:
            st = stats(valid_vals)
            multiples_out[attr] = {
                "maximum": st.maximum,
                "p75": st.p75,
                "mean": st.mean,
                "median": st.median,
                "p25": st.p25,
                "minimum": st.minimum,
                "count": st.count,
            }
        else:
            multiples_out[attr] = {
                "maximum": 0.0,
                "p75": 0.0,
                "mean": 0.0,
                "median": 0.0,
                "p25": 0.0,
                "minimum": 0.0,
                "count": 0,
            }

    methods_out = {}
    for key, m in res.methods.items():
        methods_out[key] = {
            "multiple_used": m.multiple_used,
            "implied_ev": m.implied_ev,
            "implied_equity": m.implied_equity,
            "implied_price": m.implied_price,
            "low_price": m.low_price,
            "high_price": m.high_price,
            "valid_peer_count": m.valid_peer_count,
        }

    return {
        "multiples": multiples_out,
        "methods": methods_out,
        "consensus_price": res.consensus_price,
        "valid_counts": res.valid_counts,
    }


def _build_auto_sotp_sensitivity(segments: list, cash: float, debt: float, minority: float, shares: float) -> Optional[dict]:
    if len(segments) < 2:
        return None
    # 按基准 EV 贡献挑选前两大核心分部做双变量敏感性，其余分部保持基准 EV
    ranked = sorted(segments, key=lambda s: abs(s.ebit * s.base_mult), reverse=True)
    s1, s2 = ranked[0], ranked[1]
    other_ev = sum(s.ebit * s.base_mult for s in ranked[2:])

    def _axis(seg):
        lo = min(seg.bear_mult, seg.base_mult)
        hi = max(seg.bull_mult, seg.base_mult)
        if abs(hi - lo) < 1e-6:
            lo, hi = max(1.0, seg.base_mult * 0.75), seg.base_mult * 1.25
        step = (hi - lo) / 4.0
        return [round(lo + step * i, 1) for i in range(5)]

    core_mults = _axis(s1)
    exp_mults = _axis(s2)
    matrix = sotp_sensitivity(
        core_ebit=s1.ebit,
        exp_ebit=s2.ebit,
        core_mults=core_mults,
        exp_mults=exp_mults,
        cash=cash,
        debt=debt,
        minority_interest=minority,
        shares=shares,
        other_ev=other_ev,
    )
    return {
        "row_name": s1.name,
        "col_name": s2.name,
        "core_mults": core_mults,
        "exp_mults": exp_mults,
        "matrix": matrix,
    }


def _run_sotp(sotp_params: dict) -> Optional[dict]:
    segments = [_to_segment(s) for s in sotp_params.get("segments", [])]
    shares = sotp_params.get("shares")
    if not segments or shares is None or float(shares) <= 0:
        return None
    cash = float(sotp_params.get("cash", 0.0) or 0.0)
    debt = float(sotp_params.get("debt", 0.0) or 0.0)
    minority_interest = float(sotp_params.get("minority_interest", 0.0) or 0.0)
    shares_val = float(shares)

    res = sotp_valuation(
        segments=segments,
        cash=cash,
        debt=debt,
        minority_interest=minority_interest,
        shares=shares_val,
    )
    sens = None
    sens_cfg = sotp_params.get("sensitivity")
    if sens_cfg:
        sens_matrix = sotp_sensitivity(
            core_ebit=sens_cfg["core_ebit"],
            exp_ebit=sens_cfg["exp_ebit"],
            core_mults=sens_cfg["core_mults"],
            exp_mults=sens_cfg["exp_mults"],
            cash=cash,
            debt=debt,
            minority_interest=minority_interest,
            shares=shares_val,
            other_ev=float(sens_cfg.get("other_ev", 0.0) or 0.0),
        )
        sens = {
            "core_mults": sens_cfg["core_mults"],
            "exp_mults": sens_cfg["exp_mults"],
            "matrix": sens_matrix,
        }
    elif len(segments) >= 2:
        sens = _build_auto_sotp_sensitivity(segments, cash, debt, minority_interest, shares_val)

    return {
        "bear": {"enterprise_value": res.bear.enterprise_value, "equity_value": res.bear.equity_value, "implied_price": res.bear.implied_price},
        "base": {"enterprise_value": res.base.enterprise_value, "equity_value": res.base.equity_value, "implied_price": res.base.implied_price},
        "bull": {"enterprise_value": res.bull.enterprise_value, "equity_value": res.bull.equity_value, "implied_price": res.bull.implied_price},
        "contributions": res.contributions,
        "sensitivity": sens,
    }


def _build_summary_models(dcf: Optional[dict], comps: Optional[dict], sotp: Optional[dict], summary_cfg: dict) -> list:
    models_cfg = summary_cfg["models"]
    prices = {
        "dcf_gordon": dcf["gordon"]["implied_price"] if dcf else None,
        "dcf_exit": dcf["exit"]["implied_price"] if dcf else None,
        "comps_pe": comps["methods"]["pe"]["implied_price"] if comps else None,
        "comps_ev_ebitda": comps["methods"]["ev_ebitda"]["implied_price"] if comps else None,
        "sotp": sotp["base"]["implied_price"] if sotp else None,
    }
    lows = {
        "dcf_gordon": summary_cfg.get("dcf_gordon_low") if summary_cfg.get("dcf_gordon_low") is not None else (dcf["gordon"]["low_price"] if dcf else None),
        "dcf_exit": summary_cfg.get("dcf_exit_low") if summary_cfg.get("dcf_exit_low") is not None else (dcf["exit"]["low_price"] if dcf else None),
        "comps_pe": comps["methods"]["pe"]["low_price"] if comps else None,
        "comps_ev_ebitda": comps["methods"]["ev_ebitda"]["low_price"] if comps else None,
        "sotp": sotp["bear"]["implied_price"] if sotp else None,
    }
    highs = {
        "dcf_gordon": summary_cfg.get("dcf_gordon_high") if summary_cfg.get("dcf_gordon_high") is not None else (dcf["gordon"]["high_price"] if dcf else None),
        "dcf_exit": summary_cfg.get("dcf_exit_high") if summary_cfg.get("dcf_exit_high") is not None else (dcf["exit"]["high_price"] if dcf else None),
        "comps_pe": comps["methods"]["pe"]["high_price"] if comps else None,
        "comps_ev_ebitda": comps["methods"]["ev_ebitda"]["high_price"] if comps else None,
        "sotp": sotp["bull"]["implied_price"] if sotp else None,
    }
    default_unavailable_reason = {
        "dcf_gordon": "missing dcf inputs",
        "dcf_exit": "missing dcf inputs",
        "comps_pe": "no valid peers",
        "comps_ev_ebitda": "no valid peers",
        "sotp": "no segments",
    }
    out = []
    for m in models_cfg:
        key = m["key"]
        price = prices.get(key)
        if price is None:
            out.append(
                ModelOutput(
                    key=key,
                    label=m["label"],
                    price=0.0,
                    low=0.0,
                    high=0.0,
                    weight=m.get("weight", 0.2),
                    available=False,
                    exclude_reason=default_unavailable_reason.get(key, "unavailable"),
                )
            )
            continue
        low = m.get("low") if m.get("low") is not None else lows.get(key)
        high = m.get("high") if m.get("high") is not None else highs.get(key)
        out.append(
            ModelOutput(
                key=key,
                label=m["label"],
                price=price,
                low=low if low is not None else price,
                high=high if high is not None else price,
                weight=m.get("weight", 0.2),
            )
        )
    return out


def _run_summary(summary_cfg: dict, dcf: Optional[dict], comps: Optional[dict], sotp: Optional[dict], params: dict) -> dict:
    models = _build_summary_models(dcf, comps, sotp, summary_cfg)
    net_income = summary_cfg.get("target_net_income")
    ebitda = summary_cfg.get("target_ebitda")
    segment_count = len(summary_cfg.get("sotp_segments", [])) or (1 if sotp else 0)

    dcf_p = params.get("dcf_params") or {}
    fa_p = params.get("forecast_assumptions") or {}
    shares = summary_cfg.get("shares") if "shares" in summary_cfg else dcf_p.get("shares")
    base_rev = fa_p.get("base_revenue")
    enforce_strict = bool(summary_cfg.get("enforce_strict_degradation", False))

    models = apply_degradation(
        models,
        net_income=net_income,
        ebitda=ebitda,
        segment_count=segment_count,
        dcf_gordon_price=(dcf["gordon"]["implied_price"] if dcf else None),
        dcf_exit_price=(dcf["exit"]["implied_price"] if dcf else None),
        shares=shares,
        base_revenue=base_rev,
        quality_missing=summary_cfg.get("quality_missing"),
        comps_valid_counts=(comps.get("valid_counts") if comps else None),
        min_peers=int(summary_cfg.get("min_peers", 3 if enforce_strict else 1)),
        audit_failed_models=summary_cfg.get("audit_failed_models"),
    )

    current_price = summary_cfg.get("current_price")
    try:
        res = summarize(models, current_price)
        return {
            "fair_value": res.fair_value,
            "weighted_low": res.weighted_low,
            "weighted_high": res.weighted_high,
            "full_low": res.full_low,
            "full_high": res.full_high,
            "upside": res.upside,
            "rating": res.rating,
            "used_models": res.used_models,
            "unavailable_all": False,
            "models": [
                {
                    "key": m.key,
                    "label": m.label,
                    "price": m.price,
                    "low": m.low,
                    "high": m.high,
                    "weight": m.weight,
                    "effective_weight": m.effective_weight,
                    "available": m.available,
                    "exclude_reason": m.exclude_reason,
                }
                for m in models
            ],
        }
    except NoValuationError:
        if not summary_cfg.get("allow_empty", False):
            raise
        return {
            "fair_value": None,
            "weighted_low": None,
            "weighted_high": None,
            "full_low": None,
            "full_high": None,
            "upside": None,
            "rating": "Unrated 无法估值（所有模型均已自降级，请检查缺失科目或手工补录）",
            "used_models": [],
            "unavailable_all": True,
            "models": [
                {
                    "key": m.key,
                    "label": m.label,
                    "price": m.price,
                    "low": m.low,
                    "high": m.high,
                    "weight": m.weight,
                    "effective_weight": 0.0,
                    "available": m.available,
                    "exclude_reason": m.exclude_reason,
                }
                for m in models
            ],
        }


def run_full_valuation(params: dict) -> dict:
    """完整估值编排：接收完整假设包，跑全部引擎模块，返回经浮点清洗的完整结果。"""
    wacc = _run_wacc(params["wacc_inputs"])
    forecast = _run_forecast(params["forecast_assumptions"])

    dcf = None
    if params.get("dcf_params"):
        dcf_params = dict(params["dcf_params"])
        dcf = _run_dcf(dcf_params, forecast, wacc)

    comps = None
    if params.get("comps") and params["comps"].get("peers"):
        comps = _run_comps(params["comps"])

    sotp = None
    if params.get("sotp") and params["sotp"].get("segments"):
        sotp = _run_sotp(params["sotp"])

    summary = None
    if params.get("summary"):
        summary = _run_summary(params["summary"], dcf, comps, sotp, params)

    return sanitize_floats({
        "wacc": wacc,
        "forecast": forecast,
        "dcf": dcf,
        "comps": comps,
        "sotp": sotp,
        "summary": summary,
    })


__all__ = ["run_full_valuation", "sanitize_floats"]
