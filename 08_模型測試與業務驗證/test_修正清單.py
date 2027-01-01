"""Behaviour tests for the fix list (outputs/CLC26_Fix_List.md), phases B–F.

One test per F-ID; written before the corresponding code change.
"""

from __future__ import annotations

import csv
import json
import os

import pytest

from test_規劃系統 import base_policy, flat_forecast, make_workbook
import 補貨決策服務 as replenish
import 決策政策與評估服務 as policy_mod
import 規劃資料契約 as contracts
from 規劃資料契約 import ContractError, RuleRecord, validate_policy_params
from 補貨決策服務 import RuleBook


def _master():
    return [
        {"sku": "A1", "supplier": "SUP1", "coo": "China", "brand": "B1", "lead_days": "61", "case_pack": "10"},
        {"sku": "A2", "supplier": "SUP1", "coo": "China", "brand": "B1", "lead_days": "14", "case_pack": "5"},
        {"sku": "B1", "supplier": "SUP2", "coo": "Japan", "brand": "B2", "lead_days": "7", "case_pack": "20"},
    ]


def _alerts(line):
    alerts = line["alerts"]
    if isinstance(alerts, str):
        alerts = json.loads(alerts)
    return [a["code"] for a in alerts]


def _setup_service(tmp_path):
    from 規劃應用服務 import PlanningService
    svc = PlanningService(str(tmp_path / "data"), source_dirs=[str(tmp_path)])
    wb = make_workbook(str(tmp_path / "wb.xlsx"))
    pv = svc.preview_source(wb)
    assignments = {b["block_id"]: {"kind": b["suggested_kind"], "scope_type": b["scope_type"]}
                   for b in pv["moq"]["blocks"]}
    svc.commit_source(wb, assignments, actor="tester")
    return svc, wb


def _fund_stock(svc):
    """Give the fixture SKUs opening stock that covers the upper band through their lead time."""
    for sku, qty in (("A1", 13680), ("A2", 2600), ("B1", 2000)):
        svc.update_settings(sku, {"stock": qty}, actor="tester", reason="opening stock")


# ---------------------------------------------------------------- F1.1
def test_f1_1_oos_risk_uses_upper_band_ledger_over_exposure_window():
    rules = RuleBook([])
    pol = base_policy()
    m = _master()[1]  # A2: L=2, case_pack 5
    fc = {"A2": flat_forecast(1000.0)}
    # inbound arrives at week 3 (after the 2-week lead time): aggregate rule passes (D(H)=5000 >= 1.2*D(4)=4800)
    # but the upper-band ledger loses demand in weeks 1-2 -> OOS_RISK must fire and report the first upper-band week
    ev = [{"sku": "A2", "week": 3, "kind": "GIT", "qty": 5000, "status": "planned", "source": "manual"}]
    lines = replenish.compute_plan([m], {"A2": {"stock": 0, "review_weeks": 2, "safety_min_weeks": 1}},
                                   fc, {}, rules, pol, ev)
    line = lines[0]
    assert "OOS_RISK" in _alerts(line) and line["blocking"] == 1
    assert line["band_first_shortage_week"] == 1
    # no inbound gap: opening stock covers the upper band through the lead time -> no OOS_RISK
    lines2 = replenish.compute_plan([m], {"A2": {"stock": 2500, "review_weeks": 2, "safety_min_weeks": 1}},
                                    fc, {}, rules, pol, [])
    line2 = lines2[0]
    assert "OOS_RISK" not in _alerts(line2)
    assert line2["band_first_shortage_week"] in (None, "")
    # aggregate inequality kept as a diagnostic only
    assert line2["band_high_total"] == pytest.approx(1.2 * 4000)
    assert line2["exposure_total"] == pytest.approx(4000)


# ---------------------------------------------------------------- F1.2
def test_f1_2_order_week_from_first_shortage_week():
    rules = RuleBook([])
    pol = base_policy()
    m = _master()[1]  # A2: L=2
    fc = {"A2": flat_forecast(100.0)}
    # stock 700 at decision week 1 -> first shortage week 8 -> order week 8-2-2 = 4, decision week 1 not late
    l1 = replenish.compute_plan([m], {"A2": {"stock": 700, "review_weeks": 2, "safety_min_weeks": 1}},
                                fc, {}, rules, pol, [])[0]
    assert l1["first_need_week"] == 8 and l1["order_week"] == 4
    assert "LATE_ORDER" not in _alerts(l1)
    # same shortage week 8, decision week 5 -> order week 4 < 5 -> LATE_ORDER
    l2 = replenish.compute_plan([m], {"A2": {"stock": 300, "review_weeks": 2, "safety_min_weeks": 1,
                                              "decision_week": 5}},
                                fc, {}, rules, pol, [])[0]
    assert l2["first_need_week"] == 8 and l2["order_week"] == 4
    assert "LATE_ORDER" in _alerts(l2)
    # decision week 4 == order week -> not late
    l3 = replenish.compute_plan([m], {"A2": {"stock": 400, "review_weeks": 2, "safety_min_weeks": 1,
                                              "decision_week": 4}},
                                fc, {}, rules, pol, [])[0]
    assert l3["order_week"] == 4 and "LATE_ORDER" not in _alerts(l3)
    # already short at decision week 1 -> order week clipped to 1, not late
    l4 = replenish.compute_plan([m], {"A2": {"stock": 0, "review_weeks": 2, "safety_min_weeks": 1}},
                                fc, {}, rules, pol, [])[0]
    assert l4["first_need_week"] == 1 and l4["order_week"] == 1 and "LATE_ORDER" not in _alerts(l4)


# ---------------------------------------------------------------- F1.3
def test_f1_3_forecast_snapshots_and_default_export_keep_ai_and_override(tmp_path):
    svc, _wb = _setup_service(tmp_path)
    run1 = svc.create_plan()["run_id"]
    snaps = [r for r in svc.store.read("forecast_snapshots") if r["run_id"] == run1]
    assert len(snaps) == 3 * 52
    a2_w3 = next(r for r in snaps if r["sku"] == "A2" and str(r["week"]) == "3")
    ai_before = float(a2_w3["ai_forecast"])
    assert a2_w3["final_forecast"] == a2_w3["ai_forecast"] and a2_w3["override_value"] == ""
    # override: replaced_ai is filled server-side, not trusted from the payload
    svc.save_override({"sku": "A2", "week": 3, "value": 9999, "reason": "promo intel", "actor": "planner",
                       "replaced_ai": "12345"})
    ov = [r for r in svc.store.read("overrides") if r["sku"] == "A2"][0]
    assert float(ov["replaced_ai"]) == ai_before
    run2 = svc.create_plan()["run_id"]
    snap2 = next(r for r in svc.store.read("forecast_snapshots") if r["run_id"] == run2
                 and r["sku"] == "A2" and str(r["week"]) == "3")
    assert float(snap2["ai_forecast"]) == ai_before          # AI default unchanged by the override
    assert float(snap2["override_value"]) == 9999
    assert snap2["override_reason"] == "promo intel"
    assert float(snap2["final_forecast"]) == 9999
    # default export: AI column unchanged, override value + reason alongside
    rows = list(csv.DictReader(svc.export_csv(run2, "default").splitlines()))
    r2 = next(r for r in rows if r["sku"] == "A2" and r["week"] == "03")
    assert float(r2["ai_forecast"]) == ai_before
    assert float(r2["override_value"]) == 9999 and r2["override_reason"] == "promo intel"
    assert float(r2["final_forecast"]) == 9999
    r1 = next(r for r in csv.DictReader(svc.export_csv(run1, "default").splitlines())
              if r["sku"] == "A2" and r["week"] == "03")
    assert r1["override_value"] == "" and float(r1["final_forecast"]) == ai_before
    # line detail exposes AI default vs final separately
    detail = svc.sku_detail("A2")
    assert detail["line"]["forecast_ai"]["3"] == pytest.approx(ai_before)
    assert detail["line"]["forecast"]["3"] == 9999


