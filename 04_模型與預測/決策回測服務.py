"""Decision backtest (stocking-behaviour walk-forward) — 模型行為說明.md §9.4.

For each decision week t_k on the fold grid: forecast t_k+1..t_k+H_eval with the chosen model using
only data visible at t_k, apply the chosen policy (same compute_plan path as live planning), then
simulate forward with actual sales as demand (lost-sales ledger, arrivals at t_k + lead time) and
carry closing stock / in-transit into the next fold. Score pooled across folds.

Ranking is lexicographic: 1 total cost, 2 forecast accuracy (pooled WAPE), 3 decision similarity.
"""

from __future__ import annotations

import hashlib
import json
import math

import 補貨決策服務 as replenish
import 需求預測服務 as forecast_mod
from 規劃參數 import CONSTANT
from 規劃資料契約 import ContractError, validate_policy_params
from 補貨決策服務 import RuleBook

PNES_PROXY_LABEL = "incumbent proxy (PnS-implied), not a real order record"


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def _hash(obj) -> str:
    return hashlib.sha256(_canon(obj).encode("utf-8")).hexdigest()[:16]


def _spearman(xs, ys):
    n = len(xs)
    if n < 3:
        return None

    def ranks(vals):
        order = sorted(range(n), key=lambda i: vals[i])
        r = [0.0] * n
        i = 0
        while i < n:
            j = i
            while j + 1 < n and vals[order[j + 1]] == vals[order[i]]:
                j += 1
            avg = (i + j) / 2.0 + 1.0
            for k in range(i, j + 1):
                r[order[k]] = avg
            i = j + 1
        return r

    rx, ry = ranks(xs), ranks(ys)
    mx, my = sum(rx) / n, sum(ry) / n
    num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    den = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return None if den == 0 else round(num / den, 4)


def _j(value, default):
    if isinstance(value, (dict, list)):
        return value
    if value in ("", None):
        return default
    try:
        out = json.loads(value)
    except (TypeError, ValueError):
        return default
    return out if isinstance(out, type(default)) else default


def _comp(value, status):
    if status in ("not_assessable", "not_configured"):
        value = None
    return {"value": None if value is None else round(float(value), 2), "status": status}


def _pct(num, den):
    return None if not den else round(100.0 * num / den, 2)


def _fold_list(folds):
    if folds:
        weeks = [int(x) for x in folds]
    else:
        weeks = [int(x) for x in str(CONSTANT.get("decision_folds", "26,30,34,38,42,46")).split(",")
                 if str(x).strip()]
    return sorted({w for w in weeks if 5 <= w <= 51})


def rank_leaderboard(rows: list[dict]) -> list[dict]:
    """Lexicographic ranking: total cost (when assessable) -> pooled WAPE -> quantity similarity."""
    def key(r):
        cost = r.get("cost", {}).get("total")
        cost_ok = r.get("cost", {}).get("status") in ("ok", "partial") and cost is not None
        wape = r.get("accuracy", {}).get("wape")
        sim = r.get("similarity", {}).get("quantity_similarity")
        return (0 if cost_ok else 1, cost if cost_ok else 0.0,
                0 if wape is not None else 1, wape if wape is not None else 0.0,
                -(sim if sim is not None else -1.0))
    out = sorted(rows, key=key)
    for i, r in enumerate(out, 1):
        r["rank"] = i
    return out


