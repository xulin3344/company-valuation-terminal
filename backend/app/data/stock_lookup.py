"""股票代码与公司名称智能检索与转换服务。
支持输入中文名（如“工业富联”、“智谱”、“MiniMax”）、拼音（如“gyfl”）、代码（如“601138”、“00100”、“02513”）智能解析并标准化。
数据源采用腾讯财经 Smartbox 实时接口、新浪实时行情与本地精选词库多重兜底。
"""
import logging
import re
from typing import Any, Dict, List, Optional
import urllib.parse
import urllib.request

logger = logging.getLogger(__name__)

# 本地常用权重及明星股词典
COMMON_STOCKS = [
    # 港股明星/大模型与科技龙头
    {"ticker": "00100", "market": "HK", "name": "MiniMax", "fullName": "MiniMax Group Inc. (名之梦)", "pinyin": "minimax"},
    {"ticker": "02513", "market": "HK", "name": "智谱", "fullName": "北京智谱华章科技有限公司 (Zhipu AI / Z.AI)", "pinyin": "zhipu"},
    {"ticker": "00700", "market": "HK", "name": "腾讯控股", "fullName": "腾讯控股有限公司", "pinyin": "txkg"},
    {"ticker": "03690", "market": "HK", "name": "美团", "fullName": "美团", "pinyin": "mt"},
    {"ticker": "09992", "market": "HK", "name": "泡泡玛特", "fullName": "泡泡玛特国际集团有限公司", "pinyin": "ppmt"},
    {"ticker": "09988", "market": "HK", "name": "阿里巴巴", "fullName": "阿里巴巴集团控股有限公司", "pinyin": "albb"},
    {"ticker": "01810", "market": "HK", "name": "小米集团", "fullName": "小米集团", "pinyin": "xmjt"},
    {"ticker": "01024", "market": "HK", "name": "快手", "fullName": "快手科技", "pinyin": "ks"},
    {"ticker": "01299", "market": "HK", "name": "友邦保险", "fullName": "友邦保险控股有限公司 (AIA)", "pinyin": "ybbx"},

    # A股核心资产与硬科技
    {"ticker": "601138", "market": "CN", "name": "工业富联", "fullName": "富士康工业互联网股份有限公司", "pinyin": "gyfl"},
    {"ticker": "002036", "market": "CN", "name": "联创电子", "fullName": "联创电子科技股份有限公司", "pinyin": "lcdz"},
    {"ticker": "600519", "market": "CN", "name": "贵州茅台", "fullName": "贵州茅台酒股份有限公司", "pinyin": "gzmt"},
    {"ticker": "300750", "market": "CN", "name": "宁德时代", "fullName": "宁德时代新能源科技股份有限公司", "pinyin": "ndsd"},
    {"ticker": "002594", "market": "CN", "name": "比亚迪", "fullName": "比亚迪股份有限公司", "pinyin": "byd"},
    {"ticker": "601318", "market": "CN", "name": "中国平安", "fullName": "中国平安保险(集团)股份有限公司", "pinyin": "zgpa"},

    # 美股
    {"ticker": "AAPL", "market": "US", "name": "苹果公司", "fullName": "Apple Inc.", "pinyin": "apple"},
    {"ticker": "NVDA", "market": "US", "name": "英伟达", "fullName": "NVIDIA Corporation", "pinyin": "nvda"},
    {"ticker": "MSFT", "market": "US", "name": "微软", "fullName": "Microsoft Corporation", "pinyin": "msft"},
    {"ticker": "TSLA", "market": "US", "name": "特斯拉", "fullName": "Tesla, Inc.", "pinyin": "tsla"},
    {"ticker": "BABA", "market": "US", "name": "阿里巴巴 ADR", "fullName": "Alibaba Group Holding Ltd (ADR)", "pinyin": "baba"},
]


def clean_company_name(name: str, market: str = "") -> str:
    """清理港股同股不同权/第二上市后缀（如 -W/-SW、美团-W、智谱w），严禁误删正常英文单词末尾字母。"""
    if not name:
        return ""
    n_lower = name.lower().strip()
    if "minimax" in n_lower:
        return "MiniMax"
    if "智谱" in name:
        return "智谱"

    # 仅处理明确的连字符后缀（-W/-SW/-S/-B）或中文名后紧跟的 w/sw（且非纯英文美股名）
    if str(market).upper() in ("", "HK"):
        cleaned = re.sub(r"[-_](?:SW|W|S|B)$", "", name.strip(), flags=re.IGNORECASE)
        # 中文字符后紧跟单个 w/sw（如 腾讯w / 智谱w）
        cleaned = re.sub(r"(?<=[\u4e00-\u9fff])[sS]?[wW]$", "", cleaned).strip()
        return cleaned if cleaned else name.strip()
    return name.strip()


def get_realtime_name(ticker: str, market: str) -> str:
    """通过行情接口反查上市公司的真实名称（升级 HTTPS）。"""
    q_mark = chr(34)
    m = str(market).upper()
    try:
        if m == "HK":
            code = "".join(filter(str.isdigit, ticker)).zfill(5)
            url = f"https://hq.sinajs.cn/list=rt_hk{code}"
            req = urllib.request.Request(url, headers={"Referer": "https://finance.sina.com.cn"})
            with urllib.request.urlopen(req, timeout=2) as resp:
                c = resp.read().decode("gbk", errors="ignore")
                if q_mark in c:
                    parts = c.split(q_mark)[1].split(",")
                    if len(parts) > 1:
                        name = parts[1] if parts[1] else parts[0]
                        return clean_company_name(name, market="HK")
        elif m == "CN":
            code = "".join(filter(str.isdigit, ticker))
            # 先判北交所 920/8/4，再判沪市 6/9/688
            if code.startswith(("920", "8", "4")):
                prefix = "bj"
            elif code.startswith(("6", "9", "688")):
                prefix = "sh"
            else:
                prefix = "sz"
            url = f"https://hq.sinajs.cn/list={prefix}{code}"
            req = urllib.request.Request(url, headers={"Referer": "https://finance.sina.com.cn"})
            with urllib.request.urlopen(req, timeout=2) as resp:
                c = resp.read().decode("gbk", errors="ignore")
                if q_mark in c:
                    parts = c.split(q_mark)[1].split(",")
                    if len(parts) > 0 and parts[0]:
                        return clean_company_name(parts[0], market="CN")
    except Exception as exc:
        logger.debug("get_realtime_name failed for %s (%s): %s", ticker, market, exc)
    return ""