# ---------------------------------------------------------------- F1.4
def test_f1_4_final_export_only_approved_and_carries_plan_context(tmp_path):
    svc, _wb = _setup_service(tmp_path)
    _fund_stock(svc)
    run_id = svc.create_plan()["run_id"]
    svc.approve(run_id, "A1", {"status": "Approved", "reason": "ok", "actor": "planner"})
    svc.approve(run_id, "A2", {"status": "Rejected", "reason": "no", "actor": "planner"})
    text = svc.export_csv(run_id, "final")
    rows = list(csv.DictReader(text.splitlines()))
    skus = {r["sku"] for r in rows}
    assert skus == {"A1"}                     # B1 Pending and A2 Rejected are absent
    a1 = rows[0]
    for col in ("group_key", "containers", "container_plan", "cost_total", "wac", "band",
                "rule_ids", "computed_at", "actor", "approved_cases", "final_cases"):
        assert col in a1
    assert int(a1["final_cases"]) == int(a1["approved_cases"]) == int(a1["ai_cases"])
    assert a1["actor"] == "planner" and a1["computed_at"]


# ---------------------------------------------------------------- F1.5
def test_f1_5_approvals_append_only_supplier_week_and_override_clear(tmp_path):
    svc, _wb = _setup_service(tmp_path)
    _fund_stock(svc)
    run_id = svc.create_plan()["run_id"]
    line = svc.sku_detail("A1")["line"]
    # reject then approve -> two events kept, latest wins
    svc.approve(run_id, "A1", {"status": "Rejected", "reason": "first no", "actor": "p"})
    a = svc.approve(run_id, "A1", {"status": "Approved", "reason": "ok now", "actor": "p",
                                   "approved_supplier": "SUP1", "approved_order_week": 3})
    assert a["approved_supplier"] == "SUP1" and a["approved_order_week"] == 3
    events = [r for r in svc.store.read("approvals") if r["run_id"] == run_id and r["sku"] == "A1"]
    assert len(events) == 2
    assert svc.sku_detail("A1")["approval"]["status"] == "Approved"
    # defaults come from the line when omitted
    b = svc.approve(run_id, "A2", {"status": "Approved", "reason": "ok", "actor": "p"})
    assert b["approved_supplier"] == line["supplier"] and b["approved_order_week"] == svc.sku_detail("A2")["line"]["order_week"]
    # group change appends a Needs review event instead of overwriting A2's approval row
    svc.approve(run_id, "A1", {"status": "Approved", "approved_cases": 10, "reason": "reduce", "actor": "p"})
    a2_events = [r for r in svc.store.read("approvals") if r["run_id"] == run_id and r["sku"] == "A2"]
    assert len(a2_events) == 2
    assert svc.sku_detail("A2")["approval"]["status"] == "Needs review"
    # override clear requires a reason and deactivates the override
    ov = svc.save_override({"sku": "A2", "week": 4, "value": 777, "reason": "intel", "actor": "p"})
    with pytest.raises(ContractError) as exc:
        svc.clear_override(ov["override_id"], actor="p", reason="")
    assert exc.value.code == "REASON_REQUIRED"
    cleared = svc.clear_override(ov["override_id"], actor="p", reason="wrong week")
    assert cleared["active"] in ("0", 0, False)
    active = [r for r in svc.store.read("overrides") if r["sku"] == "A2" and str(r["week"]) == "4"
              and str(r["active"]) == "1"]
    assert active == []
    # API: DELETE /api/overrides/<id>
    from 規劃API import create_app
    app = create_app(svc.data_dir, source_dirs=[str(tmp_path)])
    c = app.test_client()
    ov2 = svc.save_override({"sku": "A2", "week": 5, "value": 888, "reason": "intel", "actor": "p"})
    r = c.delete(f"/api/overrides/{ov2['override_id']}", json={"reason": "", "actor": "p"})
    assert r.status_code == 422 and r.get_json()["error"]["code"] == "REASON_REQUIRED"
    r = c.delete(f"/api/overrides/{ov2['override_id']}", json={"reason": "done", "actor": "p"})
    assert r.status_code == 200 and r.get_json()["override"]["active"] in ("0", 0, False)


# ---------------------------------------------------------------- F1.6
def test_f1_6_inventory_events_receipt_adjust_and_reference_dedupe():
    rules = RuleBook([])
    pol = base_policy()
    m = _master()[1]  # A2: L=2, case_pack 5
    fc = {"A2": flat_forecast(100.0)}
    # PO -> GIT -> RECEIPT for the same shipment reference counts once (100 units, week 2)
    ev = [
        {"sku": "A2", "week": 2, "kind": "PO", "qty": 100, "status": "planned", "source": "SHIP-1"},
        {"sku": "A2", "week": 2, "kind": "GIT", "qty": 100, "status": "planned", "source": "SHIP-1"},
        {"sku": "A2", "week": 2, "kind": "RECEIPT", "qty": 100, "status": "confirmed", "source": "SHIP-1"},
    ]
    l = replenish.compute_plan([m], {"A2": {"stock": 0, "review_weeks": 2, "safety_min_weeks": 1}},
                               fc, {}, rules, pol, ev)[0]
    assert l["timely_inbound"] == 100
    assert l["cases"] == 80  # D(5)=500 - 100 inbound = 400 units -> 80 cases (triple counting would give 40)
    # RECEIPT raises stock in its own week (arrival at start of week 3)
    ev2 = [{"sku": "A2", "week": 3, "kind": "RECEIPT", "qty": 500, "status": "confirmed", "source": "R-1"}]
    l2 = replenish.compute_plan([m], {"A2": {"stock": 0, "review_weeks": 2, "safety_min_weeks": 1}},
                                fc, {}, rules, pol, ev2)[0]
    led = {r["week"]: r for r in l2["ledger"]}
    assert led[3]["arrival"] == 500 and led[3]["closing"] == 400 and led[2]["lost"] == 100
    # ADJUST is signed and applied in its week (shrinkage lowers the balance)
    ev3 = [{"sku": "A2", "week": 2, "kind": "ADJUST", "qty": -300, "status": "confirmed", "source": "CNT-1"}]
    l3 = replenish.compute_plan([m], {"A2": {"stock": 1000, "review_weeks": 2, "safety_min_weeks": 1}},
                                fc, {}, rules, pol, ev3)[0]
    led3 = {r["week"]: r for r in l3["ledger"]}
    assert led3[1]["closing"] == 900 and led3[2]["closing"] == 500


