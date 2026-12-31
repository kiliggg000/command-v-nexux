"""Audit fixes (outputs/CLC26_Testing_Behaviour_Audit.md, H1–H5 / M1–M12).

Each test encodes the intended behaviour from the spec (01_比賽要求與業務分析/*.md,
outputs/CLC26_Fix_List.md) or from the UI's own promise, and was written to fail on the
code as audited (commit 1f3fd0f) before the fix.
"""

from __future__ import annotations

import copy
import json
import os
import sys
import types

import pytest

from test_規劃系統 import make_workbook, write_xlsx

import 補貨決策服務 as replenish
import 需求預測服務 as forecast
import 決策回測服務 as backtest_mod
import MOQ規則導入服務 as ingest
from 規劃共用工具 import read_csv
from 規劃資料契約 import ContractError, DEFAULT_POLICY_PARAMS, RuleRecord, validate_policy_params
from 補貨決策服務 import RuleBook

SALES_HEADER = ["Item", "Week", "Forecast Type", "Forecast Qty (Unit)", "Sales Qty (Unit)", "ASP", "No. of POG Stores"]
MASTER_HEADER = ["Item Code", "BU", "BU Name", "DEPT", "DEPT Name", "Class", "Brand", "Split", "Inner", "Supplier",
                 "Leadtime (Days)", "COO"]
MOQ_HEADER = ["No.", "Supplier", "Item", "Brand", "Split", "Inner", "Case", "Remark", "Max Cases per 20ft Containers"]


def _workbook(path, max_cases):
    """Two SKUs of one supplier; the MOQ sheet value is parameterised."""
    sales = [SALES_HEADER]
    for w in range(1, 53):
        sales.append(["S1", w, "Normal", 100, 100, 10.0, 100])
        sales.append(["S2", w, "Normal", 200, 200, 10.0, 100])
    master = [MASTER_HEADER,
              ["S1", "1", "BU", "D", "DEPT", "C", "B1", 1, 10, "SUP", 7, "CN"],
              ["S2", "1", "BU", "D", "DEPT", "C", "B1", 1, 10, "SUP", 7, "CN"]]
    moq = [MOQ_HEADER,
           ["1", "SUP", "S1", "B1", 1, 10, 10, "", max_cases],
           ["2", "SUP", "S2", "B1", 1, 10, 10, "", max_cases]]
    write_xlsx(path, [("Sales", sales), ("Item Master", master), ("MOQ", moq)])
    return path


def _import(svc, wb, assignments=None, sheets=None):
    pv = svc.preview_source(wb)
    if assignments is None:
        assignments = {b["block_id"]: {"kind": "max_cases_per_container", "scope_type": "supplier"}
                       for b in pv["moq"]["blocks"]}
    return svc.commit_source(wb, assignments, actor="tester", sheets=sheets), pv


def _active_rules(svc):
    return [r for r in svc.store.read("rules") if r.get("status") == "confirmed"]


# ---------------------------------------------------------------- H1 / M2
def test_h1_reimport_of_a_revised_workbook_replaces_its_rules(tmp_path):
    from 規劃應用服務 import PlanningService
    svc = PlanningService(str(tmp_path / "data"), source_dirs=[str(tmp_path)])
    wb = _workbook(str(tmp_path / "wb.xlsx"), 1000)
    res1, _ = _import(svc, wb)
    r1 = _active_rules(svc)
    assert len(r1) == 2 and all(float(r["value"]) == 1000.0 for r in r1)
    assert all(r["batch_id"] == res1["batch_id"] for r in r1)
    # revise the same file (same name, new content -> new batch) and re-import
    _workbook(wb, 1500)
    res2, _ = _import(svc, wb)
    assert res2["batch_id"] != res1["batch_id"]
    assert res2["rules_added"] == 2
    active = _active_rules(svc)
    assert len(active) == 2 and all(float(r["value"]) == 1500.0 for r in active)
    assert all(r["batch_id"] == res2["batch_id"] for r in active)
    # the old rows are kept as superseded history, never active
    old = [r for r in svc.store.read("rules") if r["batch_id"] == res1["batch_id"]]
    assert old and all(r["status"] == "superseded" for r in old)


