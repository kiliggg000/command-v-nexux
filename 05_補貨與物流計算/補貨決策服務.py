"""Per-SKU replenishment, rule resolution and container feasibility.

Reuses:
- 補貨計算審計版.plan  for horizon, raw indent, case rounding and the weekly ledger
- 採購裝櫃與運輸計算審計版.palletize / load for pallet and container geometry
  when carton/pallet/container specifications are supplied.
"""

from __future__ import annotations

import json
import math

from 規劃共用工具 import now_iso
from 規劃資料契約 import HARD_BLOCK_ALERTS, RULE_TYPES, RuleRecord
from 需求預測服務 import recommend_safety, window_total
import 補貨計算審計版 as core

CONTAINER_RULE_TYPES = ("cbm_per_case", "weight_per_case", "cases_per_pallet", "max_cases_per_container")
GROUP_RULE_TYPES = ("max_cbm_per_container", "max_weight_per_container", "container_pallets", "mix_allowed")


def _eff_week(text):
    """Effective week from a rule field: '5' -> 5; ISO date -> ISO week number; blank -> None."""
    s = str(text or "").strip()
    if not s:
        return None
    try:
        v = float(s)
        return int(v) if 1 <= v <= 53 else None
    except ValueError:
        pass
    try:
        from datetime import date
        d = date.fromisoformat(s[:10])
        wk = int(d.isocalendar()[1])
        return wk if 1 <= wk <= 53 else None
    except Exception:
        return None


class RuleBook:
    """Rule resolution by scope precedence: sku > brand > supplier_coo > supplier > global."""

    def __init__(self, rules):
        self.rules: list[RuleRecord] = []
        for r in rules:
            if isinstance(r, RuleRecord):
                self.rules.append(r)
            else:
                data = {k: r.get(k, "") for k in RuleRecord.__dataclass_fields__}
                try:
                    data["value"] = float(data["value"])
                except (TypeError, ValueError):
                    data["value"] = 0.0
                try:
                    data["source_row"] = int(float(data.get("source_row") or 0))
                except (TypeError, ValueError):
                    data["source_row"] = 0
                self.rules.append(RuleRecord(**data))
        self._index = {}
        for r in self.rules:
            self._index.setdefault((r.rule_type, r.scope_type), []).append(r)

    def _match(self, r: RuleRecord, sku, supplier, coo, brand, container, week=None):
        if r.status != "confirmed":
            return False
        if container and r.container and r.container != container:
            return False
        if week is not None:
            ef, et = _eff_week(r.effective_from), _eff_week(r.effective_to)
            if ef is not None and week < ef:
                return False
            if et is not None and week > et:
                return False
        if r.scope_type == "sku":
            return r.sku == sku
        if r.scope_type == "brand":
            return bool(brand) and r.brand == brand
        if r.scope_type == "supplier":
            return bool(supplier) and r.supplier == supplier
        if r.scope_type == "supplier_coo":
            return r.supplier == supplier and (not r.coo or r.coo.lower() == (coo or "").lower())
        if r.scope_type == "global":
            return True
        return False

    def matches(self, rule_type, sku="", supplier="", coo="", brand="", container="", scopes=None, week=None):
        out = []
        for scope in (scopes or ("sku", "brand", "supplier_coo", "supplier", "global")):
            for r in self._index.get((rule_type, scope), []):
                if self._match(r, sku, supplier, coo, brand, container, week):
                    out.append(r)
        return out

    def get(self, rule_type, sku="", supplier="", coo="", brand="", container="", scopes=None, week=None):
        found = self.matches(rule_type, sku=sku, supplier=supplier, coo=coo, brand=brand, container=container,
                             scopes=scopes, week=week)
        return found[0] if found else None

    def unconfirmed(self, rule_type, sku="", supplier="", coo="", brand="", container="", week=None):
        """Unconfirmed/provisional rules that would have applied (used for DATA_INVALID alerts)."""
        out = []
        for r in self.rules:
            if r.rule_type != rule_type or r.status in ("confirmed", "superseded", "disabled"):
                continue
            if container and r.container and r.container != container:
                continue
            if week is not None:
                ef, et = _eff_week(r.effective_from), _eff_week(r.effective_to)
                if (ef is not None and week < ef) or (et is not None and week > et):
                    continue
            if r.scope_type == "sku" and r.sku == sku:
                out.append(r)
            elif r.scope_type == "brand" and brand and r.brand == brand:
                out.append(r)
            elif r.scope_type == "supplier" and r.supplier == supplier:
                out.append(r)
            elif r.scope_type == "supplier_coo" and r.supplier == supplier and (
                    not r.coo or r.coo.lower() == (coo or "").lower()):
                out.append(r)
            elif r.scope_type == "global":
                out.append(r)
        return out


# ---------------------------------------------------------------- containers
def _geometry(entries, specs, container_type="20ft"):
    """Pallet/container geometry using the audited loader. Returns (ok, reasons, bins).

    ``skipped`` lists SKUs of the group that have no carton spec: the geometry dimension is then
    only partially checked and the caller must report it as unchecked, never as valid.
    """
    from 採購裝櫃與運輸計算審計版 import palletize, load
    specs = specs or {}
    pallet = specs.get("pallet")
    container = specs.get("container")
    if isinstance(specs.get("containers"), dict):
        container = specs["containers"].get(container_type) or container
    cartons = specs.get("cartons") or {}
    if not isinstance(cartons, dict):
        cartons = {}
    if not pallet or not container:
        return None
    reasons, bins, skipped = [], [], []
    for e in entries:
        carton = cartons.get(e["sku"])
        if not carton:
            skipped.append(e["sku"])
            continue
        if not e.get("cases"):
            continue
        try:
            pallets = [dict(p, SKU=e["sku"]) for p in palletize(e["cases"], e.get("case_pack") or 1, carton, pallet)]
            bins.extend(load(pallets, pallet, container))
        except (ValueError, KeyError, TypeError) as exc:
            reasons.append(f"{e['sku']}: {exc}")
    return {"ok": not reasons, "reasons": reasons, "bins": len(bins), "skipped": skipped}