# ---------------------------------------------------------------- F1.7
def test_f1_7_unconfirmed_rules_all_types_mov_wac_and_no_dropped_sku():
    pol = base_policy()
    m = _master()[1]
    fc = {"A2": flat_forecast(100.0)}
    # unconfirmed container-level rule for the supplier blocks the SKU
    rules = RuleBook([RuleRecord(rule_id="u1", rule_type="max_cbm_per_container", scope_type="supplier",
                                 value=27, unit="cbm", supplier="SUP1", container="20ft", status="unconfirmed",
                                 source_row=7, note="needs check")])
    l = replenish.compute_plan([m], {"A2": {"stock": 1000, "review_weeks": 2, "safety_min_weeks": 1}},
                               fc, {}, rules, pol, [])[0]
    assert "DATA_INVALID" in _alerts(l) and "max_cbm_per_container" in l["alerts"]
    # group MOV without WAC -> DATA_INVALID, not MOQ_MOV_UNMET
    rules2 = RuleBook([RuleRecord(rule_id="g1", rule_type="mov", scope_type="supplier", value=999999,
                                  unit="hkd", supplier="SUP1")])
    lines = replenish.compute_plan(_master()[:2], {"A1": {"stock": 0}, "A2": {"stock": 0}},
                                   {"A1": flat_forecast(10.0), "A2": flat_forecast(10.0)}, {}, rules2, pol, [])
    for ln in lines:
        codes = _alerts(ln)
        assert "DATA_INVALID" in codes and "MOQ_MOV_UNMET" not in codes
    # a SKU whose calculation raises is still emitted as a DATA_INVALID line (never dropped)
    lines3 = replenish.compute_plan([m], {"A2": {"stock": 0, "review_weeks": 0}},
                                    fc, {}, RuleBook([]), pol, [])
    assert len(lines3) == 1 and lines3[0]["sku"] == "A2"
    assert "DATA_INVALID" in _alerts(lines3[0]) and lines3[0]["blocking"] == 1
    assert lines3[0]["cases"] == 0
    # fallback tags on lead time / case pack
    bad = dict(m, lead_days="", case_pack="")
    l4 = replenish.compute_plan([bad], {"A2": {"stock": 0, "review_weeks": 2, "safety_min_weeks": 1}},
                                fc, {}, RuleBook([]), pol, [])[0]
    assert l4["lead_source"] == "fallback" and l4["case_pack_source"] == "fallback"
    l5 = replenish.compute_plan([m], {"A2": {"stock": 0, "review_weeks": 2, "safety_min_weeks": 1}},
                                fc, {}, RuleBook([]), pol, [])[0]
    assert l5["lead_source"] == "master" and l5["case_pack_source"] == "master"


# ---------------------------------------------------------------- F1.8
def test_f1_8_rule_effective_weeks_conflicts_and_versioned_edit(tmp_path):
    pol = base_policy()
    m = _master()[1]  # A2: L=2, pack 5
    fc = {"A2": flat_forecast(100.0)}  # D(5)=500 -> 100 cases
    r = RuleRecord(rule_id="moq-1", rule_type="moq", scope_type="sku", value=150, unit="cases", sku="A2",
                   effective_from="1", effective_to="10")
    rules = RuleBook([r])
    in_window = replenish.compute_plan([m], {"A2": {"stock": 0, "review_weeks": 2, "safety_min_weeks": 1,
                                                    "decision_week": 5}}, fc, {}, rules, pol, [])[0]
    assert in_window["cases"] == 150
    expired = replenish.compute_plan([m], {"A2": {"stock": 0, "review_weeks": 2, "safety_min_weeks": 1,
                                                  "decision_week": 20}}, fc, {}, rules, pol, [])[0]
    assert expired["cases"] == 100
    # two confirmed MOQ rules for the same SKU -> conflict -> DATA_INVALID
    rules2 = RuleBook([
        RuleRecord(rule_id="moq-a", rule_type="moq", scope_type="sku", value=150, unit="cases", sku="A2"),
        RuleRecord(rule_id="moq-b", rule_type="moq", scope_type="sku", value=200, unit="cases", sku="A2"),
    ])
    conflict = replenish.compute_plan([m], {"A2": {"stock": 0, "review_weeks": 2, "safety_min_weeks": 1}},
                                      fc, {}, rules2, pol, [])[0]
    assert "DATA_INVALID" in _alerts(conflict) and "conflict" in conflict["alerts"].lower()
    # service: confirm / disable / edit -> new version, old superseded
    svc, _wb = _setup_service(tmp_path)
    rule_id = [x for x in svc.store.read("rules") if x["rule_type"] == "max_cases_per_container"][0]["rule_id"]
    edited = svc.edit_rule(rule_id, {"value": 77}, actor="planner", reason="contract update")
    rows = svc.store.read("rules")
    old = next(x for x in rows if x["rule_id"] == rule_id)
    new = next(x for x in rows if x["rule_id"] == edited["rule_id"])
    assert old["status"] == "superseded" and new["status"] == "confirmed"
    assert float(new["value"]) == 77 and new["source_row"] == old["source_row"]
    disabled = svc.disable_rule(edited["rule_id"], actor="planner")
    assert disabled["status"] == "disabled"
    confirmed = svc.confirm_rule(edited["rule_id"], actor="planner")
    assert confirmed["status"] == "confirmed"
    from 規劃API import create_app
    c = create_app(svc.data_dir, source_dirs=[str(tmp_path)]).test_client()
    r = c.post(f"/api/rules/{edited['rule_id']}/edit", json={"changes": {"value": 88}, "actor": "p", "reason": "again"})
    assert r.status_code == 200 and r.get_json()["rule"]["value"] == 88


# ---------------------------------------------------------------- F1.9
def test_f1_9_source_full_path_and_check(tmp_path):
    from 規劃API import create_app
    svc, wb = _setup_service(tmp_path)
    src = svc.store.read("sources")[0]
    assert src["path"] == os.path.abspath(wb)
    app = create_app(svc.data_dir, source_dirs=[str(tmp_path)])
    c = app.test_client()
    r = c.get("/api/sources/check")
    assert r.status_code == 200
    st = {s["batch_id"]: s["status"] for s in r.get_json()["sources"]}
    assert list(st.values()) == ["unchanged"]
    # rewrite the file with different content -> changed
    make_workbook(str(wb))
    with open(wb, "ab") as fh:
        fh.write(b"\n")
    r = c.get("/api/sources/check")
    assert r.get_json()["sources"][0]["status"] == "changed"
    os.remove(wb)
    r = c.get("/api/sources/check")
    assert r.get_json()["sources"][0]["status"] == "missing"


