"""全量优化方案（Wave 0 ~ Wave 3）架构门禁、安全测试、10+ 公司多市场基准与回归测试集。

完全离线执行（0 外网调用），覆盖：
- T0-2: 路径穿越拦截 / /api/* 404 / 桌面端 Origin 403 / 无 CORS 通配符+凭证冲突
- Engine 零 IO AST 架构红线门禁
- T1-2 / T3-2: US GAAP 多科目零重复膨胀 & 10+ 跨市场公司标准财报映射/汇率/ADR 离线基准
- T1-2: 三表按日期键对齐（期数不等不发生索引错位）
- T1-3: Bottom-up EBIT 全链路参数敏感性（调整毛利率/销售/管理/D&A/CapEx/税率/NWC 均实时影响 DCF）
- T1-4: 负值/零值/缺失股本/缺失股价/w<=g 敏感性/NaN 清洗与降级联动
- T2-2: 少数股东权益全模型穿透（DCF / Comps / SOTP 均准确扣除）
- T2-4 / T2-6: Comps 负数同行剔除、canonical_ticker_key 跨格式去重、北交所 920 四模块一致性、clean_company_name 不误伤美股英文名
- T2-5 / T2-7: 真实五维财报勾稽（PASSED/WARNING/FAILED/UNVERIFIED + 联动降级）与手工补录 overrides 恢复
- T1-6 / T3-1: PDF 导出真实内容/多币种/四法标签/真实核验状态/无 CJK 字体 Linux 回退、ZIP 同股票重名去重、项目快照存取还原
- 性能门禁: /api/recalculate p95 延迟 < 50ms（本地通常 < 5ms）
"""
import ast
import io
import json
import math
import pathlib
import statistics
import time
import zipfile
import zlib

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.api import pdf_export, store
from app.api.main import APP_VERSION, create_app
from app.api.orchestrator import run_full_valuation
from app.data.audit import run_financial_audit
from app.data.models import RawFinancials, StandardFinancials
from app.data.pipeline import (
    analyze,
    apply_fx_bridge,
    apply_manual_overrides,
    build_engine_inputs,
    build_providers,
    estimate_effective_tax_rate,
    load_mapper,
    load_wacc_config,
)
from app.data.providers.akshare_provider import (
    cn_sina_to_raw,
    hk_frames_to_raw,
    normalize_cn_ticker,
    us_em_frames_to_raw,
)
from app.data.providers.market_data_provider import (
    _normalize_ticker_for_yf,
    canonical_ticker_key,
    extract_wacc_from_info,
)
from app.data.providers.yfinance_provider import normalize_yf_ticker, yf_frames_to_raw
from app.data.stock_lookup import clean_company_name, clean_query_string
from app.engine.autoforecast import generate_forecast_assumptions
from app.engine.comps import (
    Peer,
    TargetFinancials,
    comps_valuation,
    filter_valid_multiples,
    peer_multiples,
)
from app.engine.dcf import dcf_sensitivity, ev_to_equity
from app.engine.forecast import ForecastAssumptions, run_forecast
from app.engine.sotp import Segment, sotp_sensitivity, sotp_valuation
from app.engine.summary import UNRATED_LABEL, ModelOutput, apply_degradation, summarize
from app.engine.wacc import WACCInputs, compute_wacc

ENGINE_DIR = pathlib.Path(__file__).resolve().parents[1] / "app" / "engine"
FIXTURE_PATH = pathlib.Path(__file__).resolve().parent / "fixtures" / "basemart.json"


def _decompress_pdf_streams(pdf_bytes: bytes) -> str:
    """提取 PDF 中所有文本（含 FlateDecode 流），供无外部依赖的内容断言。"""
    chunks = [pdf_bytes.decode("latin-1", errors="ignore")]
    start = 0
    while True:
        s = pdf_bytes.find(b"stream", start)
        if s == -1:
            break
        s += len(b"stream")
        if pdf_bytes[s:s + 2] == b"\r\n":
            s += 2
        elif pdf_bytes[s:s + 1] in (b"\n", b"\r"):
            s += 1
        e = pdf_bytes.find(b"endstream", s)
        if e == -1:
            break
        raw_stream = pdf_bytes[s:e].strip()
        try:
            chunks.append(zlib.decompress(raw_stream).decode("latin-1", errors="ignore"))
        except Exception:
            pass
        start = e + len(b"endstream")
    return "\n".join(chunks)


# =========================================================================
# 1. 架构红线与安全基线（Wave 0）
# =========================================================================


def test_engine_zero_io_ast_gate():
    """核心铁律：backend/app/engine/ 下严禁导入任何网络、文件系统或数据库模块。"""
    forbidden = {
        "requests", "urllib", "http", "httpx", "aiohttp", "socket",
        "sqlite3", "yfinance", "akshare", "os", "pathlib", "subprocess", "shutil",
    }
    py_files = sorted(ENGINE_DIR.glob("*.py"))
    assert len(py_files) >= 6
    for path in py_files:
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top = alias.name.split(".")[0]
                    assert top not in forbidden, f"{path.name} illegally imports {top}"
            elif isinstance(node, ast.ImportFrom) and node.module:
                top = node.module.split(".")[0]
                assert top not in forbidden, f"{path.name} illegally imports from {top}"


def test_desktop_security_path_traversal_and_origin_enforcement(tmp_path):
    """验证桌面端：路径穿越拦截、/api/* 返回 404 JSON、非授权 Origin 返回 403 且无通配 CORS。"""
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html><body>OK</body></html>", encoding="utf-8")
    secret = tmp_path / "secret.txt"
    secret.write_text("TOP_SECRET", encoding="utf-8")

    desktop_app = create_app(
        mode="desktop",
        allowed_origins=["http://127.0.0.1:18888"],
        serve_dist=True,
        dist_dir=dist,
    )
    tc = TestClient(desktop_app)

    # 1. 健康检查带模式与版本号
    r_health = tc.get("/api/health")
    assert r_health.status_code == 200
    assert r_health.json()["mode"] == "desktop"
    assert r_health.json()["version"] == APP_VERSION

    # 2. URL 编码路径穿越必须 404 且不泄露文件内容
    for bad in ("/..%2fsecret.txt", "/..%5csecret.txt", "/missing.env", "/foo/../secret.txt"):
        r = tc.get(bad)
        assert r.status_code == 404, f"Expected 404 for {bad}, got {r.status_code}"
        assert "TOP_SECRET" not in r.text

    # 3. 不存在的 /api/* 必须返回 404 JSON，不回退 index.html
    r_api = tc.get("/api/nonexistent_endpoint")
    assert r_api.status_code == 404
    assert "application/json" in r_api.headers.get("content-type", "")
    assert "<html>" not in r_api.text

    # 4. 非白名单 Origin 必须被 403 拒绝，且响应头不得有 * 通配符
    r_evil = tc.get("/api/health", headers={"Origin": "https://evil.example"})
    assert r_evil.status_code == 403
    assert r_evil.headers.get("access-control-allow-origin") != "*"

    # 5. 白名单 Origin 放行
    r_ok = tc.get("/api/health", headers={"Origin": "http://127.0.0.1:18888"})
    assert r_ok.status_code == 200
    assert r_ok.headers.get("access-control-allow-origin") == "http://127.0.0.1:18888"