def plan_group(entries, rules: RuleBook, container="20ft", specs=None, week=None):
    """Container plan for one supplier x COO group from confirmed rules."""
    active = [e for e in entries if (e.get("cases") or 0) > 0]
    total_cases = sum(e["cases"] for e in active)
    total_cbm = sum(e["cases"] * (e.get("cbm_per_case") or 0) for e in active)
    total_weight = sum(e["cases"] * (e.get("weight_per_case") or 0) for e in active)
    has_cbm = bool(active) and all(e.get("cbm_per_case") is not None for e in active) and any(
        e.get("cbm_per_case") is not None for e in active)
    has_weight = bool(active) and all(e.get("weight_per_case") is not None for e in active) and any(
        e.get("weight_per_case") is not None for e in active)
    total_pallets = 0.0
    has_pallets = bool(active)
    for e in active:
        cpp = e.get("cases_per_pallet")
        if not cpp:
            has_pallets = False
            break
        total_pallets += math.ceil(e["cases"] / cpp)
    supplier = active[0].get("supplier", "") if active else ""
    coo = active[0].get("coo", "") if active else ""
    max_cbm = rules.get("max_cbm_per_container", supplier=supplier, coo=coo, container=container, week=week)
    max_weight = rules.get("max_weight_per_container", supplier=supplier, coo=coo, container=container, week=week)
    pallet_cap = rules.get("container_pallets", supplier=supplier, coo=coo, container=container, week=week)
    max_cbm_val = max_cbm.value if max_cbm else None
    max_weight_val = max_weight.value if max_weight else None
    pallet_cap_val = pallet_cap.value if pallet_cap else None

    checked, unchecked, needs, invalid_reasons = [], [], [], []
    fill = None
    utilisation = {}
    if has_cbm and max_cbm_val:
        checked.append("cbm")
        needs.append(("cbm", math.ceil(total_cbm / max_cbm_val)))
    else:
        unchecked.append("cbm")
    if has_weight and max_weight_val:
        checked.append("weight")
        needs.append(("weight", math.ceil(total_weight / max_weight_val)))
    else:
        unchecked.append("weight")
    if has_pallets and pallet_cap_val:
        checked.append("pallets")
        needs.append(("pallets", math.ceil(total_pallets / pallet_cap_val)))
    else:
        unchecked.append("pallets")
    # per-SKU max cases per container: case-equivalents across the group; checked only when every
    # ordered SKU of the group has a limit (same rule as cbm / weight / pallets)
    case_equiv = 0.0
    cases_checked = bool(active)
    for e in active:
        limit = e.get("max_cases_per_container")
        if not limit:
            cases_checked = False
            break
        case_equiv += e["cases"] / limit
    if cases_checked:
        checked.append("cases")
        needs.append(("cases", math.ceil(case_equiv)))
    else:
        unchecked.append("cases")
    # no checkable dimension -> container count is not assessable (never a placeholder "1")
    if not active:
        containers = 0
    elif needs:
        containers = max(n for _, n in needs)
    else:
        containers = None
    if has_cbm and max_cbm_val and containers:
        fill = total_cbm / (max_cbm_val * containers)
        utilisation["cbm"] = round(total_cbm / (max_cbm_val * containers), 4)
    if has_weight and max_weight_val and containers:
        utilisation["weight"] = round(total_weight / (max_weight_val * containers), 4)
    if has_pallets and pallet_cap_val and containers:
        utilisation["pallets"] = round(total_pallets / (pallet_cap_val * containers), 4)
    if cases_checked and containers:
        utilisation["cases"] = round(case_equiv / containers, 4)
    if fill is None and cases_checked and total_cases and containers and case_equiv:
        fill = (total_cases / case_equiv) / containers
    geometry = _geometry(active, specs or {}, container)
    geometry_skipped = []
    if geometry is None:
        unchecked.append("geometry")
    elif geometry["skipped"]:
        # some ordered SKU has no carton spec -> geometry is only partially checked: never "valid"
        geometry_skipped = geometry["skipped"]
        unchecked.append("geometry")
        if not geometry["ok"]:
            invalid_reasons.extend(geometry["reasons"])
    else:
        checked.append("geometry")
        if not geometry["ok"]:
            invalid_reasons.extend(geometry["reasons"])
    for e in active:
        cpp = e.get("cases_per_pallet")
        if cpp and e.get("weight_per_case") and max_weight_val:
            pallet_weight = cpp * e["weight_per_case"]
            if pallet_weight > max_weight_val:
                invalid_reasons.append(
                    f"{e['sku']}: pallet weight {pallet_weight:g} kg exceeds container limit {max_weight_val:g} kg")
        if cpp and e.get("cbm_per_case") and max_cbm_val:
            pallet_cbm = cpp * e["cbm_per_case"]
            if pallet_cbm > max_cbm_val:
                invalid_reasons.append(
                    f"{e['sku']}: pallet CBM {pallet_cbm:g} exceeds container CBM {max_cbm_val:g}")
    return {
        "supplier": supplier, "coo": coo, "container_type": container,
        "containers": containers,
        "total_cases": total_cases, "total_cbm": round(total_cbm, 4), "total_weight": round(total_weight, 2),
        "total_pallets": total_pallets if has_pallets else None,
        "dimensions": [{"name": name, "containers": n} for name, n in needs],
        "utilisation": utilisation,
        "checked": checked, "unchecked": unchecked,
        "fill_rate": None if fill is None else round(min(1.0, fill), 4),
        "invalid": bool(invalid_reasons), "invalid_reasons": invalid_reasons,
        "capacities": {"max_cbm": max_cbm_val, "max_weight": max_weight_val, "container_pallets": pallet_cap_val},
        "geometry_bins": None if geometry is None or geometry["skipped"] else geometry["bins"],
        "geometry_skipped": geometry_skipped,
    }


