from concurrent.futures import ThreadPoolExecutor
import logging

import pandas as pd
import requests

from .base import FinancialProvider, ProviderError
from ..models import RawFinancials

logger = logging.getLogger(__name__)

UNIT_SCALE_YUAN_TO_MILLION = 1e-6


def normalize_hk_ticker(ticker: str) -> str:
    raw = str(ticker).strip()
    digits = "".join(filter(str.isdigit, raw))
    if digits:
        return digits.zfill(5)
    try:
        from ..stock_lookup import resolve_stock

        res = resolve_stock(raw, preferred_market="HK")
        if res and res.get("ticker"):
            d = "".join(filter(str.isdigit, res["ticker"]))
            if d:
                return d.zfill(5)
    except Exception as exc:
        logger.debug("resolve_stock skipped for HK %s: %s", raw, exc)
    code = raw.split(".")[0].strip()
    return code.zfill(5)


def normalize_cn_ticker(ticker: str) -> tuple[str, str]:
    """标准化 A 股代码：返回 (6位纯数字代码, 带交易所前缀小写代码如 sz002036)。

    注意：北交所 920/8/4 必须在沪市 6/9 之前判断，防止 920xxx 被误判为沪市。
    """
    raw = str(ticker).strip()
    digits = "".join(filter(str.isdigit, raw))
    if len(digits) == 6:
        code = digits
    else:
        try:
            from ..stock_lookup import resolve_stock

            res = resolve_stock(raw, preferred_market="CN")
            if res and res.get("ticker") and len(res["ticker"]) == 6:
                code = res["ticker"]
            else:
                code = raw.split(".")[0].strip().lower()
        except Exception as exc:
            logger.debug("resolve_stock skipped for CN %s: %s", raw, exc)
            code = raw.split(".")[0].strip().lower()

    if len(code) == 6 and code.isdigit():
        if code.startswith(("920", "8", "4")):
            prefix = "bj"
        elif code.startswith(("6", "9", "688")):
            prefix = "sh"
        else:
            prefix = "sz"
        return code, f"{prefix}{code}"

    return code, code


def _prepare_long_frame(df, item_col: str = "STD_ITEM_NAME"):
    if df is None or df.empty:
        return None
    required = {"REPORT_DATE", item_col, "AMOUNT"}
    if not required.issubset(set(df.columns)):
        return None
    work = df.copy()
    work["_date"] = pd.to_datetime(work["REPORT_DATE"], errors="coerce")
    work["_amt"] = pd.to_numeric(work["AMOUNT"], errors="coerce")
    work = work.dropna(subset=["_date"])
    return work if not work.empty else None


def hk_long_frame_to_series(df, item_col: str = "STD_ITEM_NAME"):
    work = _prepare_long_frame(df, item_col=item_col)
    if work is None:
        return {}, []
    dates = sorted(work["_date"].unique())
    labels = [str(pd.Timestamp(d).date()) for d in dates]
    series = {}
    for name, group in work.groupby(item_col):
        clean_name = str(name).strip()
        if not clean_name:
            continue
        by_date = dict(zip(group["_date"], group["_amt"]))
        values = []
        for d in dates:
            raw = by_date.get(d)
            values.append(None if (raw is None or pd.isna(raw)) else float(raw))
        series[clean_name] = values
    return series, labels


def hk_long_frame_to_latest(df, item_col: str = "STD_ITEM_NAME"):
    work = _prepare_long_frame(df, item_col=item_col)
    if work is None:
        return {}
    work = work.dropna(subset=["_amt"])
    if work.empty:
        return {}
    latest = work["_date"].max()
    balance = {}
    for _, row in work[work["_date"] == latest].iterrows():
        name = str(row[item_col]).strip()
        if name and name not in balance:
            balance[name] = float(row["_amt"])
    return balance


def _align_series_by_date(base_labels: list, incoming_series: dict, incoming_labels: list) -> dict:
    if not base_labels:
        return dict(incoming_series)
    if not incoming_labels:
        return {}
    aligned = {}
    for name, vals in incoming_series.items():
        by_date = dict(zip(incoming_labels, vals))
        by_year = {d[:4]: v for d, v in zip(incoming_labels, vals) if v is not None}
        aligned[name] = [by_date[d] if d in by_date else by_year.get(d[:4]) for d in base_labels]
    return aligned


_CURRENCY_CODE_MAP = {
    "人民币": "CNY",
    "RMB": "CNY",
    "CNY": "CNY",
    "港元": "HKD",
    "港币": "HKD",
    "HKD": "HKD",
    "美元": "USD",
    "USD": "USD",
    "欧元": "EUR",
    "EUR": "EUR",
    "英镑": "GBP",
    "GBP": "GBP",
}