def test_us_provider_chain_has_yfinance_primary_and_eastmoney_us_fallback():
    """US 市场优先 yfinance，遇到 429 限流时由支持东方财富美股三表的 AkshareProvider 兜底。"""
    providers = build_providers("US")
    names = [p.name for p in providers]
    assert names == ["yfinance", "akshare"]


def test_us_eastmoney_fallback_frames_to_raw_and_mapper():
    """离线验证东方财富美股三表解析与 US 映射器零膨胀、正 CapEx 与平账核验。"""
    inc_df = pd.DataFrame({
        "REPORT_DATE": ["2025-09-27", "2026-09-26"] * 8,
        "ITEM_NAME": (
            ["营业收入", "营业收入", "主营收入", "主营收入", "营业成本", "营业成本",
             "毛利", "毛利", "营业利润", "营业利润", "归属于普通股股东净利润", "归属于普通股股东净利润",
             "摊薄每股收益-普通股", "摊薄每股收益-普通股", "摊薄加权平均股数-普通股", "摊薄加权平均股数-普通股"]
        ),
        "AMOUNT": [
            416000e6, 478834e6, 416000e6, 478834e6, 215000e6, 245232e6,
            201000e6, 233602e6, 134000e6, 158063e6, 112000e6, 132175e6,
            7.50, 8.98, 14900e6, 14720.31e6,
        ],
    })
    bal_df = pd.DataFrame({
        "REPORT_DATE": ["2026-09-26"] * 7,
        "ITEM_NAME": ["现金及现金等价物", "有价证券投资(流动)", "短期债务", "长期负债", "总资产", "总负债", "股东权益合计"],
        "AMOUNT": [36305e6, 20417e6, 9906e6, 68208e6, 404548e6, 292455e6, 112093e6],
    })
    cf_df = pd.DataFrame({
        "REPORT_DATE": ["2026-09-26"] * 3,
        "ITEM_NAME": ["折旧及摊销", "购买固定资产", "经营活动产生的现金流量净额"],
        "AMOUNT": [13423e6, -9041e6, 145097e6],
    })
    raw = us_em_frames_to_raw("AAPL", inc_df, bal_df, cf_df, price=342.56, currency="美元")
    assert raw.currency == "USD" and raw.quote_currency == "USD"
    std = load_mapper("US").standardize(raw)
    assert std.latest("revenue") == pytest.approx(478834.0, rel=1e-4)  # 营业收入与主营收入不叠加
    assert std.latest("capex") == pytest.approx(9041.0, rel=1e-4)  # 负现金流出转为正值
    assert std.balance["cash"] == pytest.approx(56722.0, rel=1e-4)
    assert std.balance["debt"] == pytest.approx(78114.0, rel=1e-4)
    assert std.balance["shares_diluted"] == pytest.approx(14720.31, rel=1e-4)
    audit = run_financial_audit(std, "Apple", {"wacc_inputs": load_wacc_config("US")})
    bs = next(c for c in audit["audit_checks"] if c["item"] == "资产负债表恒等式")
    assert bs["status"] == "PASSED"


# =========================================================================
# 2. US GAAP 无重复膨胀 & 10+ 跨市场多公司离线基准（T1-2 / T3-2）
# =========================================================================


def test_us_mapper_no_double_counting_on_overlapping_yfinance_rows():
    """真实 yfinance 美股财报同时含多个同义行时，first_match 策略必须精准取主项、零 2×–3× 膨胀。"""
    raw = RawFinancials(
        ticker="AAPL",
        market="US",
        currency="USD",
        quote_currency="USD",
        unit_scale=1e-6,
        period_labels=["2023-09-30", "2024-09-30"],
        income={
            "Total Revenue": [383285e6, 391035e6],
            "Operating Revenue": [383285e6, 391035e6],
            "Cost Of Revenue": [214137e6, 210352e6],
            "Reconciled Cost Of Revenue": [214137e6, 210352e6],
            "Gross Profit": [169148e6, 180683e6],
            "Operating Income": [114301e6, 123216e6],
            "EBIT": [114301e6, 123216e6],
            "Net Income": [96995e6, 93736e6],
            "Net Income Common Stockholders": [96995e6, 93736e6],
            "Diluted EPS": [6.13, 6.08],
            "Depreciation And Amortization": [11519e6, 11445e6],
            "Reconciled Depreciation": [11519e6, 11445e6],
            "Capital Expenditure": [-10959e6, -9447e6],
            "Tax Provision": [16741e6, 29749e6],
            "Pretax Income": [113736e6, 123485e6],
            "Research And Development": [29915e6, 31370e6],
            "Selling General And Administration": [24932e6, 26097e6],
        },
        balance={
            "Cash Cash Equivalents And Short Term Investments": [61555e6, 65171e6][-1],
            "Cash And Cash Equivalents": 29943e6,
            "Other Short Term Investments": 35228e6,
            "Total Debt": 106629e6,
            "Long Term Debt": 85750e6,
            "Current Debt": 20879e6,
            "Total Assets": 364980e6,
            "Total Liabilities Net Minority Interest": 308030e6,
            "Stockholders Equity": 56950e6,
            "Ordinary Shares Number": 15116.786e6,
            "Minority Interest": 0.0,
        },
        price=228.0,
        source="yfinance",
    )
    std = load_mapper("US").standardize(raw)
    assert std.latest("revenue") == pytest.approx(391035.0, rel=1e-4)
    assert std.latest("cogs") == pytest.approx(210352.0, rel=1e-4)
    assert std.latest("ebit") == pytest.approx(123216.0, rel=1e-4)
    assert std.latest("net_income") == pytest.approx(93736.0, rel=1e-4)
    assert std.latest("da") == pytest.approx(11445.0, rel=1e-4)
    assert std.latest("capex") == pytest.approx(9447.0, rel=1e-4)  # abs_value=True
    assert std.balance["cash"] == pytest.approx(65171.0, rel=1e-4)  # 不重复加 Cash + ST Inv
    assert std.balance["debt"] == pytest.approx(106629.0, rel=1e-4)  # 不重复加 Total + LT + Current
    assert std.balance["shares_diluted"] == pytest.approx(15116.786, rel=1e-4)


