"""动态市场数据采集与分层缓存服务：无风险利率、Beta、资本结构、汇率、动态可比公司、分析师预期。

设计原则：
1. 每个 ticker 的 yfinance info 在内存 + 磁盘按日缓存，单次 /analyze 仅请求 1 次。
2. 动态可比公司使用线程池并发抓取，修复去重逻辑，并按同币种换算市值与财报指标。
3. 统一处理汇率拉取与按日缓存，覆盖 HKD / CNY / USD 互转。
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import closing
import json
import logging
import math
from pathlib import Path
import sqlite3
import sys
import threading
import time
from typing import Optional

logger = logging.getLogger(__name__)

if getattr(sys, "frozen", False):
    _CACHE_DB_PATH = Path(sys.executable).resolve().parent / "data" / "market_cache.sqlite"
else:
    _CACHE_DB_PATH = Path(__file__).resolve().parents[3] / "data" / "market_cache.sqlite"

_mem_cache: dict = {}
_cache_lock = threading.Lock()
_disk_initialized = False

INFO_TTL = 4 * 3600      # 4 小时（同日复用，减少 Yahoo 限流）
RF_TTL = 6 * 3600        # 6 小时
FX_TTL = 12 * 3600       # 12 小时

# 静态兜底汇率（仅在无法联机获取当日汇率时回退，标注来源）
STATIC_FX_FALLBACK = {
    ("HKD", "CNY"): 0.92,
    ("CNY", "HKD"): 1.087,
    ("USD", "CNY"): 7.20,
    ("CNY", "USD"): 1.0 / 7.20,
    ("USD", "HKD"): 7.80,
    ("HKD", "USD"): 1.0 / 7.80,
    ("JPY", "USD"): 1.0 / 150.0,
    ("USD", "JPY"): 150.0,
    ("TWD", "USD"): 1.0 / 32.0,
    ("USD", "TWD"): 32.0,
    ("KRW", "USD"): 1.0 / 1380.0,
    ("USD", "KRW"): 1380.0,
    ("EUR", "USD"): 1.08,
    ("USD", "EUR"): 1.0 / 1.08,
}

# 常见中概美股 ADR 每 1 份 ADS 对应的普通股数（供市值与股本一致性校验）
KNOWN_ADR_RATIOS = {
    "BABA": 8.0,
    "PDD": 4.0,
    "JD": 2.0,
    "BIDU": 8.0,
    "NTES": 5.0,
    "LI": 2.0,
    "XPEV": 2.0,
    "NIO": 1.0,
    "TSM": 5.0,
    "SONY": 1.0,
}


def _init_disk_cache() -> None:
    global _disk_initialized
    if _disk_initialized:
        return
    try:
        _CACHE_DB_PATH.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(str(_CACHE_DB_PATH))) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS kv_cache (
                    key TEXT PRIMARY KEY,
                    ts REAL NOT NULL,
                    val TEXT NOT NULL
                )
            """)
            conn.commit()
        _disk_initialized = True
    except Exception as exc:
        logger.debug("disk cache init skipped: %s", exc)


def _cache_get(key: str, ttl: float):
    now = time.time()
    with _cache_lock:
        hit = _mem_cache.get(key)
        if hit and now - hit[0] < ttl:
            return hit[1]
    try:
        _init_disk_cache()
        if _disk_initialized:
            with closing(sqlite3.connect(str(_CACHE_DB_PATH))) as conn:
                row = conn.execute("SELECT ts, val FROM kv_cache WHERE key = ?", (key,)).fetchone()
            if row and now - row[0] < ttl:
                val = json.loads(row[1])
                with _cache_lock:
                    _mem_cache[key] = (row[0], val)
                return val
    except Exception as exc:
        logger.debug("disk cache read skipped for %s: %s", key, exc)
    return None


def _cache_set(key: str, val) -> None:
    now = time.time()
    with _cache_lock:
        _mem_cache[key] = (now, val)
        if len(_mem_cache) > 512:
            oldest = min(_mem_cache.items(), key=lambda x: x[1][0])[0]
            _mem_cache.pop(oldest, None)
    try:
        _init_disk_cache()
        if _disk_initialized:
            serialized = json.dumps(_sanitize_floats(val), ensure_ascii=False, default=str)
            with closing(sqlite3.connect(str(_CACHE_DB_PATH))) as conn:
                conn.execute(
                    "INSERT OR REPLACE INTO kv_cache (key, ts, val) VALUES (?, ?, ?)",
                    (key, now, serialized),
                )
                conn.commit()
    except Exception as exc:
        logger.debug("disk cache write skipped for %s: %s", key, exc)