# ---------------------------------------------------------------- F2.1
def test_f2_1_parameter_registry_is_single_source(tmp_path):
    from 規劃API import create_app
    import 規劃參數 as registry
    keys = {p["key"] for p in registry.REGISTRY}
    # every policy default is described in the registry and vice versa
    for k, v in contracts.DEFAULT_POLICY_PARAMS.items():
        if isinstance(v, dict):
            for sub in v:
                assert f"{k}.{sub}" in keys, f"{k}.{sub} missing from registry"
        else:
            assert k in keys, f"{k} missing from registry"
    band = next(p for p in registry.REGISTRY if p["key"] == "band")
    assert band["default"] == 0.2 and band["group"] == "Demand & safety" and band["help"]
    # hidden constants are in the registry too and marked non-editable
    for k in ("ma_window", "week_max", "horizon_cap", "fold_grid", "lgbm_learning_rate",
              "lead_fallback_days", "case_pack_fallback"):
        spec = next(p for p in registry.REGISTRY if p["key"] == k)
        assert spec["editable"] is False and spec["default"] is not None
    svc, _wb = _setup_service(tmp_path)
    app = create_app(svc.data_dir, source_dirs=[str(tmp_path)])
    c = app.test_client()
    r = c.get("/api/params")
    assert r.status_code == 200
    body = r.get_json()
    assert {p["key"] for p in body["params"]} == keys
    assert body["policy"]["version"] == "P1"
    assert body["policy"]["params"]["band"] == 0.2
    groups = {p["group"] for p in body["params"]}
    assert groups == {"Demand & safety", "Cost rates", "Ordering & containers", "Simulation & advanced"}
    r = c.get("/api/params/export")
    assert r.status_code == 200
    rows = list(csv.DictReader(r.get_data(as_text=True).splitlines()))
    assert any(x["key"] == "band" and x["group"] == "Demand & safety" for x in rows)
    assert any(x["key"] == "ma_window" and x["editable"] == "no" for x in rows)


# ---------------------------------------------------------------- F2.2
def test_f2_2_inert_params_removed_or_wired():
    # removed inert keys
    assert "containers_per_group" not in contracts.DEFAULT_POLICY_PARAMS
    assert "waiting_per_pallet_week" not in contracts.DEFAULT_POLICY_PARAMS["rates"]
    # container type + group top-up are real policy parameters now
    assert contracts.DEFAULT_POLICY_PARAMS["container_type"] == "20ft"
    assert contracts.DEFAULT_POLICY_PARAMS["allow_group_topup"] is False
    with pytest.raises(ContractError) as exc:
        validate_policy_params({"container_type": "53ft"})
    assert exc.value.code == "POLICY_INVALID"
    # legacy policies carrying removed keys are cleaned, not kept
    cleaned = validate_policy_params({"containers_per_group": 3, "rates": {"waiting_per_pallet_week": 5}})
    assert "containers_per_group" not in cleaned and "waiting_per_pallet_week" not in cleaned["rates"]

    # cost rates are computed: freight per container, handling per pallet, waste per unit
    pol = validate_policy_params({"rates": {"freight_per_container": 1000, "handling_per_pallet": 200,
                                            "waste_per_unit": 1.0, "holding_per_unit_week": 0.5,
                                            "shortage_per_unit_week": 2.0}})
    rules = RuleBook([
        RuleRecord(rule_id="c1", rule_type="cases_per_pallet", scope_type="sku", value=25, unit="cases", sku="A2"),
        RuleRecord(rule_id="c2", rule_type="container_pallets", scope_type="supplier", value=10, unit="pallets",
                   supplier="SUP1", container="20ft"),
        RuleRecord(rule_id="c3", rule_type="max_cases_per_container", scope_type="sku", value=100, unit="cases",
                   sku="A2", container="20ft"),
    ])
    m = _master()[1]
    fc = {"A2": flat_forecast(100.0)}  # stock 480 covers the upper band over L+R; D(5)=500 -> raw 20 units -> 4 cases
    l = replenish.compute_plan([m], {"A2": {"stock": 480, "review_weeks": 2, "safety_min_weeks": 1, "wac": 10.0}},
                               fc, {}, rules, pol, [])[0]
    detail = json.loads(l["cost_detail"])
    assert l["cases"] == 4
    assert detail["purchase"] == pytest.approx(4 * 5 * 10.0)
    assert detail["freight"] == pytest.approx(1000.0)          # 1 container x 1000
    assert detail["handling"] == pytest.approx(200.0 * 1)      # ceil(4/25)=1 pallet x 200
    assert detail["waste"] == pytest.approx(1.0 * 4 * 5)
    assert detail["holding"] == pytest.approx(0.5 * sum(r["closing"] for r in l["ledger"]))
    assert detail["shortage"] == pytest.approx(2.0 * sum(r["lost"] for r in l["ledger"]))
    assert l["cost_total"] == pytest.approx(sum(v for v in detail.values() if v is not None))
    # group MOQ top-up option: off -> MOQ_MOV_UNMET, on -> largest line topped up to the MOQ
    gmoq = RuleBook([RuleRecord(rule_id="g1", rule_type="moq", scope_type="supplier", value=100, unit="cases",
                                supplier="SUP1")])
    off = replenish.compute_plan([m], {"A2": {"stock": 480, "review_weeks": 2, "safety_min_weeks": 1}},
                                 fc, {}, gmoq, base_policy(), [])[0]
    assert "MOQ_MOV_UNMET" in _alerts(off) and off["cases"] == 4
    on_pol = validate_policy_params({"allow_group_topup": True})
    on = replenish.compute_plan([m], {"A2": {"stock": 480, "review_weeks": 2, "safety_min_weeks": 1}},
                                fc, {}, gmoq, on_pol, [])[0]
    assert "MOQ_MOV_UNMET" not in _alerts(on) and on["cases"] == 100 and on["group_topup_cases"] == 96
    # weights are documented as a diagnostic only (j_score), never a hard-constraint override
    import 規劃參數 as registry
    for w in ("weights.demand", "weights.minimum", "weights.fill"):
        spec = next(p for p in registry.REGISTRY if p["key"] == w)
        assert spec["group"] == "Simulation & advanced" and "diagnostic" in spec["help"].lower()


