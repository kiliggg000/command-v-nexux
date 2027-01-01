"""Supplier x COO review-cycle recommendation (blueprint §8 #4 "recommended supplier review cycle").

Design sources: 01_比賽要求與業務分析/需求與假設登記表.md:222 ("Review cycle 建議可按 supplier×COO
觀察…實際應用值按每 SKU 保存，允許計劃員改寫") and 模型行為說明.md:168.

Rules encoded here:
- the recommendation is per supplier x COO group, in whole weeks, from the group's weekly demand
  level (sum over the group's SKUs of the mean AI forecast over weeks 1..52);
- thresholds and cycle lengths are policy parameters in the single registry;
- the applied value stays per SKU: planner-set value wins ("planner"); otherwise the group
  recommendation is applied provisionally ("ai_recommended_provisional") with a non-blocking
  PROVISIONAL_ESTIMATE alert; with no estimable forecast the policy default is used
  ("default_provisional");
- the recommendation and its evidence are exposed by the API and the SKU detail.
"""

from __future__ import annotations

import json

import pytest

from test_規劃系統 import base_policy, flat_forecast

import 補貨決策服務 as replenish
import 規劃參數 as registry
from 規劃資料契約 import ContractError, DEFAULT_POLICY_PARAMS, validate_policy_params
from 補貨決策服務 import RuleBook


def _m(sku, supplier, coo, lead_days="7", case_pack="10"):
    return {"sku": sku, "supplier": supplier, "coo": coo, "brand": "B1",
            "lead_days": lead_days, "case_pack": case_pack}


def test_review_cycle_recommendation_is_per_supplier_coo_whole_weeks():
    master = [_m("S1", "SUP1", "China"), _m("S2", "SUP1", "China"),
              _m("S3", "SUP1", "Japan"), _m("S4", "SUP2", "China"), _m("S5", "SUP2", "China")]
    fc = {"S1": flat_forecast(1000.0), "S2": flat_forecast(1000.0), "S3": flat_forecast(100.0),
          "S4": flat_forecast(300.0), "S5": flat_forecast(300.0)}
    recs = replenish.recommend_review_cycles(master, fc, base_policy())
    assert set(recs) == {"SUP1|China", "SUP1|Japan", "SUP2|China"}
    hi, lo, mid = recs["SUP1|China"], recs["SUP1|Japan"], recs["SUP2|China"]
    assert hi["review_weeks"] == 2 and hi["sku_count"] == 2 and hi["group_weekly_units"] == 2000.0
    assert mid["review_weeks"] == 3 and mid["group_weekly_units"] == 600.0
    assert lo["review_weeks"] == 4 and lo["group_weekly_units"] == 100.0
    for r in (hi, mid, lo):
        assert r["source"] == "ai_recommended_provisional" and r["basis"] == "group_weekly_units"
        assert isinstance(r["review_weeks"], int) and 1 <= r["review_weeks"] <= 52
        assert r["rule"] and r["supplier"] and r["coo"] and r["group"] == f"{r['supplier']}|{r['coo']}"


def test_review_cycle_uses_policy_thresholds_and_cycles():
    master = [_m("S1", "SUP1", "China"), _m("S2", "SUP1", "Japan")]
    fc = {"S1": flat_forecast(2000.0), "S2": flat_forecast(100.0)}
    pol = base_policy(review_cycle_high_units=5000.0, review_cycle_low_weeks=6)
    recs = replenish.recommend_review_cycles(master, fc, pol)
    # 2000 units/week is below the raised high threshold -> mid cycle (3), Japan stays low -> 6
    assert recs["SUP1|China"]["review_weeks"] == 3
    assert recs["SUP1|Japan"]["review_weeks"] == 6
    assert "5000" in recs["SUP1|China"]["rule"]


def test_review_cycle_not_estimable_without_forecast():
    master = [_m("S1", "SUP1", "China")]
    recs = replenish.recommend_review_cycles(master, {"S1": {}}, base_policy())
    r = recs["SUP1|China"]
    assert r["review_weeks"] is None and r["basis"] == "no_forecast"
    assert r["source"] == "not_estimable" and r["group_weekly_units"] is None and r["sku_count"] == 1
    # partially forecast group: level is the sum over the SKUs that do have a forecast
    master2 = [_m("S1", "SUP1", "China"), _m("S2", "SUP1", "China")]
    recs2 = replenish.recommend_review_cycles(master2, {"S1": flat_forecast(100.0), "S2": {}}, base_policy())
    r2 = recs2["SUP1|China"]
    assert r2["review_weeks"] == 4 and r2["group_weekly_units"] == 100.0 and r2["sku_count"] == 2


