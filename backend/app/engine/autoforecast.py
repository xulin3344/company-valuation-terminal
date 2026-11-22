from .forecast import ForecastAssumptions

GROWTH_CAP = 0.30
GROWTH_FLOOR = 0.02
TERMINAL_GROWTH_CEILING = 0.04
DEFAULT_DA_PCT = 0.045
DEFAULT_CAPEX_PCT = 0.05

# 上市不足 2 年或无有效历史增速时，按行业回退默认初始增速
SECTOR_DEFAULT_GROWTH = {
    "Technology": 0.14,
    "Communication Services": 0.10,
    "Consumer Cyclical": 0.09,
    "Consumer Defensive": 0.06,
    "Healthcare": 0.10,
    "Financial Services": 0.07,
    "Industrials": 0.08,
    "Energy": 0.05,
    "Real Estate": 0.05,
    "Basic Materials": 0.06,
    "Utilities": 0.04,
}


def generate_forecast_assumptions(
    history_revenue: list,
    history_gross_margin: list,
    history_selling_ratio: list = None,
    history_admin_ratio: list = None,
    base_revenue: float = None,
    tax_rate: float = 0.23,
    nwc_pct_of_rev_delta: float = 0.03,
    history_ebit_margin: list = None,
    history_da_ratio: list = None,
    history_capex_ratio: list = None,
    history_rd_ratio: list = None,
    sector: str = "",
) -> ForecastAssumptions:
    default_cagr = SECTOR_DEFAULT_GROWTH.get(sector, 0.10)
    valid_rev = [r for r in (history_revenue or []) if r is not None and r > 0]
    if len(valid_rev) < 2:
        cagr = default_cagr
    else:
        cagr = (valid_rev[-1] / valid_rev[0]) ** (1.0 / (len(valid_rev) - 1)) - 1.0

    g1 = max(min(cagr, GROWTH_CAP), -GROWTH_CAP)
    g5 = min(TERMINAL_GROWTH_CEILING, max(g1 * 0.27, GROWTH_FLOOR))
    growth = [g1 + (g5 - g1) * i / 4 for i in range(5)]

    has_gross_margin = bool(history_gross_margin)
    if has_gross_margin:
        gm_mean = sum(history_gross_margin) / len(history_gross_margin)
        gm_last = history_gross_margin[-1]
    else:
        gm_mean = gm_last = 0.50
    gross_margin = [gm_last + (gm_mean - gm_last) * (i + 1) / 5 for i in range(5)]

    has_selling = bool(history_selling_ratio)
    has_admin = bool(history_admin_ratio)
    selling_last = history_selling_ratio[-1] if has_selling else 0.20
    admin_last = history_admin_ratio[-1] if has_admin else 0.06

    # EBIT 驱动策略（裁定）：
    # 1) 具备毛利率且具备费用拆分（或历史研发费用）时，采用自底向上明细模式（ebit_margin=None），
    #    将历史 (gross_margin - selling - admin - ebit_margin) 差额显式放入 other_opex_ratio，
    #    既还原历史 EBIT 口径，又保证用户在前端修改毛利率/费用率时 100% 真实驱动 EBIT 与 DCF。
    # 2) 仅当缺少毛利率或完全无费用拆分但具备历史 EBIT 利润率时，才采用显式 ebit_margin 模式。
    ebit_margin = None
    other_opex_ratio = None
    if has_gross_margin and (has_selling or has_admin):
        if history_ebit_margin:
            em_last = history_ebit_margin[-1]
            # 对齐最新期 EBIT 口径（含研发费用及其他经营收支净额）
            residual = (gm_last - selling_last - admin_last) - em_last
            if abs(residual) > 1e-6:
                other_opex_ratio = [round(residual, 6)] * 5
        elif history_rd_ratio:
            other_opex_ratio = [history_rd_ratio[-1]] * 5
    elif history_ebit_margin:
        em_mean = sum(history_ebit_margin) / len(history_ebit_margin)
        em_last = history_ebit_margin[-1]
        ebit_margin = [em_last + (em_mean - em_last) * (i + 1) / 5 for i in range(5)]

    # D&A 与 CapEx 优先使用近 3 年历史均值
    if history_da_ratio:
        recent_da = [abs(x) for x in history_da_ratio[-min(3, len(history_da_ratio)):]]
        da_base = sum(recent_da) / len(recent_da)
    else:
        da_base = DEFAULT_DA_PCT

    if history_capex_ratio:
        recent_capex = [abs(x) for x in history_capex_ratio[-min(3, len(history_capex_ratio)):]]
        capex_base = sum(recent_capex) / len(recent_capex)
    else:
        capex_base = DEFAULT_CAPEX_PCT

    base_rev = base_revenue if base_revenue is not None else (history_revenue[-1] if history_revenue else 0.0)

    return ForecastAssumptions(
        base_revenue=base_rev,
        growth=growth,
        gross_margin=gross_margin,
        selling_ratio=[selling_last] * 5,
        admin_ratio=[admin_last] * 5,
        da_pct=[da_base] * 5,
        capex_pct=[capex_base] * 5,
        nwc_pct_of_rev_delta=nwc_pct_of_rev_delta,
        tax_rate=tax_rate,
        ebit_margin=ebit_margin,
        other_opex_ratio=other_opex_ratio,
    )