def clean_query_string(query: str) -> tuple[str, Optional[str]]:
    q = (query or "").strip()
    if not q:
        return "", None

    mkt = None
    if re.match(r"^HK\d+", q, re.I):
        mkt = "HK"
        q = q[2:].strip()
    elif q.upper().endswith(".HK"):
        mkt = "HK"
        q = q[:-3].strip()
    elif re.match(r"^(SH|SZ|BJ)\d+", q, re.I):
        mkt = "CN"
        q = q[2:].strip()
    elif q.upper().endswith((".SS", ".SZ", ".BJ")):
        mkt = "CN"
        q = q[:-3].strip()

    tokens = q.split()
    if len(tokens) > 1:
        for t in tokens:
            digits = "".join(filter(str.isdigit, t))
            if len(digits) == 5:
                return digits, "HK"
            elif len(digits) == 6:
                return digits, "CN"
            elif len(digits) in (3, 4) and mkt == "HK":
                return digits.zfill(5), "HK"

    return q, mkt


def search_stocks_remote(query: str, limit: int = 10) -> List[Dict[str, Any]]:
    clean_q, _ = clean_query_string(query)
    if not clean_q:
        return []

    url = f"https://smartbox.gtimg.cn/s3/?q={urllib.parse.quote(clean_q)}&t=all"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"},
    )

    results = []
    try:
        with urllib.request.urlopen(req, timeout=3) as resp:
            raw = resp.read().decode("utf-8", errors="ignore")
            if '"' in raw:
                val = raw.split('"')[1]
                items = val.split("^")
                for item in items:
                    parts = item.split("~")
                    if len(parts) >= 5:
                        mkt, code, name, py, stype = parts[0], parts[1], parts[2], parts[3], parts[4]
                        if stype not in ("GP-A", "GP", "GP-B"):
                            continue
                        if mkt in ("sh", "sz", "bj"):
                            market = "CN"
                        elif mkt == "hk":
                            market = "HK"
                            if code.isdigit() and len(code) < 5:
                                code = code.zfill(5)
                        elif mkt == "us":
                            market = "US"
                            code = code.split(".")[0].upper()
                        else:
                            market = mkt.upper()

                        clean_name = clean_company_name(name, market=market)
                        results.append({
                            "ticker": code,
                            "market": market,
                            "name": clean_name,
                            "pinyin": py,
                            "type": stype,
                        })
                        if len(results) >= limit:
                            break
    except Exception as exc:
        logger.debug("search_stocks_remote failed for %s: %s", clean_q, exc)

    return results


def resolve_stock(query: str, preferred_market: Optional[str] = None) -> Optional[Dict[str, Any]]:
    clean_q, inferred_mkt = clean_query_string(query)
    if not clean_q:
        return None

    market_hint = inferred_mkt or preferred_market

    # 1. 优先匹配本地精选词典
    q_lower = clean_q.lower()
    for s in COMMON_STOCKS:
        if (
            s["name"].lower() == q_lower
            or s["ticker"].lower() == q_lower
            or s["pinyin"] == q_lower
            or (market_hint and s["market"] == market_hint.upper() and s["ticker"].lstrip("0") == clean_q.lstrip("0"))
        ):
            return s.copy()

    # 2. 纯 6 位数字 → A 股
    if re.fullmatch(r"\d{6}", clean_q):
        name = get_realtime_name(clean_q, "CN")
        return {"ticker": clean_q, "market": "CN", "name": name or clean_q}

    # 3. 纯 5 位数字 → 港股
    if re.fullmatch(r"\d{5}", clean_q):
        name = get_realtime_name(clean_q, "HK")
        return {"ticker": clean_q, "market": "HK", "name": name or clean_q}

    # 4. 1~4 位数字且指定港股 → 补 5 位
    if re.fullmatch(r"\d{1,4}", clean_q) and market_hint == "HK":
        code_padded = clean_q.zfill(5)
        name = get_realtime_name(code_padded, "HK")
        return {"ticker": code_padded, "market": "HK", "name": name or code_padded}

    # 5. 远程实时联想
    remote_matches = search_stocks_remote(clean_q, limit=6)
    if remote_matches:
        if market_hint:
            p_mkt = market_hint.upper()
            for m in remote_matches:
                if m["market"] == p_mkt:
                    if not m.get("name") or m["name"] == m["ticker"]:
                        m["name"] = get_realtime_name(m["ticker"], m["market"]) or m["ticker"]
                    return m
        top = remote_matches[0]
        if not top.get("name") or top["name"] == top["ticker"]:
            top["name"] = get_realtime_name(top["ticker"], top["market"]) or top["ticker"]
        return top

    # 6. 美股纯字母代码兜底
    if re.fullmatch(r"[A-Za-z]{1,5}", clean_q):
        return {"ticker": clean_q.upper(), "market": market_hint or "US", "name": clean_q.upper()}

    return None