def _extract_hk_currency_from_frames(*dfs) -> str:
    """从东财报表 DataFrame 的 CURRENCY 列权威提取报表币种；无该列时返回空串交由上游权威解析，绝不盲猜。"""
    for df in dfs:
        if df is None or getattr(df, "empty", True):
            continue
        for col in ("CURRENCY", "CURRENCY_NAME", "REPORT_CURRENCY"):
            if col in df.columns:
                vals = df[col].dropna().astype(str).str.strip()
                if not vals.empty:
                    raw_ccy = vals.iloc[0]
                    for token, code in _CURRENCY_CODE_MAP.items():
                        if token.upper() in raw_ccy.upper():
                            return code
    return ""


def hk_frames_to_raw(ticker: str, income_df, balance_df, cashflow_df, price=None, currency: str = "") -> RawFinancials:
    income, labels = hk_long_frame_to_series(income_df)
    cash_series, cash_labels = hk_long_frame_to_series(cashflow_df)
    aligned_cash = _align_series_by_date(labels, cash_series, cash_labels) if labels else cash_series
    merged = dict(income)
    for name, values in aligned_cash.items():
        key = name if name not in merged else f"{name}（现金流量表）"
        merged[key] = values
    balance = hk_long_frame_to_latest(balance_df)
    detected_ccy = currency or _extract_hk_currency_from_frames(income_df, balance_df, cashflow_df)
    return RawFinancials(
        market="HK",
        ticker=ticker,
        currency=detected_ccy,
        quote_currency="HKD",
        unit_scale=UNIT_SCALE_YUAN_TO_MILLION,
        income=merged,
        balance=balance,
        price=price,
        period_labels=labels or None,
        source="akshare",
    )


def cn_sina_to_raw(ticker: str, income_df, balance_df, cashflow_df, price=None) -> RawFinancials:
    """将新浪 A 股宽表财报转换为 RawFinancials 格式（按报告期日期对齐，并还原经营 EBIT 口径）。"""
    income_series = {}
    labels = []
    if income_df is not None and not income_df.empty:
        date_col = income_df.columns[0]
        annual_p = income_df[income_df[date_col].astype(str).str.endswith("1231")].copy()
        annual_p = annual_p.sort_values(by=date_col).tail(5)
        dates = annual_p[date_col].astype(str).tolist()
        labels = [f"{d[:4]}-12-31" for d in dates]
        for col in annual_p.columns:
            if col == date_col:
                continue
            vals = []
            for v in annual_p[col]:
                try:
                    vals.append(float(v) if pd.notna(v) else None)
                except Exception:
                    vals.append(None)
            income_series[str(col).strip()] = vals

    merged = dict(income_series)

    # A 股经营 EBIT 口径还原：中国会计准则下“营业利润”已扣除“财务费用”，加回财务费用使其更接近标准 EBIT
    if "营业利润" in merged and "财务费用" in merged:
        op_vals = merged["营业利润"]
        fin_vals = merged["财务费用"]
        if any(v is not None for v in fin_vals):
            ebit_adj = []
            for op, fin in zip(op_vals, fin_vals):
                if op is None:
                    ebit_adj.append(None)
                elif fin is None:
                    ebit_adj.append(op)
                else:
                    ebit_adj.append(op + fin)
            merged["EBIT"] = ebit_adj

    # 现金流量表：严格按报告期日期与利润表对齐
    if cashflow_df is not None and not cashflow_df.empty:
        c_date_col = cashflow_df.columns[0]
        annual_c = cashflow_df[cashflow_df[c_date_col].astype(str).str.endswith("1231")].copy()
        annual_c = annual_c.sort_values(by=c_date_col)
        c_dates = annual_c[c_date_col].astype(str).tolist()
        c_labels = [f"{d[:4]}-12-31" for d in c_dates]
        raw_cash = {}
        for col in annual_c.columns:
            if col == c_date_col:
                continue
            clean_name = str(col).strip()
            vals = []
            for v in annual_c[col]:
                try:
                    vals.append(float(v) if pd.notna(v) else None)
                except Exception:
                    vals.append(None)
            raw_cash[clean_name] = vals
        aligned_cash = _align_series_by_date(labels, raw_cash, c_labels) if labels else raw_cash
        for clean_name, vals in aligned_cash.items():
            key = clean_name if clean_name not in merged else f"{clean_name}（现金流量表）"
            merged[key] = vals

    # 资产负债表：取最新一期报告
    balance = {}
    if balance_df is not None and not balance_df.empty:
        b_date_col = balance_df.columns[0]
        latest_row_b = balance_df.sort_values(by=b_date_col).iloc[-1]
        for col in balance_df.columns:
            if col == b_date_col:
                continue
            clean_name = str(col).strip()
            try:
                v = latest_row_b[col]
                if pd.notna(v):
                    balance[clean_name] = float(v)
            except Exception:
                pass

    return RawFinancials(
        market="CN",
        ticker=ticker,
        currency="CNY",
        quote_currency="CNY",
        unit_scale=UNIT_SCALE_YUAN_TO_MILLION,
        income=merged,
        balance=balance,
        price=price,
        period_labels=labels or None,
        source="akshare",
    )


