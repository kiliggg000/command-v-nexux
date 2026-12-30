"""Demand forecasting: panel, MA4 baseline, walk-forward evaluation, band, safety."""

from __future__ import annotations

import math

from 規劃共用工具 import parse_number, parse_week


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
    if week <= 4:
        return None
    vals = []
    for w in range(week - 4, week):
        rec = series.get(w)
        if not rec or rec.get("sales") is None:
            return None
        vals.append(float(rec["sales"]))
    return sum(vals) / 4.0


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


def default_folds(max_week: int) -> list[tuple[int, int, int]]:
    """Expanding window: T in {26,30,34,38,42,46}, validation T+1..T+4."""
    folds = [(t, t + 1, t + 4) for t in (26, 30, 34, 38, 42, 46) if t + 4 <= max_week]
    if folds:
        return folds
    folds = []
    t = max(4, max_week // 3)
    while t + 4 <= max_week:
        folds.append((t, t + 1, t + 4))
        t += 4
    return folds


def _candidate_available():
    try:
        import lightgbm  # noqa: F401
        return True
    except Exception:
        return False


def _fit_lightgbm(train_rows, train_targets):
    import lightgbm as lgb  # imported lazily
    model = lgb.LGBMRegressor(n_estimators=120, learning_rate=0.08, num_leaves=31, min_child_samples=20,
                              random_state=20261230, verbosity=-1)
    model.fit(train_rows, train_targets)
    return model


def _features(series, week, item_mean, global_mean, kind_flag):
    lags = []
    for k in range(1, 5):
        rec = series.get(week - k)
        lags.append(float(rec["sales"]) if rec and rec.get("sales") is not None else -1.0)
    return lags + [sum(v for v in lags if v >= 0) / max(1, sum(1 for v in lags if v >= 0)), week,
                   1.0 if kind_flag == "Promotion" else 0.0,
                   item_mean if item_mean is not None else (global_mean or 0.0)]


def walk_forward(panel: dict, band: float = 0.2, include_candidate: bool = True) -> dict:
    """Evaluate MA4, PnS forecast and (when installed) LightGBM on identical held-out rows."""
    weeks = sorted({w for series in panel.values() for w in series})
    if not weeks:
        return {"folds": [], "models": {}, "candidate_available": _candidate_available()}
    max_week = max(weeks)
    folds = default_folds(max_week)
    candidate_ok = include_candidate and _candidate_available()
    models = {"ma4": {"pairs": [], "folds": []}, "pns": {"pairs": [], "folds": []}}
    if candidate_ok:
        models["lightgbm"] = {"pairs": [], "folds": []}

    for t, v0, v1 in folds:
        fold_pairs = {"ma4": [], "pns": []}
        if candidate_ok:
            fold_pairs["lightgbm"] = []
        # training data for candidate: rows with 4 lags and a target inside train weeks
        train_x, train_y = [], []
        global_vals = []
        for series in panel.values():
            for w, rec in series.items():
                if w <= t and rec.get("sales") is not None:
                    global_vals.append(float(rec["sales"]))
        global_mean = sum(global_vals) / len(global_vals) if global_vals else 0.0
        model = None
        if candidate_ok:
            item_means = {}
            for sku, series in panel.items():
                vals = [float(r["sales"]) for w, r in series.items() if w <= t and r.get("sales") is not None]
                item_means[sku] = sum(vals) / len(vals) if vals else None
            for sku, series in panel.items():
                for w in range(5, t + 1):
                    rec = series.get(w)
                    if not rec or rec.get("sales") is None:
                        continue
                    if any(series.get(w - k, {}).get("sales") is None for k in range(1, 5)):
                        continue
                    train_x.append(_features(series, w, item_means[sku], global_mean, rec.get("kind")))
                    train_y.append(float(rec["sales"]))
            if train_x:
                try:
                    model = _fit_lightgbm(train_x, train_y)
                except Exception:
                    model = None
        item_means_all = {}
        for sku, series in panel.items():
            vals = [float(r["sales"]) for w, r in series.items() if w <= t and r.get("sales") is not None]
            item_means_all[sku] = sum(vals) / len(vals) if vals else None
        for sku, series in panel.items():
            for w in range(v0, v1 + 1):
                rec = series.get(w)
                if not rec or rec.get("sales") is None:
                    continue
                actual = float(rec["sales"])
                m = ma4_at(series, w)
                if m is not None:
                    fold_pairs["ma4"].append((m, actual))
                if rec.get("forecast") is not None:
                    fold_pairs["pns"].append((float(rec["forecast"]), actual))
                if candidate_ok and model is not None:
                    if all(series.get(w - k, {}).get("sales") is not None for k in range(1, 5)):
                        try:
                            pred = float(model.predict([_features(series, w, item_means_all[sku], global_mean,
                                                                   rec.get("kind"))])[0])
                            pred = max(0.0, pred)
                            fold_pairs["lightgbm"].append((pred, actual))
                        except Exception:
                            pass
        for name, pairs in fold_pairs.items():
            models[name]["pairs"].extend(pairs)
            models[name]["folds"].append({"train_end": t, "validation": [v0, v1],
                                          "metrics": compute_metrics(pairs, band)})

    result = {"folds": [{"train_end": t, "validation": [v0, v1]} for t, v0, v1 in folds],
              "models": {}, "candidate_available": candidate_ok, "band": band}
    for name, data in models.items():
        result["models"][name] = {"pooled": compute_metrics(data["pairs"], band), "folds": data["folds"]}
    return result


def calibrate_band(panel: dict, band: float = 0.2, target: float = 0.95, min_samples: int = 30):
    """Suggest b from the empirical 95th percentile of |y/f - 1| over walk-forward PnS pairs."""
    ratios = []
    weeks = sorted({w for s in panel.values() for w in s})
    if not weeks:
        return {"suggested_band": None, "n": 0, "coverage_at_current": None, "status": "not_estimable"}
    max_week = max(weeks)
    for t, v0, v1 in default_folds(max_week):
        for series in panel.values():
            for w in range(v0, v1 + 1):
                rec = series.get(w)
                if not rec or rec.get("sales") is None or not rec.get("forecast"):
                    continue
                f = float(rec["forecast"])
                if f > 0:
                    ratios.append(abs(float(rec["sales"]) / f - 1.0))
    n = len(ratios)
    if n < min_samples:
        return {"suggested_band": None, "n": n, "coverage_at_current": None, "status": "not_estimable"}
    ratios.sort()
    idx = min(n - 1, max(0, math.ceil(target * n) - 1))
    return {"suggested_band": round(ratios[idx], 4), "n": n,
            "coverage_at_current": round(100.0 * sum(1 for r in ratios if r <= band) / n, 2),
            "status": "estimated"}


def planning_forecast(panel: dict, model_kind: str = "ma4") -> dict:
    """Final AI forecast for weeks 1..52 with source labels.

    Returns sku -> {week: {"ai": float|None, "source": str}}.
    """
    out: dict[str, dict[int, dict]] = {}
    all_series = panel
    global_mean = None
    if model_kind != "ma4":
        # LightGBM planning forecast trained on the full visible history.
        vals = [float(r["sales"]) for s in all_series.values() for r in s.values() if r.get("sales") is not None]
        global_mean = sum(vals) / len(vals) if vals else 0.0
    for sku, series in all_series.items():
        mean_sales = _mean_valid(series)
        item_forecast = {}
        model = None
        if model_kind == "lightgbm" and _candidate_available():
            train_x, train_y = [], []
            for w in sorted(series):
                rec = series[w]
                if rec.get("sales") is None:
                    continue
                if any(series.get(w - k, {}).get("sales") is None for k in range(1, 5)):
                    continue
                train_x.append(_features(series, w, mean_sales, global_mean, rec.get("kind")))
                train_y.append(float(rec["sales"]))
            if len(train_x) >= 8:
                try:
                    model = _fit_lightgbm(train_x, train_y)
                except Exception:
                    model = None
        for w in range(1, 53):
            rec = series.get(w)
            ai = None
            source = ""
            if model is not None and all(series.get(w - k, {}).get("sales") is not None for k in range(1, 5)):
                try:
                    ai = max(0.0, float(model.predict([_features(series, w, mean_sales, global_mean,
                                                                   rec.get("kind") if rec else "Normal")])[0]))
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


# ---------------------------------------------------------------- safety
def window_total(forecast: dict[int, float], start: int, length: int) -> float:
    """Sum forecast over start..start+length-1, clipped to week 52."""
    end = min(52, start + length - 1)
    if end < start:
        return 0.0
    return sum(float(forecast.get(w) or 0.0) for w in range(start, end + 1))


def recommend_safety(forecast: dict[int, float], decision_week: int, lead_weeks: int, review_weeks: int,
                     safety_min: int, band: float, max_safety: int = 52) -> int | None:
    """Smallest integer S >= S_min with D(L+R+S) >= (1+b) D(L+R). None when impossible by week 52."""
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
