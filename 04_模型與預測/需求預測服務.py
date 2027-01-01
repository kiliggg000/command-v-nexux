"""Demand forecasting: panel, MA4 baseline, walk-forward evaluation, band, safety."""

from __future__ import annotations

import math

from 規劃參數 import CONSTANT
from 規劃共用工具 import parse_number, parse_week

MA_WINDOW = int(CONSTANT.get("ma_window", 4))
FOLD_GRID = [int(x) for x in str(CONSTANT.get("fold_grid", "26,30,34,38,42,46")).split(",") if x.strip()]
VALIDATION_WEEKS = int(CONSTANT.get("validation_weeks", 4))
LGBM_DEFAULTS = {
    "n_estimators": int(CONSTANT.get("lgbm_n_estimators", 120)),
    "learning_rate": float(CONSTANT.get("lgbm_learning_rate", 0.08)),
    "num_leaves": int(CONSTANT.get("lgbm_num_leaves", 31)),
    "min_child_samples": int(CONSTANT.get("lgbm_min_child_samples", 20)),
    "random_state": int(CONSTANT.get("lgbm_random_state", 20261230)),
    "min_train_rows": int(CONSTANT.get("lgbm_min_train_rows", 8)),
    "scope": str(CONSTANT.get("lgbm_scope", "per_sku")),
    # extended feature switches (off by default so an existing per-SKU candidate is unchanged)
    "use_brand": bool(CONSTANT.get("lgbm_use_brand", False)),
    "use_promo_age": bool(CONSTANT.get("lgbm_use_promo_age", False)),
    "intervals": bool(CONSTANT.get("lgbm_intervals", False)),
}
LGBM_PARAM_KEYS = ("n_estimators", "learning_rate", "num_leaves", "min_child_samples", "random_state",
                   "min_train_rows", "scope", "use_brand", "use_promo_age", "intervals")
HORIZONS = (1, 4, 8, 12)            # horizon lengths (weeks) for the block-aggregated WAPE
PROMO_AGE_CAP = 26                  # consecutive promotion weeks before the target week are counted up to this
QUANTILE_ALPHAS = (0.1, 0.5, 0.9)   # P10 / P50 / P90 when a candidate is fitted with quantile intervals


def _fast_float(value):
    if value is None or value == "":
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if f == f else None


def build_panel(sales_rows: list[dict]) -> dict:
    """sku -> week -> {kind, forecast, sales, asp, pog}. Missing values stay None."""
    panel: dict[str, dict[int, dict]] = {}
    for r in sales_rows:
        sku = str(r.get("sku", "")).strip()
        if not sku:
            continue
        try:
            week = int(float(r.get("week")))
        except (TypeError, ValueError):
            continue
        if not 1 <= week <= 52:
            continue
        sales = _fast_float(r.get("sales_qty"))
        if sales is not None and sales < 0:
            sales = None
        panel.setdefault(sku, {})[week] = {
            "kind": (r.get("kind") or "Normal").strip(),
            "forecast": _fast_float(r.get("forecast_qty")),
            "sales": sales,
            "asp": _fast_float(r.get("asp")),
            "pog": _fast_float(r.get("pog")),
        }
    return panel


def ma4_at(series: dict[int, dict], week: int):
    """Mean of the previous four consecutive valid sales; None when undefined."""
    if week <= MA_WINDOW:
        return None
    vals = []
    for w in range(week - MA_WINDOW, week):
        rec = series.get(w)
        if not rec or rec.get("sales") is None:
            return None
        vals.append(float(rec["sales"]))
    return sum(vals) / float(MA_WINDOW)


def _mean_valid(series: dict[int, dict]):
    vals = [float(r["sales"]) for r in series.values() if r.get("sales") is not None]
    return sum(vals) / len(vals) if vals else None


# ---------------------------------------------------------------- metrics
def compute_metrics(pairs: list[tuple[float, float]], band: float = 0.2) -> dict:
    """pairs = [(forecast, actual)] on the same held-out rows."""
    n = len(pairs)
    if n == 0:
        return {"n": 0, "wape": None, "bias": None, "mae": None, "coverage": None}
    abs_err = sum(abs(f - y) for f, y in pairs)
    err = sum(f - y for f, y in pairs)
    total_y = sum(y for _, y in pairs)
    covered = sum(1 for f, y in pairs if abs(y - f) <= band * abs(f) + 1e-9)
    return {
        "n": n,
        "wape": None if total_y == 0 else 100.0 * abs_err / total_y,
        "bias": None if total_y == 0 else 100.0 * err / total_y,
        "mae": abs_err / n,
        "coverage": 100.0 * covered / n,
    }