# ---------------------------------------------------------------- F2.4
def test_f2_4_container_specs_utilisation_and_container_type(tmp_path):
    pol = validate_policy_params({"container_type": "40ft"})
    rules = RuleBook([])
    l = replenish.compute_plan([_master()[1]], {"A2": {"stock": 4800, "review_weeks": 2, "safety_min_weeks": 1}},
                               {"A2": flat_forecast(100.0)}, {}, rules, pol, [])[0]
    assert json.loads(l["container_plan"])["container_type"] == "40ft"
    # per-dimension utilisation
    rules2 = RuleBook([
        RuleRecord(rule_id="c1", rule_type="cbm_per_case", scope_type="sku", value=0.05, unit="cbm", sku="A1"),
        RuleRecord(rule_id="c2", rule_type="weight_per_case", scope_type="sku", value=10, unit="kg", sku="A1"),
        RuleRecord(rule_id="c3", rule_type="cases_per_pallet", scope_type="sku", value=40, unit="cases", sku="A1"),
        RuleRecord(rule_id="c4", rule_type="max_cbm_per_container", scope_type="supplier", value=27, unit="cbm",
                   supplier="SUP1", container="20ft"),
        RuleRecord(rule_id="c5", rule_type="max_weight_per_container", scope_type="supplier", value=15500,
                   unit="kg", supplier="SUP1", container="20ft"),
        RuleRecord(rule_id="c6", rule_type="container_pallets", scope_type="supplier", value=11, unit="pallets",
                   supplier="SUP1", container="20ft"),
        RuleRecord(rule_id="c7", rule_type="max_cases_per_container", scope_type="sku", value=100, unit="cases",
                   sku="A1", container="20ft"),
    ])
    plan = replenish.plan_group([{"sku": "A1", "cases": 1500, "supplier": "SUP1", "coo": "China",
                                  "cbm_per_case": 0.05, "weight_per_case": 10, "cases_per_pallet": 40,
                                  "max_cases_per_container": 100}], rules2, "20ft")
    assert plan["containers"] == 15
    u = plan["utilisation"]
    assert u["cbm"] == pytest.approx(75 / (27 * 15), abs=1e-3)
    assert u["weight"] == pytest.approx(15000 / (15500 * 15), abs=1e-3)
    assert u["pallets"] == pytest.approx(38 / (11 * 15), abs=1e-3)
    assert u["cases"] == pytest.approx(15 / 15, abs=1e-3)
    assert set(u) == {"cbm", "weight", "pallets", "cases"} and "geometry" in plan["unchecked"]
    # container specs (pallet / container / carton) are passed from the service into the plan
    svc, _wb = _setup_service(tmp_path)
    _fund_stock(svc)
    pallet = dict(Pallet="TEST ONLY", Length=1200, Width=800, Height=100, Tare=10, MaxWeight=90, MaxHeight=500)
    container = dict(Container="test", InternalLength=2400, InternalWidth=1600, InternalHeight=1500,
                     DoorWidth=900, DoorHeight=1400, MaxPayload=300, MaxCBM=5, Positions=4)
    carton = dict(Length=600, Width=400, Height=200, GrossWeight=10, MaxLayers=2, Rotate=0)
    specs = {"pallet": pallet, "containers": {"20ft": container}, "cartons": {"B1": carton}}
    svc.set_container_specs(specs)
    # B1 orders > 0 with enough demand: raise its demand via an override
    svc.save_override({"sku": "B1", "week": 1, "value": 4000, "reason": "test", "actor": "p"})
    run_id = svc.create_plan()["run_id"]
    b1 = svc.sku_detail("B1")["line"]
    plan_b1 = b1["container_plan"]
    assert b1["cases"] > 0
    assert "geometry" in plan_b1["checked"] and plan_b1["geometry_bins"] >= 1
    assert "pallets" in plan_b1["utilisation"]
    from 規劃API import create_app
    c = create_app(svc.data_dir, source_dirs=[str(tmp_path)]).test_client()
    r = c.get("/api/settings/container-specs")
    assert r.status_code == 200 and r.get_json()["specs"]["cartons"]["B1"]["Length"] == 600
    r = c.put("/api/settings/container-specs", json={"specs": {}})
    assert r.status_code == 200 and r.get_json()["specs"] == {}


# ---------------------------------------------------------------- F3.1
def test_f3_1_master_overrides_change_the_plan_with_source_tag(tmp_path):
    svc, _wb = _setup_service(tmp_path)
    _fund_stock(svc)
    run1 = svc.create_plan()["run_id"]
    base = svc.sku_detail("A2")["line"]
    assert base["lead_weeks"] == 2 and base["lead_source"] == "master"
    with pytest.raises(ContractError) as exc:
        svc.save_master_override("A2", {"lead_days": 28}, actor="p", reason="")
    assert exc.value.code == "REASON_REQUIRED"
    ov = svc.save_master_override("A2", {"lead_days": 28, "supplier": "SUP9", "coo": "Vietnam"},
                                  actor="planner", reason="supplier moved plant")
    assert ov["override_id"].startswith("MO-A2-")
    detail = svc.sku_detail("A2")
    assert float(detail["master_effective"]["lead_days"]) == 28 and float(detail["master"]["lead_days"]) == 14
    assert detail["master_override"]["reason"] == "supplier moved plant"
    run2 = svc.create_plan()["run_id"]
    line = svc.sku_detail("A2", run2)["line"]
    assert line["lead_weeks"] == 4 and line["lead_source"] == "override"
    assert line["supplier"] == "SUP9" and line["coo"] == "Vietnam"
    assert line["group_key"] == "SUP9|Vietnam"
    # delisted: no new order and DELISTED_WITH_STOCK while stock remains
    svc.save_master_override("A2", {"delisted": True}, actor="planner", reason="discontinued")
    run3 = svc.create_plan()["run_id"]
    delisted = svc.sku_detail("A2", run3)["line"]
    assert delisted["cases"] == 0 and "DELISTED_WITH_STOCK" in _alerts(delisted)
    # remove override -> back to the master row
    svc.remove_master_override("A2", actor="planner", reason="mistake")
    run4 = svc.create_plan()["run_id"]
    back = svc.sku_detail("A2", run4)["line"]
    assert back["lead_weeks"] == 2 and back["supplier"] == "SUP1"
    from 規劃API import create_app
    c = create_app(svc.data_dir, source_dirs=[str(tmp_path)]).test_client()
    r = c.post("/api/skus/A2/master-override", json={"lead_days": 35, "reason": "x", "actor": "p"})
    assert r.status_code == 200 and r.get_json()["override"]["lead_days"] == 35
    r = c.delete("/api/skus/A2/master-override", json={"reason": "undo", "actor": "p"})
    assert r.status_code == 200 and r.get_json()["removed"] == 1


# ---------------------------------------------------------------- F3.2
def test_f3_2_sheet_selection_issue_filter_browse_and_rule_api(tmp_path):
    from 規劃API import create_app
    svc, wb = _setup_service(tmp_path)
    # issue list with code filter
    issues = svc.list_issues()
    assert "codes" in issues
    filtered = svc.list_issues(code="COO_CONFLICT")
    assert all(i["code"] == "COO_CONFLICT" and i["blocking"] for i in filtered["issues"])
    # sheet selection: import only the sales sheet of a fresh data dir
    from 規劃應用服務 import PlanningService
    svc2 = PlanningService(str(tmp_path / "data2"), source_dirs=[str(tmp_path)])
    pv = svc2.preview_source(wb)
    assignments = {b["block_id"]: {"kind": b["suggested_kind"], "scope_type": b["scope_type"], "unit": "cases"}
                   for b in pv["moq"]["blocks"]}
    res = svc2.commit_source(wb, assignments, actor="t", sheets=["Forecast vs Sales Table"])
    assert res["sales_added"] == 117 and res["master_added"] == 0 and res["rules_total"] == 0
    res2 = svc2.commit_source(wb, assignments, actor="t")
    assert res2["master_added"] == 3 and res2["rules_total"] > 0
    blocks = svc2.store.read("moq_blocks")
    assert blocks and all(b["unit"] == "cases" for b in blocks)
    # folder browser restricted to allowed source folders
    app = create_app(svc.data_dir, source_dirs=[str(tmp_path)])
    c = app.test_client()
    r = c.get("/api/sources/browse")
    assert r.status_code == 200 and any(d["path"] == str(tmp_path) for d in r.get_json()["dirs"])
    r = c.get("/api/sources/browse", query_string={"path": str(tmp_path)})
    body = r.get_json()
    assert any(f["name"] == "wb.xlsx" for f in body["files"]) and body["path"] == str(tmp_path)
    r = c.get("/api/sources/browse", query_string={"path": str(tmp_path.parent)})
    assert r.status_code == 403 and r.get_json()["error"]["code"] == "SOURCE_NOT_ALLOWED"
    r = c.get("/api/issues?code=COO_CONFLICT")
    assert r.status_code == 200 and all(i["code"] == "COO_CONFLICT" for i in r.get_json()["issues"])
    # rule API: confirm / disable
    rid = [x for x in svc.store.read("rules") if x["rule_type"] == "max_cases_per_container"][0]["rule_id"]
    r = c.post(f"/api/rules/{rid}/disable", json={"actor": "p"})
    assert r.status_code == 200 and r.get_json()["rule"]["status"] == "disabled"
    r = c.post(f"/api/rules/{rid}/confirm", json={"actor": "p"})
    assert r.status_code == 200 and r.get_json()["rule"]["status"] == "confirmed"