def test_m2_reclassify_and_subset_reimport_keep_the_right_rules(tmp_path):
    from 規劃應用服務 import PlanningService
    svc = PlanningService(str(tmp_path / "data"), source_dirs=[str(tmp_path)])
    wb = _workbook(str(tmp_path / "wb.xlsx"), 1000)
    _import(svc, wb)
    assert len(_active_rules(svc)) == 2
    # re-import only the Sales sheet: MOQ blocks/rules from the other sheets stay
    res, _ = _import(svc, wb, assignments={}, sheets=["Sales"])
    assert len(_active_rules(svc)) == 2 and len(svc.store.read("moq_blocks")) == 1
    assert res["rules_added"] == 0
    # re-classify the block as unclassified: its rules disappear
    pv = svc.preview_source(wb)
    bid = pv["moq"]["blocks"][0]["block_id"]
    svc.commit_source(wb, {bid: {"kind": "unclassified"}}, actor="tester")
    assert _active_rules(svc) == [] and svc.store.read("moq_blocks")[0]["status"] == "unclassified"
    # re-classify back: rules return
    svc.commit_source(wb, {bid: {"kind": "max_cases_per_container"}}, actor="tester")
    assert len(_active_rules(svc)) == 2


# ---------------------------------------------------------------- H4
def test_h4_scenario_chart_uses_the_largest_delta_sku(tmp_path):
    from 規劃應用服務 import PlanningService
    svc = PlanningService(str(tmp_path / "data"), source_dirs=[str(tmp_path)])
    _import(svc, make_workbook(str(tmp_path / "wb.xlsx")))
    svc.update_settings("A1", {"stock": 0, "wac": 5.0}, actor="t", reason="no stock")
    svc.update_settings("A2", {"stock": 100000, "wac": 5.0}, actor="t", reason="stocked")
    svc.update_settings("B1", {"stock": 100000, "wac": 5.0}, actor="t", reason="stocked")
    run_id = svc.create_plan()["run_id"]
    sc = svc.save_scenario({"name": "x2", "scope": {"type": "all"},
                            "config": {"demand_multiplier": 2.0, "baseline_run": run_id}})
    res = svc.run_scenario(sc["scenario_id"])
    by_sku = {r["sku"]: r for r in res["rows"]}
    best = max(res["rows"], key=lambda r: abs(r["delta_cases"]))["sku"]
    assert by_sku["A1"]["delta_cases"] > 0 and best == "A1"
    assert res["chart"]["sku"] == best


# ---------------------------------------------------------------- H5
def test_h5_exact_cases_recomputes_ledger_cost_and_container_plan(tmp_path):
    from 規劃應用服務 import PlanningService
    svc = PlanningService(str(tmp_path / "data"), source_dirs=[str(tmp_path)])
    _import(svc, make_workbook(str(tmp_path / "wb.xlsx")))
    svc.update_settings("A2", {"stock": 0, "wac": 10.0}, actor="t", reason="no stock")
    run_id = svc.create_plan()["run_id"]
    base = svc.sku_detail("A2")["line"]["cases"]
    n = base + 100
    res = svc.what_if(run_id, "A2", {"exact_cases": n})
    sc = res["scenario"]
    assert sc["cases"] == n and res["delta_cases"] == 100
    arrivals = [r for r in sc["ledger"] if r["arrival"] > 0]
    assert arrivals and arrivals[0]["arrival"] == n * 5  # A2 case pack = 5
    assert sc["cost_total"] == pytest.approx(n * 5 * 10.0, abs=0.01)
    assert sc["container_plan"]["total_cases"] == n


# ---------------------------------------------------------------- H2 (stub LightGBM)
class _StubLGBM:
    fits: list = []

    def __init__(self, **kw):
        self.kw = kw

    def fit(self, X, y):
        _StubLGBM.fits.append(len(X))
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


def test_h2_plan_uses_active_model_params(tmp_path, stub_lgbm):
    from 規劃應用服務 import PlanningService
    svc = PlanningService(str(tmp_path / "data"), source_dirs=[str(tmp_path)])
    _import(svc, make_workbook(str(tmp_path / "wb.xlsx")))
    svc.store.write("model_versions", [
        {"version": "M1", "name": "MA4", "kind": "ma4", "status": "retired", "params": "{}", "metrics": "{}"},
        {"version": "M2", "name": "pooled lgbm", "kind": "lightgbm", "status": "active",
         "params": json.dumps({"scope": "pooled"}), "metrics": "{}"},
    ])
    stub_lgbm.fits.clear()
    svc.create_plan("t")
    assert len(stub_lgbm.fits) == 1  # pooled -> one model; params from the model version, not defaults
    line = svc.sku_detail("A1")["line"]
    assert line["forecast_ai_source"]["5"] == "lightgbm"


