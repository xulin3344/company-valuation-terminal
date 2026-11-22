import logging
import time as _time

import pandas as pd

from .base import FinancialProvider, ProviderError
from ..models import RawFinancials

logger = logging.getLogger(__name__)


def _date_key(label) -> str:
    try:
        ts = pd.to_datetime(str(label), errors="coerce")
        if not pd.isna(ts):
            return str(ts.date())
    except Exception:
        pass
    return str(label).strip()[:10]


def yf_frame_to_series(df):
    if df is None or df.empty:
        return {}, []
    columns = list(df.columns)
    try:
        parsed = pd.to_datetime([str(c) for c in columns], errors="coerce")
        if not all(pd.isna(p) for p in parsed):
            order = sorted(range(len(columns)), key=lambda i: parsed[i])
            columns = [columns[i] for i in order]
    except Exception:
        pass
    series = {}
    for index, row in df.iterrows():
        name = str(index).strip()
        if not name or name in series:
            continue
        values = []
        for column in columns:
            raw = pd.to_numeric(row[column], errors="coerce")
            values.append(None if pd.isna(raw) else float(raw))
        series[name] = values
    return series, [str(c) for c in columns]


def yf_frame_to_latest(df):
    if df is None or df.empty:
        return {}
    columns = list(df.columns)
    latest_col = columns[0]
    try:
        parsed = pd.to_datetime([str(c) for c in columns], errors="coerce")
        if not all(pd.isna(p) for p in parsed):
            latest_idx = max(range(len(columns)), key=lambda i: parsed[i])
            latest_col = columns[latest_idx]
    except Exception:
        pass
    balance = {}
    for index, row in df.iterrows():
        name = str(index).strip()
        if not name or name in balance:
            continue
        raw = pd.to_numeric(row[latest_col], errors="coerce")
        if not pd.isna(raw):
            balance[name] = float(raw)
    return balance


def _align_series_by_date(base_labels: list, incoming_series: dict, incoming_labels: list) -> dict:
    """按日期键将现金流量表严格对齐到利润表日期轴，杜绝年份数不等时的下标错位。"""
    if not base_labels:
        return dict(incoming_series)
    if not incoming_labels:
        return {}
    base_keys = [_date_key(l) for l in base_labels]
    inc_keys = [_date_key(l) for l in incoming_labels]
    aligned = {}
    for name, vals in incoming_series.items():
        by_date = dict(zip(inc_keys, vals))
        by_year = {k[:4]: v for k, v in zip(inc_keys, vals) if v is not None}
        out = []
        for dk in base_keys:
            if dk in by_date:
                out.append(by_date[dk])
            else:
                out.append(by_year.get(dk[:4]))
        aligned[name] = out
    return aligned


def yf_frames_to_raw(
    ticker: str,
    income_df,
    balance_df,
    cashflow_df,
    price=None,
    currency="USD",
    market="US",
    quote_currency="",
    sector="",
    industry="",
    raw_market_cap=None,
    market_data=None,
) -> RawFinancials:
    income_series, labels = yf_frame_to_series(income_df)
    cash_series, cash_labels = yf_frame_to_series(cashflow_df)
    aligned_cash = _align_series_by_date(labels, cash_series, cash_labels) if labels else cash_series
    merged = dict(income_series)
    for name, values in aligned_cash.items():
        key = name if name not in merged else f"{name}（现金流量表）"
        merged[key] = values
    balance = yf_frame_to_latest(balance_df)
    return RawFinancials(
        market=market,
        ticker=ticker,
        currency=currency,
        quote_currency=quote_currency or ({"HK": "HKD", "CN": "CNY", "US": "USD"}.get(market, "USD")),
        unit_scale=1e-6,
        income=merged,
        balance=balance,
        price=price,
        period_labels=labels or None,
        source="yfinance",
        sector=sector,
        industry=industry,
        raw_market_cap=raw_market_cap,
        market_data=market_data or {},
    )


