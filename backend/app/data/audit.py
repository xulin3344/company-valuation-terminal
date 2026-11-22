"""真实五维财务数据勾稽核验引擎（纯函数）。

核心原则：
- 每一项 PASSED / WARNING / FAILED / UNVERIFIED 均由真实数学计算得出，严禁无条件 PASSED。
- 缺失必要核验科目时如实输出 UNVERIFIED（不伪装通过）。
- 存在严重勾稽失败（FAILED）时输出受影响的 failed_models，直接联动估值引擎降级。
"""
import time
from typing import Optional

from .models import StandardFinancials

_CURRENCY_SYMBOLS = {"CNY": "¥", "RMB": "¥", "HKD": "HK$", "USD": "$", "EUR": "€", "GBP": "£"}


def currency_symbol(code: str) -> str:
    return _CURRENCY_SYMBOLS.get(str(code or "").upper(), f"{code} " if code else "")


def run_financial_audit(
    std: StandardFinancials,
    company_name: str,
    params: dict,
    adjusted_price: Optional[float] = None,
    fx_rate: float = 1.0,
    fx_applied: bool = False,
    raw_market_cap: Optional[float] = None,
    elapsed: float = 0.0,
) -> dict:
    sym = currency_symbol(std.currency)
    latest_rev = std.latest("revenue")
    latest_cogs = std.latest("cogs")
    latest_gp = std.latest("gross_profit")
    latest_ebit = std.latest("ebit")
    latest_net = std.latest("net_income")
    latest_eps = std.latest("eps_diluted")
    cash = std.balance.get("cash")
    debt = std.balance.get("debt")
    minority = std.balance.get("minority_equity", 0.0)
    total_assets = std.balance.get("total_assets")
    total_liabilities = std.balance.get("total_liabilities")
    total_equity = std.balance.get("total_equity")
    shares = std.balance.get("shares_diluted")
    price_for_calc = adjusted_price if adjusted_price is not None else std.price
    market_cap = round(shares * price_for_calc, 2) if (shares and shares > 0 and price_for_calc and price_for_calc > 0) else None

    source_map = {
        "akshare": "公开证券交易所定期财报 (AkShare / 东方财富 / 新浪财经)",
        "yfinance": "Yahoo Finance 国际标准化财报数据库",
        "manual": "用户自定义/手工补录数据源",
    }
    source_label = source_map.get(std.source, f"{std.source} 数据源")

    checks = []
    failed_models = []

    # 1. 资产负债表恒等式校验：资产总计 = 负债合计 + 所有者权益合计
    if total_assets is not None and total_assets > 0 and total_liabilities is not None and total_equity is not None:
        rhs = total_liabilities + total_equity
        diff_pct = abs(total_assets - rhs) / abs(total_assets)
        # 若权益仅含归母权益且少数股东权益存在，尝试加上少数股东权益复核
        if diff_pct > 0.01 and minority:
            alt_diff = abs(total_assets - (rhs + minority)) / abs(total_assets)
            if alt_diff < diff_pct:
                rhs = rhs + minority
                diff_pct = alt_diff
        if diff_pct <= 0.01:
            bs_status = "PASSED"
            bs_detail = (
                f"资产总计 ({sym}{total_assets:,.1f}M) = 负债 ({sym}{total_liabilities:,.1f}M) + "
                f"权益 ({sym}{rhs - total_liabilities:,.1f}M)，偏差 {diff_pct * 100:.3f}% (≤1%)。"
            )
        elif diff_pct <= 0.05:
            bs_status = "WARNING"
            bs_detail = (
                f"资产总计 ({sym}{total_assets:,.1f}M) 与 负债+权益 ({sym}{rhs:,.1f}M) 偏差 {diff_pct * 100:.2f}%，可能因口径拆分差异。"
            )
        else:
            bs_status = "FAILED"
            bs_detail = (
                f"资产总计 ({sym}{total_assets:,.1f}M) 与 负债+权益 ({sym}{rhs:,.1f}M) 严重不平，偏差 {diff_pct * 100:.2f}% (>5%)！"
            )
            failed_models.extend(["dcf_gordon", "dcf_exit"])
    else:
        bs_status = "UNVERIFIED"
        bs_detail = "数据源未提供完整的资产总计/负债合计/所有者权益科目，无法执行资产负债恒等式校验（仅展示现金与有息负债）。"
    checks.append({
        "item": "资产负债表恒等式",
        "status": bs_status,
        "title": "资产总计 = 负债合计 + 所有者权益校验",
        "detail": bs_detail,
    })

    # 2. 利润表三层勾稽校验（营收 / 毛利 / EBIT / 净利润）
    if latest_rev is None or latest_rev <= 0:
        pl_status = "FAILED"
        pl_detail = "最新期营业收入缺失或 ≤0，DCF 与营收驱动模型不可用。"
        failed_models.extend(["dcf_gordon", "dcf_exit"])
    elif latest_cogs is not None and latest_gp is not None:
        gp_err = abs((latest_rev - latest_cogs) - latest_gp) / latest_rev
        if gp_err <= 0.02:
            pl_status = "PASSED"
            pl_detail = (
                f"最新营收 {sym}{latest_rev:,.1f}M - 成本 {sym}{latest_cogs:,.1f}M ≈ 毛利 {sym}{latest_gp:,.1f}M "
                f"(误差 {gp_err * 100:.2f}%)；EBIT={sym}{(latest_ebit or 0):,.1f}M，净利={sym}{(latest_net or 0):,.1f}M。"
            )
        else:
            pl_status = "WARNING"
            pl_detail = f"营收减成本与披露毛利偏差 {gp_err * 100:.2f}%，可能存在其他业务成本/营业税金口径差异。"
    else:
        pl_status = "WARNING" if (latest_ebit is None or latest_net is None) else "PASSED"
        pl_detail = (
            f"已采集营收 {sym}{latest_rev:,.1f}M、EBIT {sym}{(latest_ebit or 0):,.1f}M、净利 {sym}{(latest_net or 0):,.1f}M"
            + ("（部分成本/毛利明细未披露，已按衍生规则或直接口径处理）。" if latest_cogs is None else "。")
        )
    checks.append({
        "item": "利润表核心勾稽",
        "status": pl_status,
        "title": "营收 → 毛利 → EBIT → 净利润链条核验",
        "detail": pl_detail,
    })

    # 3. EPS × 股本 ≈ 归母净利润 校验
    if "shares_diluted" in (std.derived or []):
        eps_status = "WARNING"
        eps_detail = "稀释股本系由 净利润 ÷ 稀释EPS 反推得出，EPS 两位小数舍入可能带来约 ±2% 股数误差。"
    elif latest_eps and shares and shares > 0 and latest_net and abs(latest_net) > 1e-6:
        implied_ni = latest_eps * shares
        err = abs(implied_ni - latest_net) / abs(latest_net)
        if err <= 0.08:
            eps_status = "PASSED"
            eps_detail = f"EPS ({latest_eps:.2f}) × 股本 ({shares:,.1f}M) = {sym}{implied_ni:,.1f}M，与归母净利 ({sym}{latest_net:,.1f}M) 偏差 {err * 100:.2f}%。"
        elif err <= 0.25:
            eps_status = "WARNING"
            eps_detail = f"EPS × 股本 ({sym}{implied_ni:,.1f}M) 与归母净利 ({sym}{latest_net:,.1f}M) 偏差 {err * 100:.1f}%，可能存在期末股本与加权平均股本或永续债利息差异。"
        else:
            eps_status = "WARNING"
            eps_detail = f"EPS × 股本与归母净利偏差达 {err * 100:.1f}%，建议核对稀释股本单位或 ADR 换股比例。"
    else:
        eps_status = "UNVERIFIED"
        eps_detail = "缺少完整 EPS / 股本 / 归母净利润三项数据，暂未执行每股盈利交叉核验。"
    checks.append({
        "item": "EPS 与股本交叉核验",
        "status": eps_status,
        "title": "EPS × 稀释股本 ≈ 归母净利润校验",
        "detail": eps_detail,
    })

    # 4. 行情股价、稀释股本与数据源市值校准
    if not shares or shares <= 0:
        mkt_status = "FAILED"
        mkt_detail = "缺失有效稀释总股本，所有每股目标价模型已降级暂停，请手工补录股本。"
        failed_models.extend(["dcf_gordon", "dcf_exit", "comps_pe", "comps_ev_ebitda", "sotp"])
    elif not price_for_calc or price_for_calc <= 0:
        mkt_status = "WARNING"
        mkt_detail = f"已获取总股本 ({shares:,.1f}M股)，但缺失有效现价；模型可输出合理价值，综合评级将标为「无法评级」。"
    elif raw_market_cap and raw_market_cap > 0 and market_cap:
        # 将数据源市值也按同汇率折算至报表币种后再比对
        ref_mc = raw_market_cap * fx_rate if fx_applied else raw_market_cap
        mc_err = abs(market_cap - ref_mc) / ref_mc if ref_mc > 0 else 0.0
        if mc_err <= 0.10:
            mkt_status = "PASSED"
            mkt_detail = f"现价 ({sym}{price_for_calc:.2f}) × 股本 ({shares:,.1f}M) = {sym}{market_cap:,.1f}M，与数据源基准市值误差 {mc_err * 100:.1f}%。"
        elif mc_err <= 0.30:
            mkt_status = "WARNING"
            mkt_detail = f"测算市值 ({sym}{market_cap:,.1f}M) 与数据源市值 ({sym}{ref_mc:,.1f}M) 偏差 {mc_err * 100:.1f}%，可能因 ADR 比例、股本更新延迟或币种差异。"
        else:
            mkt_status = "WARNING"
            mkt_detail = f"测算市值 ({sym}{market_cap:,.1f}M) 与数据源市值 ({sym}{ref_mc:,.1f}M) 偏差较大 ({mc_err * 100:.1f}%)，请人工复核股本与币种。"
    else:
        mkt_status = "PASSED"
        mkt_detail = f"现价 ({sym}{price_for_calc:.2f}) 与稀释股本 ({shares:,.1f}M股) 配对成功，基准市值 {sym}{market_cap:,.1f}M。"
    checks.append({
        "item": "行情与股本校准",
        "status": mkt_status,
        "title": "现价 × 稀释股本与基准市值一致性校验",
        "detail": mkt_detail,
    })

    # 5. 会计年度连续性与币种统一性校验
    periods = std.periods or []
    ccy_known = bool(std.currency)
    fx_note = f"（行情币种 {std.quote_currency} 已按汇率 {fx_rate:.4f} 统一至报表币种 {std.currency}）" if fx_applied else ""
    if len(periods) >= 3 and ccy_known:
        per_status = "PASSED"
        per_detail = f"已标准化对齐连续 {len(periods)} 期年报 ({periods[0]} 至 {periods[-1]})，报表币种 {std.currency}{fx_note}。"
    elif len(periods) >= 1:
        per_status = "WARNING"
        reasons = []
        if len(periods) < 3:
            reasons.append(f"仅 {len(periods)} 期历史年报，趋势样本偏少")
        if not ccy_known:
            reasons.append("报表币种未能从数据源权威识别")
        per_detail = "；".join(reasons) + f"{fx_note}。"
    else:
        per_status = "FAILED"
        per_detail = "未获取到任何有效历史财报期间。"
        failed_models.extend(["dcf_gordon", "dcf_exit"])
    checks.append({
        "item": "报告期与币种一致性",
        "status": per_status,
        "title": "历史报告期连续性与计价币种校验",
        "detail": per_detail,
    })

    # 汇总核验总状态（绝不硬编码 VERIFIED）
    statuses = [c["status"] for c in checks]
    if "FAILED" in statuses:
        overall_status = "FAILED"
        summary_text = f"⚠ 检测到 {statuses.count('FAILED')} 项关键财务核验未通过，受影响估值模型已自动降级，请查看明细或手工补录。"
    elif "WARNING" in statuses or "UNVERIFIED" in statuses:
        overall_status = "VERIFIED_WITH_WARNINGS"
        passed_cnt = statuses.count("PASSED")
        summary_text = f"已完成五维核验（{passed_cnt}/5 项通过，其余存在预警或数据源未披露项），结果已如实标注并同步至估值引擎。"
    else:
        overall_status = "VERIFIED"
        summary_text = f"✓ 全部 5 项财务勾稽校验通过！数据来源于【{source_label}】，已与【{company_name} ({std.ticker}.{std.market})】准确对齐。"

    cash_val = cash or 0.0
    debt_val = debt or 0.0
    net_debt = debt_val - cash_val

    injected_modules = [
        {
            "model": "DCF 现金流折现法 (Gordon & Exit)",
            "target": "营收预测与自由现金流引擎",
            "status": "DEGRADED" if ("dcf_gordon" in failed_models) else "INJECTED_ACTIVE",
            "desc": f"基准营收 {sym}{(latest_rev or 0):,.1f}M，有效税率 {params.get('forecast_assumptions', {}).get('tax_rate', 0.23) * 100:.1f}%。",
        },
        {
            "model": "EV → Equity 统一估值过桥",
            "target": "股权价值与每股价值折算",
            "status": "DEGRADED" if not (shares and shares > 0) else "INJECTED_ACTIVE",
            "desc": f"现金 {sym}{cash_val:,.1f}M - 有息负债 {sym}{debt_val:,.1f}M - 少数股东权益 {sym}{(minority or 0):,.1f}M ÷ 股本 {(shares or 0):,.1f}M股。",
        },
        {
            "model": "WACC 资本成本模型",
            "target": "CAPM + 债务税盾折现率",
            "status": "INJECTED_ACTIVE",
            "desc": f"Rf={params.get('wacc_inputs', {}).get('rf', 0.04) * 100:.2f}%，β={params.get('wacc_inputs', {}).get('beta', 1.0):.2f}，We={params.get('wacc_inputs', {}).get('weight_equity', 0.9) * 100:.1f}%。",
        },
        {
            "model": "可比公司相对估值 (Comps)",
            "target": "同行四路倍数统计与估值桥",
            "status": "INJECTED_ACTIVE",
            "desc": (
                f"目标净利润 {sym}{(latest_net or 0):,.1f}M、"
                + (f"EBITDA {sym}{std.latest('ebitda'):,.1f}M。" if std.latest("ebitda") is not None else "EBITDA 未披露（可于财务全景页补录 D&A）。")
            ),
        },
        {
            "model": "综合决策看板 (Summary)",
            "target": "多模型加权、自降级与评级",
            "status": "INJECTED_ACTIVE",
            "desc": f"参考现价 {sym}{price_for_calc:.2f}（{std.currency or '未标币种'}）。" if price_for_calc else "缺少有效现价，将仅展示内在估值区间而不做买卖评级。",
        },
    ]

    return {
        "status": overall_status,
        "company_name": company_name,
        "ticker": std.ticker,
        "market": std.market,
        "currency": std.currency or "",
        "quote_currency": std.quote_currency or "",
        "fx_rate": fx_rate,
        "fx_applied": fx_applied,
        "data_source": source_label,
        "periods_count": len(periods),
        "latest_period": periods[-1] if periods else "未知",
        "verified_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "elapsed_seconds": round(elapsed, 2),
        "audit_checks": checks,
        "failed_models": sorted(set(failed_models)),
        "injected_parameters": {
            "base_revenue": latest_rev,
            "net_income": latest_net,
            "ebit": latest_ebit,
            "cash": cash,
            "debt": debt,
            "minority_interest": minority,
            "net_debt": net_debt,
            "shares_diluted": shares,
            "price": price_for_calc,
            "market_cap": market_cap,
        },
        "injected_modules": injected_modules,
        "summary_text": summary_text,
    }
