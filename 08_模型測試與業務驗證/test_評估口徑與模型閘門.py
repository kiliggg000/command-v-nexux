"""Behaviour tests for the evaluation-defect fixes (band/gate calibration, reporting cuts, model params).

Written before the code change. Covers:
  - horizon-aggregated WAPE (non-overlapping blocks per SKU) next to the pooled weekly number
  - per-SKU distribution, promotion/normal split, volume deciles
  - like-for-like PnS row (same SKU-weeks as MA4) and the PnS-only rows
  - per-model coverage tolerance inside walk_forward
  - model publish gate judged at the coverage tolerance, not at the policy band
  - pooled candidate params: brand feature, promo-block age feature, quantile intervals
  - the kept 5-year generator carries no per-BU margin / cost-rate tables
"""

from __future__ import annotations

import json
import sys
import types

import pytest

import 需求預測服務 as forecast
from test_修正清單 import _fund_stock, _setup_service
from test_規劃系統 import make_workbook  # noqa: F401  (re-exported for the service fixture)


# ---------------------------------------------------------------- helpers
def _flat_panel(sales=100.0, pns=None, weeks=range(1, 53), kind="Normal"):
    return {w: {"kind": kind, "forecast": (sales if pns is None else pns), "sales": sales,
                "asp": 1.0, "pog": 1} for w in weeks}


def _alternating_panel():
    """MA4 forecast is exactly 150 every week; sales alternate 100 / 200 -> weekly WAPE 33.3 %, H=4 WAPE 0."""
    return {"S1": {w: {"kind": "Normal", "forecast": 150.0, "sales": 100.0 if w % 2 else 200.0,
                       "asp": 1.0, "pog": 1} for w in range(1, 53)}}


def _ten_sku_panel():
    """SKU k (1..10) has mean m = 100*(11-k) and MA4 error d = 0.20*m (k<=5) or 0.50*m (k>=6).

    sales alternate m+d / m-d so MA4 = m and per-SKU WAPE is exactly 20 % or 50 %. SKUs 6..10 are
    Promotion in every week, so the promo split is 50 % vs 20 %.
    """
    panel = {}
    for k in range(1, 11):
        m = 100.0 * (11 - k)
        d = (0.20 if k <= 5 else 0.50) * m
        sku = f"S{k:02d}"
        panel[sku] = {}
        for w in range(1, 53):
            panel[sku][w] = {"kind": "Promotion" if k >= 6 else "Normal", "forecast": m,
                             "sales": m + d if w % 2 else m - d, "asp": 1.0, "pog": 1}
    return panel


class _StubLGBM:
    fits: list = []

    def __init__(self, **kw):
        self.kw = kw

    def fit(self, X, y):
        _StubLGBM.fits.append({"n": len(X), "cols": len(X[0]) if X else 0, "kw": self.kw})
        self.mean = sum(y) / len(y) if y else 0.0
        return self

    def predict(self, X):
        return [self.mean] * len(X)


@pytest.fixture
def stub_lgbm(monkeypatch):
    mod = types.ModuleType("lightgbm")
    mod.LGBMRegressor = _StubLGBM
    monkeypatch.setitem(sys.modules, "lightgbm", mod)
    _StubLGBM.fits = []
    return _StubLGBM


# ---------------------------------------------------------------- horizon aggregation
def test_horizon_aggregation_sums_forecasts_over_non_overlapping_blocks():
    res = forecast.walk_forward(_alternating_panel(), band=0.2)
    ma4 = res["models"]["ma4"]
    assert ma4["pooled"]["wape"] == pytest.approx(100 * 50 / 150, abs=0.01)
    h = ma4["horizon"]
    assert set(h) == {"1", "4", "8", "12"}
    # H=1 is the pooled weekly number; H=4/8/12 cancel the alternating error exactly
    assert h["1"]["wape"] == pytest.approx(ma4["pooled"]["wape"])
    assert h["1"]["n"] == ma4["pooled"]["n"]
    assert h["4"]["wape"] == pytest.approx(0.0, abs=1e-9) and h["4"]["n"] == 6
    assert h["8"]["wape"] == pytest.approx(0.0, abs=1e-9) and h["8"]["n"] == 3
    assert h["12"]["wape"] == pytest.approx(0.0, abs=1e-9) and h["12"]["n"] == 2