def test_h2_evaluation_honours_model_scope(stub_lgbm):
    panel = {s: {w: {"kind": "Normal", "forecast": 10.0, "sales": 10.0 * w, "asp": 10.0, "pog": 100.0}
                 for w in range(1, 31)} for s in ("S1", "S2", "S3")}
    stub_lgbm.fits.clear()
    forecast._evaluate_pairs(panel, [(26, 27, 30)], include_candidate=True,
                             model_params={"scope": "per_sku"})
    assert len(stub_lgbm.fits) == 3  # one model per SKU
    stub_lgbm.fits.clear()
    forecast._evaluate_pairs(panel, [(26, 27, 30)], include_candidate=True,
                             model_params={"scope": "pooled"})
    assert len(stub_lgbm.fits) == 1


def test_h2_decision_backtest_uses_the_selected_model(stub_lgbm):
    panel = {s: {w: {"kind": "Normal", "forecast": 10.0 * w, "sales": 10.0 * w, "asp": 10.0, "pog": 100.0}
                 for w in range(1, 53)} for s in ("S1", "S2")}
    master = [{"sku": s, "supplier": "SUP", "coo": "CN", "brand": "B", "lead_days": 7, "case_pack": 10}
              for s in ("S1", "S2")]
    settings = {s: {"stock": 1000, "reserved": 0, "wac": 5.0} for s in ("S1", "S2")}
    pol = copy.deepcopy(DEFAULT_POLICY_PARAMS)
    cf = forecast.causal_forecast(panel, 30, "lightgbm", {"scope": "per_sku"})
    assert cf["S1"][31]["source"] == "lightgbm"
    stub_lgbm.fits.clear()
    ma4 = backtest_mod.run_backtest(panel, master, settings, RuleBook([]), pol, model_kind="ma4",
                                    folds=[30, 34], h_eval=4)
    assert stub_lgbm.fits == []
    stub_lgbm.fits.clear()
    lgbm = backtest_mod.run_backtest(panel, master, settings, RuleBook([]), pol, model_kind="lightgbm",
                                     model_params={"scope": "per_sku"}, folds=[30, 34], h_eval=4)
    assert len(stub_lgbm.fits) >= 2  # one fit per SKU per fold
    assert lgbm["leaderboard"][0]["accuracy"] != ma4["leaderboard"][0]["accuracy"]


# ---------------------------------------------------------------- H3
def test_h3_new_sku_stock_is_unconfirmed_until_entered(tmp_path):
    from 規劃應用服務 import PlanningService
    svc = PlanningService(str(tmp_path / "data"), source_dirs=[str(tmp_path)])
    _import(svc, make_workbook(str(tmp_path / "wb.xlsx")))
    assert svc.sku_state.get_settings("A1")["stock_confirmed"] is False
    svc.create_plan("t")
    line = svc.sku_detail("A1")["line"]
    alerts = line["alerts"] if isinstance(line["alerts"], list) else json.loads(line["alerts"])
    assert line["blocking"] == 1
    assert any(a["code"] == "DATA_INVALID" and "not confirmed" in a["message"] for a in alerts)
    # entering a stock figure confirms it
    s = svc.update_settings("A1", {"stock": 13680}, actor="t", reason="opening stock")
    assert s["stock_confirmed"] is True


# ---------------------------------------------------------------- M1
def test_m1_policy_review_weeks_default_must_be_at_least_one():
    with pytest.raises(ContractError) as exc:
        validate_policy_params({**copy.deepcopy(DEFAULT_POLICY_PARAMS), "review_weeks_default": 0})
    assert exc.value.code == "POLICY_INVALID"
    import 規劃參數 as registry
    assert registry.spec("review_weeks_default")["min"] == 1


