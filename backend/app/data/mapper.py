"""策略化会计科目标准化映射引擎。

核心设计：彻底区分“同义词优先级匹配 (first_match)”与“互斥分项汇总 (sum / sum_slots / fallback_groups)”，
根除 yfinance 等数据源同时返回总计行与分项行（如 Total Debt + Long Term Debt + Current Debt、
Operating Income + EBIT）造成的 2×–3× 重复累加失真。
"""
from ..engine.errors import InvalidAssumptionError
from .accounts import BALANCE_ACCOUNTS, INCOME_ACCOUNTS
from .models import RawFinancials, StandardFinancials

PER_SHARE_ACCOUNTS = {"eps_diluted"}

DERIVATION_RULES = (
    ("gross_profit", ("revenue", "cogs"), lambda r: r["revenue"] - r["cogs"]),
    (
        "ebit",
        ("gross_profit", "selling_expense", "admin_expense"),
        lambda r: r["gross_profit"] - r["selling_expense"] - r["admin_expense"] - (r.get("rd_expense") or 0.0),
    ),
    ("ebitda", ("ebit", "da"), lambda r: r["ebit"] + r["da"]),
    ("da", ("ebitda", "ebit"), lambda r: r["ebitda"] - r["ebit"]),
    ("net_income", ("pretax_profit", "tax_expense"), lambda r: r["pretax_profit"] - r["tax_expense"]),
    ("pretax_profit", ("net_income", "tax_expense"), lambda r: r["net_income"] + r["tax_expense"]),
)


def normalize_name(name: str) -> str:
    if name is None:
        return ""
    text = str(name)
    translated = text.translate(
        str.maketrans(
            "０１２３４５６７８９ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ（）",
            "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz()",
        )
    )
    return "".join(translated.split()).lower()


def _series_has_value(series) -> bool:
    return bool(series) and any(v is not None for v in series)


def _sum_series(existing, incoming) -> list:
    if existing is None:
        return list(incoming)
    length = max(len(existing), len(incoming))
    out = []
    for i in range(length):
        a = existing[i] if i < len(existing) else None
        b = incoming[i] if i < len(incoming) else None
        if a is None:
            out.append(b)
        elif b is None:
            out.append(a)
        else:
            out.append(a + b)
    return out


def _coalesce_series(existing, incoming) -> list:
    """按优先级补空：已有非空期保留高优先级值，缺失期用次优先级同义词填补，严禁相加。"""
    if existing is None:
        return list(incoming)
    length = max(len(existing), len(incoming))
    out = []
    for i in range(length):
        a = existing[i] if i < len(existing) else None
        b = incoming[i] if i < len(incoming) else None
        out.append(a if a is not None else b)
    return out


def _compile_rule(spec) -> dict:
    """将 YAML 中的简化列表或结构化规则统一编译为策略对象。"""
    if isinstance(spec, list):
        return {"strategy": "first_match", "aliases": list(spec), "abs_value": False}
    if isinstance(spec, dict):
        strategy = spec.get("strategy", "first_match")
        abs_val = bool(spec.get("abs_value", False))
        if strategy == "first_match":
            return {"strategy": "first_match", "aliases": list(spec.get("aliases") or spec.get("items") or []), "abs_value": abs_val}
        if strategy == "sum":
            return {"strategy": "sum", "items": list(spec.get("items") or spec.get("aliases") or []), "abs_value": abs_val}
        if strategy == "sum_slots":
            return {"strategy": "sum_slots", "slots": [list(slot) for slot in spec.get("slots", [])], "abs_value": abs_val}
        if strategy == "fallback_groups":
            compiled_groups = []
            for grp in spec.get("groups", []):
                mode = grp.get("mode", "first_match")
                if mode == "sum_slots":
                    compiled_groups.append({"mode": "sum_slots", "slots": [list(s) for s in grp.get("slots", [])]})
                else:
                    compiled_groups.append({"mode": mode, "items": list(grp.get("items") or grp.get("aliases") or [])})
            return {"strategy": "fallback_groups", "groups": compiled_groups, "abs_value": abs_val}
    raise InvalidAssumptionError(f"invalid account mapping rule: {spec!r}")


def _extract_rule_names(rule: dict) -> list[str]:
    names = []
    strategy = rule["strategy"]
    if strategy == "first_match":
        names.extend(rule["aliases"])
    elif strategy == "sum":
        names.extend(rule["items"])
    elif strategy == "sum_slots":
        for slot in rule["slots"]:
            names.extend(slot)
    elif strategy == "fallback_groups":
        for grp in rule["groups"]:
            if grp["mode"] == "sum_slots":
                for slot in grp["slots"]:
                    names.extend(slot)
            else:
                names.extend(grp["items"])
    return names