def test_horizon_aggregation_keeps_a_persistent_bias():
    # forecast 120 vs actual 100 every week: weekly WAPE 20 % and the 4-week block WAPE is also 20 %
    panel = {"S1": {w: {"kind": "Normal", "forecast": 120.0, "sales": 100.0, "asp": 1.0, "pog": 1}
                    for w in range(1, 53)}}
    res = forecast.walk_forward(panel, band=0.2)
    ma4 = res["models"]["ma4"]  # MA4 = 100 -> WAPE 0
    assert ma4["pooled"]["wape"] == pytest.approx(0.0, abs=1e-9)
    pns = res["models"]["pns"]
    assert pns["pooled"]["wape"] == pytest.approx(20.0)
    assert pns["horizon"]["4"]["wape"] == pytest.approx(20.0)
    assert pns["horizon"]["8"]["bias"] == pytest.approx(20.0)


# ---------------------------------------------------------------- distribution, regime, decile, like-for-like
def test_sku_distribution_regime_and_volume_decile_cuts():
    res = forecast.walk_forward(_ten_sku_panel(), band=0.2)
    ma4 = res["models"]["ma4"]
    assert ma4["pooled"]["wape"] == pytest.approx(100 * (0.2 * 4000 + 0.5 * 1500) / 5500)  # volume-weighted
    dist = ma4["sku_distribution"]
    assert dist["skus"] == 10
    assert dist["median_wape"] == pytest.approx(20.0)
    assert dist["share_le_20"] == pytest.approx(50.0)
    assert dist["share_le_30"] == pytest.approx(50.0)
    reg = {g["key"]: g for g in ma4["by_regime"]}
    assert set(reg) == {"Normal", "Promotion"}
    assert reg["Normal"]["wape"] == pytest.approx(20.0) and reg["Normal"]["n"] == 5 * 24
    assert reg["Promotion"]["wape"] == pytest.approx(50.0) and reg["Promotion"]["n"] == 5 * 24
    dec = ma4["by_volume_decile"]
    assert [d["key"] for d in dec] == [f"D{i}" for i in range(1, 11)]
    assert dec[0]["wape"] == pytest.approx(20.0) and dec[0]["n"] == 24     # top decile = S01
    assert dec[-1]["wape"] == pytest.approx(50.0) and dec[-1]["n"] == 24   # bottom decile = S10


def test_pns_like_for_like_row_uses_the_ma4_rows_only():
    panel = {"A": _flat_panel(sales=100.0, pns=110.0)}
    # B has sales only from week 47 -> MA4 is undefined for every scored week (27..50); PnS still forecasts it
    panel["B"] = {w: {"kind": "Normal", "forecast": 500.0, "sales": 100.0, "asp": 1.0, "pog": 1}
                  for w in range(47, 53)}
    res = forecast.walk_forward(panel, band=0.2)
    ma4, pns = res["models"]["ma4"], res["models"]["pns"]
    assert ma4["pooled"]["n"] == 24                      # A only
    assert pns["pooled"]["n"] == 28                      # A + 4 weeks of B
    lfl = pns["like_for_like"]
    assert lfl["n"] == ma4["pooled"]["n"] == 24
    assert lfl["wape"] == pytest.approx(10.0) and lfl["bias"] == pytest.approx(10.0)
    assert pns["exclusive"]["n"] == 4 and pns["exclusive"]["wape"] == pytest.approx(400.0)


def test_walk_forward_reports_calibration_per_model_at_the_service_target():
    panel = _alternating_panel()
    panel["S2"] = {w: dict(rec) for w, rec in panel["S1"].items()}
    res = forecast.walk_forward(panel, band=0.2, target=0.8)
    cal = res["models"]["ma4"]["calibration"]
    assert cal["status"] == "estimated" and cal["target"] == 0.8 and cal["n"] == 48
    direct = forecast.calibrate_tolerance(panel, band=0.2, target=0.8)
    assert cal["coverage_tolerance"] == direct["coverage_tolerance"]
    assert res["models"]["pns"]["calibration"]["status"] == "estimated"


# ---------------------------------------------------------------- model publish gate
def _model_row(version, **metrics):
    return {"version": version, "name": version, "kind": "lightgbm", "status": "candidate",
            "created_at": "2026-01-01T00:00:00+00:00", "params": json.dumps({"scope": "pooled"}),
            "metrics": json.dumps(metrics), "note": "synthetic metrics for the gate test"}