@pytest.mark.parametrize(
    "case",
    [
        # 1. HK CNY 财报 (泡泡玛特)
        {"ticker": "09992", "market": "HK", "currency": "CNY", "quote_currency": "HKD", "price": 143.0, "fx": 0.92, "adr": 1.0, "rev": 37120.0, "cogs": 10355.0, "ebit": 16533.0, "ni": 13594.0, "da": 1800.0, "capex": 1200.0, "cash": 17500.0, "debt": 2500.0, "assets": 45000.0, "liab": 15000.0, "equity": 30000.0, "shares": 1343.0},
        # 2. HK CNY 财报 (腾讯)
        {"ticker": "00700", "market": "HK", "currency": "CNY", "quote_currency": "HKD", "price": 420.0, "fx": 0.92, "adr": 1.0, "rev": 660257.0, "cogs": 310000.0, "ebit": 208000.0, "ni": 194000.0, "da": 42000.0, "capex": 55000.0, "cash": 150000.0, "debt": 120000.0, "assets": 1780000.0, "liab": 780000.0, "equity": 1000000.0, "shares": 9300.0},
        # 3. HK USD 财报 (友邦保险风格跨币种 HKD->USD)
        {"ticker": "01299", "market": "HK", "currency": "USD", "quote_currency": "HKD", "price": 62.0, "fx": 0.128, "adr": 1.0, "rev": 19000.0, "cogs": 11000.0, "ebit": 6800.0, "ni": 5400.0, "da": 400.0, "capex": 300.0, "cash": 9000.0, "debt": 11000.0, "assets": 280000.0, "liab": 235000.0, "equity": 45000.0, "shares": 11000.0},
        # 4. HK CNY 财报 (小米)
        {"ticker": "01810", "market": "HK", "currency": "CNY", "quote_currency": "HKD", "price": 35.0, "fx": 0.92, "adr": 1.0, "rev": 365900.0, "cogs": 289000.0, "ebit": 24500.0, "ni": 23600.0, "da": 6500.0, "capex": 8000.0, "cash": 95000.0, "debt": 30000.0, "assets": 380000.0, "liab": 195000.0, "equity": 185000.0, "shares": 25000.0},
        # 5. US USD 财报 (Apple)
        {"ticker": "AAPL", "market": "US", "currency": "USD", "quote_currency": "USD", "price": 228.0, "fx": 1.0, "adr": 1.0, "rev": 391035.0, "cogs": 210352.0, "ebit": 123216.0, "ni": 93736.0, "da": 11445.0, "capex": 9447.0, "cash": 65171.0, "debt": 106629.0, "assets": 364980.0, "liab": 308030.0, "equity": 56950.0, "shares": 15117.0},
        # 6. US USD 财报 (Microsoft)
        {"ticker": "MSFT", "market": "US", "currency": "USD", "quote_currency": "USD", "price": 420.0, "fx": 1.0, "adr": 1.0, "rev": 245122.0, "cogs": 74114.0, "ebit": 109433.0, "ni": 88136.0, "da": 22287.0, "capex": 44477.0, "cash": 75543.0, "debt": 67127.0, "assets": 512163.0, "liab": 243686.0, "equity": 268477.0, "shares": 7469.0},
        # 7. US USD 财报 (NVIDIA 高增速)
        {"ticker": "NVDA", "market": "US", "currency": "USD", "quote_currency": "USD", "price": 135.0, "fx": 1.0, "adr": 1.0, "rev": 130497.0, "cogs": 32639.0, "ebit": 81453.0, "ni": 72880.0, "da": 1864.0, "capex": 3236.0, "cash": 43210.0, "debt": 10270.0, "assets": 111601.0, "liab": 32274.0, "equity": 79327.0, "shares": 24500.0},
        # 8. US ADR CNY 财报 (阿里巴巴 USD->CNY + ADR 1:8)
        {"ticker": "BABA", "market": "US", "currency": "CNY", "quote_currency": "USD", "price": 100.0, "fx": 7.25, "adr": 8.0, "rev": 941168.0, "cogs": 586000.0, "ebit": 113350.0, "ni": 79741.0, "da": 42000.0, "capex": 32000.0, "cash": 400000.0, "debt": 170000.0, "assets": 1764829.0, "liab": 670000.0, "equity": 1094829.0, "shares": 19000.0},
        # 9. CN CNY 财报 (贵州茅台)
        {"ticker": "600519", "market": "CN", "currency": "CNY", "quote_currency": "CNY", "price": 1520.0, "fx": 1.0, "adr": 1.0, "rev": 174144.0, "cogs": 14000.0, "ebit": 119000.0, "ni": 86228.0, "da": 2000.0, "capex": 4500.0, "cash": 170000.0, "debt": 500.0, "assets": 298900.0, "liab": 56000.0, "equity": 242900.0, "shares": 1256.0},
        # 10. CN CNY 财报 (宁德时代)
        {"ticker": "300750", "market": "CN", "currency": "CNY", "quote_currency": "CNY", "price": 260.0, "fx": 1.0, "adr": 1.0, "rev": 362013.0, "cogs": 273500.0, "ebit": 58000.0, "ni": 50745.0, "da": 24000.0, "capex": 31000.0, "cash": 303500.0, "debt": 125000.0, "assets": 786658.0, "liab": 513000.0, "equity": 273658.0, "shares": 4403.0},
        # 11. CN 北交所 920 新代码
        {"ticker": "920001", "market": "CN", "currency": "CNY", "quote_currency": "CNY", "price": 18.5, "fx": 1.0, "adr": 1.0, "rev": 1200.0, "cogs": 780.0, "ebit": 180.0, "ni": 145.0, "da": 45.0, "capex": 60.0, "cash": 400.0, "debt": 120.0, "assets": 1800.0, "liab": 600.0, "equity": 1200.0, "shares": 150.0},
        # 12. 亏损高成长公司（验证 PE 降级但 DCF / EV/Sales 仍可用）
        {"ticker": "LOSS", "market": "US", "currency": "USD", "quote_currency": "USD", "price": 12.0, "fx": 1.0, "adr": 1.0, "rev": 1500.0, "cogs": 600.0, "ebit": -120.0, "ni": -180.0, "da": 50.0, "capex": 80.0, "cash": 900.0, "debt": 200.0, "assets": 2200.0, "liab": 700.0, "equity": 1500.0, "shares": 250.0},
    ],
)
def test_multi_market_12_company_offline_benchmark(case):
    """T3-2 离线 12 家跨市场公司端到端基准：映射精度 <1%、汇率/ADR 换算、真实核验、完整估值无崩溃。"""
    market = case["market"]
    if market == "HK":
        income_raw = {
            "营业额": [case["rev"] * 0.85, case["rev"]],
            "销售成本": [case["cogs"] * 0.85, case["cogs"]],
            "毛利": [(case["rev"] - case["cogs"]) * 0.85, case["rev"] - case["cogs"]],
            "经营溢利": [case["ebit"] * 0.85, case["ebit"]],
            "股东应占溢利": [case["ni"] * 0.85, case["ni"]],
            "折旧及摊销": [case["da"] * 0.9, case["da"]],
            "购建固定资产支付的现金": [case["capex"] * 0.9, case["capex"]],
        }
        bal_raw = {
            "现金及现金等价物": case["cash"],
            "借款": case["debt"],
            "总资产": case["assets"],
            "总负债": case["liab"],
            "总权益": case["equity"],
            "已发行股本": case["shares"],
        }
    elif market == "US":
        income_raw = {
            "Total Revenue": [case["rev"] * 0.85, case["rev"]],
            "Cost Of Revenue": [case["cogs"] * 0.85, case["cogs"]],
            "Gross Profit": [(case["rev"] - case["cogs"]) * 0.85, case["rev"] - case["cogs"]],
            "Operating Income": [case["ebit"] * 0.85, case["ebit"]],
            "Net Income": [case["ni"] * 0.85, case["ni"]],
            "Depreciation And Amortization": [case["da"] * 0.9, case["da"]],
            "Capital Expenditure": [-case["capex"] * 0.9, -case["capex"]],
        }
        bal_raw = {
            "Cash Cash Equivalents And Short Term Investments": case["cash"],
            "Total Debt": case["debt"],
            "Total Assets": case["assets"],
            "Total Liabilities Net Minority Interest": case["liab"],
            "Stockholders Equity": case["equity"],
            "Ordinary Shares Number": case["shares"],
        }
    else:
        income_raw = {
            "营业收入": [case["rev"] * 0.85, case["rev"]],
            "营业成本": [case["cogs"] * 0.85, case["cogs"]],
            "营业利润": [case["ebit"] * 0.85, case["ebit"]],
            "归属于母公司所有者的净利润": [case["ni"] * 0.85, case["ni"]],
            "固定资产折旧、油气资产折耗、生产性生物资产折旧": [case["da"] * 0.9, case["da"]],
            "购建固定资产、无形资产和其他长期资产支付的现金": [case["capex"] * 0.9, case["capex"]],
        }
        bal_raw = {
            "货币资金": case["cash"],
            "短期借款": case["debt"] * 0.4,
            "长期借款": case["debt"] * 0.6,
            "资产总计": case["assets"],
            "负债合计": case["liab"],
            "所有者权益(或股东权益)合计": case["equity"],
            "实收资本(或股本)": case["shares"],
        }

    manual_data = {
        "market": market,
        "currency": case["currency"],
        "quote_currency": case["quote_currency"],
        "adr_ratio": case["adr"],
        "unit_scale": 1.0,
        "period_labels": ["2024", "2025"],
        "income": income_raw,
        "balance": bal_raw,
        "price": case["price"],
    }
    std = analyze(case["ticker"], market, manual_data=manual_data, skip_resolve=True)
    # 1. 核心科目映射误差 < 1%
    assert std.latest("revenue") == pytest.approx(case["rev"], rel=0.01)
    assert std.latest("ebit") == pytest.approx(case["ebit"], rel=0.01)
    assert std.latest("net_income") == pytest.approx(case["ni"], rel=0.01)
    assert std.balance["cash"] == pytest.approx(case["cash"], rel=0.01)
    assert std.balance["debt"] == pytest.approx(case["debt"], rel=0.01)

    # 2. 跨币种 & ADR 统一换算验证
    expected_price = case["price"] * case["fx"] / case["adr"]
    adj_price, fx_applied, fx_rate = apply_fx_bridge(
        std.price, std.currency, std.quote_currency, fx_rate=case["fx"], adr_ratio=case["adr"]
    )
    assert adj_price == pytest.approx(expected_price, rel=1e-4)
    if case["currency"] != case["quote_currency"]:
        assert fx_applied is True

    # 3. 引擎输入构建严格零外网 + 估值可正常执行
    inp = build_engine_inputs(std, fx_rate=case["fx"], adr_ratio=case["adr"])
    assert inp["price"] == pytest.approx(expected_price, rel=1e-4)
    audit = run_financial_audit(
        std, case["ticker"], {"wacc_inputs": inp["default_wacc_inputs"]},
        adjusted_price=adj_price, fx_rate=fx_rate, fx_applied=fx_applied,
    )
    bs_check = next(c for c in audit["audit_checks"] if c["item"] == "资产负债表恒等式")
    assert bs_check["status"] == "PASSED"

    # 亏损公司：确保 PE 和 EV/EBITDA 正确降级，其余不崩溃
    if case["ni"] < 0:
        from dataclasses import asdict
        from app.data.pipeline import build_forecast_assumptions
        fa = build_forecast_assumptions(std, inputs=inp)
        recalc_req = {
            "wacc_inputs": {**inp["default_wacc_inputs"], "beta": 1.0, "kd": 0.04, "weight_equity": 0.9},
            "forecast_assumptions": asdict(fa),
            "dcf_params": {
                "g": 0.025, "exit_multiple": 12.0,
                "cash": inp["cash"], "debt": inp["debt"],
                "minority_interest": inp["minority_interest"], "shares": inp["shares"],
            },
            "comps": {
                "peers": [
                    {"name": "P1", "ticker": "P1", "market_cap": 10000, "net_debt": -500, "net_income": 500, "ebitda": 900, "ebit": 700, "revenue": 3000},
                    {"name": "P2", "ticker": "P2", "market_cap": 12000, "net_debt": -500, "net_income": 600, "ebitda": 1050, "ebit": 850, "revenue": 3500},
                ],
                "target": asdict(inp["target"]),
                "shares": inp["shares"],
            },
            "summary": {
                "models": [
                    {"key": "dcf_gordon", "label": "DCF 永续", "weight": 0.25},
                    {"key": "dcf_exit", "label": "DCF Exit", "weight": 0.25},
                    {"key": "comps_pe", "label": "Comps P/E", "weight": 0.25},
                    {"key": "comps_ev_ebitda", "label": "Comps EV/EBITDA", "weight": 0.25},
                ],
                "current_price": inp["price"],
                "target_net_income": inp["target"].net_income,
                "target_ebitda": inp["target"].ebitda,
                "allow_empty": True,
            },
        }
        res = run_full_valuation(recalc_req)
        used = res["summary"]["used_models"]
        assert "comps_pe" not in used
        assert "comps_ev_ebitda" not in used
        assert "dcf_gordon" not in used
        assert res["summary"]["unavailable_all"] is True
        # 同时验证 EV/Sales 倍数对亏损高成长公司仍输出正隐含价
        assert res["comps"]["methods"]["ev_sales"]["implied_price"] > 0