# ---------------------------------------------------------------- F3.3
def test_f3_3_run_commit_is_transactional_and_incomplete_runs_ignored(tmp_path):
    svc, _wb = _setup_service(tmp_path)
    _fund_stock(svc)
    res = svc.create_plan(actor="planner")
    run = next(r for r in svc.store.read("runs") if r["run_id"] == res["run_id"])
    assert run["status"] == "complete" and run["completed_at"] and run["actor"] == "planner" and run["rules_hash"]
    # a half-written run (status building) is marked incomplete on startup and ignored as latest
    rows = svc.store.read("runs")
    rows.append({"run_id": "RUN-HALF", "created_at": "2026-01-01T00:00:00+00:00", "decision_week": 1,
                 "model_version": "M1", "policy_version": "P1", "watermark": "", "status": "building",
                 "note": "", "actor": "", "rules_hash": "", "completed_at": ""})
    svc.store.write("runs", rows)
    from 規劃應用服務 import PlanningService
    svc2 = PlanningService(svc.data_dir, source_dirs=[str(tmp_path)])
    half = next(r for r in svc2.store.read("runs") if r["run_id"] == "RUN-HALF")
    assert half["status"] == "incomplete"
    assert svc2.latest_run()["run_id"] == res["run_id"]
    assert "RUN-HALF" not in [r["run_id"] for r in svc2.list_runs() if r["status"] not in ("building", "incomplete", "failed")]


# ---------------------------------------------------------------- F3.4
def test_f3_4_restore_preview_lists_replaced_and_removed_tables(tmp_path):
    from 規劃API import create_app
    svc, _wb = _setup_service(tmp_path)
    _fund_stock(svc)
    svc.create_plan()
    backup = svc.create_backup("before changes")
    bid = backup["backup_id"]
    # change the state after the backup: add an override (overrides.csv did not exist in the backup)
    svc.save_override({"sku": "A2", "week": 3, "value": 1, "reason": "r", "actor": "p"})
    preview = svc.preview_restore(bid)
    by_table = {t["table"]: t for t in preview["tables"]}
    assert by_table["overrides"]["action"] == "remove" and by_table["overrides"]["current_rows"] == 1
    assert by_table["sku_master"]["action"] == "replace"
    assert by_table["sku_master"]["backup_rows"] == by_table["sku_master"]["current_rows"] == 3
    app = create_app(svc.data_dir, source_dirs=[str(tmp_path)])
    c = app.test_client()
    r = c.get(f"/api/backups/{bid}/preview")
    assert r.status_code == 200 and any(t["table"] == "overrides" for t in r.get_json()["tables"])
    r = c.post(f"/api/backups/{bid}/restore", json={"confirm": True})
    assert r.status_code == 200
    assert svc.store.read("overrides") == []
    assert float(svc.sku_detail("A2")["master"]["lead_days"]) == 14


# ---------------------------------------------------------------- F5.1
def test_f5_1_forecast_eval_split_grouping_top_errors_and_model_calibration(tmp_path):
    svc, _wb = _setup_service(tmp_path)
    _fund_stock(svc)
    res = svc.evaluate_forecast("all", "", split={"first_decision_week": 30, "step": 2,
                                                   "validation_weeks": 2, "tail_holdout": True})
    folds = res["walk_forward"]["folds"]
    assert folds[0]["train_end"] == 30 and folds[0]["validation"] == [31, 32]
    assert folds[-1]["validation"] == [51, 52]          # tail holdout
    assert any(f["train_end"] == 32 for f in folds)
    ma4 = res["walk_forward"]["models"]["ma4"]
    assert len(ma4["by_week"]) > 0 and all("key" in x and "wape" in x for x in ma4["by_week"])
    assert {x["key"] for x in ma4["by_brand"]} <= {"B1", "B2"}
    assert ma4["top_errors"] and len(ma4["top_errors"]) <= 20 and "abs_err" in ma4["top_errors"][0]
    assert res["calibration"]["model"] == "ma4"          # calibrated on the active model's residuals
    assert res["eval_id"].startswith("EV-")
    ev = svc.get_evaluation(res["eval_id"])
    assert ev["kind"] == "forecast_accuracy" and ev["result"]["walk_forward"]["models"]
    assert any(e["eval_id"] == res["eval_id"] for e in svc.list_evaluations("forecast_accuracy"))
    # calibration follows the chosen model: perfect PnS forecast, oscillating demand -> MA4 residuals are large
    import 需求預測服務 as forecast
    panel = {"S": {w: {"kind": "Normal", "forecast": 100.0 if w % 2 else 200.0,
                       "sales": 100.0 if w % 2 else 200.0, "asp": 1.0, "pog": 1} for w in range(1, 53)}}
    cal_ma4 = forecast.calibrate_tolerance(panel, band=0.2, model="ma4", min_samples=10)
    cal_pns = forecast.calibrate_tolerance(panel, band=0.2, model="pns", min_samples=10)
    assert cal_ma4["status"] == "estimated" and cal_ma4["coverage_tolerance"] > 0.25
    assert cal_pns["status"] == "estimated" and cal_pns["coverage_tolerance"] == 0.0


