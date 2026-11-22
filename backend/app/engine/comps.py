from dataclasses import dataclass, field
import math
from typing import Optional

from .errors import InvalidAssumptionError


@dataclass
class Peer:
    name: str
    ticker: str
    market_cap: float
    net_debt: float
    revenue: float
    ebitda: float
    ebit: float
    net_income: float

    @property
    def ev(self) -> float:
        return self.market_cap + self.net_debt


@dataclass
class PeerMultiples:
    name: str
    ev_sales: Optional[float]
    ev_ebitda: Optional[float]
    ev_ebit: Optional[float]
    pe: Optional[float]


@dataclass
class MultiplesStats:
    maximum: float
    p75: float
    mean: float
    median: float
    p25: float
    minimum: float
    count: int = 0


@dataclass
class TargetFinancials:
    revenue: float
    ebitda: float
    ebit: float
    net_income: float
    net_debt: float
    minority_interest: float = 0.0


@dataclass
class CompsMethod:
    key: str
    multiple_used: float
    implied_ev: float
    implied_equity: float
    implied_price: float
    low_price: float
    high_price: float
    valid_peer_count: int = 0


@dataclass
class CompsResult:
    methods: dict
    consensus_price: float
    valid_counts: dict = field(default_factory=dict)


def _positive_ratio(num: float, den: float) -> Optional[float]:
    if num is None or den is None or num <= 0 or den <= 0:
        return None
    val = num / den
    if math.isnan(val) or math.isinf(val) or val <= 0:
        return None
    return val


def peer_multiples(peers: list) -> list:
    out = []
    for p in peers:
        ev = p.ev
        ev_sales = _positive_ratio(ev, p.revenue)
        ev_ebitda = _positive_ratio(ev, p.ebitda)
        ev_ebit = _positive_ratio(ev, p.ebit)
        if ev_ebit is None and ev_ebitda is not None:
            ev_ebit = ev_ebitda * 1.2
        pe = _positive_ratio(p.market_cap, p.net_income)
        out.append(
            PeerMultiples(
                name=p.name,
                ev_sales=ev_sales,
                ev_ebitda=ev_ebitda,
                ev_ebit=ev_ebit,
                pe=pe,
            )
        )
    return out


def filter_valid_multiples(values: list, cap: Optional[float] = None) -> list:
    """剔除 None、<=0 及极端异常倍数，避免亏损同行或零分母拉偏中位数。"""
    clean = [v for v in values if v is not None and not math.isnan(v) and not math.isinf(v) and v > 0]
    if cap is not None:
        capped = [v for v in clean if v <= cap]
        if capped:
            return capped
    return clean


def percentile(values: list, q: float) -> float:
    if not values:
        raise ValueError("values must be non-empty")
    if not 0 <= q <= 1:
        raise ValueError("q must be in [0, 1]")
    vals = sorted(values)
    n = len(vals)
    pos = (n - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return vals[lo]
    return vals[lo] + (vals[hi] - vals[lo]) * (pos - lo)


def stats(values: list) -> MultiplesStats:
    s = sorted(values)
    if not s:
        raise ValueError("values must be non-empty")
    return MultiplesStats(
        maximum=s[-1],
        p75=percentile(s, 0.75),
        mean=sum(s) / len(s),
        median=percentile(s, 0.5),
        p25=percentile(s, 0.25),
        minimum=s[0],
        count=len(s),
    )


def _bridge(mult: float, metric: float, bridge: str, target: TargetFinancials, shares: float):
    if shares is None or shares <= 0:
        raise InvalidAssumptionError("shares must be positive")
    minority = target.minority_interest or 0.0
    if bridge == "equity":
        equity = mult * metric
        ev = equity + target.net_debt + minority
    else:
        ev = mult * metric
        equity = ev - target.net_debt - minority
    return ev, equity, equity / shares


_METHOD_SPECS = (
    ("pe", "pe", "equity", "net_income", 300.0),
    ("ev_ebitda", "ev_ebitda", "ev", "ebitda", 150.0),
    ("ev_ebit", "ev_ebit", "ev", "ebit", 200.0),
    ("ev_sales", "ev_sales", "ev", "revenue", 80.0),
)


def comps_valuation(peers: list, target: TargetFinancials, shares: float) -> CompsResult:
    if shares is None or shares <= 0:
        raise InvalidAssumptionError("shares must be positive")
    if not peers:
        raise InvalidAssumptionError("comps requires at least one peer")

    multiples = peer_multiples(peers)
    methods = {}
    valid_counts = {}
    prices = []

    for key, mult_attr, bridge, metric_attr, outlier_cap in _METHOD_SPECS:
        raw_values = [getattr(m, mult_attr) for m in multiples]
        valid = filter_valid_multiples(raw_values, cap=outlier_cap)
        valid_counts[key] = len(valid)
        if not valid:
            methods[key] = CompsMethod(
                key=key,
                multiple_used=0.0,
                implied_ev=0.0,
                implied_equity=0.0,
                implied_price=0.0,
                low_price=0.0,
                high_price=0.0,
                valid_peer_count=0,
            )
            continue

        st = stats(valid)
        metric = getattr(target, metric_attr)
        ev, equity, price = _bridge(st.median, metric, bridge, target, shares)
        _, _, low_price = _bridge(st.p25, metric, bridge, target, shares)
        _, _, high_price = _bridge(st.p75, metric, bridge, target, shares)
        methods[key] = CompsMethod(
            key=key,
            multiple_used=st.median,
            implied_ev=ev,
            implied_equity=equity,
            implied_price=price,
            low_price=low_price,
            high_price=high_price,
            valid_peer_count=len(valid),
        )
        if metric > 0 and price > 0:
            prices.append(price)

    consensus = sum(prices) / len(prices) if prices else 0.0
    return CompsResult(methods=methods, consensus_price=consensus, valid_counts=valid_counts)