def test_date_keyed_three_statement_alignment():
    """利润表 4 期、现金流量表仅 2 期时，必须按日期键精准对齐，严禁按数组下标错位。"""
    inc_cols = [pd.Timestamp(f"{y}-12-31") for y in (2025, 2024, 2023, 2022)]
    cf_cols = [pd.Timestamp(f"{y}-12-31") for y in (2025, 2024)]
    inc_df = pd.DataFrame([[400.0, 300.0, 200.0, 100.0]], index=["Total Revenue"], columns=inc_cols)
    bal_df = pd.DataFrame([[50.0, 40.0]], index=["Cash And Cash Equivalents"], columns=cf_cols)
    cf_df = pd.DataFrame([[25.0, 20.0]], index=["Depreciation And Amortization"], columns=cf_cols)

    raw = yf_frames_to_raw("TEST", inc_df, bal_df, cf_df, price=10.0, currency="USD")
    assert [p[:4] for p in raw.period_labels] == ["2022", "2023", "2024", "2025"]
    # 2022/2023 缺失现金流 -> None；2024->20.0，2025->25.0（绝不能错位到 2022/2023）
    assert raw.income["Depreciation And Amortization"] == [None, None, 20.0, 25.0]

    # HK AkShare 同样按日期对齐
    hk_inc = pd.DataFrame({
        "REPORT_DATE": ["2023-12-31", "2024-12-31", "2025-12-31"],
        "STD_ITEM_NAME": ["营业额", "营业额", "营业额"],
        "AMOUNT": [100e6, 200e6, 300e6],
    })
    hk_bal = pd.DataFrame({
        "REPORT_DATE": ["2025-12-31"],
        "STD_ITEM_NAME": ["现金及现金等价物"],
        "AMOUNT": [50e6],
    })
    hk_cf = pd.DataFrame({
        "REPORT_DATE": ["2025-12-31"],
        "STD_ITEM_NAME": ["折旧及摊销"],
        "AMOUNT": [15e6],
    })
    hk_raw = hk_frames_to_raw("09992", hk_inc, hk_bal, hk_cf)
    assert hk_raw.income["折旧及摊销"] == [None, None, 15e6]