def default_folds(max_week: int, tail_holdout: bool = False) -> list[tuple[int, int, int]]:
    """Expanding window: T in the registry fold grid, validation T+1..T+4.

    With ``tail_holdout`` the last weeks (51-52) are scored as a separate tail fold.
    """
    v = VALIDATION_WEEKS
    folds = [(t, t + 1, t + v) for t in FOLD_GRID if t + v <= max_week]
    if not folds:
        folds = []
        t = max(4, max_week // 3)
        while t + v <= max_week:
            folds.append((t, t + 1, t + v))
            t += v
    if tail_holdout and max_week >= 52:
        tail = (50, 51, 52)
        if tail not in folds:
            folds.append(tail)
    return folds


def build_folds(max_week: int, split: dict | None = None, tail_holdout: bool = False):
    """Fold list from a split config {first_decision_week, step, validation_weeks, tail_holdout}."""
    if not split:
        return default_folds(max_week, tail_holdout)
    first = int(split.get("first_decision_week", 26))
    step = max(1, int(split.get("step", 4)))
    v = max(1, int(split.get("validation_weeks", VALIDATION_WEEKS)))
    tail = bool(split.get("tail_holdout", tail_holdout))
    folds = []
    t = max(4, first)
    while t + v <= max_week:
        folds.append((t, t + 1, t + v))
        t += step
    if tail and max_week >= 52:
        tail_fold = (max_week - 2, max_week - 1, max_week)
        if tail_fold not in folds:
            folds.append(tail_fold)
    return folds


def _candidate_available():
    try:
        import lightgbm  # noqa: F401
        return True
    except Exception:
        return False


def _lgbm_params(params: dict | None) -> dict:
    p = dict(LGBM_DEFAULTS)
    for k in LGBM_PARAM_KEYS:
        if params and params.get(k) not in (None, ""):
            p[k] = params[k]
    return p


class _QuantileLGBM:
    """Three quantile regressors (P10 / P50 / P90); ``predict`` returns the median (P50)."""

    def __init__(self, models: dict):
        self.models = models

    def predict(self, rows):
        return self.models[0.5].predict(rows)

    def predict_interval(self, rows):
        lo = self.models[0.1].predict(rows)
        hi = self.models[0.9].predict(rows)
        return lo, hi


def _fit_lightgbm(train_rows, train_targets, params: dict | None = None):
    import lightgbm as lgb  # imported lazily
    p = _lgbm_params(params)
    common = dict(n_estimators=int(p["n_estimators"]), learning_rate=float(p["learning_rate"]),
                  num_leaves=int(p["num_leaves"]), min_child_samples=int(p["min_child_samples"]),
                  random_state=int(p["random_state"]), verbosity=-1)
    if p.get("intervals"):
        fitted = {}
        for alpha in QUANTILE_ALPHAS:
            m = lgb.LGBMRegressor(objective="quantile", alpha=alpha, **common)
            m.fit(train_rows, train_targets)
            fitted[alpha] = m
        return _QuantileLGBM(fitted)
    model = lgb.LGBMRegressor(**common)
    model.fit(train_rows, train_targets)
    return model


def _promo_age(series, week) -> int:
    """Consecutive promotion weeks immediately before ``week`` (capped at PROMO_AGE_CAP)."""
    n = 0
    for k in range(1, PROMO_AGE_CAP + 1):
        rec = series.get(week - k)
        if not rec or rec.get("kind") != "Promotion":
            break
        n += 1
    return n


def _features(series, week, item_mean, global_mean, brand_code=None, use_brand=False, use_promo_age=False):
    """Features known at forecast time for target ``week``.

    Only lagged information is used: four lagged sales, their mean, the week index, the number of
    promotion weeks among the four lags, and the item mean. The target week's own promotion flag
    or ASP is never a feature (not known at forecast time). Optional extended columns (off by
    default, switched on per model version): the brand code, and the length of the promotion block
    ending at the previous week (``promo_age``).
    """
    lags = []
    promo_lags = 0
    for k in range(1, MA_WINDOW + 1):
        rec = series.get(week - k)
        lags.append(float(rec["sales"]) if rec and rec.get("sales") is not None else -1.0)
        if rec and rec.get("kind") == "Promotion":
            promo_lags += 1
    valid = [v for v in lags if v >= 0]
    lag_mean = sum(valid) / len(valid) if valid else 0.0
    row = lags + [lag_mean, week, float(promo_lags),
                  item_mean if item_mean is not None else (global_mean or 0.0)]
    if use_brand:
        row.append(float(brand_code) if brand_code is not None else -1.0)
    if use_promo_age:
        row.append(float(_promo_age(series, week)))
    return row


def _train_rows(series, train_end, item_mean, global_mean, brand_code=None, params=None):
    """Lag-complete training rows with target week <= train_end."""
    p = params or {}
    xs, ys = [], []
    for w in range(MA_WINDOW + 1, train_end + 1):
        rec = series.get(w)
        if not rec or rec.get("sales") is None:
            continue
        if any(series.get(w - k, {}).get("sales") is None for k in range(1, MA_WINDOW + 1)):
            continue
        xs.append(_features(series, w, item_mean, global_mean, brand_code=brand_code,
                            use_brand=bool(p.get("use_brand")), use_promo_age=bool(p.get("use_promo_age"))))
        ys.append(float(rec["sales"]))
    return xs, ys


def _brand_codes(brand_of: dict | None) -> dict:
    if not brand_of:
        return {}
    return {b: i for i, b in enumerate(sorted({str(v) for v in brand_of.values() if str(v)}))}


def _fit_models_for_fold(panel, train_end, item_means, global_mean, params, brand_of=None):
    """Fit the candidate on rows visible up to ``train_end``.

    ``scope == "pooled"`` returns one model under ``"__pooled__"``; otherwise one model per SKU
    (SKUs without enough rows are simply absent). Fit errors are swallowed (candidate unavailable
    for that fold/SKU) and surface as an empty mapping.
    """
    min_rows = int(params["min_train_rows"])
    codes = _brand_codes(brand_of)
    code_of = {sku: codes.get(str((brand_of or {}).get(sku, "")), -1) for sku in panel}
    if params["scope"] == "pooled":
        xs, ys = [], []
        for sku, series in panel.items():
            x, y = _train_rows(series, train_end, item_means.get(sku), global_mean, code_of.get(sku), params)
            xs.extend(x)
            ys.extend(y)
        if len(xs) < min_rows:
            return {}
        try:
            return {"__pooled__": _fit_lightgbm(xs, ys, params)}
        except Exception:
            return {}
    out = {}
    for sku, series in panel.items():
        xs, ys = _train_rows(series, train_end, item_means.get(sku), global_mean, code_of.get(sku), params)
        if len(xs) < min_rows:
            continue
        try:
            out[sku] = _fit_lightgbm(xs, ys, params)
        except Exception:
            continue
    return out


def _evaluate_pairs(panel: dict, folds: list, include_candidate: bool = True,
                    model_params: dict | None = None, brand_of: dict | None = None) -> dict:
    """Walk-forward pairs per model: {model: [(fold, sku, week, forecast, actual, kind), ...]} and fold meta.

    The candidate honours ``model_params['scope']``: ``pooled`` fits one model per fold, ``per_sku``
    fits one model per SKU per fold (the same scope ``planning_forecast`` uses). Quantile candidates
    also return ``intervals[model] = [(lo, hi, actual), ...]`` for the 80 % P10–P90 interval.
    """
    candidate_ok = include_candidate and _candidate_available()
    models = {"ma4": [], "pns": []}
    if candidate_ok:
        models["lightgbm"] = []
    fold_meta = [{"train_end": t, "validation": [v0, v1]} for t, v0, v1 in folds]
    per_fold = {name: [] for name in models}  # list of (fold_index, sku, week, f, y, kind)
    intervals = {name: [] for name in models} if candidate_ok else {}
    params = _lgbm_params(model_params) if candidate_ok else {}
    codes = _brand_codes(brand_of)
    code_of = {sku: codes.get(str((brand_of or {}).get(sku, "")), -1) for sku in panel}
    use_brand, use_promo_age = bool(params.get("use_brand")), bool(params.get("use_promo_age"))
    for fi, (t, v0, v1) in enumerate(folds):
        global_vals = [float(rec["sales"]) for series in panel.values() for w, rec in series.items()
                       if w <= t and rec.get("sales") is not None]
        global_mean = sum(global_vals) / len(global_vals) if global_vals else 0.0
        item_means = {}
        for sku, series in panel.items():
            vals = [float(r["sales"]) for w, r in series.items() if w <= t and r.get("sales") is not None]
            item_means[sku] = sum(vals) / len(vals) if vals else None
        fitted = {}
        if candidate_ok:
            fitted = _fit_models_for_fold(panel, t, item_means, global_mean, params, brand_of)
        for sku, series in panel.items():
            model = (fitted.get(sku) or fitted.get("__pooled__")) if candidate_ok else None
            for w in range(v0, v1 + 1):
                rec = series.get(w)
                if not rec or rec.get("sales") is None:
                    continue
                actual = float(rec["sales"])
                kind = rec.get("kind") or "Normal"
                m = ma4_at(series, w)
                if m is not None:
                    per_fold["ma4"].append((fi, sku, w, m, actual, kind))
                if rec.get("forecast") is not None:
                    per_fold["pns"].append((fi, sku, w, float(rec["forecast"]), actual, kind))
                if candidate_ok and model is not None:
                    if all(series.get(w - k, {}).get("sales") is not None for k in range(1, MA_WINDOW + 1)):
                        try:
                            x = _features(series, w, item_means.get(sku), global_mean,
                                          brand_code=code_of.get(sku), use_brand=use_brand,
                                          use_promo_age=use_promo_age)
                            pred = float(model.predict([x])[0])
                            pred = max(0.0, pred)
                            per_fold["lightgbm"].append((fi, sku, w, pred, actual, kind))
                            if hasattr(model, "predict_interval"):
                                lo, hi = model.predict_interval([x])
                                intervals["lightgbm"].append((max(0.0, float(lo[0])), max(0.0, float(hi[0])), actual))
                        except Exception:
                            pass
    return {"per_fold": per_fold, "folds": fold_meta, "candidate_available": candidate_ok,
            "intervals": intervals}


def _group_metrics(rows: list, band: float, key_fn, limit: int | None = None) -> list[dict]:
    groups: dict = {}
    for sku, week, f, y in rows:
        k = key_fn(sku, week)
        g = groups.setdefault(k, {"key": k, "pairs": [], "abs_err": 0.0, "err": 0.0, "actual": 0.0})
        g["pairs"].append((f, y))
        g["abs_err"] += abs(f - y)
        g["err"] += f - y
        g["actual"] += y
    out = []
    for k, g in groups.items():
        m = compute_metrics(g["pairs"], band)
        m["key"] = k
        m["abs_err"] = g["abs_err"]
        m["err"] = g["err"]
        m["actual"] = g["actual"]
        out.append(m)
    if limit:
        out.sort(key=lambda x: -x["abs_err"])
        out = out[:limit]
    return out


def _blocks(series: dict, weeks: list, h: int):
    """Non-overlapping consecutive blocks of length h -> [(sum forecast, sum actual)]."""
    out = []
    for i in range(0, len(weeks) - h + 1, h):
        chunk = weeks[i:i + h]
        out.append((sum(series[w][0] for w in chunk), sum(series[w][1] for w in chunk)))
    return out


def _horizon_metrics(rows: list) -> dict:
    """WAPE/bias of forecast sums over non-overlapping H-week blocks per SKU (H in HORIZONS).

    ``rows`` = [(sku, week, forecast, actual)]. Blocks never span a gap in the scored weeks, so a
    SKU scored on weeks 27-50 gives 6 blocks at H=4, 3 at H=8 and 2 at H=12. The quantity a planner
    orders is a sum over the order horizon, so this is the error that matches the decision.
    """
    by_sku: dict[str, dict[int, tuple[float, float]]] = {}
    for sku, w, f, y in rows:
        by_sku.setdefault(sku, {})[w] = (float(f), float(y))
    out = {}
    for h in HORIZONS:
        pairs = []
        for series in by_sku.values():
            run: list[int] = []
            for w in sorted(series):
                if run and w != run[-1] + 1:
                    pairs.extend(_blocks(series, run, h))
                    run = []
                run.append(w)
            if run:
                pairs.extend(_blocks(series, run, h))
        m = compute_metrics(pairs, 0.2)
        out[str(h)] = {"n": m["n"], "wape": m["wape"], "bias": m["bias"]}
    return out


def _sku_distribution(rows: list) -> dict:
    """Distribution of per-SKU WAPE over the held-out rows (median, quartiles, shares at 20/30 %)."""
    by: dict[str, list[float]] = {}
    for sku, _w, f, y in rows:
        g = by.setdefault(sku, [0.0, 0.0])
        g[0] += abs(f - y)
        g[1] += y
    wapes = sorted(100.0 * a / t for a, t in by.values() if t > 0)
    n = len(wapes)
    if not n:
        return {"skus": 0, "median_wape": None, "p25_wape": None, "p75_wape": None,
                "share_le_20": None, "share_le_30": None}

    def _q(p):
        return round(wapes[min(n - 1, max(0, math.ceil(p * n) - 1))], 2)

    return {"skus": n, "median_wape": _q(0.5), "p25_wape": _q(0.25), "p75_wape": _q(0.75),
            "share_le_20": round(100.0 * sum(1 for x in wapes if x <= 20.0) / n, 2),
            "share_le_30": round(100.0 * sum(1 for x in wapes if x <= 30.0) / n, 2)}


def _decile_metrics(rows: list, band: float) -> list[dict]:
    """Volume deciles D1 (highest total actual units) .. D10 (lowest), with WAPE/bias/MAE per decile."""
    vol: dict[str, float] = {}
    for sku, _w, _f, y in rows:
        vol[sku] = vol.get(sku, 0.0) + y
    ranked = sorted(vol, key=lambda s: (-vol[s], s))
    n = len(ranked)
    dec_of = {sku: min(10, 1 + (i * 10) // n) for i, sku in enumerate(ranked)}
    groups: dict[int, list] = {}
    for sku, _w, f, y in rows:
        g = groups.setdefault(dec_of[sku], {"pairs": [], "abs_err": 0.0, "err": 0.0, "actual": 0.0})
        g["pairs"].append((f, y))
        g["abs_err"] += abs(f - y)
        g["err"] += f - y
        g["actual"] += y
    out = []
    for d in sorted(groups):
        g = groups[d]
        m = compute_metrics(g["pairs"], band)
        m.update({"key": f"D{d}", "decile": d, "abs_err": g["abs_err"], "err": g["err"], "actual": g["actual"]})
        out.append(m)
    return out


def _calibration_from_rows(rows: list, band: float, target: float = 0.95, min_samples: int = 30) -> dict:
    """Coverage tolerance from the empirical quantile of |y/f - 1| over held-out rows.

    ``rows`` = [(fold, sku, week, forecast, actual, kind)]. The returned ``coverage_tolerance`` is the
    accuracy tolerance that would contain ``target`` of actuals; it is NOT the policy band ``band``
    (which sets the ordering buffer). Only meaningful out of sample, so it is computed on
    walk-forward residuals. ``coverage_at_current`` is the coverage actually achieved at the policy band.
    """
    ratios = []
    for row in rows:
        f, y = row[3], row[4]
        if f > 0:
            ratios.append(abs(y / f - 1.0))
    n = len(ratios)
    if n < min_samples:
        return {"coverage_tolerance": None, "n": n, "coverage_at_current": None, "status": "not_estimable",
                "target": target}
    ratios.sort()
    idx = min(n - 1, max(0, math.ceil(target * n) - 1))
    return {"coverage_tolerance": round(ratios[idx], 4), "n": n, "target": target,
            "coverage_at_current": round(100.0 * sum(1 for r in ratios if r <= band) / n, 2),
            "status": "estimated"}


def walk_forward(panel: dict, band: float = 0.2, include_candidate: bool = True, folds=None,
                 tail_holdout: bool = False, model_params: dict | None = None,
                 brand_of: dict | None = None, target: float = 0.95, min_samples: int = 30) -> dict:
    """Evaluate MA4, PnS forecast and (when installed) LightGBM on identical held-out rows.

    Besides the pooled weekly metrics each model carries: horizon-aggregated WAPE (H = 1, 4, 8, 12),
    the per-SKU WAPE distribution, promotion/normal and volume-decile cuts, and the coverage tolerance
    for the service ``target``. PnS also gets ``like_for_like`` (restricted to the rows MA4 can
    score) and ``exclusive`` (the rows only PnS has).
    """
    weeks = sorted({w for series in panel.values() for w in series})
    if not weeks:
        return {"folds": [], "models": {}, "candidate_available": _candidate_available()}
    max_week = max(weeks)
    if isinstance(folds, dict):
        fold_list = build_folds(max_week, folds, tail_holdout)
    elif folds:
        fold_list = [tuple(int(x) for x in f) for f in folds]
    else:
        fold_list = default_folds(max_week, tail_holdout)
    ev = _evaluate_pairs(panel, fold_list, include_candidate, model_params, brand_of)
    brand_of = brand_of or {}
    result = {"folds": ev["folds"], "models": {}, "candidate_available": ev["candidate_available"], "band": band}
    ma4_keys = {(row[1], row[2]) for row in ev["per_fold"].get("ma4", [])}
    for name, rows in ev["per_fold"].items():
        pairs = [(row[3], row[4]) for row in rows]
        by_fold = []
        for fi, meta in enumerate(ev["folds"]):
            fp = [(row[3], row[4]) for row in rows if row[0] == fi]
            by_fold.append(dict(meta, metrics=compute_metrics(fp, band)))
        by_sku = [(row[1], row[2], row[3], row[4]) for row in rows]
        kind_of = {(row[1], row[2]): row[5] for row in rows}
        model_out = {
            "pooled": compute_metrics(pairs, band),
            "folds": by_fold,
            "top_errors": _group_metrics(by_sku, band, lambda sku, w: sku, limit=20),
            "by_brand": _group_metrics(by_sku, band, lambda sku, w: brand_of.get(sku, "") or "(unknown)"),
            "by_week": _group_metrics(by_sku, band, lambda sku, w: w),
            "by_regime": _group_metrics(by_sku, band, lambda sku, w: kind_of.get((sku, w), "Normal")),
            "by_volume_decile": _decile_metrics(by_sku, band),
            "horizon": _horizon_metrics(by_sku),
            "sku_distribution": _sku_distribution(by_sku),
            "calibration": _calibration_from_rows(rows, band, target, min_samples),
        }
        if name == "pns":
            lfl_rows = [row for row in rows if (row[1], row[2]) in ma4_keys]
            lfl = [(row[3], row[4]) for row in lfl_rows]
            only = [(row[3], row[4]) for row in rows if (row[1], row[2]) not in ma4_keys]
            model_out["like_for_like"] = dict(compute_metrics(lfl, band), rows=len(lfl),
                                              horizon=_horizon_metrics([(r[1], r[2], r[3], r[4]) for r in lfl_rows]))
            model_out["exclusive"] = dict(compute_metrics(only, band), rows=len(only))
        iv = (ev.get("intervals") or {}).get(name) or []
        if iv:
            widths = []
            for (lo, hi, _y), row in zip(iv, rows):
                if row[3] > 0:
                    widths.append(100.0 * (hi - lo) / row[3])
            widths.sort()
            model_out["intervals"] = {
                "nominal": round(QUANTILE_ALPHAS[-1] - QUANTILE_ALPHAS[0], 2), "n": len(iv),
                "coverage": round(100.0 * sum(1 for lo, hi, y in iv if lo - 1e-9 <= y <= hi + 1e-9) / len(iv), 2),
                # median width as % of the point forecast (a mean is dominated by near-zero forecasts)
                "median_width_pct": round(widths[len(widths) // 2], 2) if widths else None,
            }
        result["models"][name] = model_out
    return result


def calibrate_tolerance(panel: dict, band: float = 0.2, target: float = 0.95, min_samples: int = 30,
                        model: str = "ma4", folds=None, model_params: dict | None = None,
                        brand_of: dict | None = None):
    """Coverage tolerance from the empirical quantile of |y/f - 1| over the model's walk-forward residuals.

    ``band`` is the policy band b (ordering buffer) and is only used to report the coverage actually
    achieved at it. The returned ``coverage_tolerance`` is an accuracy measure, not a policy setting.
    """
    weeks = sorted({w for s in panel.values() for w in s})
    if not weeks:
        return {"coverage_tolerance": None, "n": 0, "coverage_at_current": None, "status": "not_estimable",
                "model": model, "target": target}
    max_week = max(weeks)
    if isinstance(folds, list):
        fold_list = [tuple(int(x) for x in f) for f in folds]
    elif isinstance(folds, dict):
        fold_list = build_folds(max_week, folds, False)
    else:
        fold_list = default_folds(max_week, False)
    include_candidate = model == "lightgbm" and _candidate_available()
    ev = _evaluate_pairs(panel, fold_list, include_candidate, model_params, brand_of)
    rows = ev["per_fold"].get(model) or []
    if model == "lightgbm" and not include_candidate:
        rows = ev["per_fold"]["ma4"]  # candidate unavailable: fall back to the MA4 residuals, reported as such
        model = "ma4"
    out = _calibration_from_rows(rows, band, target, min_samples)
    out["model"] = model
    return out


def planning_forecast(panel: dict, model_kind: str = "ma4", model_params: dict | None = None,
                      brand_of: dict | None = None) -> dict:
    """Final AI forecast for weeks 1..52 with source labels.

    Returns sku -> {week: {"ai": float|None, "source": str}}. ``brand_of`` (sku -> brand) feeds the
    optional brand feature; the quantile wrapper's point forecast is the median.
    """
    out: dict[str, dict[int, dict]] = {}
    params = _lgbm_params(model_params)
    use_brand, use_promo_age = bool(params.get("use_brand")), bool(params.get("use_promo_age"))
    use_lgbm = model_kind == "lightgbm" and _candidate_available()
    pooled_model = None
    global_mean = None
    item_means = {}
    codes = _brand_codes(brand_of)
    if use_lgbm:
        vals = [float(r["sales"]) for s in panel.values() for r in s.values() if r.get("sales") is not None]
        global_mean = sum(vals) / len(vals) if vals else 0.0
        for sku, series in panel.items():
            v = [float(r["sales"]) for r in series.values() if r.get("sales") is not None]
            item_means[sku] = sum(v) / len(v) if v else None
        if params["scope"] == "pooled":
            train_x, train_y = [], []
            for sku, series in panel.items():
                code = codes.get(str((brand_of or {}).get(sku, "")), -1)
                for w in sorted(series):
                    rec = series[w]
                    if rec.get("sales") is None:
                        continue
                    if any(series.get(w - k, {}).get("sales") is None for k in range(1, MA_WINDOW + 1)):
                        continue
                    train_x.append(_features(series, w, item_means[sku], global_mean, brand_code=code,
                                             use_brand=use_brand, use_promo_age=use_promo_age))
                    train_y.append(float(rec["sales"]))
            if len(train_x) >= int(params["min_train_rows"]):
                try:
                    pooled_model = _fit_lightgbm(train_x, train_y, params)
                except Exception:
                    pooled_model = None
    for sku, series in panel.items():
        mean_sales = _mean_valid(series)
        code = codes.get(str((brand_of or {}).get(sku, "")), -1)
        item_forecast = {}
        model = None
        if use_lgbm:
            if params["scope"] == "pooled":
                model = pooled_model
            else:
                train_x, train_y = [], []
                for w in sorted(series):
                    rec = series[w]
                    if rec.get("sales") is None:
                        continue
                    if any(series.get(w - k, {}).get("sales") is None for k in range(1, MA_WINDOW + 1)):
                        continue
                    train_x.append(_features(series, w, mean_sales, global_mean, brand_code=code,
                                             use_brand=use_brand, use_promo_age=use_promo_age))
                    train_y.append(float(rec["sales"]))
                if len(train_x) >= int(params["min_train_rows"]):
                    try:
                        model = _fit_lightgbm(train_x, train_y, params)
                    except Exception:
                        model = None
        for w in range(1, 53):
            rec = series.get(w)
            ai = None
            source = ""
            if model is not None and all(series.get(w - k, {}).get("sales") is not None for k in range(1, MA_WINDOW + 1)):
                try:
                    ai = max(0.0, float(model.predict(
                        [_features(series, w, mean_sales, global_mean, brand_code=code,
                                   use_brand=use_brand, use_promo_age=use_promo_age)])[0]))
                    source = "lightgbm"
                except Exception:
                    ai = None
            if ai is None:
                ai = ma4_at(series, w)
                if ai is not None:
                    source = "ma4"
            if ai is None and rec and rec.get("forecast") is not None:
                ai = float(rec["forecast"])
                source = "pns_fallback"
            if ai is None and mean_sales is not None:
                ai = mean_sales
                source = "mean_fallback"
            item_forecast[w] = {"ai": ai, "source": source or "not_estimable"}
        out[sku] = item_forecast
    return out


def causal_forecast(panel: dict, decision_week: int, model_kind: str = "ma4",
                    model_params: dict | None = None, weeks: int = 52, brand_of: dict | None = None) -> dict:
    """Multi-step forecast from ``decision_week`` using only sales at weeks <= decision_week.

    Used by the decision backtest. MA4 is held flat at the last known 4-week mean for every future
    week. When ``model_kind == "lightgbm"`` and the candidate is installed, a model is fitted on
    rows visible at ``decision_week`` (one per SKU, or one pooled model when
    ``model_params['scope'] == 'pooled'``) and predicts future weeks recursively (predictions become
    the lags of the next step); a week the model cannot produce falls back to the flat MA4 value.
    Returns sku -> {week: {"ai": float|None, "source": str}} for weeks 1..weeks.
    """
    out: dict[str, dict[int, dict]] = {}
    use_lgbm = model_kind == "lightgbm" and _candidate_available()
    fitted, known, item_means, global_mean = {}, {}, {}, 0.0
    params = _lgbm_params(model_params)
    use_brand, use_promo_age = bool(params.get("use_brand")), bool(params.get("use_promo_age"))
    codes = _brand_codes(brand_of)
    if use_lgbm:
        known = {sku: {w: rec for w, rec in series.items() if w <= decision_week}
                 for sku, series in panel.items()}
        vals = [float(r["sales"]) for s in known.values() for r in s.values() if r.get("sales") is not None]
        global_mean = sum(vals) / len(vals) if vals else 0.0
        for sku, series in known.items():
            v = [float(r["sales"]) for r in series.values() if r.get("sales") is not None]
            item_means[sku] = sum(v) / len(v) if v else None
        fitted = _fit_models_for_fold(known, decision_week, item_means, global_mean, params, brand_of)
    for sku, series in panel.items():
        known_s = known.get(sku, {}) if use_lgbm else {
            w: rec for w, rec in series.items() if w <= decision_week}
        vals = [float(r["sales"]) for w, r in sorted(known_s.items()) if r.get("sales") is not None]
        last_vals = [float(known_s[w]["sales"]) for w in range(decision_week - MA_WINDOW + 1, decision_week + 1)
                     if w in known_s and known_s[w].get("sales") is not None]
        if len(last_vals) == MA_WINDOW:
            base = sum(last_vals) / float(MA_WINDOW)
        elif vals:
            base = sum(vals[-MA_WINDOW:]) / len(vals[-MA_WINDOW:])
        else:
            base = None
        model = (fitted.get(sku) or fitted.get("__pooled__")) if use_lgbm else None
        code = codes.get(str((brand_of or {}).get(sku, "")), -1)
        hist = dict(known_s)
        item = {}
        for w in range(1, weeks + 1):
            if w <= decision_week:
                m = ma4_at(series, w)
                if m is None:
                    rec = series.get(w)
                    m = float(rec["forecast"]) if rec and rec.get("forecast") is not None else None
                item[w] = {"ai": m, "source": "ma4" if m is not None else "not_estimable"}
                continue
            if model is not None:
                try:
                    pred = max(0.0, float(model.predict(
                        [_features(hist, w, item_means.get(sku), global_mean, brand_code=code,
                                   use_brand=use_brand, use_promo_age=use_promo_age)])[0]))
                    item[w] = {"ai": pred, "source": "lightgbm"}
                    hist[w] = {"kind": "Normal", "sales": pred, "forecast": None, "asp": None, "pog": None}
                    continue
                except Exception:
                    model = None
            item[w] = {"ai": base, "source": "ma4_flat" if base is not None else "not_estimable"}
        out[sku] = item
    return out


# ---------------------------------------------------------------- safety
def window_total(forecast: dict[int, float], start: int, length: int) -> float:
    """Sum forecast over start..start+length-1, clipped to week 52."""
    end = min(52, start + length - 1)
    if end < start:
        return 0.0
    return sum(float(forecast.get(w) or 0.0) for w in range(start, end + 1))


def recommend_safety(forecast: dict[int, float], decision_week: int, lead_weeks: int, review_weeks: int,
                     safety_min: int, band: float, max_safety: int | None = None) -> int | None:
    """Smallest integer S >= S_min with D(L+R+S) >= (1+b) D(L+R). None when impossible by week 52."""
    max_safety = int(CONSTANT.get("max_safety_weeks", 52)) if max_safety is None else max_safety
    prefix = [0.0] * 54
    for w in range(1, 53):
        prefix[w] = prefix[w - 1] + float(forecast.get(w) or 0.0)

    def total(length: int) -> float:
        end = min(52, decision_week + length - 1)
        return prefix[end] - prefix[decision_week - 1] if end >= decision_week else 0.0

    base = lead_weeks + review_weeks
    target = (1.0 + band) * total(base)
    s = max(0, int(safety_min))
    while s <= max_safety:
        if total(base + s) >= target - 1e-9:
            return s
        s += 1
    return None