def us_em_frames_to_raw(
    ticker: str,
    income_df,
    balance_df,
    cashflow_df,
    price=None,
    currency: str = "USD",
    shares: float = None,
    raw_market_cap: float = None,
) -> RawFinancials:
    """将东方财富美股三表长表（REPORT_DATE/ITEM_NAME/AMOUNT）转换为 RawFinancials。"""
    income, labels = hk_long_frame_to_series(income_df, item_col="ITEM_NAME")
    # 最多保留近 5 年年报，避免十余年前陈旧期次拉偏增长拟合
    if len(labels) > 5:
        keep_n = 5
        labels = labels[-keep_n:]
        income = {k: v[-keep_n:] for k, v in income.items()}

    balance = hk_long_frame_to_latest(balance_df, item_col="ITEM_NAME")
    cashflow, cf_labels = hk_long_frame_to_series(cashflow_df, item_col="ITEM_NAME")
    aligned_cf = _align_series_by_date(labels, cashflow, cf_labels) if labels else cashflow

    merged_income = dict(income)
    for k, v in aligned_cf.items():
        if k not in merged_income:
            merged_income[k] = v
        else:
            merged_income[f"{k}（现金流量表）"] = v

    # 将利润表里的最新摊薄/基本加权股数同步至 balance 便于 shares_diluted 映射
    for sh_key in ("摊薄加权平均股数-普通股", "基本加权平均股数-普通股"):
        if sh_key not in balance and sh_key in income:
            non_null = [v for v in income[sh_key] if v is not None and v > 0]
            if non_null:
                balance[sh_key] = non_null[-1]
                break
    if shares and shares > 0 and "总股本" not in balance:
        balance["总股本"] = float(shares)

    resolved_curr = str(currency or "USD").strip().upper()
    if resolved_curr in ("美元", "USD"):
        resolved_curr = "USD"
    elif resolved_curr in ("人民币", "RMB", "CNY"):
        resolved_curr = "CNY"
    elif resolved_curr in ("港元", "港币", "HKD"):
        resolved_curr = "HKD"

    return RawFinancials(
        ticker=str(ticker).strip().upper(),
        market="US",
        currency=resolved_curr,
        quote_currency="USD",
        unit_scale=UNIT_SCALE_YUAN_TO_MILLION,
        income=merged_income,
        balance=balance,
        price=price,
        raw_market_cap=raw_market_cap,
        period_labels=labels or None,
        source="akshare",
    )


def _fetch_us_sina_quote(ticker: str) -> tuple:
    """新浪美股实时行情：返回 (price_usd, total_shares, market_cap_m)。"""
    code = str(ticker).strip().lower().replace(".", "$")
    url = f"https://hq.sinajs.cn/list=gb_{code}"
    try:
        resp = requests.get(
            url,
            headers={"Referer": "https://finance.sina.com.cn", "User-Agent": "Mozilla/5.0"},
            timeout=5,
        )
        if resp.status_code != 200 or "=" not in resp.text:
            return None, None, None
        body = resp.text.split('="', 1)[1].split('"', 1)[0]
        parts = body.split(",")
        if len(parts) < 20:
            return None, None, None
        price = float(parts[1]) if parts[1] else None
        mc_raw = float(parts[12]) if parts[12] else None
        shares_raw = float(parts[19]) if parts[19] else None
        mc_m = (mc_raw / 1e6) if (mc_raw and mc_raw > 0) else None
        return price, shares_raw, mc_m
    except Exception as exc:
        logger.debug("sina US quote failed for %s: %s", ticker, exc)
        return None, None, None