# ---------------------------------------------------------------- F5.2
def test_f5_2_decision_backtest_runs_pools_and_is_reproducible(tmp_path):
    from 規劃API import create_app
    import 決策回測服務 as backtest_mod
    svc, _wb = _setup_service(tmp_path)
    _fund_stock(svc)
    res = svc.run_decision_backtest({"folds": [30], "h_eval": 4, "reference": "pns_proxy", "actor": "t"})
    assert res["eval_id"].startswith("EV-") and res["reference"] == "pns_proxy"
    assert "incumbent proxy" in res["reference_label"]
    lb = res["leaderboard"][0]
    assert lb["rank"] == 1
    assert lb["cost"]["status"] == "not_assessable" and lb["cost"]["total"] is None  # no rates configured
    assert lb["accuracy"]["n"] > 0 and lb["accuracy"]["wape"] is not None
    sim = lb["similarity"]
    assert sim["reference"] == "pns_proxy" and 0 <= sim["quantity_similarity"] <= 1
    assert 0 <= sim["decision_match_pct"] <= 100 and sim["timing_similarity"] is not None
    assert lb["invalid_candidate"] is False and lb["service"]["hard_violations"] == 0
    assert len(res["folds"]) == 1 and res["folds"][0]["decision_week"] == 30
    # B1 has no sales before week 40 -> excluded (and counted) in fold 30; A1/A2 are scored
    assert res["folds"][0]["excluded_skus"] >= 1
    res_rows = [r for r in svc.store.read("backtest_results") if r["eval_id"] == res["eval_id"]]
    assert len(res_rows) == 2 and {r["sku"] for r in res_rows} == {"A1", "A2"}
    assert all(int(float(r["cases"])) > 0 for r in res_rows)
    led = svc.backtest_ledger(res["eval_id"], fold="0", sku="A2")
    assert len(led["rows"]) == 4 and all(r["closing"] >= 0 for r in led["rows"])
    # same config -> identical hashes; different fold grid -> different config hash
    res2 = svc.run_decision_backtest({"folds": [30], "h_eval": 4, "reference": "pns_proxy"})
    assert res2["result_hash"] == res["result_hash"] and res2["config_hash"] == res["config_hash"]
    res3 = svc.run_decision_backtest({"folds": [30, 34], "h_eval": 4, "reference": "pns_proxy"})
    assert res3["config_hash"] != res["config_hash"]
    # fold 34 legitimately flags OOS_RISK: stock left at week 34 cannot cover L+R at the upper band
    assert res3["leaderboard"][0]["invalid_candidate"] is True
    # cost rates configured -> cost is assessed and ordered by total cost first
    import 決策政策與評估服務 as policy_mod
    params = validate_policy_params({"rates": {"freight_per_container": 500, "handling_per_pallet": 20,
                                               "holding_per_unit_week": 0.1, "shortage_per_unit_week": 1.0}})
    panel = svc._panel()
    master = svc._effective_master()
    settings = svc.sku_state.all_settings()
    for s in settings.values():
        s["stock"] = 2600
    # A2 has a WAC, A1 does not; with a 10-week scoring window both receive arrivals in-window, so the
    # pooled purchase cost is assessable for A2 and flagged partial (never silently zero) for A1
    settings["A2"]["wac"] = 10.0
    r = backtest_mod.run_backtest(panel, master, settings, svc._rules(), params, folds=[30, 34], h_eval=10)
    row = r["leaderboard"][0]
    assert row["cost"]["status"] in ("ok", "partial") and row["cost"]["total"] > 0
    assert row["cost"]["components"]["freight"]["value"] > 0
    assert row["cost"]["components"]["purchase"]["status"] == "partial"  # SKUs without WAC are flagged, not zero
    assert row["cost"]["components"]["purchase"]["value"] > 0
    assert row["cost"]["components"]["holding"]["status"] == "partial"
    # leaderboard ordering: cheaper first, then WAPE, then similarity; cost-not-assessable rows rank after
    rows = [
        {"name": "expensive-accurate", "cost": {"total": 200, "status": "ok"}, "accuracy": {"wape": 10},
         "similarity": {"quantity_similarity": 0.9}},
        {"name": "cheap-worse-wape", "cost": {"total": 100, "status": "ok"}, "accuracy": {"wape": 30},
         "similarity": {"quantity_similarity": 0.5}},
        {"name": "no-cost", "cost": {"total": None, "status": "not_assessable"}, "accuracy": {"wape": 5},
         "similarity": {"quantity_similarity": 0.8}},
    ]
    ranked = backtest_mod.rank_leaderboard(rows)
    assert [x["name"] for x in ranked] == ["cheap-worse-wape", "expensive-accurate", "no-cost"]
    # hard violation in a fold flags the candidate invalid (stock 0 -> OOS_RISK blocks)
    for s in settings.values():
        s["stock"] = 0
    bad = backtest_mod.run_backtest(panel, master, settings, svc._rules(), params, folds=[30], h_eval=4)
    assert bad["leaderboard"][0]["invalid_candidate"] is True
    assert bad["leaderboard"][0]["service"]["hard_violations"] > 0
    # API
    c = create_app(svc.data_dir, source_dirs=[str(tmp_path)]).test_client()
    r = c.post("/api/evaluations/decision", json={"folds": [30], "h_eval": 4, "reference": "pns_proxy"})
    assert r.status_code == 200 and r.get_json()["eval_id"]
    eid = r.get_json()["eval_id"]
    r = c.get(f"/api/evaluations/decision/{eid}")
    assert r.status_code == 200 and r.get_json()["result"]["leaderboard"]
    r = c.get(f"/api/evaluations/decision/{eid}/ledger?fold=0&sku=A2")
    assert r.status_code == 200 and len(r.get_json()["rows"]) == 4


# ---------------------------------------------------------------- F5.3
def test_f5_3_real_orders_import_becomes_the_reference(tmp_path):
    svc, _wb = _setup_service(tmp_path)
    _fund_stock(svc)
    orders = tmp_path / "orders.csv"
    with open(orders, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["sku", "week", "cases"])
        w.writerow(["A1", "30", "5"])
        w.writerow(["A2", "30", "1"])
    with pytest.raises(ContractError) as exc:
        svc.run_decision_backtest({"folds": [30], "h_eval": 4, "reference": "real_orders"})
    assert exc.value.code == "EVALUATION_INVALID"
    imp = svc.import_real_orders(str(orders), actor="t")
    assert imp["rows"] == 2 and imp["skus"] == 2 and imp["cases"] == 6
    assert any(o["batch_id"] == imp["batch_id"] for o in svc.list_real_orders())
    res = svc.run_decision_backtest({"folds": [30], "h_eval": 4, "reference": "real_orders"})
    sim = res["leaderboard"][0]["similarity"]
    assert sim["reference"] == "real_orders" and sim["reference_label"] == "imported historical orders"
    assert res["reference"] == "real_orders"
    # an orders file without usable rows is rejected explicitly
    bad = tmp_path / "bad.csv"
    bad.write_text("foo,bar\n1,2\n", encoding="utf-8")
    with pytest.raises(ContractError) as exc:
        svc.import_real_orders(str(bad))
    assert exc.value.code == "ORDERS_EMPTY"


# ---------------------------------------------------------------- F5.4
def test_f5_4_lightgbm_features_no_target_promo_and_model_lifecycle(tmp_path):
    import 需求預測服務 as forecast
    series = {w: {"sales": 100.0 + w, "kind": "Normal", "forecast": 1.0} for w in range(1, 11)}
    series[6]["kind"] = "Promotion"
    f_normal = forecast._features(series, 6, 10.0, 5.0)
    series[6]["kind"] = "Normal"
    f_norm2 = forecast._features(series, 6, 10.0, 5.0)
    assert f_normal == f_norm2                      # target-week promo flag is not a feature
    series[5]["kind"] = "Promotion"                 # lagged promo is
    assert forecast._features(series, 6, 10.0, 5.0) != f_norm2
    p = forecast._lgbm_params({"n_estimators": 50, "learning_rate": 0.2, "scope": "pooled"})
    assert p["n_estimators"] == 50 and p["learning_rate"] == 0.2 and p["scope"] == "pooled"
    assert p["num_leaves"] == forecast.LGBM_DEFAULTS["num_leaves"]  # registry default
    svc, _wb = _setup_service(tmp_path)
    _fund_stock(svc)
    from 規劃API import create_app
    c = create_app(svc.data_dir, source_dirs=[str(tmp_path)]).test_client()
    # register a second MA4 candidate; it cannot beat MA4 (identical) so publishing is blocked
    r = c.post("/api/models", json={"name": "MA4 twin", "kind": "ma4"})
    assert r.status_code == 200
    mv = r.get_json()["version"]
    r = c.post(f"/api/models/{mv}/evaluate", json={"actor": "t"})
    assert r.status_code == 200 and r.get_json()["metrics"]["pooled"]["n"] > 0
    r = c.get(f"/api/models/{mv}/gates")
    gates = {g["id"]: g["ok"] for g in r.get_json()["gates"]}
    assert gates["evaluated"] is True and gates["wape_below_ma4"] is False
    r = c.post(f"/api/models/{mv}/publish", json={"actor": "t"})
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "PUBLISH_BLOCKED"
    # a model with metrics beating MA4 and PnS passes the gates and can be published / rolled back
    rows = svc.store.read("model_versions")
    rows.append({"version": "M9", "name": "strong candidate", "kind": "lightgbm", "status": "candidate",
                 "created_at": "2026-01-01T00:00:00+00:00",
                 "params": json.dumps({"scope": "per_sku"}),
                 "metrics": json.dumps({"pooled": {"n": 100, "wape": 10.0, "bias": 1.0, "coverage": 80.0},
                                        "horizon": {"8": {"n": 20, "wape": 8.0, "bias": 0.5}},
                                        "baselines": {"ma4": {"wape": 20.0}, "pns": {"wape": 25.0},
                                                      "ma4_horizon": {"8": {"n": 20, "wape": 9.0, "bias": 0.1}}},
                                        "calibration": {"coverage_tolerance": 0.50, "target": 0.95,
                                                        "status": "estimated", "n": 100},
                                        "baseline_calibration": {"coverage_tolerance": 0.55, "target": 0.95,
                                                                 "status": "estimated", "n": 100}}),
                 "note": "synthetic metrics for the gate test"})
    svc.store.write("model_versions", rows)
    assert svc.model_gates("M9")["ok"] is True
    out = svc.publish_model("M9", actor="t")
    assert out["status"] == "active" and svc.active_model()["version"] == "M9"
    svc.rollback_model("M1", actor="t")
    assert svc.active_model()["version"] == "M1"
    # lightgbm candidate evaluation fails explicitly when the dependency is missing
    if not forecast._candidate_available():
        r = c.post("/api/models/M2/evaluate", json={"actor": "t"})
        assert r.status_code == 422 and r.get_json()["error"]["code"] == "MODEL_UNAVAILABLE"