# ---------------------------------------------------------------- M6
def test_m6_repeated_supplier_and_brand_values_do_not_duplicate_rules():
    weight_block = {
        "block_id": "B9-1", "sheet": "S", "section": "A", "supplier": "SUP",
        "headers_norm": ["no", "supplier", "item", "brand", "split", "inner", "case", "weightbycaseskg", "20ft", "40ft"],
        "headers": ["No.", "Supplier", "Item", "Brand", "Split", "Inner", "Case", "Weight By Cases (KG)", "20Ft", "40Ft"],
        "data": [
            {"row": 2, "item": "S1", "supplier": "SUP", "brand": "B", "weight_per_case": "2",
             "container_20ft": "15000 kg", "container_40ft": "26000 kg"},
            {"row": 3, "item": "S2", "supplier": "SUP", "brand": "B", "weight_per_case": "3",
             "container_20ft": "15000 kg", "container_40ft": "26000 kg"},
        ],
    }
    rules, _ = ingest.extract_rules(weight_block, "weight_limit", "supplier", {}, "B-x", "tester", "f.xlsx")
    sup = [r for r in rules if r.scope_type == "supplier"]
    assert sorted((r.rule_type, r.container, r.value) for r in sup) == [
        ("max_weight_per_container", "20ft", 15000.0), ("max_weight_per_container", "40ft", 26000.0)]
    brand_block = {
        "block_id": "B9-2", "sheet": "S", "section": "B", "supplier": "SUP",
        "headers_norm": ["no", "supplier", "item", "brand", "split", "inner", "case", "moq", "mov"],
        "headers": ["No.", "Supplier", "Item", "Brand", "Split", "Inner", "Case", "MOQ", "MOV"],
        "data": [
            {"row": 2, "item": "S1", "supplier": "SUP", "brand": "B", "moq": "110", "mov": "30000"},
            {"row": 3, "item": "S2", "supplier": "SUP", "brand": "B", "moq": "110", "mov": "30000"},
        ],
    }
    rules2, _ = ingest.extract_rules(brand_block, "brand_mix_moq", "brand", {}, "B-x", "tester", "f.xlsx")
    brand_rules = [r for r in rules2 if r.scope_type == "brand"]
    assert sorted((r.rule_type, r.value) for r in brand_rules) == [("moq", 110.0), ("mov", 30000.0)]


# ---------------------------------------------------------------- M8
def test_m8_backtest_rejects_fold_gap_larger_than_h_eval():
    panel = {s: {w: {"kind": "Normal", "forecast": 10.0, "sales": 10.0, "asp": 10.0, "pog": 100.0}
                 for w in range(1, 53)} for s in ("S1",)}
    master = [{"sku": "S1", "supplier": "SUP", "coo": "CN", "brand": "B", "lead_days": 7, "case_pack": 10}]
    settings = {"S1": {"stock": 1000, "reserved": 0, "wac": 5.0}}
    with pytest.raises(ContractError) as exc:
        backtest_mod.run_backtest(panel, master, settings, RuleBook([]), copy.deepcopy(DEFAULT_POLICY_PARAMS),
                                  folds=[26, 40], h_eval=4)
    assert exc.value.code == "EVALUATION_INVALID"
    # a gap within h_eval is still accepted
    res = backtest_mod.run_backtest(panel, master, settings, RuleBook([]), copy.deepcopy(DEFAULT_POLICY_PARAMS),
                                    folds=[26, 30], h_eval=4)
    assert len(res["folds"]) == 2


# ---------------------------------------------------------------- M9
def test_m9_stock_confirmed_string_is_parsed_not_truthy(tmp_path):
    from 規劃應用服務 import PlanningService
    svc = PlanningService(str(tmp_path / "data"), source_dirs=[str(tmp_path)])
    _import(svc, make_workbook(str(tmp_path / "wb.xlsx")))
    assert svc.update_settings("A1", {"stock_confirmed": "false"}, actor="t", reason="r")["stock_confirmed"] is False
    assert svc.update_settings("A1", {"stock_confirmed": "0"}, actor="t", reason="r")["stock_confirmed"] is False
    assert svc.update_settings("A1", {"stock_confirmed": "true"}, actor="t", reason="r")["stock_confirmed"] is True