class AkshareProvider(FinancialProvider):
    name = "akshare"

    def __init__(self, market: str = None):
        self.market = str(market).upper() if market else None

    def fetch(self, ticker: str) -> RawFinancials:
        try:
            import akshare as ak
        except ImportError as exc:
            raise ProviderError(f"akshare not installed: {exc}")

        if self.market == "US":
            return self._fetch_us(ak, ticker)

        is_cn = False
        digits = "".join(filter(str.isdigit, str(ticker)))
        if self.market == "CN":
            is_cn = True
        elif self.market is None and len(digits) == 6 and not str(ticker).upper().endswith(".HK"):
            is_cn = True

        if is_cn:
            return self._fetch_cn(ak, ticker)
        return self._fetch_hk(ak, ticker)

    def _fetch_us(self, ak, ticker: str) -> RawFinancials:
        sym = str(ticker).strip().upper()
        with ThreadPoolExecutor(max_workers=5) as pool:
            f_inc = pool.submit(self._try, ak.stock_financial_us_report_em, stock=sym, symbol="综合损益表", indicator="年报")
            f_bal = pool.submit(self._try, ak.stock_financial_us_report_em, stock=sym, symbol="资产负债表", indicator="年报")
            f_cf = pool.submit(self._try, ak.stock_financial_us_report_em, stock=sym, symbol="现金流量表", indicator="年报")
            f_ind = pool.submit(self._try, ak.stock_financial_us_analysis_indicator_em, symbol=sym, indicator="年报")
            f_quote = pool.submit(_fetch_us_sina_quote, sym)
            income_df = f_inc.result()
            balance_df = f_bal.result()
            cashflow_df = f_cf.result()
            ind_df = f_ind.result()
            price, quote_shares, raw_mc_m = f_quote.result()

        if income_df is None and balance_df is None and cashflow_df is None:
            raise ProviderError(f"akshare returned no Eastmoney US report data for {sym}")

        currency = "USD"
        if ind_df is not None and not ind_df.empty:
            for col in ("CURRENCY_ABBR", "CURRENCY"):
                if col in ind_df.columns:
                    vals = ind_df[col].dropna().astype(str).tolist()
                    if vals:
                        currency = vals[0]
                        break

        return us_em_frames_to_raw(
            ticker=sym,
            income_df=income_df,
            balance_df=balance_df,
            cashflow_df=cashflow_df,
            price=price,
            currency=currency,
            shares=quote_shares,
            raw_market_cap=raw_mc_m,
        )

    def _fetch_cn(self, ak, ticker: str) -> RawFinancials:
        code, symbol_with_prefix = normalize_cn_ticker(ticker)
        income_df = self._try(ak.stock_financial_report_sina, stock=code, symbol="利润表")
        balance_df = self._try(ak.stock_financial_report_sina, stock=code, symbol="资产负债表")
        cashflow_df = self._try(ak.stock_financial_report_sina, stock=code, symbol="现金流量表")
        if income_df is None and balance_df is None and cashflow_df is None:
            raise ProviderError(f"akshare returned no report data for A-share {code}")
        price = self._fetch_price_cn(ak, symbol_with_prefix, code)
        return cn_sina_to_raw(code, income_df, balance_df, cashflow_df, price=price)

    def _fetch_hk(self, ak, ticker: str) -> RawFinancials:
        code = normalize_hk_ticker(ticker)
        income_df = self._try(ak.stock_financial_hk_report_em, stock=code, symbol="利润表", indicator="年度")
        balance_df = self._try(ak.stock_financial_hk_report_em, stock=code, symbol="资产负债表", indicator="年度")
        cashflow_df = self._try(ak.stock_financial_hk_report_em, stock=code, symbol="现金流量表", indicator="年度")
        if income_df is None and balance_df is None and cashflow_df is None:
            raise ProviderError(f"akshare returned no report data for {code}")
        price = self._fetch_price_hk(ak, code)
        return hk_frames_to_raw(ticker, income_df, balance_df, cashflow_df, price=price)

    @staticmethod
    def _try(func, **kwargs):
        try:
            return func(**kwargs)
        except Exception as exc:
            logger.warning("akshare call %s(%s) failed: %s", getattr(func, "__name__", func), kwargs, exc)
            return None

    @staticmethod
    def _fetch_price_hk(ak, code):
        try:
            daily = ak.stock_hk_daily(symbol=code)
            if daily is not None and not daily.empty and "close" in daily.columns:
                close = pd.to_numeric(daily["close"], errors="coerce").dropna()
                if not close.empty:
                    return float(close.iloc[-1])
        except Exception as exc:
            logger.warning("akshare HK price fetch failed for %s: %s", code, exc)
        return None

    @staticmethod
    def _fetch_price_cn(ak, symbol_with_prefix: str, code: str):
        try:
            daily = ak.stock_zh_a_daily(symbol=symbol_with_prefix)
            if daily is not None and not daily.empty and "close" in daily.columns:
                close = pd.to_numeric(daily["close"], errors="coerce").dropna()
                if not close.empty:
                    return float(close.iloc[-1])
        except Exception as exc:
            logger.debug("akshare CN daily price failed for %s: %s", symbol_with_prefix, exc)
        try:
            hist = ak.stock_zh_a_hist(symbol=code, period="daily", adjust="qfq")
            if hist is not None and not hist.empty and "收盘" in hist.columns:
                close = pd.to_numeric(hist["收盘"], errors="coerce").dropna()
                if not close.empty:
                    return float(close.iloc[-1])
        except Exception as exc:
            logger.warning("akshare CN hist price failed for %s: %s", code, exc)
        return None
