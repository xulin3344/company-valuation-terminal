"""PDF 导出：将估值结果与真实核验报告生成跨平台无乱码 PDF 研报。"""
import os
from pathlib import Path
import re
from typing import Optional

from fpdf import FPDF

from ..data.audit import currency_symbol

_METHOD_LABELS = {
    "pe": "P/E 市盈率倍数",
    "ev_ebitda": "EV/EBITDA 企业价值倍数",
    "ev_ebit": "EV/EBIT 息税前利润倍数",
    "ev_sales": "EV/Sales 市销率倍数",
}


def _fmt(v, d=2):
    if v is None:
        return "—"
    if isinstance(v, (int, float)):
        return f"{v:,.{d}f}"
    return str(v)


def _pct(v, d=2):
    if v is None:
        return "—"
    return f"{v * 100:.{d}f}%"


def _find_cjk_font() -> Optional[str]:
    bundled_dir = Path(__file__).resolve().parents[1] / "assets" / "fonts"
    candidates = [
        str(bundled_dir / "NotoSansSC-Regular.ttf"),
        str(bundled_dir / "NotoSansCJKsc-Regular.otf"),
        # Windows
        "C:/Windows/Fonts/msyh.ttc",
        "C:/Windows/Fonts/simhei.ttf",
        "C:/Windows/Fonts/simsun.ttc",
        # macOS
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Light.ttc",
        "/Library/Fonts/Arial Unicode.ttf",
        # Linux / CI
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    ]
    for p in candidates:
        if os.path.exists(p):
            return p
    return None


def safe_filename_stem(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(raw or "report")).strip("._")
    return cleaned or "report"


def _ascii_fallback(text: str) -> str:
    """在极简无中文字体 Linux 容器下防止 fpdf2 Helvetica 抛 Unicode 异常。"""
    return text.encode("latin-1", errors="ignore").decode("latin-1") or "-"