def test_plan_uses_recommendation_only_when_planner_has_not_set_review():
    master = [_m("S1", "SUP1", "China"), _m("S2", "SUP1", "China")]
    fc = {"S1": flat_forecast(100.0), "S2": flat_forecast(100.0)}  # group 200 -> low cycle 4
    rules = RuleBook([])
    pol = base_policy()
    lines = replenish.compute_plan(master, {"S1": {"stock": 0}, "S2": {"stock": 0, "review_weeks": 3}},
                                   fc, {}, rules, pol, [])
    by = {l["sku"]: l for l in lines}
    rec_line, set_line = by["S1"], by["S2"]
    assert rec_line["review_weeks"] == 4 and rec_line["review_source"] == "ai_recommended_provisional"
    alerts = json.loads(rec_line["alerts"])
    prov = [a for a in alerts if a["code"] == "PROVISIONAL_ESTIMATE" and "Review weeks" in a["message"]]
    assert prov and prov[0]["blocking"] is False
    assert "SUP1|China" in prov[0]["message"] and "200" in prov[0]["message"]
    assert rec_line["horizon_weeks"] == rec_line["lead_weeks"] + 4 + rec_line["safety_weeks"]
    assert set_line["review_weeks"] == 3 and set_line["review_source"] == "planner"
    assert not [a for a in json.loads(set_line["alerts"])
                if a["code"] == "PROVISIONAL_ESTIMATE" and "Review weeks" in a["message"]]


def test_plan_falls_back_to_default_when_group_has_no_forecast():
    master = [_m("S1", "SUP1", "China")]
    lines = replenish.compute_plan(master, {"S1": {"stock": 0}}, {}, {}, RuleBook([]), base_policy(), [])
    line = lines[0]
    assert line["review_weeks"] == 2 and line["review_source"] == "default_provisional"
    assert not [a for a in json.loads(line["alerts"])
                if a["code"] == "PROVISIONAL_ESTIMATE" and "Review weeks" in a["message"]]


def test_review_cycle_api_and_sku_detail_expose_evidence(tmp_path):
    from test_稽核修正 import _import, _workbook
    from 規劃應用服務 import PlanningService
    from 規劃API import create_app

    svc = PlanningService(str(tmp_path / "data"), source_dirs=[str(tmp_path)])
    wb = _workbook(str(tmp_path / "wb.xlsx"), 1000)  # S1 100/wk + S2 200/wk, same supplier SUP, COO CN
    _import(svc, wb)
    svc.create_plan(actor="tester")
    c = create_app(svc.data_dir, source_dirs=[str(tmp_path)]).test_client()
    r = c.get("/api/review-cycles")
    assert r.status_code == 200
    body = r.get_json()
    recs = [x for x in body["recommendations"] if x["group"] == "SUP|CN"]
    assert len(recs) == 1
    rec = recs[0]
    assert rec["review_weeks"] == 4 and rec["sku_count"] == 2
    assert rec["group_weekly_units"] == pytest.approx(300.0, abs=1.0)
    assert rec["source"] == "ai_recommended_provisional" and body["basis"] and body["policy_version"]

    d = c.get("/api/skus/S1").get_json()
    assert d["review_cycle"]["review_weeks"] == 4 and d["review_cycle"]["group"] == "SUP|CN"
    assert d["line"]["review_weeks"] == 4 and d["line"]["review_source"] == "ai_recommended_provisional"

    # a planner-set value is saved per SKU and wins on the next plan
    c.put("/api/skus/S1/settings", json={"settings": {"review_weeks": 2}, "actor": "planner", "reason": "test"})
    svc.create_plan(actor="tester")
    d2 = c.get("/api/skus/S1").get_json()
    assert d2["line"]["review_weeks"] == 2 and d2["line"]["review_source"] == "planner"
    assert d2["review_cycle"]["review_weeks"] == 4  # the recommendation itself is unchanged
    d3 = c.get("/api/skus/S2").get_json()
    assert d3["line"]["review_weeks"] == 4 and d3["line"]["review_source"] == "ai_recommended_provisional"


def test_review_cycle_policy_params_in_registry_and_validated():
    keys = {p["key"] for p in registry.REGISTRY}
    for k in ("review_cycle_high_units", "review_cycle_mid_units", "review_cycle_high_weeks",
              "review_cycle_mid_weeks", "review_cycle_low_weeks"):
        assert k in keys and k in DEFAULT_POLICY_PARAMS
        assert registry.spec(k)["group"] == "Demand & safety" and registry.spec(k)["help"]
    assert DEFAULT_POLICY_PARAMS["review_cycle_high_weeks"] == 2
    assert DEFAULT_POLICY_PARAMS["review_cycle_mid_weeks"] == 3
    assert DEFAULT_POLICY_PARAMS["review_cycle_low_weeks"] == 4
    validate_policy_params(dict(DEFAULT_POLICY_PARAMS))
    for bad in ({"review_cycle_high_weeks": 0}, {"review_cycle_low_weeks": 53},
                {"review_cycle_mid_weeks": 1.5}, {"review_cycle_high_units": -1},
                {"review_cycle_mid_units": 9000, "review_cycle_high_units": 1000},
                {"review_cycle_high_weeks": 5, "review_cycle_low_weeks": 4}):
        with pytest.raises(ContractError) as e:
            validate_policy_params({**DEFAULT_POLICY_PARAMS, **bad})
        assert e.value.code == "POLICY_INVALID"