def _metrics(band, coverage=38.0, horizon8=8.0, tol_key="coverage_tolerance"):
    return {"band": 0.2,
            "pooled": {"n": 100, "wape": 10.0, "bias": 1.0, "coverage": coverage},
            "horizon": {"8": {"n": 20, "wape": horizon8, "bias": 0.5}},
            "baselines": {"ma4": {"wape": 20.0}, "pns": {"wape": 25.0},
                          "ma4_horizon": {"8": {"n": 20, "wape": 9.0, "bias": 0.1}}},
            "calibration": {tol_key: band, "target": 0.95, "status": "estimated", "n": 100},
            "baseline_calibration": {tol_key: 0.55, "target": 0.95, "status": "estimated", "n": 100}}


def test_gate_judges_coverage_at_the_coverage_tolerance_not_the_policy_band(tmp_path):
    svc, _wb = _setup_service(tmp_path)
    rows = svc.store.read("model_versions")
    # coverage at the policy band (38 %) is below the old 50 % bar, but the band needed for 95 % is no
    # wider than MA4's (0.50 <= 0.55) -> the gate passes
    rows.append(_model_row("M8", **_metrics(0.50)))
    # needs a wider band than MA4 -> the gate fails and publishing is refused
    rows.append(_model_row("M7", **_metrics(0.70)))
    # metrics stored before the tolerance rename (key "suggested_band") are still judged
    rows.append(_model_row("M4", **_metrics(0.50, tol_key="suggested_band")))
    # no calibration recorded -> cannot be judged -> fails (never passes by default)
    rows.append(_model_row("M6", **{"band": 0.2, "pooled": {"n": 100, "wape": 10.0, "bias": 1.0, "coverage": 90.0},
                                    "baselines": {"ma4": {"wape": 20.0}, "pns": {"wape": 25.0}}}))
    # weekly WAPE better than MA4 but the 8-week order-horizon WAPE is worse (18 vs 9) -> refused
    rows.append(_model_row("M5", **_metrics(0.50, horizon8=18.0)))
    svc.store.write("model_versions", rows)

    g8 = {g["id"]: g for g in svc.model_gates("M8")["gates"]}
    assert g8["coverage_ok"]["ok"] is True and "0.5" in g8["coverage_ok"]["detail"] and "0.55" in g8["coverage_ok"]["detail"]
    assert g8["horizon_wape_below_ma4"]["ok"] is True
    assert svc.model_gates("M8")["ok"] is True
    assert svc.model_gates("M4")["ok"] is True
    assert svc.publish_model("M8", actor="t")["status"] == "active"
    svc.rollback_model("M1", actor="t")

    g7 = {g["id"]: g for g in svc.model_gates("M7")["gates"]}
    assert g7["coverage_ok"]["ok"] is False
    with pytest.raises(Exception) as exc:
        svc.publish_model("M7", actor="t")
    assert "publish blocked" in str(exc.value).lower() or getattr(exc.value, "code", "") == "PUBLISH_BLOCKED"
    g6 = {g["id"]: g for g in svc.model_gates("M6")["gates"]}
    assert g6["coverage_ok"]["ok"] is False and g6["horizon_wape_below_ma4"]["ok"] is False
    g5 = {g["id"]: g for g in svc.model_gates("M5")["gates"]}
    assert g5["horizon_wape_below_ma4"]["ok"] is False and g5["coverage_ok"]["ok"] is True
    assert svc.model_gates("M5")["ok"] is False


def test_evaluate_model_stores_calibration_horizon_and_distribution(tmp_path):
    svc, _wb = _setup_service(tmp_path)
    _fund_stock(svc)
    mv = svc.register_model({"kind": "ma4", "name": "MA4 twin"})["version"]
    out = svc.evaluate_model(mv, actor="t")
    m = out["metrics"]
    for key in ("calibration", "baseline_calibration", "horizon", "sku_distribution", "by_regime"):
        assert m.get(key), key
    assert m["calibration"]["target"] == 0.95
    assert m["calibration"]["coverage_tolerance"] == m["baseline_calibration"]["coverage_tolerance"]
    assert set(m["horizon"]) == {"1", "4", "8", "12"}
    assert "pns_like_for_like" in m["baselines"]
    # an identical MA4 twin still cannot pass the accuracy gate
    gates = {g["id"]: g["ok"] for g in svc.model_gates(mv)["gates"]}
    assert gates["wape_below_ma4"] is False and gates["coverage_ok"] is True