def generate_pdf(
    project: dict,
    assumptions: dict,
    result: dict,
    data_verification: Optional[dict] = None,
) -> bytes:
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_auto_page_break(auto=True, margin=15)

    cjk_font = _find_cjk_font()
    if cjk_font:
        pdf.add_font("CJK", "", cjk_font)
        pdf.add_font("CJK", "B", cjk_font)
        font_family = "CJK"
        has_cjk = True
    else:
        font_family = "Helvetica"
        has_cjk = False

    def _txt(s: str) -> str:
        return s if has_cjk else _ascii_fallback(s)

    pdf.add_page()

    # 推断正确币种符号（绝不把美元写死成 ¥）
    dv = data_verification or result.get("data_verification") or {}
    ccy_code = (
        project.get("currency")
        or assumptions.get("currency")
        or dv.get("currency")
        or ({"US": "USD", "HK": "HKD", "CN": "CNY"}.get(str(project.get("market", "")).upper(), "CNY"))
    )
    sym = currency_symbol(ccy_code) if has_cjk else f"{ccy_code} "

    # 报告标题区
    pdf.set_font(font_family, "B", 16)
    pdf.cell(0, 10, _txt("上市公司智能全维估值研报 (Valuation Report)"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(font_family, "", 10)
    name = project.get("name", "")
    ticker = project.get("ticker", "")
    market = project.get("market", "")
    updated_at = str(project.get("updated_at", ""))[:10]
    pdf.cell(
        0,
        6,
        _txt(f"标的公司: {name} ({ticker}.{market})   币种: {ccy_code}   日期: {updated_at}"),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(3)

    # 一、财报数据真实性核验与参数注入（如实输出，严禁伪造 100% PASSED）
    dcf_p = assumptions.get("dcf_params") or {}
    fa_p = assumptions.get("forecast_assumptions") or {}
    comps_p = assumptions.get("comps") or {}
    target_p = comps_p.get("target") or {}
    summary_p = assumptions.get("summary") or {}

    base_rev = fa_p.get("base_revenue") or target_p.get("revenue")
    ebit = target_p.get("ebit")
    net_inc = target_p.get("net_income")
    cash = dcf_p.get("cash")
    debt = dcf_p.get("debt")
    minority = dcf_p.get("minority_interest", 0.0)
    net_debt = (debt - cash) if (debt is not None and cash is not None) else None
    shares = dcf_p.get("shares") or dcf_p.get("shares_diluted") or comps_p.get("shares")
    price = summary_p.get("current_price") or dcf_p.get("price")
    market_cap = (price * shares) if (price and shares) else None

    ds_name = dv.get("data_source", "未附带在线数据源记录（历史项目快照）")
    periods_cnt = dv.get("periods_count")
    audit_status = dv.get("status", "UNVERIFIED")
    audit_summary = dv.get("summary_text") or "未附带实时五维勾稽核验记录，以下参数来自项目保存快照。"

    pdf.set_font(font_family, "B", 12)
    pdf.cell(0, 7, _txt("一、财报数据核验与参数注入 (Financial Data Audit)"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(font_family, "", 9)
    period_str = f" · 连续 {periods_cnt} 期年报" if periods_cnt else ""
    pdf.cell(0, 5, _txt(f"  数据来源: {ds_name}{period_str}"), new_x="LMARGIN", new_y="NEXT")
    pdf.multi_cell(0, 5, _txt(f"  核验结论 [{audit_status}]: {audit_summary}"))
    for chk in dv.get("audit_checks", []):
        pdf.cell(
            0,
            4.5,
            _txt(f"    - [{chk.get('status', 'UNVERIFIED')}] {chk.get('item', '')}: {chk.get('detail', '')}"),
            new_x="LMARGIN",
            new_y="NEXT",
        )
    pdf.cell(
        0,
        5,
        _txt(f"  注入基准营收: {sym}{_fmt(base_rev, 1)} M   EBIT: {sym}{_fmt(ebit, 1)} M   净利润: {sym}{_fmt(net_inc, 1)} M"),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.cell(
        0,
        5,
        _txt(
            f"  现金: {sym}{_fmt(cash, 1)} M   有息负债: {sym}{_fmt(debt, 1)} M   "
            f"少数股东权益: {sym}{_fmt(minority, 1)} M   净负债: {sym}{_fmt(net_debt, 1)} M"
        ),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.cell(
        0,
        5,
        _txt(f"  稀释总股本: {_fmt(shares, 2)} M股   现价: {sym}{_fmt(price, 2)}   基准市值: {sym}{_fmt(market_cap, 1)} M"),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(3)

    # 二、WACC
    w = result.get("wacc") or {}
    pdf.set_font(font_family, "B", 12)
    pdf.cell(0, 7, _txt("二、加权平均资本成本 (WACC & Cost of Capital)"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(font_family, "", 9)
    pdf.cell(
        0,
        5,
        _txt(
            f"  股权成本 (Ke): {_pct(w.get('cost_of_equity'))}   "
            f"税后债务成本 (Kd*(1-t)): {_pct(w.get('after_tax_cost_of_debt'))}   "
            f"综合 WACC: {_pct(w.get('wacc'))}"
        ),
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(3)

    # 三、5年财务预测
    f = result.get("forecast") or {}
    pdf.set_font(font_family, "B", 12)
    pdf.cell(0, 7, _txt("三、未来 5 年财务投影与自由现金流 (5-Year Forecast)"), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font(font_family, "", 9)
    rev = f.get("revenue", [])
    ufcf = f.get("ufcf", [])
    pdf.cell(0, 5, _txt(f"  营业收入 (Y1~Y5, 百万): {', '.join(_fmt(v, 0) for v in rev)}"), new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 5, _txt(f"  无杠杆自由现金流 UFCF (Y1~Y5, 百万): {', '.join(_fmt(v, 0) for v in ufcf)}"), new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 5, _txt(f"  终值年 EBITDA (Y5): {sym}{_fmt(f.get('ebitda_terminal'), 0)} M"), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)

    # 四、DCF
    dcf = result.get("dcf") or {}
    if dcf:
        pdf.set_font(font_family, "B", 12)
        pdf.cell(0, 7, _txt("四、内生价值：DCF 现金流折现估值法 (Discounted Cash Flow)"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(font_family, "", 9)
        g = dcf.get("gordon") or {}
        e = dcf.get("exit") or {}
        pdf.cell(
            0,
            5,
            _txt(f"  Gordon 永续增长法: EV = {sym}{_fmt(g.get('enterprise_value'), 0)} M   每股价值 = {sym}{_fmt(g.get('implied_price'))}"),
            new_x="LMARGIN",
            new_y="NEXT",
        )
        pdf.cell(
            0,
            5,
            _txt(f"  Exit 退出乘数法:   EV = {sym}{_fmt(e.get('enterprise_value'), 0)} M   每股价值 = {sym}{_fmt(e.get('implied_price'))}"),
            new_x="LMARGIN",
            new_y="NEXT",
        )
        pdf.ln(3)

    # 五、可比公司（修复四路乘数标签错标）
    comps = result.get("comps") or {}
    if comps and comps.get("methods"):
        pdf.set_font(font_family, "B", 12)
        pdf.cell(0, 7, _txt("五、相对价值：可比公司乘数估值法 (Trading Multiples)"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(font_family, "", 9)
        for k, m in comps["methods"].items():
            label_name = _METHOD_LABELS.get(k.lower(), k.upper())
            pdf.cell(
                0,
                5,
                _txt(
                    f"  {label_name}: 中枢倍数 = {_fmt(m.get('multiple_used'))}x   "
                    f"隐含每股 = {sym}{_fmt(m.get('implied_price'))}   "
                    f"区间 = [{sym}{_fmt(m.get('low_price'))}, {sym}{_fmt(m.get('high_price'))}]"
                ),
                new_x="LMARGIN",
                new_y="NEXT",
            )
        pdf.cell(0, 5, _txt(f"  相对估值共识均价 (Consensus): {sym}{_fmt(comps.get('consensus_price'))}"), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(3)

    # 六、SOTP
    sotp = result.get("sotp") or {}
    if sotp:
        pdf.set_font(font_family, "B", 12)
        pdf.cell(0, 7, _txt("六、多元业务：SOTP 分部加总估值 (Sum-of-the-Parts)"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(font_family, "", 9)
        for label, cname in [("bear", "悲观情境"), ("base", "基准情境"), ("bull", "乐观情境")]:
            s_item = sotp.get(label) or {}
            pdf.cell(
                0,
                5,
                _txt(f"  {cname} ({label}): EV = {sym}{_fmt(s_item.get('enterprise_value'), 0)} M   每股价值 = {sym}{_fmt(s_item.get('implied_price'))}"),
                new_x="LMARGIN",
                new_y="NEXT",
            )
        pdf.ln(3)

    # 七、综合决策看板
    s = result.get("summary") or {}
    if s:
        pdf.set_font(font_family, "B", 12)
        pdf.cell(0, 7, _txt("七、综合决策看板与公允价值结论 (Valuation Decision)"), new_x="LMARGIN", new_y="NEXT")
        pdf.set_font(font_family, "", 10)
        pdf.cell(
            0,
            6,
            _txt(f"  公允内在价值: {sym}{_fmt(s.get('fair_value'))}   加权区间: [{sym}{_fmt(s.get('weighted_low'))}, {sym}{_fmt(s.get('weighted_high'))}]"),
            new_x="LMARGIN",
            new_y="NEXT",
        )
        pdf.cell(
            0,
            6,
            _txt(f"  包络区间: [{sym}{_fmt(s.get('full_low'))}, {sym}{_fmt(s.get('full_high'))}]   潜在空间: {_pct(s.get('upside'))}"),
            new_x="LMARGIN",
            new_y="NEXT",
        )
        pdf.cell(0, 6, _txt(f"  综合评级: 【{s.get('rating', 'UNRATED')}】"), new_x="LMARGIN", new_y="NEXT")
        pdf.ln(4)

    pdf.set_font(font_family, "", 8)
    pdf.multi_cell(
        0,
        4,
        _txt(
            "免责声明 (Disclaimer): 本估值研报为模型推演结果，非投资建议。DCF 与乘数模型对输入参数高度敏感，"
            "数据来源于公开接口，投资者应独立尽调并审慎决策。"
        ),
    )
    return bytes(pdf.output())


__all__ = ["generate_pdf", "safe_filename_stem"]