# ---------------------------------------------------------------- replenishment
def _ceil_div(a, b):
    if b <= 0:
        return 0
    return int(math.ceil(max(0.0, a) / b - 1e-9))


def _event_map(events):
    """sku -> {week: net arrival units}.

    PO / GIT / RECEIPT that share a non-empty reference (``source``) are the same shipment in
    different states and count once (RECEIPT beats GIT beats PO). ADJUST is signed and applied
    in its own week.
    """
    chosen = {}
    adjusts = {}
    for idx, e in enumerate(events):
        kind = str(e.get("kind", "")).upper()
        if kind not in ("PO", "GIT", "RECEIPT", "ADJUST"):
            continue
        try:
            week = int(float(e.get("week") or 0))
            qty = float(e.get("qty") or 0)
        except (TypeError, ValueError):
            continue
        if not (1 <= week <= 52):
            continue
        sku = str(e.get("sku", ""))
        if kind == "ADJUST":
            if qty != 0:
                adjusts.setdefault(sku, {})
                adjusts[sku][week] = adjusts[sku].get(week, 0.0) + qty
            continue
        if qty <= 0:
            continue
        ref = str(e.get("source") or "").strip()
        key = (sku, ref) if ref and ref != "manual" else (sku, f"__row__{idx}:{e.get('event_id', '')}")
        prio = {"PO": 1, "GIT": 2, "RECEIPT": 3}[kind]
        cur = chosen.get(key)
        if cur is None or prio > cur[0]:
            chosen[key] = (prio, week, qty)
    out = {}
    for (sku, _key), (_prio, week, qty) in chosen.items():
        out.setdefault(sku, {})
        out[sku][week] = out[sku].get(week, 0.0) + qty
    for sku, by_week in adjusts.items():
        out.setdefault(sku, {})
        for week, qty in by_week.items():
            out[sku][week] = out[sku].get(week, 0.0) + qty
    return out


def _dedupe_alerts(alerts):
    seen, out = set(), []
    for a in alerts:
        key = (a["code"], a["message"])
        if key in seen:
            continue
        seen.add(key)
        out.append(a)
    return out


def _cost_detail(line):
    d = line.get("cost_detail")
    if isinstance(d, dict):
        return dict(d)
    try:
        return json.loads(d) if d not in ("", None) else {}
    except (TypeError, ValueError):
        return {}


def _set_cost(line, key, value):
    detail = _cost_detail(line)
    detail[key] = value
    line["cost_detail"] = json.dumps({k: (None if v is None else round(float(v), 2)) for k, v in detail.items()})
    vals = [float(v) for v in detail.values() if v is not None]
    line["cost_total"] = round(sum(vals), 2) if vals else None


def _base_line(sku, supplier, coo, brand, decision_week, now):
    """A zeroed line used when the calculation cannot produce quantities (never drop the SKU)."""
    return {
        "run_id": "", "sku": sku, "supplier": supplier, "coo": coo, "brand": brand,
        "lead_weeks": 0, "review_weeks": 0, "safety_weeks": 0, "safety_source": "", "safety_ai": "",
        "horizon_weeks": 0, "decision_week": decision_week, "window_start": decision_week,
        "window_end": decision_week, "clipped": 0, "forecast_total": 0.0, "stock": 0.0, "reserved": 0.0,
        "available": 0.0, "timely_inbound": 0.0, "raw_indent": 0.0, "case_pack": 0.0, "cases": 0,
        "final_cases": 0, "final_units": 0, "order_week": decision_week, "first_empty_week": None,
        "first_shortage_week": None, "first_need_week": None, "band_first_shortage_week": None,
        "woc": None, "stock_value": None, "alerts": "[]", "blocking": 1, "moq_rule": "",
        "mov_status": "not_applicable", "mov_rule": "", "group_key": f"{supplier}|{coo}",
        "group_cases": 0, "group_value": 0.0, "cost_total": None, "cost_detail": "{}",
        "container_group": f"{supplier}|{coo}", "container_plan": "{}", "safety_min": 0,
        "safety_source_min": "", "review_source": "", "band_high_total": 0.0, "exposure_total": 0.0,
        "ledger": [], "forecast": {}, "forecast_ai": {}, "forecast_ai_source": {}, "override_meta": {},
        "wac": None, "band": 0.0, "created_at": now, "lead_source": "", "case_pack_source": "",
        "rule_ids": [], "group_topup_cases": 0,
    }


REVIEW_CYCLE_BASIS = "group_weekly_units"


def recommend_review_cycles(master, forecasts, policy) -> dict:
    """Recommended review cycle per supplier x COO group (whole weeks), with its evidence.

    A supplier ships the SKUs of one COO on a single cycle, so the recommendation is made per
    supplier x COO group from the group's weekly demand level: the sum over the group's SKUs of the
    mean AI forecast over weeks 1..52. High-volume groups are recommended a shorter cycle, low-volume
    groups a longer one. Thresholds and cycle lengths are policy parameters (registry). The result is
    advice only: the value applied to a SKU is stored in sku_settings and a planner-set value wins.
    """
    high_units = float(policy.get("review_cycle_high_units", 2000))
    mid_units = float(policy.get("review_cycle_mid_units", 500))
    high_weeks = int(policy.get("review_cycle_high_weeks", 2))
    mid_weeks = int(policy.get("review_cycle_mid_weeks", 3))
    low_weeks = int(policy.get("review_cycle_low_weeks", 4))
    rule = (f">= {high_units:g} units/week -> {high_weeks} weeks; "
            f">= {mid_units:g} -> {mid_weeks} weeks; else {low_weeks} weeks")
    groups = {}
    for m in master:
        groups.setdefault(f"{m.get('supplier', '')}|{m.get('coo', '')}", []).append(m)
    out = {}
    for key in sorted(groups):
        members = groups[key]
        supplier, coo = key.split("|", 1)
        level, observed = 0.0, 0
        for m in members:
            vec = forecasts.get(m["sku"], {}) or {}
            vals = []
            for w in range(1, 53):
                rec = vec.get(w) if isinstance(vec.get(w), dict) else None
                v = rec.get("ai") if isinstance(rec, dict) else None
                if v is not None:
                    try:
                        vals.append(float(v))
                    except (TypeError, ValueError):
                        pass
            if vals:
                level += sum(vals) / len(vals)
                observed += 1
        if observed == 0:
            out[key] = {"group": key, "supplier": supplier, "coo": coo, "review_weeks": None,
                        "basis": "no_forecast", "group_weekly_units": None, "sku_count": len(members),
                        "skus_with_forecast": 0, "source": "not_estimable",
                        "rule": "no estimable forecast in the group; the policy default is used"}
            continue
        level = round(level, 1)
        if level >= high_units:
            weeks, band = high_weeks, "high"
        elif level >= mid_units:
            weeks, band = mid_weeks, "mid"
        else:
            weeks, band = low_weeks, "low"
        out[key] = {"group": key, "supplier": supplier, "coo": coo, "review_weeks": weeks,
                    "basis": REVIEW_CYCLE_BASIS, "group_weekly_units": level, "sku_count": len(members),
                    "skus_with_forecast": observed, "source": "ai_recommended_provisional",
                    "volume_band": band, "rule": rule}
    return out


