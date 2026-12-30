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
from 規劃資料契約 import HARD_BLOCK_ALERTS, RuleRecord
from 需求預測服務 import recommend_safety, window_total
import 補貨計算審計版 as core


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

    def _match(self, r: RuleRecord, sku, supplier, coo, brand, container):
        if r.status != "confirmed":
            return False
        if container and r.container and r.container != container:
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

    def get(self, rule_type, sku="", supplier="", coo="", brand="", container="", scopes=None):
        for scope in (scopes or ("sku", "brand", "supplier_coo", "supplier", "global")):
            for r in self._index.get((rule_type, scope), []):
                if self._match(r, sku, supplier, coo, brand, container):
                    return r
        return None

    def unconfirmed(self, rule_type, sku="", supplier="", coo="", brand="", container=""):
        """Unconfirmed rules that would have applied (used for DATA_INVALID alerts)."""
        out = []
        for r in self.rules:
            if r.rule_type != rule_type or r.status == "confirmed":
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
        return out


# ---------------------------------------------------------------- containers
def _geometry(entries, specs):
    """Pallet/container geometry using the audited loader. Returns (ok, reasons, bins)."""
    from 採購裝櫃與運輸計算審計版 import palletize, load
    pallet = specs.get("pallet")
    container = specs.get("container")
    cartons = specs.get("cartons", {})
    if not pallet or not container:
        return None
    reasons, bins = [], []
    for e in entries:
        carton = cartons.get(e["sku"])
        if not carton or not e.get("cases"):
            continue
        try:
            pallets = [dict(p, SKU=e["sku"]) for p in palletize(e["cases"], e.get("case_pack") or 1, carton, pallet)]
            bins.extend(load(pallets, pallet, container))
        except ValueError as exc:
            reasons.append(f"{e['sku']}: {exc}")
    return {"ok": not reasons, "reasons": reasons, "bins": len(bins)}


def plan_group(entries, rules: RuleBook, container="20ft", specs=None):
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
    max_cbm = rules.get("max_cbm_per_container", supplier=supplier, coo=coo, container=container)
    max_weight = rules.get("max_weight_per_container", supplier=supplier, coo=coo, container=container)
    pallet_cap = rules.get("container_pallets", supplier=supplier, coo=coo, container=container)
    max_cbm_val = max_cbm.value if max_cbm else None
    max_weight_val = max_weight.value if max_weight else None
    pallet_cap_val = pallet_cap.value if pallet_cap else None

    checked, unchecked, needs, invalid_reasons = [], [], [], []
    fill = None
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
    # per-SKU max cases per container: case-equivalents across the group
    case_equiv = 0.0
    cases_checked = False
    for e in active:
        limit = e.get("max_cases_per_container")
        if limit:
            cases_checked = True
            case_equiv += e["cases"] / limit
        else:
            case_equiv += 1.0  # an item without a per-container rule occupies at least one share
    if cases_checked:
        checked.append("cases")
        needs.append(("cases", math.ceil(case_equiv)))
    else:
        unchecked.append("cases")
    containers = max([n for _, n in needs] + [1 if active else 0])
    if has_cbm and max_cbm_val and containers:
        fill = total_cbm / (max_cbm_val * containers)
    elif cases_checked and total_cases and containers:
        # fallback denominator: total case-equivalents per container (reported, not hidden)
        fill = (total_cases / case_equiv) / containers if case_equiv else None
    geometry = _geometry(active, specs or {})
    if geometry is None:
        unchecked.append("geometry")
    elif not geometry["ok"]:
        invalid_reasons.extend(geometry["reasons"])
        checked.append("geometry")
    else:
        checked.append("geometry")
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
        "containers": containers if active else 0,
        "total_cases": total_cases, "total_cbm": round(total_cbm, 4), "total_weight": round(total_weight, 2),
        "total_pallets": total_pallets if has_pallets else None,
        "dimensions": [{"name": name, "containers": n} for name, n in needs],
        "checked": checked, "unchecked": unchecked,
        "fill_rate": None if fill is None else round(min(1.0, fill), 4),
        "invalid": bool(invalid_reasons), "invalid_reasons": invalid_reasons,
        "capacities": {"max_cbm": max_cbm_val, "max_weight": max_weight_val, "container_pallets": pallet_cap_val},
        "geometry_bins": None if geometry is None else geometry["bins"],
    }