def test_cn_mapper_uses_cashflow_da_not_balance_accumulated_depreciation():
    """A 股 CN 映射必须采用现金流量表当期折旧摊销，不得使用资产负债表『累计折旧』。"""
    inc_df = pd.DataFrame({
        "报告日": ["20251231"],
        "营业收入": [1000e6],
        "营业成本": [600e6],
        "营业利润": [200e6],
        "财务费用": [20e6],
        "归属于母公司所有者的净利润": [150e6],
    })
    bal_df = pd.DataFrame({
        "报告日": ["20251231"],
        "货币资金": [300e6],
        "累计折旧": [9999e6],  # 巨额累计折旧，绝不能混入当期 D&A
        "实收资本(或股本)": [100e6],
    })
    cf_df = pd.DataFrame({
        "报告日": ["20251231"],
        "固定资产折旧、油气资产折耗、生产性生物资产折旧": [40e6],
        "无形资产摊销": [10e6],
        "购建固定资产、无形资产和其他长期资产支付的现金": [50e6],
    })
    raw = cn_sina_to_raw("600519", inc_df, bal_df, cf_df, price=50.0)
    std = load_mapper("CN").standardize(raw)
    assert std.latest("da") == pytest.approx(50.0, rel=1e-4)  # 40 + 10 = 50M，绝非 9999M
    # 营业利润 + 财务费用 还原经营性 EBIT
    assert std.latest("ebit") == pytest.approx(220.0, rel=1e-4)


# =========================================================================
# 3. Bottom-up EBIT 敏感性与边界安全（T1-3 / T1-4）
# =========================================================================


def test_bottom_up_ebit_all_drivers_affect_dcf():
    """核心修复 T1-3：autoforecast 生成的假设中，修改任一驱动参数均必须实时传导至 DCF 估值。"""
    fa = generate_forecast_assumptions(
        history_revenue=[10000.0, 12000.0, 15000.0],
        history_gross_margin=[0.55, 0.57, 0.60],
        history_selling_ratio=[0.18, 0.17, 0.16],
        history_admin_ratio=[0.08, 0.08, 0.07],
        history_rd_ratio=[0.05, 0.05, 0.05],
        history_ebit_margin=[0.20, 0.22, 0.25],  # 含研发在内的其他净费用 = 0.60 - 0.16 - 0.07 - 0.25 = 0.12
        history_da_ratio=[0.04, 0.04, 0.04],
        history_capex_ratio=[0.05, 0.05, 0.05],
        tax_rate=0.20,
    )
    # 必须走 bottom-up 模式（ebit_margin 为 None，差额计入 other_opex_ratio）
    assert fa.ebit_margin is None
    assert fa.other_opex_ratio is not None
    assert fa.other_opex_ratio[0] == pytest.approx(0.60 - 0.16 - 0.07 - 0.25, abs=1e-4)

    base_res = run_forecast(fa)
    assert base_res.ebit_driver == "bottom_up"
    base_ufcf_sum = sum(base_res.ufcf)

    def _ufcf_with(**overrides):
        d = {
            "base_revenue": fa.base_revenue,
            "growth": list(fa.growth),
            "gross_margin": list(fa.gross_margin),
            "selling_ratio": list(fa.selling_ratio),
            "admin_ratio": list(fa.admin_ratio),
            "other_opex_ratio": list(fa.other_opex_ratio),
            "tax_rate": fa.tax_rate,
            "da_pct": list(fa.da_pct),
            "capex_pct": list(fa.capex_pct),
            "nwc_pct_of_rev_delta": fa.nwc_pct_of_rev_delta,
        }
        d.update(overrides)
        return sum(run_forecast(ForecastAssumptions(**d)).ufcf)

    assert _ufcf_with(gross_margin=[g + 0.05 for g in fa.gross_margin]) > base_ufcf_sum
    assert _ufcf_with(selling_ratio=[s + 0.03 for s in fa.selling_ratio]) < base_ufcf_sum
    assert _ufcf_with(admin_ratio=[a + 0.02 for a in fa.admin_ratio]) < base_ufcf_sum
    assert _ufcf_with(da_pct=[d + 0.02 for d in fa.da_pct]) > base_ufcf_sum
    assert _ufcf_with(capex_pct=[c + 0.02 for c in fa.capex_pct]) < base_ufcf_sum
    assert _ufcf_with(tax_rate=0.10) > base_ufcf_sum
    assert _ufcf_with(nwc_pct_of_rev_delta=0.15) < base_ufcf_sum