def compute_plan(master, settings, forecasts, overrides, rules: RuleBook, policy, events, now=None,
                 specs=None):
    now = now or now_iso()
    band = float(policy.get("band", 0.20))
    review_default = int(policy.get("review_weeks_default", 2))
    review_recs = recommend_review_cycles(master, forecasts, policy)
    safety_default = int(policy.get("safety_min_weeks_default", 1))
    container_type = policy.get("container_type", "20ft") or "20ft"
    rates = policy.get("rates", {}) or {}
    events_by_sku = _event_map(events)

    lines = []
    contexts = {}
    for m in master:
        sku = m["sku"]
        st = settings.get(sku, {})
        alerts = []

        def alert(code, message, blocking=None):
            alerts.append({"code": code, "message": message,
                           "blocking": code in HARD_BLOCK_ALERTS if blocking is None else blocking})

        supplier, coo, brand = m.get("supplier", ""), m.get("coo", ""), m.get("brand", "")
        try:
            lead_days = float(m.get("lead_days"))
        except (TypeError, ValueError):
            lead_days = None
        try:
            case_pack = float(m.get("case_pack"))
        except (TypeError, ValueError):
            case_pack = None
        lead_source = "override" if str(m.get("master_override", "")) == "1" else "master"
        case_pack_source = lead_source
        if lead_days is None or lead_days <= 0:
            alert("DATA_INVALID", f"{sku}: Leadtime (Days) missing or invalid (fallback 7 days used)")
            lead_days = 7.0
            lead_source = "fallback"
        lead_weeks = int(math.ceil(lead_days / 7.0))
        if case_pack is None or case_pack <= 0:
            alert("DATA_INVALID", f"{sku}: Case pack (Split x Inner) missing or invalid (fallback 1 used)")
            case_pack = 1.0
            case_pack_source = "fallback"

        review_weeks = st.get("review_weeks")
        if review_weeks not in (None, ""):
            review_source = "planner"
            review_weeks = int(review_weeks)
        else:
            rec = review_recs.get(f"{supplier}|{coo}")
            if rec and rec["review_weeks"] is not None:
                review_weeks, review_source = int(rec["review_weeks"]), "ai_recommended_provisional"
                alert("PROVISIONAL_ESTIMATE",
                      f"Review weeks {review_weeks} is a provisional AI recommendation for {supplier}|{coo} "
                      f"(group demand {rec['group_weekly_units']:g} units/week over {rec['sku_count']} SKU(s)); "
                      "set Review weeks on the SKU to override", False)
            else:
                review_weeks, review_source = review_default, "default_provisional"
        safety_min = st.get("safety_min_weeks")
        safety_source_min = "planner" if safety_min not in (None, "") else "default_provisional"
        safety_min = int(safety_min) if safety_min not in (None, "") else safety_default
        decision_week = int(st.get("decision_week") or 1)
        if not (1 <= decision_week <= 52):
            decision_week = 1
        stock = float(st.get("stock") or 0.0)
        reserved = float(st.get("reserved") or 0.0)
        stock_confirmed = st.get("stock_confirmed", "1") not in (False, "0", "False", 0)
        if not stock_confirmed:
            alert("DATA_INVALID", f"{sku}: stock state not confirmed (needs input)")
        available = max(0.0, stock - reserved)
        wac = st.get("wac")
        wac = float(wac) if wac not in (None, "") else None
        delisted = str(m.get("delisted", "")).strip().lower() in ("1", "true", "yes", "y")

        ai_vec = forecasts.get(sku, {})
        ov = overrides.get(sku, {}) or {}
        f, ai_vals, ai_src, override_meta = {}, {}, {}, {}
        missing_weeks, sources = [], set()
        for w in range(1, 53):
            rec = ai_vec.get(w) if isinstance(ai_vec.get(w), dict) else {}
            ai_v = rec.get("ai")
            ai_vals[w] = None if ai_v is None else float(ai_v)
            ai_src[w] = rec.get("source", "")
            if w in ov:
                entry = ov[w]
                if isinstance(entry, dict):
                    f[w] = float(entry.get("value", 0.0))
                    override_meta[str(w)] = {"value": f[w], "reason": entry.get("reason", ""),
                                             "override_id": entry.get("override_id", "")}
                else:
                    f[w] = float(entry)
                    override_meta[str(w)] = {"value": f[w], "reason": "", "override_id": ""}
            elif ai_v is not None:
                f[w] = float(ai_v)
                sources.add(rec.get("source", ""))
            else:
                missing_weeks.append(w)
                f[w] = 0.0
        if missing_weeks:
            alert("DATA_INVALID", f"{sku}: forecast not estimable for weeks {missing_weeks[:5]}")
        if any(s in ("pns_fallback", "mean_fallback") for s in sources) and not ov:
            alert("PROVISIONAL_ESTIMATE", "Forecast falls back to a provisional source for some weeks", False)

        exposure_len = lead_weeks + review_weeks
        exposure_total = window_total(f, decision_week, exposure_len)
        safety_ai = recommend_safety(f, decision_week, lead_weeks, review_weeks, safety_min, band)
        if safety_ai is None:
            safety_weeks, safety_source = safety_min, "human_minimum_insufficient"
        elif safety_ai > safety_min:
            safety_weeks, safety_source = safety_ai, "ai_recommended_provisional"
        else:
            safety_weeks, safety_source = safety_min, "human_minimum"
        if safety_source != "human_minimum":
            alert("PROVISIONAL_ESTIMATE", f"Safety weeks {safety_weeks} is a provisional AI estimate", False)

        horizon = lead_weeks + review_weeks + safety_weeks
        raw_end = decision_week + horizon - 1
        window_end = min(52, raw_end)
        clipped = raw_end > 52
        if clipped:
            alert("HORIZON_CLIPPED", f"Horizon reaches week {raw_end}; clipped to week 52", False)
        window_weeks = max(0, window_end - decision_week + 1)

        inbound = events_by_sku.get(sku, {})
        receipts = []
        for i, (w, q) in enumerate(sorted(inbound.items())):
            if q > 0:
                receipts.append((f"EVT{i}", "RECEIPT", "实际", w, q))
            elif q < 0:
                receipts.append((f"EVT{i}", "ADJUST", "实际", w, q))
        try:
            base = core.plan(f, stock, reserved, lead_days, review_weeks, safety_weeks, 0, case_pack,
                             receipts, start_week=decision_week, horizon_weeks=52, lost_sales=True)
        except ValueError as exc:
            alert("DATA_INVALID", f"{sku}: {exc}")
            line = _base_line(sku, supplier, coo, brand, decision_week, now)
            line["alerts"] = json.dumps(_dedupe_alerts(alerts), ensure_ascii=False)
            line["blocking"] = 1
            line["band"] = band
            lines.append(line)
            continue
        lead_weeks = base["交期周"]
        demand_total = base["需求"]
        timely_inbound = base["及时到货"]
        raw_indent = max(0.0, base["原始件"])
        cases = base["建议箱"] if raw_indent > 0 else 0

        # rule conflicts (two confirmed rules for the same key block the SKU)
        rule_ids = []
        for rtype, scopes in (("moq", ("sku", "brand")), ("mov", ("sku", "brand")), ("wac", ("sku", "brand"))):
            found = rules.matches(rtype, sku=sku, supplier=supplier, coo=coo, brand=brand,
                                  container=container_type, scopes=scopes, week=decision_week)
            if len(found) > 1:
                alert("DATA_INVALID", f"{sku}: conflicting {rtype} rules "
                                      f"({', '.join(r.rule_id for r in found)}); resolve before planning")

        moq_rule = rules.get("moq", sku=sku, supplier=supplier, coo=coo, brand=brand,
                             scopes=("sku", "brand"), week=decision_week)
        if moq_rule and cases > 0:
            cases = max(cases, int(math.ceil(moq_rule.value - 1e-9)))
            rule_ids.append(moq_rule.rule_id)
        mov_rule = rules.get("mov", sku=sku, supplier=supplier, coo=coo, brand=brand,
                             scopes=("sku", "brand"), week=decision_week)
        wac_rule = rules.get("wac", sku=sku, supplier=supplier, coo=coo, brand=brand,
                             scopes=("sku", "brand"), week=decision_week)
        if wac is None and wac_rule:
            wac = wac_rule.value
            rule_ids.append(wac_rule.rule_id)
        mov_status = "not_applicable"
        if mov_rule and cases > 0:
            if wac is None or wac <= 0:
                mov_status = "not_assessed"
                alert("DATA_INVALID", f"{sku}: MOV {mov_rule.value:g} cannot be assessed without WAC")
            else:
                value = cases * case_pack * wac
                if value < mov_rule.value:
                    cases += _ceil_div(mov_rule.value - value, case_pack * wac)
                    if moq_rule:
                        cases = max(cases, int(math.ceil(moq_rule.value - 1e-9)))
                    mov_status = "topped_up"
                else:
                    mov_status = "met"
                rule_ids.append(mov_rule.rule_id)
        elif mov_rule:
            mov_status = "not_applicable"

        if delisted:
            if cases > 0:
                cases = 0
            remaining = stock + sum(q for q in inbound.values() if q > 0)
            if remaining > 0:
                alert("DELISTED_WITH_STOCK", f"{sku}: delisted; no new order while {remaining:g} units "
                                             f"of stock/inbound remain", False)

        # what-if / scenario "exact cases": applied before the ledger, band ledger, costs and the
        # container plan are built, so every derived number describes the forced quantity
        exact = st.get("_exact_cases")
        if exact not in (None, ""):
            try:
                cases = max(0, int(exact))
            except (TypeError, ValueError):
                alert("DATA_INVALID", f"{sku}: exact cases must be an integer")

        # unconfirmed / provisional rules of any type that would apply
        for rtype in RULE_TYPES:
            bad = rules.unconfirmed(rtype, sku=sku, supplier=supplier, coo=coo, brand=brand,
                                    container=container_type, week=decision_week)
            if bad:
                alert("DATA_INVALID", f"{sku}: rule {rtype} from row {bad[0].source_row} is "
                                      f"{bad[0].status or 'unconfirmed'} ({bad[0].note or 'needs confirmation'})")

        # ledger including the new order arriving at decision_week + L
        order_units = cases * case_pack
        receipts2 = list(receipts)
        if cases > 0 and decision_week + lead_weeks <= 52:
            receipts2.append(("NEW", "PO", "预计", decision_week + lead_weeks, order_units))
        try:
            full = core.plan(f, stock, reserved, lead_days, review_weeks, safety_weeks, 0, case_pack,
                             receipts2, start_week=decision_week, horizon_weeks=52, lost_sales=True)
        except ValueError as exc:
            alert("DATA_INVALID", f"{sku}: {exc}")
            line = _base_line(sku, supplier, coo, brand, decision_week, now)
            line["alerts"] = json.dumps(_dedupe_alerts(alerts), ensure_ascii=False)
            line["blocking"] = 1
            line["band"] = band
            lines.append(line)
            continue
        ledger = [{"week": r["周"], "opening": round(r["期初"], 2), "arrival": round(r["到货"], 2),
                   "demand": round(r["需求"], 2), "closing": round(r["期末"], 2), "lost": round(r["流失"], 2)}
                  for r in full["明细"]]
        first_shortage = full["缺货周"]
        first_empty = None
        total_lost, holding_units = 0.0, 0.0
        for row in full["明细"]:
            if first_empty is None and row["期末"] <= 0 and row["需求"] > 0:
                first_empty = row["周"]
            total_lost += row["流失"]
            holding_units += row["期末"]
        if first_empty is not None:
            alert("EMPTY", f"Stock reaches zero at week {first_empty} under agreed demand", False)

        # OOS_RISK: upper-band demand path over the L+R exposure window (same ledger, same order)
        band_first = None
        exposure_end = min(52, decision_week + lead_weeks + review_weeks - 1)
        try:
            f_up = {w: (1.0 + band) * f[w] for w in range(1, 53)}
            full_up = core.plan(f_up, stock, reserved, lead_days, review_weeks, safety_weeks, 0, case_pack,
                                receipts2, start_week=decision_week, horizon_weeks=52, lost_sales=True)
            for row in full_up["明细"]:
                if decision_week <= row["周"] <= exposure_end and row["流失"] > 0:
                    band_first = row["周"]
                    break
        except ValueError as exc:
            alert("DATA_INVALID", f"{sku}: upper-band ledger failed: {exc}")
        if band_first is not None:
            alert("OOS_RISK", f"Upper-band demand (+{band:.0%}) loses sales at week {band_first} inside the "
                              f"L+R exposure window (weeks {decision_week}-{exposure_end})", True)

        # order week from the first shortage week under agreed demand (before the new order arrives)
        first_need = base["缺货周"]
        if first_need is None:
            order_week = decision_week
        else:
            order_week = max(1, int(first_need) - lead_weeks - review_weeks)
        if decision_week > order_week:
            alert("LATE_ORDER", f"Order week {order_week} is before decision week {decision_week}", False)

        avg_weekly = demand_total / window_weeks if window_weeks > 0 else 0.0
        woc = (available / avg_weekly) if avg_weekly > 0 else None

        cost_detail, purchase = {}, None
        if wac is not None and rates.get("purchase", True):
            purchase = cases * case_pack * wac
        cost_detail["purchase"] = purchase
        if rates.get("holding_per_unit_week") is not None and wac is not None:
            cost_detail["holding"] = holding_units * float(rates["holding_per_unit_week"])
        if rates.get("shortage_per_unit_week") is not None:
            cost_detail["shortage"] = total_lost * float(rates["shortage_per_unit_week"])
        if rates.get("waste_per_unit") is not None:
            cost_detail["waste"] = cases * case_pack * float(rates["waste_per_unit"])
        cost_detail["freight"] = None
        cost_detail["handling"] = None
        cost_total = None
        vals = [v for v in cost_detail.values() if v is not None]
        if vals:
            cost_total = sum(vals)
        alerts = _dedupe_alerts(alerts)
        blocking = any(a["blocking"] for a in alerts)
        lines.append({
            "run_id": "", "sku": sku, "supplier": supplier, "coo": coo, "brand": brand,
            "lead_weeks": lead_weeks, "review_weeks": review_weeks, "safety_weeks": safety_weeks,
            "safety_source": safety_source, "safety_ai": "" if safety_ai is None else safety_ai,
            "horizon_weeks": horizon, "decision_week": decision_week, "window_start": decision_week,
            "window_end": window_end, "clipped": int(clipped),
            "forecast_total": round(demand_total, 2), "stock": stock, "reserved": reserved,
            "available": round(available, 2), "timely_inbound": round(timely_inbound, 2),
            "raw_indent": round(raw_indent, 2), "case_pack": case_pack,
            "cases": cases, "final_cases": cases, "final_units": cases * case_pack,
            "order_week": order_week, "first_empty_week": first_empty, "first_shortage_week": first_shortage,
            "first_need_week": first_need, "band_first_shortage_week": band_first,
            "woc": None if woc is None else round(woc, 2),
            "stock_value": None if wac is None else round(stock * wac, 2),
            "alerts": json.dumps(alerts, ensure_ascii=False), "blocking": int(blocking),
            "moq_rule": "" if not moq_rule else moq_rule.value, "mov_status": mov_status,
            "group_key": f"{supplier}|{coo}", "group_cases": 0, "group_value": 0.0,
            "cost_total": None if cost_total is None else round(cost_total, 2),
            "cost_detail": json.dumps({k: (None if v is None else round(v, 2)) for k, v in cost_detail.items()}),
            "container_group": f"{supplier}|{coo}", "container_plan": "{}",
            "band_high_total": round((1 + band) * exposure_total, 2),
            "exposure_total": round(exposure_total, 2),
            "ledger": ledger, "mov_rule": "" if not mov_rule else mov_rule.value,
            "wac": wac, "band": band, "created_at": now,
            "forecast": {str(w): round(f[w], 2) for w in range(1, 53)},
            "forecast_ai": {str(w): (None if ai_vals[w] is None else round(ai_vals[w], 2))
                            for w in range(1, 53)},
            "forecast_ai_source": ai_src, "override_meta": override_meta,
            "review_source": review_source, "safety_min": safety_min,
            "safety_source_min": safety_source_min,
            "lead_source": lead_source, "case_pack_source": case_pack_source,
            "rule_ids": rule_ids, "group_topup_cases": 0,
        })
        contexts[sku] = {"f": f, "stock": stock, "reserved": reserved, "lead_days": lead_days,
                         "review_weeks": review_weeks, "safety_weeks": safety_weeks, "case_pack": case_pack,
                         "receipts": receipts, "decision_week": decision_week}

    _apply_groups(lines, rules, policy, container_type, specs, contexts, band)
    return lines


