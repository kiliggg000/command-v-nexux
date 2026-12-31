"""Policy evaluation: cost components, diagnostic J, what-if scenarios and OOS rate."""

from __future__ import annotations

import copy
import json
import random

import 補貨決策服務 as replenish
from 規劃資料契約 import DEFAULT_POLICY_PARAMS, validate_policy_params
from 補貨決策服務 import RuleBook


def _as_json(value, default):
    if isinstance(value, (list, dict)):
        return value
    try:
        return json.loads(value) if value not in ("", None) else default
    except (TypeError, ValueError):
        return default


def j_score(line: dict, plan: dict | None, params: dict) -> dict:
    w = params.get("weights", {})
    band = float(params.get("band", 0.2))
    demand_total = float(line.get("forecast_total") or 0)
    exposure = float(line.get("exposure_total") or 0)
    e_d = max(0.0, (1 + band) * exposure - demand_total) / max(1.0, demand_total)
    alerts = _as_json(line.get("alerts"), [])
    hard_rule = any(a["code"] in ("MOQ_MOV_UNMET", "CONTAINER_INVALID", "DATA_INVALID") for a in alerts)
    e_m = 1.0 if hard_rule else 0.0
    fill = (plan or {}).get("fill_rate")
    e_f = 1.0 - (fill if fill is not None else 0.0)
    score = w.get("demand", 0) * e_d ** 2 + w.get("minimum", 0) * e_m ** 2 + w.get("fill", 0) * e_f ** 2
    return {"e_demand": round(e_d, 4), "e_minimum": e_m, "e_fill": round(e_f, 4), "fill": fill,
            "J": round(score, 6)}


def scenario_oos(line: dict, params: dict) -> dict:
    """Share of seeded demand scenarios with a shortage inside the exposure window."""
    n = int(params.get("scenario_count", 0))
    seed = int(params.get("scenario_seed", 0))
    if n <= 0:
        return {"n": 0, "seed": seed, "triggered": 0, "rate": None, "status": "not_estimable",
                "note": "no scenarios configured"}
    band = float(params.get("band", 0.2))
    forecast = {int(k): float(v) for k, v in _as_json(line.get("forecast"), {}).items()}
    L = int(line["lead_weeks"])
    R = int(line["review_weeks"])
    dw = int(line["decision_week"])
    available = float(line.get("available") or 0)
    inbound = {}
    # timely inbound already summed in the line; model it at window start for the scenario check
    supply_at_start = available + float(line.get("timely_inbound") or 0)
    order_units = float(line.get("cases") or 0) * float(line.get("case_pack") or 0)
    rng = random.Random(seed)
    sigma = max(band, 1e-6)
    triggered = 0
    for _ in range(n):
        mult = max(0.0, rng.gauss(1.0, sigma))
        stock = supply_at_start
        hit = False
        for w in range(dw, min(52, dw + L + R - 1) + 1):
            if w == dw + L:
                stock += order_units
            demand = forecast.get(w, 0.0) * mult
            if demand > stock + 1e-9:
                hit = True
                break
            stock -= demand
        if hit:
            triggered += 1
    return {"n": n, "seed": seed, "triggered": triggered, "rate": round(100.0 * triggered / n, 2),
            "status": "estimated", "sigma": sigma}


def what_if(line: dict, master_row: dict, base_settings: dict, base_forecast: dict, rules: RuleBook,
            policy: dict, events: list[dict], changes: dict, specs: dict | None = None) -> dict:
    """Recompute one SKU under a user scenario without touching stored state."""
    policy = validate_policy_params(policy)
    settings = dict(base_settings)
    forecast = copy.deepcopy(base_forecast)
    for key in ("stock", "reserved", "review_weeks", "safety_min_weeks", "decision_week", "wac"):
        if key in changes and changes[key] not in (None, ""):
            settings[key] = changes[key]
    overrides = {}
    if changes.get("demand_multiplier") not in (None, ""):
        mult = float(changes["demand_multiplier"])
        for w, rec in forecast.items():
            if rec.get("ai") is not None:
                forecast[w] = {"ai": float(rec["ai"]) * mult, "source": rec.get("source", "")}
    if changes.get("week_overrides"):
        for w, val in changes["week_overrides"].items():
            try:
                overrides[int(w)] = float(val)
            except (TypeError, ValueError):
                continue
    if changes.get("exact_cases") not in (None, ""):
        settings["_exact_cases"] = int(changes["exact_cases"])
    master = dict(master_row)
    if changes.get("lead_weeks") not in (None, ""):
        master["lead_days"] = float(changes["lead_weeks"]) * 7
    lines = replenish.compute_plan([master], {master["sku"]: settings}, {master["sku"]: forecast},
                                   {master["sku"]: overrides} if overrides else {}, rules, policy, events,
                                   specs=specs)
    result = lines[0]
    if settings.get("_exact_cases") is not None:
        exact = max(0, int(settings["_exact_cases"]))
        result["cases"] = exact
        result["final_cases"] = exact
        result["final_units"] = exact * (result.get("case_pack") or 0)
    plan = _as_json(result.get("container_plan"), {})
    return {
        "sku": master["sku"],
        "baseline": {"cases": line["cases"], "forecast_total": line["forecast_total"],
                     "safety_weeks": line["safety_weeks"], "horizon_weeks": line["horizon_weeks"],
                     "alerts": _as_json(line["alerts"], []), "container_plan": _as_json(line["container_plan"], {}),
                     "cost_total": line.get("cost_total")},
        "scenario": {"cases": result["cases"], "forecast_total": result["forecast_total"],
                     "safety_weeks": result["safety_weeks"], "horizon_weeks": result["horizon_weeks"],
                     "alerts": _as_json(result["alerts"], []), "container_plan": plan,
                     "cost_total": result.get("cost_total"), "raw_indent": result["raw_indent"],
                     "first_shortage_week": result["first_shortage_week"],
                     "first_empty_week": result["first_empty_week"], "ledger": result["ledger"]},
        "delta_cases": result["cases"] - line["cases"],
        "risk_baseline": scenario_oos(line, policy),
        "risk_scenario": scenario_oos(result, policy),
        "affected_group": [m for m in (changes.get("_group_members") or []) if m != master["sku"]],
        "note": "what-if is decision support only; it is not a forecast evaluation and is never a training label",
    }