# ---------------------------------------------------------------- replenishment
def _ceil_div(a, b):
    if b <= 0:
        return 0
    return int(math.ceil(max(0.0, a) / b - 1e-9))


def _event_map(events):
    out = {}
    for e in events:
        kind = str(e.get("kind", "")).upper()
        if kind not in ("PO", "GIT"):
            continue
        try:
            week = int(float(e.get("week") or 0))
            qty = float(e.get("qty") or 0)
        except (TypeError, ValueError):
            continue
        if not (1 <= week <= 52) or qty <= 0:
            continue
        out.setdefault(str(e.get("sku", "")), {})
        out[str(e.get("sku", ""))][week] = out[str(e.get("sku", ""))].get(week, 0.0) + qty
    return out


def _status_label(status):
    return {"planned": "预计", "confirmed": "实际", "simulated": "模拟"}.get(str(status or ""), "预计")


def _dedupe_alerts(alerts):
    seen, out = set(), []
    for a in alerts:
        key = (a["code"], a["message"])
        if key in seen:
            continue
        seen.add(key)
        out.append(a)
    return out


def compute_plan(master, settings, forecasts, overrides, rules: RuleBook, policy, events, now=None,
                 specs=None):
    now = now or now_iso()
    band = float(policy.get("band", 0.20))
    review_default = int(policy.get("review_weeks_default", 2))
    safety_default = int(policy.get("safety_min_weeks_default", 1))
    container_type = policy.get("container_type", "20ft")
    events_by_sku = _event_map(events)

    lines = []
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
        if lead_days is None or lead_days <= 0:
            alert("DATA_INVALID", f"{sku}: Leadtime (Days) missing or invalid")
            lead_days = 7.0
        lead_weeks = int(math.ceil(lead_days / 7.0))
        if case_pack is None or case_pack <= 0:
            alert("DATA_INVALID", f"{sku}: Case pack (Split x Inner) missing or invalid")
            case_pack = 1.0

        review_weeks = st.get("review_weeks")
        review_source = "planner" if review_weeks not in (None, "") else "default_provisional"
        review_weeks = int(review_weeks) if review_weeks not in (None, "") else review_default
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

        ai_vec = forecasts.get(sku, {})
        ov = overrides.get(sku, {})
        f = {}
        missing_weeks, sources = [], set()
        for w in range(1, 53):
            rec = ai_vec.get(w) if isinstance(ai_vec.get(w), dict) else {}
            if w in ov:
                f[w] = float(ov[w])
            elif rec.get("ai") is not None:
                f[w] = float(rec["ai"])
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
            receipts.append((f"EVT{i}", "PO", "预计", w, q))
        try:
            base = core.plan(f, stock, reserved, lead_days, review_weeks, safety_weeks, 0, case_pack,
                             receipts, start_week=decision_week, horizon_weeks=52, lost_sales=True)
        except ValueError as exc:
            alert("DATA_INVALID", f"{sku}: {exc}")
            continue
        lead_weeks = base["交期周"]
        demand_total = base["需求"]
        timely_inbound = base["及时到货"]
        raw_indent = max(0.0, base["原始件"])
        cases = base["建议箱"] if raw_indent > 0 else 0

        moq_rule = rules.get("moq", sku=sku, supplier=supplier, coo=coo, brand=brand, scopes=("sku", "brand"))
        if moq_rule and cases > 0:
            cases = max(cases, int(math.ceil(moq_rule.value - 1e-9)))
        mov_rule = rules.get("mov", sku=sku, supplier=supplier, coo=coo, brand=brand, scopes=("sku", "brand"))
        wac_rule = rules.get("wac", sku=sku, supplier=supplier, coo=coo, brand=brand, scopes=("sku", "brand"))
        if wac is None and wac_rule:
            wac = wac_rule.value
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
        elif mov_rule:
            mov_status = "met"

        for rtype in ("max_cases_per_container", "cases_per_pallet", "weight_per_case", "cbm_per_case", "moq", "mov"):
            bad = rules.unconfirmed(rtype, sku=sku, supplier=supplier, coo=coo, brand=brand,
                                    container=container_type)
            if bad:
                alert("DATA_INVALID", f"{sku}: rule {rtype} from row {bad[0].source_row} is unconfirmed ({bad[0].note})")

        oos_risk = demand_total + 1e-9 < (1.0 + band) * exposure_total and exposure_total > 0
        if oos_risk:
            alert("OOS_RISK", f"Upper-band demand over L+R ({exposure_total * (1 + band):,.0f}) exceeds coverage "
                              f"over H ({demand_total:,.0f})", True)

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

        order_week = max(1, decision_week - lead_weeks - review_weeks)
        if decision_week > order_week:
            alert("LATE_ORDER", f"Order week {order_week} is before decision week {decision_week}", False)

        avg_weekly = demand_total / window_weeks if window_weeks > 0 else 0.0
        woc = (available / avg_weekly) if avg_weekly > 0 else None

        rates = policy.get("rates", {})
        cost_detail, cost_total, purchase = {}, None, None
        if wac is not None and rates.get("purchase", True):
            purchase = cases * case_pack * wac
        if rates.get("holding_per_unit_week") is not None and wac is not None:
            cost_detail["holding"] = holding_units * float(rates["holding_per_unit_week"])
        if rates.get("shortage_per_unit_week") is not None:
            cost_detail["shortage"] = total_lost * float(rates["shortage_per_unit_week"])
        cost_detail["purchase"] = purchase
        if purchase is not None:
            cost_total = purchase + sum(v for k, v in cost_detail.items()
                                        if k in ("holding", "shortage") and v is not None)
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
            "review_source": review_source, "safety_min": safety_min,
            "safety_source_min": safety_source_min,
        })

    _apply_groups(lines, rules, policy, container_type, specs)
    return lines