def run_backtest(panel: dict, master: list[dict], settings: dict, rules: RuleBook, policy: dict, *,
                 model_kind: str = "ma4", model_params: dict | None = None, folds=None, h_eval=None,
                 reference: str = "pns_proxy", real_orders: dict | None = None,
                 brand_of: dict | None = None, specs: dict | None = None) -> dict:
    policy = validate_policy_params(policy)
    rates = policy.get("rates", {}) or {}
    band = float(policy.get("band", 0.2))
    h_eval = int(h_eval or CONSTANT.get("decision_h_eval", 8))
    if h_eval < 1 or h_eval > 52:
        raise ContractError("EVALUATION_INVALID", "h_eval must be 1..52", "h_eval")
    fold_weeks = _fold_list(folds)
    if not fold_weeks:
        raise ContractError("EVALUATION_INVALID", "no valid decision weeks in the fold grid (5..51)", "folds")
    for a, b in zip(fold_weeks, fold_weeks[1:]):
        if b - a > h_eval:
            raise ContractError("EVALUATION_INVALID",
                                f"fold gap {b - a} weeks ({a} -> {b}) exceeds h_eval={h_eval}: the stock state "
                                f"cannot be carried across unsimulated weeks; add folds or raise h_eval", "folds")
    if reference not in ("pns_proxy", "real_orders"):
        raise ContractError("EVALUATION_INVALID", "reference must be 'pns_proxy' or 'real_orders'", "reference")
    if reference == "real_orders" and not real_orders:
        raise ContractError("EVALUATION_INVALID", "real_orders reference needs an imported orders file", "reference")
    if model_kind == "lightgbm" and not forecast_mod._candidate_available():
        raise ContractError("MODEL_UNAVAILABLE", "lightgbm is not installed; the candidate cannot be evaluated",
                            "model")
    skus = [m["sku"] for m in master]
    stock = {}
    for m in master:
        st = settings.get(m["sku"], {}) or {}
        try:
            stock[m["sku"]] = max(0.0, float(st.get("stock") or 0.0))
        except (TypeError, ValueError):
            stock[m["sku"]] = 0.0
    in_transit: dict[str, dict[int, float]] = {}
    pns_fc = None
    if reference == "pns_proxy":
        pns_fc = {}
        for sku in skus:
            series = panel.get(sku, {})
            pns_fc[sku] = {w: {"ai": (float(rec["forecast"]) if rec and rec.get("forecast") is not None else None),
                               "source": "pns"} for w, rec in series.items()}

    closing_hist: dict[int, dict[str, float]] = {}
    arrivals_by_week: dict[int, dict[str, float]] = {}
    fold_results, result_rows, ledger_rows, pooled_pairs = [], [], [], []
    sim = {"demand": 0.0, "sold": 0.0, "lost": 0.0, "stockout_weeks": 0, "unit_weeks": 0.0, "woc": [],
           "skus_scored": 0}

    for fi, tk in enumerate(fold_weeks):
        # SKUs with no sales observation at or before t_k have no visible history in this fold: excluded
        active_skus = [sku for sku in skus
                       if any(rec.get("sales") is not None for w, rec in panel.get(sku, {}).items() if w <= tk)]
        fold_master = [m for m in master if m["sku"] in set(active_skus)]
        # ---- opening state at the start of decision week t_k: closing of t_k-1 + arrivals at t_k
        # (first fold: the imported opening stock)
        if tk - 1 in closing_hist:
            opening = {sku: closing_hist[tk - 1].get(sku, 0.0) + arrivals_by_week.get(tk, {}).get(sku, 0.0)
                       for sku in skus}
        else:
            opening = {sku: stock[sku] + arrivals_by_week.get(tk, {}).get(sku, 0.0) for sku in skus}

        # ---- policy decision at t_k (forecast uses only sales <= t_k)
        fc_model = forecast_mod.causal_forecast(panel, tk, model_kind, model_params,
                                                  brand_of={m["sku"]: m.get("brand", "") for m in master})
        settings_t = {}
        for sku in skus:
            st = dict(settings.get(sku, {}) or {})
            st["stock"] = opening[sku]
            st["decision_week"] = tk
            settings_t[sku] = st
        lines = replenish.compute_plan(fold_master, settings_t, fc_model, {}, rules, policy, [], specs=specs)
        lines_by = {l["sku"]: l for l in lines}

        # ---- reference decision for this fold
        if reference == "real_orders":
            ref_cases = {sku: 0 for sku in skus}
            ref_weeks: dict[str, list[int]] = {}
            for (sku, w), c in (real_orders or {}).items():
                if sku not in ref_cases:
                    continue
                if int(w) == tk:
                    ref_cases[sku] += int(c)
                ref_weeks.setdefault(sku, []).append(int(w))
        else:
            ref_lines = replenish.compute_plan(fold_master, settings_t, pns_fc, {}, rules, policy, [], specs=specs)
            ref_cases = {l["sku"]: l["cases"] for l in ref_lines}
            ref_weeks = {sku: [tk] for sku in active_skus}

        # ---- schedule the policy's new orders (arrival at t_k + lead time)
        for l in lines:
            if l["cases"] > 0:
                at = tk + int(l["lead_weeks"])
                if at <= 52 + h_eval:
                    arrivals_by_week.setdefault(at, {})
                    arrivals_by_week[at][l["sku"]] = (arrivals_by_week[at].get(l["sku"], 0.0)
                                                       + l["cases"] * (l["case_pack"] or 0))

        # ---- simulate weeks t_k .. t_k + h_eval with actual sales (week t_k keeps the path continuous;
        #      scoring covers t_k+1 .. t_k + h_eval)
        end = min(52, tk + h_eval)
        acc = {sku: {"demand": 0.0, "sold": 0.0, "lost": 0.0, "arrivals": 0.0, "unit_weeks": 0.0,
                     "stockout_weeks": 0, "first_shortage": None, "closing": opening[sku], "has_sales": False}
               for sku in skus}
        fold_pairs = []
        prev_closing = dict(opening)
        for w in range(tk, end + 1):
            wk_arr = arrivals_by_week.get(w, {})
            closing_w = {}
            for sku in skus:
                arr = 0.0 if w == tk else wk_arr.get(sku, 0.0)
                rec = panel.get(sku, {}).get(w)
                dem = float(rec["sales"]) if rec and rec.get("sales") is not None else 0.0
                avail = prev_closing[sku] + arr
                sold = min(dem, avail)
                lost = dem - sold
                closing = avail - sold
                closing_w[sku] = closing
                if w > tk:
                    a = acc[sku]
                    a["demand"] += dem
                    a["sold"] += sold
                    a["lost"] += lost
                    a["arrivals"] += arr
                    a["unit_weeks"] += closing
                    a["closing"] = closing
                    if lost > 0:
                        a["stockout_weeks"] += 1
                        if a["first_shortage"] is None:
                            a["first_shortage"] = w
                    if rec and rec.get("sales") is not None:
                        a["has_sales"] = True
                        f_rec = fc_model.get(sku, {}).get(w) or {}
                        if f_rec.get("ai") is not None:
                            fold_pairs.append((float(f_rec["ai"]), dem))
                    ledger_rows.append({"fold": fi, "sku": sku, "week": w,
                                        "opening": round(prev_closing[sku], 2),
                                        "arrival": round(arr, 2), "demand": round(dem, 2),
                                        "closing": round(closing, 2), "lost": round(lost, 2)})
                prev_closing[sku] = closing
            closing_hist[w] = closing_w
        window = list(range(tk + 1, end + 1))

        # ---- cost (each component assessable only when its rate is configured)
        wac = {l["sku"]: l.get("wac") for l in lines}
        purchase, purch_ok, purch_exp = 0.0, 0, 0
        holding, hold_ok, hold_exp = 0.0, 0, 0
        shortage, short_ok, short_exp = 0.0, 0, 0
        for sku in active_skus:
            a = acc[sku]
            has_wac = bool(wac.get(sku))
            if a["arrivals"] > 0:
                purch_exp += 1
                if has_wac:
                    purchase += a["arrivals"] * wac[sku]
                    purch_ok += 1
            if a["unit_weeks"] > 0:
                hold_exp += 1
                if has_wac:
                    holding += a["unit_weeks"]
                    hold_ok += 1
            if a["lost"] > 0:
                short_exp += 1
                if has_wac:
                    shortage += a["lost"]
                    short_ok += 1

        def _status(ok, exp):
            if exp == 0 or ok == 0:
                return "not_assessable"
            return "ok" if ok == exp else "partial"

        containers, pallets, groups_seen = 0, 0, set()
        for l in lines:
            if l["cases"] <= 0:
                continue
            gk = l["group_key"]
            if gk in groups_seen:
                continue
            groups_seen.add(gk)
            plan = _j(l.get("container_plan"), {})
            containers += int(plan.get("containers") or 0)
            pallets += int(plan.get("total_pallets") or 0)
        units_ordered = sum(l["cases"] * (l["case_pack"] or 0) for l in lines)
        fr_rate = rates.get("freight_per_container")
        hd_rate = rates.get("handling_per_pallet")
        hl_rate = rates.get("holding_per_unit_week")
        sh_rate = rates.get("shortage_per_unit_week")
        ws_rate = rates.get("waste_per_unit")
        components = {
            "purchase": _comp(purchase, _status(purch_ok, purch_exp)) if rates.get("purchase", True)
            else _comp(None, "not_configured"),
            "freight": _comp(fr_rate * containers, "ok") if fr_rate is not None else _comp(None, "not_configured"),
            "handling": _comp(hd_rate * pallets, "ok") if hd_rate is not None else _comp(None, "not_configured"),
            "holding": _comp(hl_rate * holding, _status(hold_ok, hold_exp)) if hl_rate is not None
            else _comp(None, "not_configured"),
            "shortage": _comp(sh_rate * shortage, _status(short_ok, short_exp)) if sh_rate is not None
            else _comp(None, "not_configured"),
            "waste": _comp(ws_rate * units_ordered, "ok") if ws_rate is not None else _comp(None, "not_configured"),
        }
        vals = [c["value"] for c in components.values() if c["value"] is not None]
        total = round(sum(vals), 2) if vals else None
        if total is None:
            total_status = "not_assessable"
        elif any(c["status"] == "partial" for c in components.values()):
            total_status = "partial"
        else:
            total_status = "ok"

        # ---- accuracy
        accuracy = forecast_mod.compute_metrics(fold_pairs, band)
        pooled_pairs.extend(fold_pairs)

        # ---- similarity against the reference decision
        n_skus = len(active_skus)
        match, qty_sim, timing, qs, rs = 0, [], [], [], []
        excluded = len(skus) - n_skus
        for sku in active_skus:
            q = int(lines_by[sku]["cases"])
            qr = int(ref_cases.get(sku, 0))
            qs.append(q)
            rs.append(qr)
            if not acc[sku]["has_sales"]:
                excluded += 1
            if (q > 0) == (qr > 0):
                match += 1
            qty_sim.append(1.0 - abs(q - qr) / max(q, qr, 1))
            if q > 0:
                timing.append(1.0 if any(abs(w - tk) <= 1 for w in ref_weeks.get(sku, [])) else 0.0)
        similarity = {
            "decision_match_pct": _pct(match, n_skus),
            "quantity_similarity": round(sum(qty_sim) / n_skus, 4) if n_skus else None,
            "timing_similarity": round(sum(timing) / len(timing), 4) if timing else None,
            "spearman": _spearman(qs, rs),
            "reference": reference,
            "reference_label": PNES_PROXY_LABEL if reference == "pns_proxy" else "imported historical orders",
        }

        # ---- service metrics and hard violations
        hard = 0
        hard_codes: dict[str, int] = {}
        for l in lines:
            codes = [a["code"] for a in _j(l.get("alerts"), []) if a.get("blocking")]
            if codes:
                hard += 1
                for c in codes:
                    hard_codes[c] = hard_codes.get(c, 0) + 1
        fold_demand = sum(acc[s]["demand"] for s in active_skus)
        fold_sold = sum(acc[s]["sold"] for s in active_skus)
        fold_lost = sum(acc[s]["lost"] for s in active_skus)
        fold_sow = sum(acc[s]["stockout_weeks"] for s in active_skus)
        fold_uw = sum(acc[s]["unit_weeks"] for s in active_skus)
        wocs = []
        for s in active_skus:
            a = acc[s]
            if a["demand"] > 0 and window:
                weekly = a["demand"] / len(window)
                if weekly > 0:
                    wocs.append((a["unit_weeks"] / len(window)) / weekly)
        service = {
            "scored_skus": n_skus,
            "demand_units": round(fold_demand, 2), "sold_units": round(fold_sold, 2),
            "lost_units": round(fold_lost, 2), "stockout_weeks": fold_sow,
            "fill_rate": _pct(fold_sold, fold_demand),
            "avg_woc": round(sum(wocs) / len(wocs), 2) if wocs else None,
            "excluded_skus": excluded, "hard_violations": hard, "hard_violation_codes": hard_codes,
            "containers": containers, "pallets": pallets,
        }
        fold_results.append({
            "fold": fi, "decision_week": tk, "weeks": [window[0], window[-1]] if window else [],
            "cost": {"components": components, "total": total, "status": total_status},
            "accuracy": accuracy, "similarity": similarity, "service": service,
            "hard_violations": hard, "excluded_skus": excluded,
        })

        # ---- per-SKU fold rows
        for sku in active_skus:
            a = acc[sku]
            q = int(lines_by[sku]["cases"])
            qr = int(ref_cases.get(sku, 0))
            sku_wac = wac.get(sku)
            pc = (a["arrivals"] * sku_wac) if (a["arrivals"] > 0 and sku_wac) else None
            hc = (a["unit_weeks"] * hl_rate) if (hl_rate is not None and sku_wac) else None
            sc = (a["lost"] * sh_rate) if (sh_rate is not None and sku_wac) else None
            tot = sum(v for v in (pc, hc, sc) if v is not None)
            codes = [x["code"] for x in _j(lines_by[sku].get("alerts"), []) if x.get("blocking")]
            result_rows.append({
                "fold": fi, "sku": sku, "cases": q, "ref_cases": qr,
                "demand_units": round(a["demand"], 2), "sold_units": round(a["sold"], 2),
                "lost_units": round(a["lost"], 2), "stockout_weeks": a["stockout_weeks"],
                "first_shortage_week": a["first_shortage"], "closing_avg": round(a["closing"], 2),
                "purchase_cost": None if pc is None else round(pc, 2),
                "freight_cost": None, "handling_cost": None,
                "holding_cost": None if hc is None else round(hc, 2),
                "shortage_cost": None if sc is None else round(sc, 2),
                "waste_cost": None, "total_cost": round(tot, 2) if (pc or hc or sc) is not None else 0.0,
                "hard_alerts": ";".join(codes),
            })

        sim["demand"] += fold_demand
        sim["sold"] += fold_sold
        sim["lost"] += fold_lost
        sim["stockout_weeks"] += fold_sow
        sim["unit_weeks"] += fold_uw
        sim["skus_scored"] += n_skus - excluded
        if wocs:
            sim["woc"].append(sum(wocs) / len(wocs))

    # ---- pooled aggregates
    pooled_components = {}
    for name in ("purchase", "freight", "handling", "holding", "shortage", "waste"):
        vals = [f["cost"]["components"][name]["value"] for f in fold_results
                if f["cost"]["components"][name]["value"] is not None]
        statuses = [f["cost"]["components"][name]["status"] for f in fold_results]
        if not vals:
            status = "not_configured" if all(s == "not_configured" for s in statuses) else "not_assessable"
            pooled_components[name] = _comp(None, status)
        else:
            status = "partial" if any(s == "partial" for s in statuses) else "ok"
            pooled_components[name] = _comp(sum(vals), status)
    pvals = [c["value"] for c in pooled_components.values() if c["value"] is not None]
    p_total = round(sum(pvals), 2) if pvals else None
    if p_total is None:
        p_status = "not_assessable"
    elif any(c["status"] == "partial" for c in pooled_components.values()):
        p_status = "partial"
    else:
        p_status = "ok"
    fold_n = [max(1, int(f["service"].get("scored_skus") or 0)) for f in fold_results]
    total_match = sum((f["similarity"]["decision_match_pct"] or 0.0) * n / 100.0
                      for f, n in zip(fold_results, fold_n))
    total_pairs = sum(fold_n)
    qty_vals = [f["similarity"]["quantity_similarity"] for f in fold_results
                if f["similarity"]["quantity_similarity"] is not None]
    tim_vals = [f["similarity"]["timing_similarity"] for f in fold_results
                if f["similarity"]["timing_similarity"] is not None]
    sp_vals = [f["similarity"]["spearman"] for f in fold_results if f["similarity"]["spearman"] is not None]
    pooled_similarity = {
        "decision_match_pct": _pct(total_match, total_pairs),
        "quantity_similarity": round(sum(qty_vals) / len(qty_vals), 4) if qty_vals else None,
        "timing_similarity": round(sum(tim_vals) / len(tim_vals), 4) if tim_vals else None,
        "spearman": round(sum(sp_vals) / len(sp_vals), 4) if sp_vals else None,
        "reference": reference,
        "reference_label": PNES_PROXY_LABEL if reference == "pns_proxy" else "imported historical orders",
    }
    hard_total = sum(f["hard_violations"] for f in fold_results)
    pooled = {
        "model": model_kind, "policy": {"band": band, "version": None},
        "cost": {"components": pooled_components, "total": p_total, "status": p_status},
        "accuracy": forecast_mod.compute_metrics(pooled_pairs, band),
        "similarity": pooled_similarity,
        "service": {
            "demand_units": round(sim["demand"], 2), "sold_units": round(sim["sold"], 2),
            "lost_units": round(sim["lost"], 2), "stockout_weeks": sim["stockout_weeks"],
            "fill_rate": _pct(sim["sold"], sim["demand"]),
            "avg_woc": round(sum(sim["woc"]) / len(sim["woc"]), 2) if sim["woc"] else None,
            "hard_violations": hard_total, "skus_scored": sim["skus_scored"],
        },
        "invalid_candidate": hard_total > 0,
    }
    config = {"model": model_kind, "model_params": model_params or {}, "policy_params": policy,
              "folds": fold_weeks, "h_eval": h_eval, "reference": reference, "band": band,
              "rates": rates, "skus": len(skus), "n_folds": len(fold_weeks)}
    config_hash = _hash(config)
    leaderboard = rank_leaderboard([dict(pooled)])
    result_hash = _hash({"config_hash": config_hash, "leaderboard": leaderboard, "folds": fold_results})
    return {
        "config": config, "config_hash": config_hash, "result_hash": result_hash,
        "reference": reference, "reference_label": pooled_similarity["reference_label"],
        "leaderboard": leaderboard, "folds": fold_results, "results": result_rows,
        "ledger": ledger_rows,
    }