def normalize_yf_ticker(ticker: str, market: str = None) -> tuple[str, str, str]:
    """标准化 Yahoo Finance 代码，返回 (yf_ticker, market, default_currency)。"""
    raw = str(ticker).strip()
    digits = "".join(filter(str.isdigit, raw))
    m = str(market).upper() if market else None

    if not digits and not raw.upper().endswith((".SZ", ".SS", ".BJ", ".HK")):
        try:
            from ..stock_lookup import resolve_stock

            res = resolve_stock(raw, preferred_market=m)
            if res and res.get("ticker"):
                ticker = res["ticker"]
                raw = ticker
                digits = "".join(filter(str.isdigit, raw))
                if not m:
                    m = res.get("market")
        except Exception as exc:
            logger.debug("resolve_stock skipped for %s: %s", raw, exc)

    # A 股识别：必须先判断北交所 920/8/4，再判断沪市 6/9/688，避免 920xxx 被 "9" 截胡为 .SS
    if m == "CN" or (m is None and len(digits) == 6 and not raw.upper().endswith(".HK")):
        if raw.upper().endswith((".SZ", ".SS", ".BJ")):
            return raw.upper(), "CN", "CNY"
        if digits.startswith(("920", "8", "4")):
            return f"{digits}.BJ", "CN", "CNY"
        if digits.startswith(("6", "9", "688")):
            return f"{digits}.SS", "CN", "CNY"
        if digits:
            return f"{digits}.SZ", "CN", "CNY"

    # 港股识别
    if m == "HK" or (m is None and (raw.upper().endswith(".HK") or len(digits) == 5)):
        clean = raw.split(".")[0].strip()
        code = digits.zfill(4)[-4:] if digits else clean
        return f"{code}.HK", "HK", "HKD"

    return raw.upper(), m or "US", "USD"


class YFinanceProvider(FinancialProvider):
    name = "yfinance"
    MAX_RETRIES = 2
    RETRY_DELAY = 1.5

    def __init__(self, market: str = None):
        self.market = str(market).upper() if market else None

    def fetch(self, ticker: str) -> RawFinancials:
        try:
            import yfinance as yf
        except ImportError as exc:
            raise ProviderError(f"yfinance not installed: {exc}")

        yf_ticker, effective_market, default_curr = normalize_yf_ticker(ticker, self.market)
        income_df = balance_df = cashflow_df = None
        last_exc = None
        ticker_obj = None

        for attempt in range(self.MAX_RETRIES + 1):
            try:
                # yfinance >= 0.2.58 / 1.x 内置 curl_cffi 会话，严禁传入 requests.Session
                ticker_obj = yf.Ticker(yf_ticker)
                income_df = self._safe(getattr, (ticker_obj, "income_stmt"))
                balance_df = self._safe(getattr, (ticker_obj, "balance_sheet"))
                cashflow_df = self._safe(getattr, (ticker_obj, "cashflow"))
            except Exception as exc:
                last_exc = exc
                msg = str(exc)
                logger.warning("yfinance attempt %d failed for %s: %s", attempt + 1, yf_ticker, msg)
                # 遇到 Yahoo 429 限流立即快速失败，避免阻塞重试，把机会交给备用数据源
                if "Too Many Requests" in msg or "Rate limited" in msg or "429" in msg:
                    raise ProviderError(f"yfinance rate limited for {yf_ticker}: {msg}")
                if attempt < self.MAX_RETRIES:
                    _time.sleep(self.RETRY_DELAY * (2 ** attempt))
                continue

            income_empty = income_df is None or getattr(income_df, "empty", True)
            balance_empty = balance_df is None or getattr(balance_df, "empty", True)
            if income_empty and balance_empty:
                last_exc = ProviderError(f"yfinance returned no statement data for {yf_ticker}")
                if attempt < self.MAX_RETRIES:
                    _time.sleep(self.RETRY_DELAY * (2 ** attempt))
                continue
            break
        else:
            raise ProviderError(
                f"yfinance failed after {self.MAX_RETRIES + 1} attempts for {yf_ticker}: {last_exc}"
            )

        info = {}
        try:
            info = ticker_obj.info or {}
        except Exception as exc:
            logger.warning("yfinance info unavailable for %s: %s", yf_ticker, exc)

        price = self._safe_price(ticker_obj, info)
        currency = info.get("financialCurrency") or default_curr
        quote_currency = info.get("currency") or default_curr
        raw_mc = info.get("marketCap")
        raw_mc_m = (float(raw_mc) / 1e6) if raw_mc else None

        return yf_frames_to_raw(
            ticker=ticker,
            income_df=income_df,
            balance_df=balance_df,
            cashflow_df=cashflow_df,
            price=price,
            currency=currency,
            market=effective_market,
            quote_currency=quote_currency,
            sector=info.get("sector", ""),
            industry=info.get("industry", ""),
            raw_market_cap=raw_mc_m,
            market_data={"yf_info": info},
        )

    @staticmethod
    def _safe(getter, args):
        try:
            return getter(*args)
        except Exception as exc:
            msg = str(exc)
            if "Too Many Requests" in msg or "Rate limited" in msg or "429" in msg:
                raise
            logger.debug("yfinance property read failed (%s): %s", args, exc)
            return None

    @staticmethod
    def _safe_price(ticker_obj, info: dict = None):
        if info:
            for key in ("currentPrice", "regularMarketPrice", "previousClose"):
                val = info.get(key)
                if val:
                    return float(val)
        try:
            fast = ticker_obj.fast_info
            price = fast["last_price"] if hasattr(fast, "__getitem__") else None
            if price:
                return float(price)
        except Exception as exc:
            logger.debug("yfinance fast_info price failed: %s", exc)
        return None