def _apply_groups(lines, rules, policy, container_type, specs=None, contexts=None, band=0.2):
    rates = policy.get("rates", {}) or {}
    allow_topup = bool(policy.get("allow_group_topup", False))
    by_sku = {l["sku"]: l for l in lines}
    groups = {}
    for line in lines:
        groups.setdefault(line["group_key"], []).append(line)
    for gkey, members in groups.items():
        supplier, coo = gkey.split("|", 1)
        week = max(int(m.get("decision_week") or 1) for m in members)
        active_members = [m for m in members if m["cases"] > 0]

        # container-level rule conflicts for the group
        for rtype in GROUP_RULE_TYPES:
            found = rules.matches(rtype, supplier=supplier, coo=coo, container=container_type,
                                  scopes=("supplier_coo", "supplier", "global"), week=week)
            if len(found) > 1:
                for m in members:
                    alerts = json.loads(m["alerts"])
                    alerts.append({"code": "DATA_INVALID", "blocking": True,
                                   "message": f"conflicting {rtype} rules for {supplier}/{coo}: "
                                              f"{', '.join(r.rule_id for r in found)}"})
                    m["alerts"] = json.dumps(_dedupe_alerts(alerts), ensure_ascii=False)
                    m["blocking"] = 1

        def totals():
            tc = sum(m["cases"] for m in members)
            tv = sum((m["cases"] * (m["case_pack"] or 0) * (m["wac"] or 0)) for m in members)
            for m in members:
                m["group_cases"] = tc
                m["group_value"] = round(tv, 2)
            return tc, tv

        total_cases, total_value = totals()
        topped = set()
        if total_cases > 0:
            g_moq = rules.get("moq", supplier=supplier, coo=coo, week=week,
                              scopes=("supplier_coo", "supplier", "global"))
            g_mov = rules.get("mov", supplier=supplier, coo=coo, week=week,
                              scopes=("supplier_coo", "supplier", "global"))
            if allow_topup and g_moq and total_cases < g_moq.value:
                # top up the largest line so the group reaches its MOQ (policy option; off by default)
                target = max(active_members, key=lambda m: m["cases"])
                add = int(math.ceil(g_moq.value - total_cases - 1e-9))
                target["cases"] += add
                target["group_topup_cases"] = target.get("group_topup_cases", 0) + add
                topped.add(target["sku"])
                total_cases, total_value = totals()
            if allow_topup and g_mov and total_value < g_mov.value:
                priced = [m for m in active_members if (m.get("wac") or 0) > 0]
                if priced:
                    target = max(priced, key=lambda m: m["cases"])
                    pack = target.get("case_pack") or 1
                    add = _ceil_div(g_mov.value - total_value, pack * target["wac"])
                    if add > 0:
                        target["cases"] += add
                        target["group_topup_cases"] = target.get("group_topup_cases", 0) + add
                        topped.add(target["sku"])
                        total_cases, total_value = totals()
            # a top-up changed the order quantity: rebuild that line's ledger, band ledger,
            # shortage/empty alerts and cost components with the final quantity
            for s in topped:
                _rebuild_after_topup(by_sku[s], (contexts or {}).get(s) or {}, rates, band)
            reasons = []
            if g_moq and total_cases < g_moq.value:
                reasons.append(f"group MOQ {g_moq.value:g} cases not met ({total_cases} cases)")
            if g_mov and total_value < g_mov.value:
                missing_wac = [m["sku"] for m in active_members if not (m.get("wac") or 0) > 0]
                if missing_wac:
                    msg = (f"group MOV {g_mov.value:g} cannot be assessed: WAC missing for "
                           f"{', '.join(missing_wac[:5])}")
                    for m in members:
                        a = json.loads(m["alerts"])
                        a.append({"code": "DATA_INVALID", "message": msg, "blocking": True})
                        m["alerts"] = json.dumps(_dedupe_alerts(a), ensure_ascii=False)
                        m["blocking"] = 1
                else:
                    reasons.append(f"group MOV {g_mov.value:g} not met ({total_value:,.0f})")
            if reasons:
                for m in members:
                    alerts = json.loads(m["alerts"])
                    alerts.append({"code": "MOQ_MOV_UNMET", "message": "; ".join(reasons), "blocking": True})
                    m["alerts"] = json.dumps(_dedupe_alerts(alerts), ensure_ascii=False)
                    m["blocking"] = 1

        entries = []
        for m in members:
            if m["cases"] <= 0:
                continue
            sku, brand = m["sku"], m["brand"]
            for rtype in CONTAINER_RULE_TYPES:
                found = rules.matches(rtype, sku=sku, supplier=supplier, coo=coo, brand=brand,
                                      container=container_type, week=week)
                if len(found) > 1:
                    alerts = json.loads(m["alerts"])
                    alerts.append({"code": "DATA_INVALID", "blocking": True,
                                   "message": f"{sku}: conflicting {rtype} rules "
                                              f"({', '.join(r.rule_id for r in found)})"})
                    m["alerts"] = json.dumps(_dedupe_alerts(alerts), ensure_ascii=False)
                    m["blocking"] = 1
            cbm_rule = rules.get("cbm_per_case", sku=sku, supplier=supplier, coo=coo, brand=brand, week=week)
            wpc_rule = rules.get("weight_per_case", sku=sku, supplier=supplier, coo=coo, brand=brand, week=week)
            cpp_rule = rules.get("cases_per_pallet", sku=sku, supplier=supplier, coo=coo, brand=brand, week=week)
            mcc_rule = rules.get("max_cases_per_container", sku=sku, supplier=supplier, coo=coo, brand=brand,
                                 container=container_type, week=week)
            for r in (cbm_rule, wpc_rule, cpp_rule, mcc_rule):
                if r is not None and r.rule_id not in m["rule_ids"]:
                    m["rule_ids"].append(r.rule_id)
            entries.append({
                "sku": sku, "cases": m["cases"], "supplier": supplier, "coo": coo,
                "case_pack": m["case_pack"],
                "cbm_per_case": cbm_rule.value if cbm_rule else None,
                "weight_per_case": wpc_rule.value if wpc_rule else None,
                "cases_per_pallet": cpp_rule.value if cpp_rule else None,
                "max_cases_per_container": mcc_rule.value if mcc_rule else None,
            })
        plan = plan_group(entries, rules, container_type, specs, week=week)
        plan["supplier"], plan["coo"] = supplier, coo
        plan_str = json.dumps(plan, ensure_ascii=False)
        for m in members:
            m["container_plan"] = plan_str
            if plan["invalid"]:
                alerts = json.loads(m["alerts"])
                alerts.append({"code": "CONTAINER_INVALID", "message": "; ".join(plan["invalid_reasons"]),
                               "blocking": True})
                m["alerts"] = json.dumps(_dedupe_alerts(alerts), ensure_ascii=False)
                m["blocking"] = 1
        # freight / handling cost rates (allocated across the active lines by cases share)
        if total_cases > 0 and active_members:
            if rates.get("freight_per_container") is not None and plan["containers"]:
                total_freight = float(rates["freight_per_container"]) * plan["containers"]
                for m in active_members:
                    share = m["cases"] / total_cases
                    _set_cost(m, "freight", total_freight * share)
            if rates.get("handling_per_pallet") is not None and plan.get("total_pallets"):
                total_handling = float(rates["handling_per_pallet"]) * float(plan["total_pallets"])
                for m in active_members:
                    share = m["cases"] / total_cases
                    _set_cost(m, "handling", total_handling * share)