def test_boundary_conditions_zero_tax_negative_rev_cagr_and_sensitivity_nulls():
    """边界安全：0% 税率合法、0/负营收 CAGR 不除零崩溃、w<=g 敏感性单元返回 None、缺失股价返回 Unrated。"""
    # 1. tax_rate == 0.0 合法（免税区/累计亏损抵税）
    fa_zero_tax = ForecastAssumptions(
        base_revenue=1000.0,
        growth=[0.1] * 5,
        gross_margin=[0.5] * 5,
        selling_ratio=[0.1] * 5,
        admin_ratio=[0.05] * 5,
        da_pct=[0.04] * 5,
        capex_pct=[0.05] * 5,
        tax_rate=0.0,
    )
    res_zero = run_forecast(fa_zero_tax)
    assert all(n == pytest.approx(e) for n, e in zip(res_zero.nopat, res_zero.ebit))

    # 2. 0 / 负营收与单期营收均不抛异常
    fa_edge = generate_forecast_assumptions(history_revenue=[0.0, 500.0], history_gross_margin=[0.4])
    assert len(fa_edge.growth) == 5
    fa_single = generate_forecast_assumptions(history_revenue=[1000.0], history_gross_margin=[0.5], sector="Technology")
    assert fa_single.growth[0] > 0

    # 3. dcf_sensitivity 在 w <= g 单元格返回 None 而不整表崩溃
    sens = dcf_sensitivity(
        ufcf=[100.0, 110.0, 120.0, 130.0, 140.0],
        wacc_list=[0.04, 0.08, 0.10],
        g_list=[0.02, 0.05],  # w=0.04 <= g=0.05 应为 None
        cash=200.0,
        debt=100.0,
        shares=100.0,
    )
    assert sens[0][1] is None
    assert sens[1][1] is not None and sens[1][1] > 0

    # 4. 负 DCF 估值与缺失股本自动降级；缺失当前股价时 upside=None 且返回 Unrated
    models = [
        ModelOutput("dcf_gordon", "DCF 永续", -15.0, -20.0, -10.0, 0.30),
        ModelOutput("dcf_exit", "DCF Exit", 50.0, 40.0, 60.0, 0.30),
        ModelOutput("comps_pe", "P/E", 55.0, 45.0, 65.0, 0.40),
    ]
    degraded = apply_degradation(models, net_income=100.0, ebitda=200.0, shares=100.0, base_revenue=1000.0)
    assert not next(m for m in degraded if m.key == "dcf_gordon").available
    summary_unrated = summarize(degraded, current_price=None)
    assert summary_unrated.upside is None
    assert summary_unrated.rating == UNRATED_LABEL
    assert summary_unrated.used_models == ["dcf_exit", "comps_pe"]
    # 校验归一化权重 effective_weight
    used_eff = [m.effective_weight for m in degraded if m.key in summary_unrated.used_models]
    assert sum(used_eff) == pytest.approx(1.0, abs=1e-4)

    # 缺失股本时所有模型降级
    no_shares = apply_degradation(models, shares=0.0)
    assert all(not m.available for m in no_shares)


def test_wacc_ssot_and_country_risk_premium():
    """验证 WACC 参数单一事实来源（wacc_params.yaml）及国家风险溢价计入 Ke。"""
    hk_cfg = load_wacc_config("HK")
    assert hk_cfg["country_risk_premium"] > 0
    w_no_crp = compute_wacc(WACCInputs(rf=0.04, beta=1.0, erp=0.05, kd=0.04, tax_rate=0.165, weight_equity=0.9))
    w_crp = compute_wacc(
        WACCInputs(rf=0.04, beta=1.0, erp=0.05, country_risk_premium=0.01, kd=0.04, tax_rate=0.165, weight_equity=0.9)
    )
    assert w_crp.cost_of_equity == pytest.approx(w_no_crp.cost_of_equity + 0.01, abs=1e-9)


# =========================================================================
# 4. 少数股东权益全模型穿透（T2-2）
# =========================================================================


def test_minority_interest_penetrates_dcf_comps_and_sotp():
    """少数股东权益必须从 EV -> Equity 桥准确扣除，同时覆盖 DCF、Comps EV 和 SOTP。"""
    eq_no_mi, p_no_mi = ev_to_equity(ev=1000.0, cash=200.0, debt=100.0, minority_interest=0.0, shares=100.0)
    eq_mi, p_mi = ev_to_equity(ev=1000.0, cash=200.0, debt=100.0, minority_interest=150.0, shares=100.0)
    assert eq_no_mi - eq_mi == pytest.approx(150.0)
    assert p_no_mi - p_mi == pytest.approx(1.5)

    # Comps EV/EBITDA
    peers = [
        Peer("P1", "P1", market_cap=1000, net_debt=0, revenue=500, ebitda=100, ebit=80, net_income=100),
        Peer("P2", "P2", market_cap=1200, net_debt=0, revenue=500, ebitda=100, ebit=80, net_income=100),
    ]
    c0 = comps_valuation(peers, TargetFinancials(revenue=500, ebitda=100, ebit=80, net_income=100, net_debt=-100, minority_interest=0.0), shares=100.0)
    c1 = comps_valuation(peers, TargetFinancials(revenue=500, ebitda=100, ebit=80, net_income=100, net_debt=-100, minority_interest=150.0), shares=100.0)
    assert c0.methods["ev_ebitda"].implied_price - c1.methods["ev_ebitda"].implied_price == pytest.approx(1.5, rel=1e-4)

    # SOTP（含 3+ 分部广义二维敏感性）
    segs = [
        Segment("核心", ebit=100.0, bear_mult=8.0, base_mult=10.0, bull_mult=12.0),
        Segment("云服务", ebit=200.0, bear_mult=2.0, base_mult=3.0, bull_mult=4.0),
        Segment("其他", ebit=50.0, bear_mult=1.0, base_mult=1.5, bull_mult=2.0),
    ]
    s0 = sotp_valuation(segs, cash=200.0, debt=100.0, minority_interest=0.0, shares=100.0)
    s1 = sotp_valuation(segs, cash=200.0, debt=100.0, minority_interest=150.0, shares=100.0)
    assert s0.base.implied_price - s1.base.implied_price == pytest.approx(1.5, rel=1e-4)

    sens = sotp_sensitivity(
        core_ebit=100.0, exp_ebit=200.0,
        core_mults=[8.0, 10.0, 12.0], exp_mults=[2.0, 3.0, 4.0],
        cash=200.0, debt=100.0, minority_interest=150.0, shares=100.0,
        other_ev=75.0,
    )
    assert sens[1][1] == pytest.approx(s1.base.implied_price, rel=1e-4)