# ---------------------------------------------------------------- F5.5
def test_f5_5_policy_publish_gates_need_a_clean_comparison(tmp_path):
    from 規劃API import create_app
    svc, _wb = _setup_service(tmp_path)
    _fund_stock(svc)
    p2 = svc.create_policy({"band": 0.3, "name": "wider band"}, actor="t", note="gate test")
    with pytest.raises(ContractError) as exc:
        svc.publish_policy(p2["version"], actor="t")
    assert exc.value.code == "PUBLISH_BLOCKED"
    gates = svc.policy_gates(p2["version"])
    assert gates["ok"] is False and {g["id"] for g in gates["gates"]} == {"comparison_record", "no_hard_violation"}
    comp = svc.compare_policy(p2["version"], actor="t", folds=[30], h_eval=4)
    assert comp["candidate_version"] == p2["version"] and comp["active_version"] == "P1"
    assert comp["candidate"]["leaderboard"] and comp["active"]["leaderboard"]
    gates = svc.policy_gates(p2["version"])
    assert gates["ok"] is True
    out = svc.publish_policy(p2["version"], actor="t")
    assert out["status"] == "active" and svc.active_policy()["version"] == p2["version"]
    svc.rollback_policy("P1", actor="t")
    assert svc.active_policy()["version"] == "P1"
    # a candidate whose comparison shows a hard violation cannot be published
    svc.update_settings("A2", {"stock": 0}, actor="t", reason="force OOS")
    p3 = svc.create_policy({"band": 0.25, "name": "bad candidate"}, actor="t", note="bad")
    comp3 = svc.compare_policy(p3["version"], actor="t", folds=[30], h_eval=4)
    hv = comp3["candidate"]["leaderboard"][0]["service"]["hard_violations"]
    assert hv > 0
    with pytest.raises(ContractError) as exc:
        svc.publish_policy(p3["version"], actor="t")
    assert exc.value.code == "PUBLISH_BLOCKED"
    assert svc.active_policy()["version"] == "P1"
    c = create_app(svc.data_dir, source_dirs=[str(tmp_path)]).test_client()
    r = c.post(f"/api/evaluations/policies/{p3['version']}/publish", json={"actor": "t"})
    assert r.status_code == 409 and r.get_json()["error"]["code"] == "PUBLISH_BLOCKED"


# ---------------------------------------------------------------- W5 scenarios
def test_w5_scenarios_save_run_compare_and_never_touch_the_plan(tmp_path):
    from 規劃API import create_app
    svc, _wb = _setup_service(tmp_path)
    _fund_stock(svc)
    run_id = svc.create_plan()["run_id"]
    lines_before = svc.store.read("plan_lines")
    approvals_before = svc.store.read("approvals")
    pol_before = svc.active_policy()["version"]
    sc = svc.save_scenario({"name": "demand +50%", "scope": {"type": "sku", "sku": "A2"},
                            "config": {"demand_multiplier": 1.5, "scenario_count": 20, "scenario_seed": 7},
                            "actor": "planner"})
    assert sc["scenario_id"].startswith("SC-")
    assert len(svc.list_scenarios()) == 1
    res = svc.run_scenario(sc["scenario_id"], actor="planner")
    assert res["rows"] and res["rows"][0]["sku"] == "A2"
    row = res["rows"][0]
    assert row["scenario_cases"] > row["baseline_cases"] and row["delta_cases"] > 0
    assert row["scenario_forecast_total"] > row["baseline_forecast_total"]
    assert res["chart"] and len(res["chart"]["weeks"]) == len(res["chart"]["closing"])
    assert res["totals"]["delta_cases"] == row["delta_cases"]
    assert svc.store.read("plan_lines") == lines_before
    assert svc.store.read("approvals") == approvals_before
    assert svc.active_policy()["version"] == pol_before
    # update in place, duplicate detection not needed: saving with scenario_id updates the same row
    upd = svc.save_scenario({"scenario_id": sc["scenario_id"], "name": "demand +80%",
                             "scope": {"type": "sku", "sku": "A2"}, "config": {"demand_multiplier": 1.8}})
    assert upd["scenario_id"] == sc["scenario_id"] and len(svc.list_scenarios()) == 1
    res2 = svc.run_scenario(sc["scenario_id"])
    assert res2["rows"][0]["scenario_cases"] > row["scenario_cases"]
    # group scope covers all SKUs of the supplier x COO group
    grp = svc.save_scenario({"name": "group +20%", "scope": {"type": "group", "supplier": "SUP1", "coo": "China"},
                             "config": {"demand_multiplier": 1.2}})
    gres = svc.run_scenario(grp["scenario_id"])
    assert {r["sku"] for r in gres["rows"]} == {"A1", "A2"}
    # API round trip + delete
    c = create_app(svc.data_dir, source_dirs=[str(tmp_path)]).test_client()
    r = c.post("/api/scenarios", json={"name": "api scenario", "scope": {"type": "sku", "sku": "A1"},
                                       "config": {"demand_multiplier": 1.1}})
    assert r.status_code == 200
    sid = r.get_json()["scenario"]["scenario_id"]
    r = c.post(f"/api/scenarios/{sid}/run", json={"actor": "t"})
    assert r.status_code == 200 and r.get_json()["rows"][0]["sku"] == "A1"
    r = c.delete(f"/api/scenarios/{sid}")
    assert r.status_code == 200
    assert all(x["scenario_id"] != sid for x in svc.list_scenarios())