class AccountMapper:
    def __init__(self, config: dict):
        if not config or "accounts" not in config:
            raise InvalidAssumptionError("mapper config must contain accounts section")
        self.market = config.get("market", "")
        self.debt_includes_lease = bool(config.get("debt_includes_lease", False))
        self.lease_names = {normalize_name(l) for l in config.get("lease_accounts", [])}
        self._rules = {}
        self._index = {}
        for standard, spec in config["accounts"].items():
            rule = _compile_rule(spec)
            self._rules[standard] = rule
            for synonym in _extract_rule_names(rule):
                norm = normalize_name(synonym)
                if norm and norm not in self._index:
                    self._index[norm] = standard

    def map_name(self, raw_name: str):
        return self._index.get(normalize_name(raw_name))

    def is_lease_account(self, raw_name: str) -> bool:
        return normalize_name(raw_name) in self.lease_names

    @staticmethod
    def _build_norm_lookup(raw_dict: dict) -> dict:
        """建立 normalized_name -> [(raw_name, value), ...] 索引，同时保留剥离表后缀后的备选键。"""
        exact = {}
        for raw_name, val in raw_dict.items():
            norm = normalize_name(raw_name)
            if not norm:
                continue
            exact.setdefault(norm, []).append((raw_name, val))
            # 兼容合并现金流时附加的 "（现金流量表）" 后缀
            for suffix in ("(现金流量表)",):
                if norm.endswith(suffix):
                    base_norm = norm[: -len(suffix)]
                    if base_norm:
                        exact.setdefault(base_norm, []).append((raw_name, val))
        return exact

    def _eval_income_group(self, mode: str, items_or_slots, lookup: dict, scale: float, is_per_share: bool):
        def _scale(series):
            if is_per_share:
                return [None if v is None else float(v) for v in series]
            return [None if v is None else float(v) * scale for v in series]

        if mode == "first_match":
            merged = None
            for alias in items_or_slots:
                entries = lookup.get(normalize_name(alias))
                if not entries:
                    continue
                for _, series in entries:
                    scaled = _scale(series)
                    if _series_has_value(scaled):
                        merged = _coalesce_series(merged, scaled)
                        if all(v is not None for v in merged):
                            return merged
            return merged

        if mode == "sum":
            merged = None
            seen_raw = set()
            for alias in items_or_slots:
                entries = lookup.get(normalize_name(alias))
                if not entries:
                    continue
                for raw_name, series in entries:
                    if raw_name in seen_raw:
                        continue
                    scaled = _scale(series)
                    if _series_has_value(scaled):
                        seen_raw.add(raw_name)
                        merged = _sum_series(merged, scaled)
            return merged

        if mode == "sum_slots":
            merged = None
            for slot in items_or_slots:
                slot_val = self._eval_income_group("first_match", slot, lookup, scale, is_per_share)
                if _series_has_value(slot_val):
                    merged = _sum_series(merged, slot_val)
            return merged

        return None

    def _eval_balance_group(self, mode: str, items_or_slots, lookup: dict, scale: float):
        """返回 (value, matched_raw_names) 或 (None, set())。"""
        if mode == "first_match":
            for alias in items_or_slots:
                entries = lookup.get(normalize_name(alias))
                if not entries:
                    continue
                for raw_name, val in entries:
                    if val is not None:
                        return float(val) * scale, {raw_name}
            return None, set()

        if mode == "sum":
            total = 0.0
            matched = set()
            for alias in items_or_slots:
                entries = lookup.get(normalize_name(alias))
                if not entries:
                    continue
                for raw_name, val in entries:
                    if raw_name in matched or val is None:
                        continue
                    total += float(val) * scale
                    matched.add(raw_name)
            return (total, matched) if matched else (None, set())

        if mode == "sum_slots":
            total = 0.0
            matched = set()
            for slot in items_or_slots:
                val, m_raw = self._eval_balance_group("first_match", slot, lookup, scale)
                if val is not None and not (m_raw & matched):
                    total += val
                    matched.update(m_raw)
            return (total, matched) if matched else (None, set())

        return None, set()

    def _resolve_income_account(self, standard: str, rule: dict, lookup: dict, scale: float):
        is_per_share = standard in PER_SHARE_ACCOUNTS
        strategy = rule["strategy"]
        res = None
        if strategy == "first_match":
            res = self._eval_income_group("first_match", rule["aliases"], lookup, scale, is_per_share)
        elif strategy == "sum":
            res = self._eval_income_group("sum", rule["items"], lookup, scale, is_per_share)
        elif strategy == "sum_slots":
            res = self._eval_income_group("sum_slots", rule["slots"], lookup, scale, is_per_share)
        elif strategy == "fallback_groups":
            for grp in rule["groups"]:
                payload = grp["slots"] if grp["mode"] == "sum_slots" else grp["items"]
                cand = self._eval_income_group(grp["mode"], payload, lookup, scale, is_per_share)
                if _series_has_value(cand):
                    res = cand
                    break
        if res is not None and rule.get("abs_value"):
            res = [None if v is None else abs(v) for v in res]
        return res

    def _resolve_balance_account(self, rule: dict, lookup: dict, scale: float):
        strategy = rule["strategy"]
        if strategy == "first_match":
            return self._eval_balance_group("first_match", rule["aliases"], lookup, scale)
        if strategy == "sum":
            return self._eval_balance_group("sum", rule["items"], lookup, scale)
        if strategy == "sum_slots":
            return self._eval_balance_group("sum_slots", rule["slots"], lookup, scale)
        if strategy == "fallback_groups":
            for grp in rule["groups"]:
                payload = grp["slots"] if grp["mode"] == "sum_slots" else grp["items"]
                val, matched = self._eval_balance_group(grp["mode"], payload, lookup, scale)
                if val is not None:
                    return val, matched
        return None, set()

    def standardize(self, raw: RawFinancials) -> StandardFinancials:
        scale = raw.unit_scale or 1.0
        income_lookup = self._build_norm_lookup(raw.income)
        balance_lookup = self._build_norm_lookup(raw.balance)

        income = {}
        for standard in INCOME_ACCOUNTS:
            rule = self._rules.get(standard)
            if not rule:
                continue
            resolved = self._resolve_income_account(standard, rule, income_lookup, scale)
            if _series_has_value(resolved):
                income[standard] = resolved

        balance = {}
        debt_matched_raw = set()
        for standard in BALANCE_ACCOUNTS:
            rule = self._rules.get(standard)
            if not rule:
                continue
            val, matched = self._resolve_balance_account(rule, balance_lookup, scale)
            if val is not None:
                balance[standard] = val
                if standard == "debt":
                    debt_matched_raw = matched

        # IFRS-16 租赁负债计入有息负债：避免与 Total Debt 或已匹配的融资租赁行重复叠加
        if self.debt_includes_lease:
            total_debt_aliases = {normalize_name("Total Debt"), normalize_name("有息负债")}
            already_total_debt = any(normalize_name(r) in total_debt_aliases for r in debt_matched_raw)
            if not already_total_debt:
                lease_total = 0.0
                lease_found = False
                for raw_name, value in raw.balance.items():
                    if value is None or raw_name in debt_matched_raw:
                        continue
                    if self.is_lease_account(raw_name):
                        lease_total += float(value) * scale
                        lease_found = True
                if lease_found:
                    balance["debt"] = balance.get("debt", 0.0) + lease_total

        derived = []
        self._derive_series(income, derived)
        self._derive_shares_from_eps(income, balance, derived)

        length = max((len(s) for s in income.values()), default=0)
        if raw.period_labels and len(raw.period_labels) == length:
            periods = list(raw.period_labels)
        else:
            periods = [f"FY-{length - i}" for i in range(length)]

        return StandardFinancials(
            market=raw.market or self.market,
            ticker=raw.ticker,
            currency=raw.currency,
            quote_currency=raw.quote_currency,
            source=raw.source,
            periods=periods,
            income=income,
            balance=balance,
            price=raw.price,
            derived=derived,
            sector=raw.sector,
            industry=raw.industry,
            raw_market_cap=raw.raw_market_cap,
            adr_ratio=raw.adr_ratio or 1.0,
        )

    def _derive_series(self, income: dict, derived_log: list) -> None:
        for _ in range(3):
            added = []
            for target, deps, fn in DERIVATION_RULES:
                if target in income and _series_has_value(income[target]):
                    continue
                if not all(d in income and _series_has_value(income[d]) for d in deps):
                    continue
                length = min(len(income[d]) for d in deps)
                series = []
                for i in range(length):
                    row = {
                        name: income[name][i]
                        for name in income
                        if len(income[name]) > i and income[name][i] is not None
                    }
                    if all(d in row for d in deps):
                        try:
                            series.append(float(fn(row)))
                        except (TypeError, KeyError):
                            series.append(None)
                    else:
                        series.append(None)
                if _series_has_value(series):
                    income[target] = series
                    added.append(target)
            if not added:
                break
            derived_log.extend(added)

    @staticmethod
    def _latest_value(income: dict, account: str):
        for value in reversed(income.get(account, [])):
            if value is not None:
                return value
        return None

    def _derive_shares_from_eps(self, income: dict, balance: dict, derived_log: list) -> None:
        if "shares_diluted" in balance and balance["shares_diluted"]:
            return
        eps = self._latest_value(income, "eps_diluted")
        net_income = self._latest_value(income, "net_income")
        if eps is None or eps <= 0 or net_income is None or net_income <= 0:
            return
        balance["shares_diluted"] = net_income / eps
        derived_log.append("shares_diluted")