# =========================================================================
# 5. Comps 过滤、北交所 920 一致性、跨格式去重与名称清洗（T2-4 / T2-6）
# =========================================================================


def test_comps_filters_negative_and_zero_peers():
    """亏损同行返回 None 并被统计剔除，不扭曲中位数或产生负倍数。"""
    loss_peer = Peer("LossCo", "LOSS", market_cap=500, net_debt=-50, revenue=200, ebitda=-10, ebit=-20, net_income=-50)
    pm = peer_multiples([loss_peer])[0]
    assert pm.pe is None and pm.ev_ebitda is None and pm.ev_ebit is None
    assert pm.ev_sales == pytest.approx(2.25)

    assert filter_valid_multiples([-10.0, 0.0, float("nan"), 12.0, 15.0, 20.0]) == [12.0, 15.0, 20.0]


def test_bse_920_consistency_canonical_dedup_and_english_name_cleanup():
    """北交所 920 四模块路由一致、跨格式代码去重、英文名不被港股后缀规则误伤。"""
    # 1. 北交所 920 四模块路由一致
    ak_code, ak_sym = normalize_cn_ticker("920001")
    assert ak_sym == "bj920001" and ak_code == "920001"
    yf_sym, yf_mkt, yf_ccy = normalize_yf_ticker("920001", market="CN")
    assert yf_sym == "920001.BJ" and yf_mkt == "CN" and yf_ccy == "CNY"
    assert _normalize_ticker_for_yf("920001", market="CN") == "920001.BJ"
    cleaned_q, inferred_mkt = clean_query_string("BJ920001")
    assert cleaned_q == "920001" and inferred_mkt == "CN"

    # 2. 跨格式代码去重
    assert canonical_ticker_key("00700") == canonical_ticker_key("0700.HK") == "700"
    assert canonical_ticker_key("01810") == canonical_ticker_key("1810.HK") == "1810"
    assert canonical_ticker_key("AAPL") == canonical_ticker_key("aapl") == "AAPL"

    # 3. 英文公司名清洗不得误伤美股含 W/S/B 的单词
    assert clean_company_name("Tesla Motors", "US") == "Tesla Motors"
    assert clean_company_name("Amazon Web Services", "US") == "Amazon Web Services"
    assert clean_company_name("美团-W", "HK") == "美团"
    assert clean_company_name("阿里巴巴-SW", "HK") == "阿里巴巴"


def test_extract_wacc_from_info_no_network():
    """从预抓取 info 提取 Beta 与资本结构无需再触发额外网络请求。"""
    extracted = extract_wacc_from_info({"beta": 1.25, "marketCap": 800e9, "totalDebt": 200e9})
    assert extracted["beta"] == pytest.approx(1.25)
    assert extracted["weight_equity"] == pytest.approx(0.80)


# =========================================================================
# 6. 真实五维财报勾稽 + 联动降级 + 手工补录 overrides（T2-5 / T2-7）
# =========================================================================


def test_real_audit_failed_unverified_and_manual_override_recovery():
    """真实核验：平账 PASSED、严重不平 FAILED 并联动降级 DCF、缺项 UNVERIFIED、手工补录后恢复可用。"""
    # 1. 严重不平资产负债表 -> FAILED + failed_models 含 dcf
    bad_std = StandardFinancials(
        ticker="BAD", market="US", currency="USD", periods=["2025"],
        income={"revenue": [1000.0], "cogs": [400.0], "gross_profit": [600.0], "ebit": [200.0], "net_income": [150.0]},
        balance={"total_assets": 5000.0, "total_liabilities": 1000.0, "total_equity": 1000.0, "cash": 300.0, "debt": 200.0, "shares_diluted": 100.0},
        price=20.0, source="manual",
    )
    audit_bad = run_financial_audit(bad_std, "BadCo", build_engine_inputs(bad_std))
    assert audit_bad["status"] == "FAILED"
    assert "dcf_gordon" in audit_bad["failed_models"]

    # 2. 缺失总资产/总负债 -> UNVERIFIED（严禁伪装 PASSED）
    unver_std = StandardFinancials(
        ticker="UNV", market="US", currency="USD", periods=["2025"],
        income={"revenue": [1000.0], "ebit": [200.0], "net_income": [150.0]},
        balance={"cash": 300.0, "debt": 200.0, "shares_diluted": None},  # 同时缺失股本
        price=20.0, source="manual",
    )
    audit_unv = run_financial_audit(unver_std, "UnvCo", build_engine_inputs(unver_std))
    bs_item = next(c for c in audit_unv["audit_checks"] if c["item"] == "资产负债表恒等式")
    assert bs_item["status"] == "UNVERIFIED"

    # 3. 手工补录 overrides 后恢复股本与总资产并重新通过核验
    patched = apply_manual_overrides(
        unver_std,
        {"shares_diluted": 100.0, "total_assets": 2000.0, "total_liabilities": 800.0, "total_equity": 1200.0},
    )
    assert patched.balance["shares_diluted"] == pytest.approx(100.0)
    audit_fixed = run_financial_audit(patched, "UnvCo", build_engine_inputs(patched))
    bs_fixed = next(c for c in audit_fixed["audit_checks"] if c["item"] == "资产负债表恒等式")
    assert bs_fixed["status"] == "PASSED"


# =========================================================================
# 7. PDF 导出真实内容/跨平台回退、ZIP 去重与项目快照 roundtrip（T1-6 / T3-1）
# =========================================================================