def _rebuild_after_topup(line, ctx, rates, band):
    """Rebuild ledger, band ledger, shortage/empty alerts and cost after a group top-up.

    ``ctx`` holds the inputs compute_plan used for this line (forecast vector, stock, lead/review/
    safety weeks, case pack, receipts, decision week). Only the two ledger-derived alerts (EMPTY,
    OOS_RISK) are refreshed; every other alert is kept.
    """
    f = ctx.get("f")
    if f is None:
        return
    stock, reserved = ctx.get("stock", 0.0), ctx.get("reserved", 0.0)
    lead_days, review = ctx.get("lead_days", 7.0), ctx.get("review_weeks", 2)
    safety, pack = ctx.get("safety_weeks", 1), ctx.get("case_pack", 1)
    dw = int(ctx.get("decision_week", 1))
    lead_weeks = int(line.get("lead_weeks") or 0)
    cases = int(line["cases"])
    receipts2 = list(ctx.get("receipts") or [])
    if cases > 0 and dw + lead_weeks <= 52:
        receipts2.append(("NEW", "PO", "预计", dw + lead_weeks, cases * pack))
    try:
        full = core.plan(f, stock, reserved, lead_days, review, safety, 0, pack, receipts2,
                         start_week=dw, horizon_weeks=52, lost_sales=True)
    except ValueError:
        return
    line["ledger"] = [{"week": r["周"], "opening": round(r["期初"], 2), "arrival": round(r["到货"], 2),
                       "demand": round(r["需求"], 2), "closing": round(r["期末"], 2), "lost": round(r["流失"], 2)}
                      for r in full["明细"]]
    first_empty, total_lost, holding_units = None, 0.0, 0.0
    for row in full["明细"]:
        if first_empty is None and row["期末"] <= 0 and row["需求"] > 0:
            first_empty = row["周"]
        total_lost += row["流失"]
        holding_units += row["期末"]
    line["first_empty_week"] = first_empty
    alerts = [a for a in json.loads(line["alerts"]) if a["code"] not in ("EMPTY", "OOS_RISK")]
    if first_empty is not None:
        alerts.append({"code": "EMPTY", "blocking": False,
                       "message": f"{line['sku']}: Stock reaches zero at week {first_empty} under agreed demand"})
    band_first = None
    exposure_end = min(52, dw + lead_weeks + int(review) - 1)
    try:
        f_up = {w: (1.0 + band) * f[w] for w in range(1, 53)}
        full_up = core.plan(f_up, stock, reserved, lead_days, review, safety, 0, pack, receipts2,
                            start_week=dw, horizon_weeks=52, lost_sales=True)
        for row in full_up["明细"]:
            if dw <= row["周"] <= exposure_end and row["流失"] > 0:
                band_first = row["周"]
                break
    except ValueError:
        pass
    line["band_first_shortage_week"] = band_first
    if band_first is not None:
        alerts.append({"code": "OOS_RISK", "blocking": True,
                       "message": f"{line['sku']}: Upper-band demand (+{band:.0%}) loses sales at week "
                                  f"{band_first} inside the L+R exposure window (weeks {dw}-{exposure_end})"})
    alerts = _dedupe_alerts(alerts)
    line["alerts"] = json.dumps(alerts, ensure_ascii=False)
    line["blocking"] = int(any(a["blocking"] for a in alerts))
    detail = _cost_detail(line)
    wac = line.get("wac")
    if wac is not None and rates.get("purchase", True):
        detail["purchase"] = cases * pack * wac
    if rates.get("holding_per_unit_week") is not None and wac is not None:
        detail["holding"] = holding_units * float(rates["holding_per_unit_week"])
    if rates.get("shortage_per_unit_week") is not None:
        detail["shortage"] = total_lost * float(rates["shortage_per_unit_week"])
    if rates.get("waste_per_unit") is not None:
        detail["waste"] = cases * pack * float(rates["waste_per_unit"])
    line["cost_detail"] = json.dumps({k: (None if v is None else round(float(v), 2)) for k, v in detail.items()})
    vals = [float(v) for v in detail.values() if v is not None]
    line["cost_total"] = round(sum(vals), 2) if vals else None
    line["final_cases"] = cases
    line["final_units"] = cases * pack
