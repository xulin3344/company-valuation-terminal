from abc import ABC, abstractmethod
import logging
import threading
import time as _time

from ..models import RawFinancials

logger = logging.getLogger(__name__)


class ProviderError(Exception):
    pass


class FinancialProvider(ABC):
    name = "base"

    @abstractmethod
    def fetch(self, ticker: str) -> RawFinancials:
        raise NotImplementedError


_cache: dict = {}
_cache_lock = threading.Lock()
_CACHE_TTL = 300  # 5 分钟
_CACHE_MAXSIZE = 256


def _evict_if_needed() -> None:
    if len(_cache) <= _CACHE_MAXSIZE:
        return
    now = _time.time()
    expired = [k for k, (ts, _) in _cache.items() if now - ts >= _CACHE_TTL]
    for k in expired:
        _cache.pop(k, None)
    while len(_cache) > _CACHE_MAXSIZE:
        oldest_key = min(_cache.items(), key=lambda item: item[1][0])[0]
        _cache.pop(oldest_key, None)


def fetch_with_fallback(providers: list, ticker: str, market: str = "") -> RawFinancials:
    eff_market = (market or getattr(providers[0], "market", "") if providers else market) or ""
    cache_key = f"{str(eff_market).upper()}:{ticker.strip().upper()}"
    now = _time.time()
    with _cache_lock:
        if cache_key in _cache:
            ts, result = _cache[cache_key]
            if now - ts < _CACHE_TTL:
                return result

    errors = []
    for provider in providers:
        try:
            result = provider.fetch(ticker)
            with _cache_lock:
                _cache[cache_key] = (_time.time(), result)
                _evict_if_needed()
            return result
        except Exception as exc:
            logger.warning("Provider %s failed for %s (%s): %s", provider.name, ticker, eff_market, exc)
            errors.append(f"{provider.name}: {exc}")
    raise ProviderError("all providers failed | " + " | ".join(errors))