def test_pdf_export_content_currency_and_linux_no_cjk_fallback(monkeypatch):
    """PDF 导出包含真实股本/现价/多币种/四法标签/真实核验状态，无中文字体环境零崩溃。"""
    basemart = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    params = {
        "wacc_inputs": basemart["wacc_inputs"],
        "forecast_assumptions": basemart["forecast_assumptions"],
        "dcf_params": {
            "g": basemart["dcf_inputs"]["g"],
            "exit_multiple": basemart["dcf_inputs"]["exit_multiple"],
            "ebitda_terminal": basemart["dcf_inputs"]["ebitda_terminal"],
            "cash": basemart["dcf_inputs"]["cash"],
            "debt": basemart["dcf_inputs"]["debt"],
            "minority_interest": basemart["dcf_inputs"]["minority_interest"],
            "shares": basemart["dcf_inputs"]["shares"],
        },
        "comps": {"peers": basemart["peers"], "target": basemart["target"], "shares": basemart["comps_shares"]},
        "sotp": {"segments": basemart["sotp_segments"], "cash": basemart["sotp_cash"], "debt": basemart["sotp_debt"], "shares": basemart["sotp_shares"]},
        "summary": {"models": basemart["summary_models"], "current_price": 228.50},
    }
    res = run_full_valuation(params)
    dv = {
        "status": "WARNING",
        "currency": "USD",
        "data_source": "Yahoo Finance",
        "summary_text": "Balance sheet unverified",
        "audit_checks": [{"item": "BS", "status": "UNVERIFIED", "title": "BS Check", "detail": "Missing Total Assets"}],
    }
    proj = {"name": "Apple Inc", "ticker": "AAPL", "market": "US", "currency": "USD", "updated_at": "2026-11-22"}

    # 1. 默认环境生成有效 PDF
    raw_pdf = pdf_export.generate_pdf(proj, params, res, data_verification=dv)
    assert raw_pdf.startswith(b"%PDF-")
    assert len(raw_pdf) > 2000

    # 2. 模拟精简 Linux 容器（无任何 CJK 字体）：不崩溃且能验证真实内容（非硬编码 100% PASSED）
    monkeypatch.setattr(pdf_export, "_find_cjk_font", lambda: None)
    ascii_pdf = pdf_export.generate_pdf(proj, params, res, data_verification=dv)
    assert ascii_pdf.startswith(b"%PDF-")
    text = _decompress_pdf_streams(ascii_pdf)
    assert "USD" in text
    assert "228.50" in text
    assert "1,343.00" in text  # 真实股本正确读取（不再是 —）
    assert "EV/EBIT" in text and "EV/Sales" in text  # 四法标签完整
    assert "WARNING" in text and "UNVERIFIED" in text
    assert "100%" not in text  # 绝不伪造 100% 通过


def test_project_snapshot_roundtrip_and_zip_deduplication(tmp_path, monkeypatch):
    """项目保存+快照读取完整还原，且批量 ZIP 导出相同 ticker 不互相覆盖。"""
    db_path = tmp_path / "test_projects.db"
    monkeypatch.setattr(store, "DEFAULT_DB_PATH", db_path)
    store.init_db(db_path)

    app_inst = create_app(mode="web", serve_dist=False)
    tc = TestClient(app_inst)

    basemart = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    assumptions = {
        "wacc_inputs": basemart["wacc_inputs"],
        "forecast_assumptions": basemart["forecast_assumptions"],
        "dcf_params": {
            "g": basemart["dcf_inputs"]["g"],
            "exit_multiple": basemart["dcf_inputs"]["exit_multiple"],
            "ebitda_terminal": basemart["dcf_inputs"]["ebitda_terminal"],
            "cash": basemart["dcf_inputs"]["cash"],
            "debt": basemart["dcf_inputs"]["debt"],
            "minority_interest": basemart["dcf_inputs"]["minority_interest"],
            "shares": basemart["dcf_inputs"]["shares"],
        },
        "summary": {"models": basemart["summary_models"], "current_price": 143.0},
    }
    snapshot = {"ticker": "09992", "market": "HK", "currency": "CNY", "periods": ["2024", "2025"]}

    r1 = tc.post("/api/projects", json={"name": "方案A", "ticker": "09992", "market": "HK", "payload": assumptions, "snapshot": snapshot})
    r2 = tc.post("/api/projects", json={"name": "方案B", "ticker": "09992", "market": "HK", "payload": assumptions, "snapshot": snapshot})
    assert r1.status_code == 200 and r2.status_code == 200
    pid1, pid2 = r1.json()["id"], r2.json()["id"]
    assert pid1 != pid2

    # 加载项目同时带回 snapshot
    loaded = tc.get(f"/api/projects/{pid1}").json()
    assert loaded["snapshot"] == snapshot

    # 批量 PDF ZIP 导出两个相同 ticker 的项目，文件名必须唯一无覆盖
    r_zip = tc.get("/api/projects/export-all/pdf")
    assert r_zip.status_code == 200
    with zipfile.ZipFile(io.BytesIO(r_zip.content)) as zf:
        names = zf.namelist()
        assert len(names) == 2
        assert len(set(names)) == 2


# =========================================================================
# 8. 性能与 NaN 清洗门禁
# =========================================================================


def test_recalculate_p95_latency_and_nan_sanitization():
    """/api/recalculate 连续 20 次请求 p95 延迟 < 50ms，且结果不含 NaN/Inf。"""
    app_inst = create_app(mode="web", serve_dist=False)
    tc = TestClient(app_inst)
    basemart = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    payload = {
        "wacc_inputs": basemart["wacc_inputs"],
        "forecast_assumptions": basemart["forecast_assumptions"],
        "dcf_params": {
            "g": basemart["dcf_inputs"]["g"],
            "exit_multiple": basemart["dcf_inputs"]["exit_multiple"],
            "ebitda_terminal": basemart["dcf_inputs"]["ebitda_terminal"],
            "cash": basemart["dcf_inputs"]["cash"],
            "debt": basemart["dcf_inputs"]["debt"],
            "minority_interest": basemart["dcf_inputs"]["minority_interest"],
            "shares": basemart["dcf_inputs"]["shares"],
        },
        "comps": {"peers": basemart["peers"], "target": basemart["target"], "shares": basemart["comps_shares"]},
        "sotp": {"segments": basemart["sotp_segments"], "cash": basemart["sotp_cash"], "debt": basemart["sotp_debt"], "shares": basemart["sotp_shares"]},
        "summary": {"models": basemart["summary_models"], "current_price": basemart["summary_current_price"]},
    }
    # 预热一次
    assert tc.post("/api/recalculate", json=payload).status_code == 200
    latencies_ms = []
    last_body = None
    for _ in range(20):
        t0 = time.perf_counter()
        r = tc.post("/api/recalculate", json=payload)
        latencies_ms.append((time.perf_counter() - t0) * 1000.0)
        assert r.status_code == 200
        last_body = r.json()

    p95 = sorted(latencies_ms)[int(len(latencies_ms) * 0.95)]
    assert p95 < 50.0, f"recalculate p95 too slow: {p95:.2f}ms"

    # 确保 JSON 序列化中绝无非法 NaN / Infinity
    def _assert_finite(obj):
        if isinstance(obj, float):
            assert math.isfinite(obj)
        elif isinstance(obj, dict):
            for v in obj.values():
                _assert_finite(v)
        elif isinstance(obj, list):
            for v in obj:
                _assert_finite(v)

    _assert_finite(last_body)
    # 2D SOTP 敏感性自动生成
    assert last_body["sotp"]["sensitivity"] is not None
    # SOTP / DCF 均含有效足球场区间
    assert len(last_body["summary"]["models"]) == 5