def _sanitize_floats(obj):
    """递归将 dict/list 中的 NaN/Inf 替换为 None，确保 JSON 序列化合法。"""
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return obj
    if isinstance(obj, dict):
        return {k: _sanitize_floats(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_floats(v) for v in obj]
    return obj


def _normalize_ticker_for_yf(ticker: str, market: str = "") -> str:
    raw = str(ticker).strip()
    digits = "".join(filter(str.isdigit, raw))
    m = str(market).upper() if market else ""
    if m == "CN" or (len(digits) == 6 and not raw.upper().endswith((".SZ", ".SS", ".BJ", ".HK"))):
        if raw.upper().endswith((".SZ", ".SS", ".BJ")):
            return raw.upper()
        # 北交所 920/8/4 优先判断
        if digits.startswith(("920", "8", "4")):
            return f"{digits}.BJ"
        if digits.startswith(("6", "9", "688")):
            return f"{digits}.SS"
        return f"{digits}.SZ"
    if m == "HK" or (len(digits) == 5 and not raw.upper().endswith(".HK")):
        code = digits.zfill(4)[-4:] if digits else raw.split(".")[0]
        return f"{code}.HK"
    return raw.upper()


def canonical_ticker_key(ticker: str) -> str:
    """规范化代码用于可比公司自我去重（如 00700 / 0700.HK / 700 -> '700'）。"""
    base = str(ticker or "").strip().upper().split(".")[0]
    if base.isdigit():
        return base.lstrip("0") or "0"
    return base


def _safe_yf_info(ticker: str, market: str = "") -> dict:
    """安全获取 yfinance info 字典（带内存+磁盘按日缓存），失败返回空字典。"""
    normalized = _normalize_ticker_for_yf(ticker, market)
    cache_key = f"yf_info:{normalized}"
    cached = _cache_get(cache_key, INFO_TTL)
    if cached is not None:
        return cached
    try:
        import yfinance as yf

        t = yf.Ticker(normalized)
        info = t.info or {}
        if info:
            _cache_set(cache_key, info)
        return info
    except Exception as exc:
        logger.warning("yfinance info fetch failed for %s: %s", normalized, exc)
        return {}


def fetch_fx_rate(from_ccy: str, to_ccy: str) -> tuple[float, str]:
    """获取 from_ccy -> to_ccy 汇率，返回 (rate, source)。"""
    src = str(from_ccy or "").strip().upper()
    dst = str(to_ccy or "").strip().upper()
    if not src or not dst or src == dst:
        return 1.0, "identity"

    cache_key = f"fx:{src}_{dst}"
    cached = _cache_get(cache_key, FX_TTL)
    if cached is not None:
        return float(cached["rate"]), cached.get("source", "cache")

    pair_ticker = f"{src}{dst}=X"
    try:
        import yfinance as yf

        hist = yf.Ticker(pair_ticker).history(period="5d")
        if hist is not None and not hist.empty and "Close" in hist.columns:
            close = hist["Close"].dropna()
            if not close.empty and float(close.iloc[-1]) > 0:
                rate = round(float(close.iloc[-1]), 6)
                _cache_set(cache_key, {"rate": rate, "source": "dynamic_yf_fx"})
                return rate, "dynamic_yf_fx"
    except Exception as exc:
        logger.warning("fetch_fx_rate(%s->%s) failed: %s", src, dst, exc)

    if (src, dst) in STATIC_FX_FALLBACK:
        return STATIC_FX_FALLBACK[(src, dst)], "static_fallback"
    if (dst, src) in STATIC_FX_FALLBACK:
        return round(1.0 / STATIC_FX_FALLBACK[(dst, src)], 6), "static_fallback"
    return 1.0, "unknown_fallback"


def fetch_risk_free_rate(market: str = "US") -> tuple[float, str]:
    """获取无风险利率：CN 默认 2.1%；US/HK 取 10 年期美债 ^TNX（带缓存）。"""
    m = str(market).upper()
    if m == "CN":
        return 0.021, "cn_10y_benchmark"
    cache_key = f"rf:{m}"
    cached = _cache_get(cache_key, RF_TTL)
    if cached is not None:
        return float(cached["rf"]), cached.get("source", "cache")
    try:
        import yfinance as yf

        hist = yf.Ticker("^TNX").history(period="5d")
        if hist is not None and not hist.empty and "Close" in hist.columns:
            val = hist["Close"].dropna()
            if not val.empty:
                rf = round(float(val.iloc[-1]) / 100.0, 4)
                _cache_set(cache_key, {"rf": rf, "source": "dynamic_TNX"})
                return rf, "dynamic_TNX"
    except Exception as exc:
        logger.warning("fetch_risk_free_rate failed for %s: %s", m, exc)
    fallback = {"US": 0.042, "HK": 0.042, "CN": 0.021}.get(m, 0.042)
    return fallback, "static_fallback"


def extract_wacc_from_info(info: dict) -> dict:
    """从单次获取的 Ticker.info 字典提取 Beta 与资本结构（零额外网络请求）。"""
    out = {}
    beta = info.get("beta")
    if beta and isinstance(beta, (int, float)) and 0 < beta < 5:
        out["beta"] = round(float(beta), 3)
        out["beta_source"] = "dynamic_yfinance"
    else:
        out["beta"] = 1.0
        out["beta_source"] = "fallback"

    market_cap = info.get("marketCap") or 0
    total_debt = info.get("totalDebt") or 0
    quote_ccy = info.get("currency") or ""
    fin_ccy = info.get("financialCurrency") or quote_ccy
    # 市值与债务跨币种时先统一到财报币种再算资本权重
    if market_cap and quote_ccy and fin_ccy and quote_ccy.upper() != fin_ccy.upper():
        fx, _ = fetch_fx_rate(quote_ccy, fin_ccy)
        market_cap = market_cap * fx

    interest = info.get("interestExpense")
    if interest and total_debt:
        kd = max(0.01, min(0.15, abs(float(interest)) / float(total_debt)))
        out["kd"] = round(kd, 4)
        out["kd_source"] = "dynamic_yfinance"
    else:
        out["kd"] = 0.035
        out["kd_source"] = "fallback"

    total = market_cap + total_debt
    if total > 0 and market_cap > 0:
        we = max(0.30, min(0.99, round(market_cap / total, 4)))
        out["weight_equity"] = we
        out["cap_structure_source"] = "dynamic_yfinance"
    else:
        out["weight_equity"] = 0.98
        out["cap_structure_source"] = "fallback"
    return out


def fetch_beta(ticker: str) -> float:
    return extract_wacc_from_info(_safe_yf_info(ticker))["beta"]


def fetch_sector_industry(ticker: str) -> dict:
    info = _safe_yf_info(ticker)
    return {"sector": info.get("sector", ""), "industry": info.get("industry", "")}


def fetch_capital_structure_from_market(ticker: str) -> dict:
    info = _safe_yf_info(ticker)
    w = extract_wacc_from_info(info)
    return {
        "market_cap": info.get("marketCap", 0) or 0,
        "total_debt": info.get("totalDebt", 0) or 0,
        "total_cash": info.get("totalCash", 0) or 0,
        "weight_equity": w["weight_equity"],
        "kd": w["kd"],
    }


def fetch_market_context(ticker: str, market: str, preloaded_info: Optional[dict] = None) -> dict:
    """并发拉取单次 /analyze 所需的全部市场上下文（仅 1 次标的 info + 1 次缓存 Rf）。"""
    info = preloaded_info or {}
    rf_val, rf_source = 0.042, "fallback"
    with ThreadPoolExecutor(max_workers=2) as pool:
        f_rf = pool.submit(fetch_risk_free_rate, market)
        f_info = None if info else pool.submit(_safe_yf_info, ticker, market)
        rf_val, rf_source = f_rf.result()
        if f_info is not None:
            info = f_info.result()

    wacc_dyn = extract_wacc_from_info(info)
    wacc_dyn["rf"] = rf_val
    wacc_dyn["rf_source"] = rf_source

    base_ticker = str(ticker).strip().upper().split(".")[0]
    adr_ratio = KNOWN_ADR_RATIOS.get(base_ticker, 1.0) if str(market).upper() == "US" else 1.0
    raw_mc = info.get("marketCap")

    return {
        "info": info,
        "dynamic_wacc": wacc_dyn,
        "sector": info.get("sector", ""),
        "industry": info.get("industry", ""),
        "quote_currency": info.get("currency", ""),
        "financial_currency": info.get("financialCurrency", ""),
        "raw_market_cap": (float(raw_mc) / 1e6) if raw_mc else None,
        "shares_outstanding": (float(info["sharesOutstanding"]) / 1e6) if info.get("sharesOutstanding") else None,
        "adr_ratio": adr_ratio,
    }


def fetch_analyst_estimates(ticker: str, market: str = "") -> dict:
    """采集 Yahoo Finance 分析师一致预期（按需异步接口使用，不阻塞首屏）。"""
    normalized = _normalize_ticker_for_yf(ticker, market)
    cache_key = f"analyst:{normalized}"
    cached = _cache_get(cache_key, INFO_TTL)
    if cached is not None:
        return cached

    estimates = {}
    try:
        import yfinance as yf

        t = yf.Ticker(normalized)
        for key, attr in (
            ("price_targets", "analyst_price_targets"),
            ("earnings_estimate", "earnings_estimate"),
            ("revenue_estimate", "revenue_estimate"),
        ):
            try:
                val = getattr(t, attr)
                if key == "price_targets" and val:
                    estimates[key] = dict(val) if not isinstance(val, dict) else val
                elif val is not None and not getattr(val, "empty", True):
                    estimates[key] = val.reset_index().to_dict(orient="records")
            except Exception as exc:
                logger.debug("analyst %s failed for %s: %s", key, normalized, exc)
    except Exception as exc:
        logger.warning("fetch_analyst_estimates failed for %s: %s", normalized, exc)

    cleaned = _sanitize_floats(estimates)
    if cleaned:
        _cache_set(cache_key, cleaned)
    return cleaned


def fetch_market_overview(ticker: str, market: str = "", info: Optional[dict] = None) -> dict:
    info = info if info is not None else _safe_yf_info(ticker, market)
    res = {
        "market_cap": info.get("marketCap"),
        "enterprise_value": info.get("enterpriseValue"),
        "trailing_pe": info.get("trailingPE"),
        "forward_pe": info.get("forwardPE"),
        "ev_to_ebitda": info.get("enterpriseToEbitda"),
        "fifty_two_week_high": info.get("fiftyTwoWeekHigh"),
        "fifty_two_week_low": info.get("fiftyTwoWeekLow"),
        "dividend_yield": info.get("dividendYield"),
        "shares_outstanding": info.get("sharesOutstanding"),
    }
    return _sanitize_floats(res)


# 按市场与行业/板块分类的可比候选池（港/A 股优先同市场同行，避免盲目对标美股巨头）
MARKET_SECTOR_CANDIDATES = {
    "HK": {
        "Communication Services": ["0700.HK", "1024.HK", "9999.HK", "9888.HK", "9626.HK", "0772.HK"],
        "Consumer Cyclical": ["9988.HK", "3690.HK", "9618.HK", "2020.HK", "9992.HK", "2331.HK"],
        "Technology": ["1810.HK", "0992.HK", "0981.HK", "2382.HK", "0268.HK", "3888.HK"],
        "Financial Services": ["1299.HK", "0005.HK", "2318.HK", "0388.HK", "0939.HK", "1398.HK"],
        "Healthcare": ["2269.HK", "6160.HK", "1801.HK", "1177.HK", "1093.HK", "2359.HK"],
    },
    "CN": {
        "Technology": ["601138.SS", "002475.SZ", "002241.SZ", "603501.SS", "688981.SS", "002415.SZ"],
        "Industrials": ["300750.SZ", "002594.SZ", "601012.SS", "300274.SZ", "600031.SS", "000333.SZ"],
        "Consumer Defensive": ["600519.SS", "000858.SZ", "000568.SZ", "600809.SS", "603288.SS", "600887.SS"],
        "Consumer Cyclical": ["002594.SZ", "601633.SS", "000625.SZ", "600104.SS", "000333.SZ", "000651.SZ"],
        "Financial Services": ["601318.SS", "600036.SS", "601166.SS", "600030.SS", "601398.SS", "601601.SS"],
    },
}

INDUSTRY_CANDIDATES = {
    "Consumer Electronics": ["AAPL", "SONY", "1810.HK", "0992.HK", "7974.T", "DELL"],
    "Internet Content & Information": ["GOOGL", "META", "0700.HK", "BIDU", "1024.HK", "SNAP"],
    "Entertainment": ["DIS", "NFLX", "CMCSA", "9992.HK", "8136.T", "7832.T"],
    "Software - Application": ["MSFT", "CRM", "ORCL", "SAP", "ADBE", "INTU"],
    "Software - Infrastructure": ["MSFT", "ORCL", "NOW", "SNOW", "PLTR", "CRWD"],
    "Semiconductors": ["NVDA", "TSM", "AMD", "INTC", "AVGO", "QCOM"],
    "Auto Manufacturers": ["TSLA", "BYDDY", "TM", "F", "GM", "LI"],
    "Drug Manufacturers - General": ["JNJ", "PFE", "MRK", "ABBV", "LLY", "NVO"],
    "Banks - Diversified": ["JPM", "BAC", "WFC", "C", "GS", "MS"],
    "Luxury Goods": ["MC.PA", "RMS.PA", "KER.PA", "1913.HK", "CPRI", "TPR"],
}

SECTOR_CANDIDATES = {
    "Technology": ["AAPL", "MSFT", "GOOGL", "META", "NVDA", "AVGO"],
    "Communication Services": ["GOOGL", "META", "DIS", "NFLX", "0700.HK", "TMUS"],
    "Consumer Cyclical": ["AMZN", "TSLA", "NKE", "MCD", "SBUX", "HD"],
    "Healthcare": ["JNJ", "UNH", "PFE", "MRK", "ABBV", "LLY"],
    "Financial Services": ["JPM", "BAC", "GS", "MS", "BRK-B", "SCHW"],
    "Consumer Defensive": ["PG", "KO", "PEP", "WMT", "COST", "CL"],
    "Industrials": ["CAT", "HON", "UPS", "GE", "UNP", "DE"],
    "Energy": ["XOM", "CVX", "COP", "SLB", "EOG", "MPC"],
    "Real Estate": ["PLD", "AMT", "SPG", "O", "WELL", "EQIX"],
}


def _fetch_single_peer(peer_ticker: str) -> Optional[dict]:
    pi = _safe_yf_info(peer_ticker)
    if not pi:
        return None
    mc = pi.get("marketCap") or 0
    if mc <= 0:
        return None

    # 统一市值与财务指标币种：把 marketCap 从交易币种换算至财务报表币种，防止 HKD/CNY、USD/TWD 跨币种除出失真倍数
    quote_ccy = (pi.get("currency") or "").upper()
    fin_ccy = (pi.get("financialCurrency") or quote_ccy).upper()
    fx = 1.0
    if quote_ccy and fin_ccy and quote_ccy != fin_ccy:
        fx, _ = fetch_fx_rate(quote_ccy, fin_ccy)

    mc_aligned = mc * fx
    rev = round((pi.get("totalRevenue") or 0) / 1e6, 1)
    ebitda = round((pi.get("ebitda") or 0) / 1e6, 1)
    op_inc = pi.get("operatingIncome")
    if op_inc is not None and op_inc != 0:
        ebit = round(op_inc / 1e6, 1)
    elif ebitda > 0:
        ebit = round(ebitda * 0.85, 1)
    else:
        ebit = 0.0

    return {
        "name": pi.get("shortName") or peer_ticker,
        "ticker": peer_ticker,
        "market_cap": round(mc_aligned / 1e6, 1),
        "net_debt": round(((pi.get("totalDebt") or 0) - (pi.get("totalCash") or 0)) / 1e6, 1),
        "revenue": rev,
        "ebitda": ebitda,
        "ebit": ebit,
        "net_income": round((pi.get("netIncomeToCommon") or 0) / 1e6, 1),
        "currency": fin_ccy or quote_ccy,
        "period_basis": "TTM",
    }


def fetch_dynamic_peers(
    ticker: str,
    max_peers: int = 6,
    market: str = "",
    target_info: Optional[dict] = None,
) -> list:
    """根据市场+行业并发拉取可比公司实时数据（修复自我去重与跨币种混算）。"""
    info = target_info if target_info is not None else _safe_yf_info(ticker, market)
    industry = info.get("industry", "")
    sector = info.get("sector", "")
    mkt = str(market).upper()

    # 优先本市场同板块候选，再补充全球细分行业与板块候选
    candidates = []
    if mkt in MARKET_SECTOR_CANDIDATES and sector in MARKET_SECTOR_CANDIDATES[mkt]:
        candidates.extend(MARKET_SECTOR_CANDIDATES[mkt][sector])
    for c in INDUSTRY_CANDIDATES.get(industry, []):
        if c not in candidates:
            candidates.append(c)
    if not candidates:
        candidates.extend(SECTOR_CANDIDATES.get(sector, []))
    if not candidates:
        return []

    target_key = canonical_ticker_key(ticker)
    filtered = [c for c in candidates if canonical_ticker_key(c) != target_key][: max_peers + 2]
    if not filtered:
        return []

    peers_by_ticker = {}
    with ThreadPoolExecutor(max_workers=min(6, len(filtered))) as pool:
        future_map = {pool.submit(_fetch_single_peer, pt): pt for pt in filtered}
        for fut in as_completed(future_map):
            pt = future_map[fut]
            try:
                res = fut.result()
                if res:
                    peers_by_ticker[pt] = res
            except Exception as exc:
                logger.warning("peer fetch failed for %s: %s", pt, exc)

    # 保持候选优先级顺序输出
    ordered = [peers_by_ticker[pt] for pt in filtered if pt in peers_by_ticker]
    return ordered[:max_peers]