# ---------------------------------------------------------------- M10
def test_m10_api_client_errors_are_4xx(tmp_path):
    from 規劃應用服務 import PlanningService
    from 規劃API import create_app
    svc = PlanningService(str(tmp_path / "data"), source_dirs=[str(tmp_path)])
    _import(svc, make_workbook(str(tmp_path / "wb.xlsx")))
    app = create_app(svc.data_dir, source_dirs=[str(tmp_path)])
    c = app.test_client()
    r = c.get("/api/evaluations/forecast?first_decision_week=abc")
    assert r.status_code == 422 and r.get_json()["error"]["code"] == "EVALUATION_INVALID"
    app.config["MAX_CONTENT_LENGTH"] = 100
    r = c.post("/api/sources/preview", data=b"x" * 500, content_type="application/json")
    assert r.status_code == 413 and r.get_json()["error"]["code"] == "PAYLOAD_TOO_LARGE"


# ---------------------------------------------------------------- M11
def test_m11_csv_import_decodes_chinese_encodings(tmp_path):
    text = "供應商,數量\n百佳,100\n"
    for enc in ("gbk", "big5", "utf-16"):
        p = tmp_path / f"enc_{enc}.csv"
        p.write_bytes(text.encode(enc))
        rows = read_csv(str(p))[0][1]
        assert rows[0] == ["供應商", "數量"], f"{enc} decoded as {rows[0]!r}"
        assert rows[1] == ["百佳", "100"]


# ---------------------------------------------------------------- M5
def test_m5_container_specs_are_validated_and_partial_geometry_is_unchecked(tmp_path):
    from 規劃應用服務 import PlanningService
    from 規劃API import create_app
    svc = PlanningService(str(tmp_path / "data"), source_dirs=[str(tmp_path)])
    with pytest.raises(ContractError) as exc:
        svc.set_container_specs({"pallet": {"Length": 1000}, "container": {"InternalLength": 5800},
                                 "cartons": {"A": {"Length": 400}}})
    assert exc.value.code == "SPECS_INVALID"
    assert svc.set_container_specs({}) == {}
    pallet = {"Length": 1200, "Width": 1000, "Height": 150, "Tare": 20, "MaxWeight": 1200, "MaxHeight": 1800}
    container = {"InternalLength": 5800, "InternalWidth": 2300, "InternalHeight": 2350, "DoorWidth": 2280,
                 "DoorHeight": 2250, "MaxPayload": 20000, "MaxCBM": 33, "Positions": 20}
    carton = {"Length": 400, "Width": 300, "Height": 300, "GrossWeight": 8, "MaxLayers": 6, "Rotate": 1}
    specs = {"pallet": pallet, "container": container, "cartons": {"A": carton}}
    svc.set_container_specs(specs)
    entries = [{"sku": "A", "cases": 50, "supplier": "S", "coo": "C", "case_pack": 10},
               {"sku": "B", "cases": 5000, "supplier": "S", "coo": "C", "case_pack": 10}]
    pg = replenish.plan_group(entries, RuleBook([]), "20ft", specs)
    assert "geometry" in pg["unchecked"] and "geometry" not in pg["checked"]  # B has no carton spec
    pg_full = replenish.plan_group(entries[:1], RuleBook([]), "20ft", specs)
    assert "geometry" in pg_full["checked"] and pg_full["geometry_bins"] >= 1
    c = create_app(svc.data_dir, source_dirs=[str(tmp_path)]).test_client()
    r = c.put("/api/settings/container-specs", json={"specs": {"pallet": {"Length": 1000}}})
    assert r.status_code == 422 and r.get_json()["error"]["code"] == "SPECS_INVALID"


# ---------------------------------------------------------------- M12
def test_m12_runs_carry_an_engine_version_and_stale_runs_are_flagged(tmp_path):
    from 規劃應用服務 import PlanningService
    svc = PlanningService(str(tmp_path / "data"), source_dirs=[str(tmp_path)])
    _import(svc, make_workbook(str(tmp_path / "wb.xlsx")))
    run_id = svc.create_plan("t")["run_id"]
    latest = svc.latest_run()
    assert latest["run_id"] == run_id and latest.get("engine_version") and latest["stale"] is False
    # simulate a run written by an older engine (no engine_version column value)
    rows = svc.store.read("runs")
    for r in rows:
        if r["run_id"] == run_id:
            r["engine_version"] = ""
    svc.store.write("runs", rows)
    assert svc.latest_run()["stale"] is True
    assert svc.status()["last_run"]["stale"] is True
    assert next(r for r in svc.list_runs() if r["run_id"] == run_id)["stale"] is True