# ---------------------------------------------------------------- candidate model params
def test_pooled_candidate_with_brand_promo_age_and_quantile_intervals(stub_lgbm):
    panel = {s: _flat_panel(sales=100.0) for s in ("S1", "S2", "S3")}
    brand_of = {"S1": "B1", "S2": "B1", "S3": "B2"}
    params = {"scope": "pooled", "use_brand": True, "use_promo_age": True, "intervals": True}
    res = forecast.walk_forward(panel, band=0.2, model_params=params, brand_of=brand_of)
    lgb = res["models"]["lightgbm"]
    assert lgb["pooled"]["n"] > 0 and "intervals" in lgb
    assert lgb["intervals"]["nominal"] == 0.8 and "coverage" in lgb["intervals"]
    # one pooled fit per fold; with quantile intervals three quantile models per fit; 10 feature columns
    assert len(stub_lgbm.fits) == 6 * 3
    assert all(f["cols"] == 10 for f in stub_lgbm.fits)
    assert all(f["kw"].get("objective") == "quantile" for f in stub_lgbm.fits)
    assert sorted(f["kw"].get("alpha") for f in stub_lgbm.fits[:3]) == [0.1, 0.5, 0.9]
    # default params keep the original 8 columns and one fit per fold (no behaviour change for M2)
    stub_lgbm.fits.clear()
    forecast.walk_forward(panel, band=0.2, model_params={"scope": "pooled"})
    assert len(stub_lgbm.fits) == 6 and all(f["cols"] == 8 for f in stub_lgbm.fits)


def test_planning_and_causal_forecast_use_the_same_extended_features(stub_lgbm):
    panel = {s: _flat_panel(sales=100.0) for s in ("S1", "S2")}
    brand_of = {"S1": "B1", "S2": "B2"}
    params = {"scope": "pooled", "use_brand": True, "use_promo_age": True, "intervals": True}
    pf = forecast.planning_forecast(panel, "lightgbm", params, brand_of=brand_of)
    assert pf["S1"][10]["source"] == "lightgbm"
    assert len(stub_lgbm.fits) == 3 and all(f["cols"] == 10 for f in stub_lgbm.fits)
    stub_lgbm.fits.clear()
    cf = forecast.causal_forecast(panel, 30, "lightgbm", params, brand_of=brand_of)
    assert cf["S1"][31]["source"] == "lightgbm"
    assert len(stub_lgbm.fits) == 3 and all(f["cols"] == 10 for f in stub_lgbm.fits)


# ---------------------------------------------------------------- evaluation store size
def test_csv_store_reads_evaluation_results_larger_than_the_default_field_limit(tmp_path):
    """A forecast evaluation now carries horizon/decile/regime/calibration payloads for 3 models and
    its JSON result exceeds the csv module's default 128 KiB field limit; the store must still read it."""
    from 本地CSV儲存庫 import CsvStore
    store = CsvStore(str(tmp_path))
    big = json.dumps({"blob": "x" * 200_000})
    assert len(big) > 131072
    store.write("evaluations", [{"eval_id": "EV-0001", "kind": "forecast_accuracy", "result": big}])
    store.append("evaluations", [{"eval_id": "EV-0002", "kind": "forecast_accuracy", "result": "{}"}], key="eval_id")
    rows = store.read("evaluations")
    assert [r["eval_id"] for r in rows] == ["EV-0001", "EV-0002"] and rows[0]["result"] == big


# ---------------------------------------------------------------- generator compliance
def test_generator_has_no_per_bu_margin_or_year_rate_tables():
    import 生成五年模擬歷史 as gen
    assert not hasattr(gen, "BU_MARGIN"), "per-BU margin table is sponsor-derived; use one generic margin"
    assert 0.15 <= gen.DEFAULT_MARGIN <= 0.35
    for name in ("HANDLING_PER_PALLET", "HOLDING_ANNUAL_PCT", "ORDER_COST", "WASTE_PCT", "GOODWILL_PCT"):
        val = getattr(gen, name)
        assert isinstance(val, (int, float)) and not isinstance(val, bool), f"{name} must be one generic constant"
    assert isinstance(gen.TIER_MULT, dict) and set(gen.TIER_MULT) == {"critical", "normal", "low"}