def _apply_groups(lines, rules, policy, container_type, specs=None):
    groups = {}
    for line in lines:
        groups.setdefault(line["group_key"], []).append(line)
    for gkey, members in groups.items():
        supplier, coo = gkey.split("|", 1)
        total_cases = sum(m["cases"] for m in members)
        total_value = sum((m["cases"] * (m["case_pack"] or 0) * (m["wac"] or 0)) for m in members)
        for m in members:
            m["group_cases"] = total_cases
            m["group_value"] = round(total_value, 2)
        if total_cases > 0:
            g_moq = rules.get("moq", supplier=supplier, coo=coo, scopes=("supplier_coo", "supplier", "global"))
            g_mov = rules.get("mov", supplier=supplier, coo=coo, scopes=("supplier_coo", "supplier", "global"))
            reasons = []
            if g_moq and total_cases < g_moq.value:
                reasons.append(f"group MOQ {g_moq.value:g} cases not met ({total_cases} cases)")
            if g_mov and total_value < g_mov.value:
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
            cbm_rule = rules.get("cbm_per_case", sku=sku, supplier=supplier, coo=coo, brand=brand)
            wpc_rule = rules.get("weight_per_case", sku=sku, supplier=supplier, coo=coo, brand=brand)
            cpp_rule = rules.get("cases_per_pallet", sku=sku, supplier=supplier, coo=coo, brand=brand)
            mcc_rule = rules.get("max_cases_per_container", sku=sku, supplier=supplier, coo=coo, brand=brand,
                                 container=container_type)
            entries.append({
                "sku": sku, "cases": m["cases"], "supplier": supplier, "coo": coo,
                "case_pack": m["case_pack"],
                "cbm_per_case": cbm_rule.value if cbm_rule else None,
                "weight_per_case": wpc_rule.value if wpc_rule else None,
                "cases_per_pallet": cpp_rule.value if cpp_rule else None,
                "max_cases_per_container": mcc_rule.value if mcc_rule else None,
            })
        plan = plan_group(entries, rules, container_type, specs)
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
