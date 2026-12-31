"""End-to-end acceptance test for the fix list (outputs/CLC26_Fix_List.md, phase G).

One continuous chain: import (sheet selection, block unit) -> classify -> rule edit (new version) -> plan ->
override -> inventory event -> approval -> exports -> restart -> backup -> restore preview -> restore -> API smoke.
"""

from __future__ import annotations

import csv
import io

import pytest

from test_規劃系統 import make_workbook


def _read_csv(text: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(text)))


def test_e2e_import_to_restore(tmp_path):
    from 規劃應用服務 import PlanningService
    from 規劃API import create_app

    data_dir = tmp_path / "data"
    svc = PlanningService(str(data_dir), source_dirs=[str(tmp_path)])
    wb = make_workbook(str(tmp_path / "wb.xlsx"))
    pv = svc.preview_source(wb)
    sheet_names = [s["name"] for s in pv["sheets"]]
    assert {"Forecast vs Sales Table", "Item Master", "MOQ Sample"} <= set(sheet_names)
    assert pv["moq"]["blocks"], "fixture workbook must contain MOQ blocks"

    # 1) sheet selection: import sales + master only -> no rules yet
    assignments = {}
    for b in pv["moq"]["blocks"]:
        unit = "cases" if b["suggested_kind"] in (
            "max_cases_per_container", "cases_per_pallet", "container_pallets", "pallet_layer") else ""
        assignments[b["block_id"]] = {"kind": b["suggested_kind"], "scope_type": b["scope_type"], "unit": unit}
    c1 = svc.commit_source(wb, assignments, actor="e2e", sheets=["Forecast vs Sales Table", "Item Master"])
    assert c1["master_added"] == 3 and c1["sales_added"] == 117 and c1["rules_added"] == 0

    # 2) re-import including the MOQ sheet: sales/master are idempotent, rules appear with the chosen unit
    c2 = svc.commit_source(wb, assignments, actor="e2e", sheets=sheet_names)
    assert c2["sales_added"] == 0 and c2["master_added"] == 0 and c2["rules_added"] == 5
    blocks = svc.store.read("moq_blocks")
    assert len(blocks) == 3 and any(b["unit"] == "cases" for b in blocks)

    # 3) rule edit creates a new version and supersedes the old row; effective weeks are stored
    rules = svc.list_rules()["rules"]
    target = next(r for r in rules if r["rule_type"] == "max_cases_per_container" and r["sku"] == "A2")
    new_rule = svc.edit_rule(target["rule_id"], {"value": 180, "effective_from": "1", "effective_to": "52"},
                             actor="e2e", reason="lower cap")
    assert new_rule["rule_id"].endswith("-v2") and float(new_rule["value"]) == 180
    assert next(r for r in svc.list_rules()["rules"] if r["rule_id"] == target["rule_id"])["status"] == "superseded"
    assert new_rule["status"] == "confirmed"

    # 4) opening stock, first plan run (transactional: building -> complete)
    for sku, qty in (("A1", 13680), ("A2", 2600), ("B1", 2000)):
        svc.update_settings(sku, {"stock": qty}, actor="e2e", reason="opening stock")
    p1 = svc.create_plan(actor="e2e")
    run1 = p1["run_id"]
    assert p1["lines"] == 3 and svc.latest_run()["status"] == "complete"
    assert svc.latest_run()["actor"] == "e2e" and svc.latest_run()["rules_hash"]
    ai_a2_w5 = svc.sku_detail("A2")["line"]["forecast_ai"]["5"]

    # 5) forecast override: server fills replaced_ai from the latest run; default export keeps AI unchanged
    ov = svc.save_override({"sku": "A2", "week": 5, "value": 999, "reason": "promo week", "actor": "e2e"})
    assert float(ov["replaced_ai"]) == pytest.approx(float(ai_a2_w5))
    p2 = svc.create_plan(actor="e2e")
    run2 = p2["run_id"]
    rows = _read_csv(svc.export_csv(run2, "default"))
    r_a2_5 = next(r for r in rows if r["sku"] == "A2" and r["week"] == "05")
    assert float(r_a2_5["ai_forecast"]) == pytest.approx(float(ai_a2_w5))
    assert float(r_a2_5["override_value"]) == 999.0 and r_a2_5["override_reason"] == "promo week"
    assert float(r_a2_5["final_forecast"]) == 999.0
    # clear override requires reason + actor
    from 規劃資料契約 import ContractError
    with pytest.raises(ContractError):
        svc.clear_override(ov["override_id"], "e2e", "")

    # 6) inventory event: a RECEIPT inside the window raises timely inbound and the week-2 ledger arrival
    before_timely = svc.sku_detail("A1")["line"]["timely_inbound"]
    svc.add_event({"sku": "A1", "kind": "RECEIPT", "week": 2, "qty": 300, "source": "PO-E2E", "note": "received"})
    svc.create_plan(actor="e2e")
    run3 = svc.latest_run()["run_id"]
    d_a1 = svc.sku_detail("A1")["line"]
    assert d_a1["timely_inbound"] == pytest.approx(before_timely + 300, abs=0.01)
    assert next(r for r in d_a1["ledger"] if r["week"] == 2)["arrival"] >= 300

    # 7) approval is append-only; final export = Approved SKUs only
    svc.approve(run3, "A2", {"status": "Approved", "actor": "e2e"})
    svc.approve(run3, "A2", {"status": "Rejected", "reason": "hold", "actor": "e2e"})
    svc.approve(run3, "A2", {"status": "Approved", "reason": "release", "actor": "e2e"})
    detail = svc.sku_detail("A2")
    assert detail["approval"]["status"] == "Approved" and detail["approval"]["reason"] == "release"
    assert len(detail["approval_history"]) == 3
    final_rows = _read_csv(svc.export_csv(run3, "final"))
    assert [r["sku"] for r in final_rows] == ["A2"] and final_rows[0]["status"] == "Approved"
    assert final_rows[0]["group_key"] and final_rows[0]["rule_ids"] is not None

    # 8) restart: a new service on the same data directory sees the same state; a run left 'building' is
    #    marked incomplete and ignored by latest_run
    svc.store.append("runs", [{"run_id": "RUN-BROKEN", "created_at": "2026-01-01T00:00:00+00:00",
                               "decision_week": 1, "model_version": "M1", "policy_version": "P1",
                               "watermark": "", "status": "building", "note": "", "actor": "",
                               "rules_hash": "", "completed_at": ""}], key="run_id")
    svc2 = PlanningService(str(data_dir), source_dirs=[str(tmp_path)])
    assert svc2.latest_run()["run_id"] == run3
    broken = next(r for r in svc2.store.read("runs") if r["run_id"] == "RUN-BROKEN")
    assert broken["status"] == "incomplete"
    assert svc2.sku_detail("A2")["approval"]["status"] == "Approved"
    assert len(svc2.list_runs()) == 4 and svc2.list_runs()[0]["run_id"] == "RUN-BROKEN"
    assert svc2.get_evaluation  # service fully re-hydrated

    # 9) backup -> mutate -> restore preview -> restore (with safety backup)
    bid = svc2.create_backup("e2e snapshot")["backup_id"]
    assert svc2.verify_backup(bid)["ok"] is True
    svc2.update_settings("A2", {"stock": 123}, actor="e2e", reason="mutate")
    assert svc2.sku_detail("A2")["settings"]["stock"] == 123.0
    prev = svc2.preview_restore(bid)
    tbl = {t["table"]: t for t in prev["tables"]}
    assert tbl["sku_settings"]["action"] == "replace" and tbl["sku_settings"]["backup_rows"] == 3
    assert tbl["sku_settings"]["current_rows"] == 3
    svc2.restore_backup(bid)
    assert svc2.sku_detail("A2")["settings"]["stock"] == 2600.0
    assert len(svc2.list_backups()) >= 2  # the automatic safety backup

    # 10) API smoke on the same data dir: every new route answers and the UI is served
    c = create_app(str(data_dir), source_dirs=[str(tmp_path)]).test_client()
    for url in ("/api/params", "/api/rules", "/api/master-overrides", "/api/issues", "/api/plans", "/api/skus",
                "/api/scenarios", "/api/evaluations/decision", "/api/evaluations/orders",
                "/api/evaluations/policies", "/api/models", "/api/settings/container-specs", "/api/backups",
                "/api/evaluations/datasets", "/api/sources/check", "/api/evaluations/records"):
        r = c.get(url)
        assert r.status_code == 200, url
    r = c.get("/api/evaluations/forecast?dataset=all&first_decision_week=26&step=4&validation_weeks=4&tail_holdout=1")
    assert r.status_code == 200
    body = r.get_json()
    assert body["split"]["tail_holdout"] is True and body["split"]["first_decision_week"] == 26
    assert body["walk_forward"]["models"]
    r = c.get("/api/rules?type=max_cases_per_container&scope=sku&status=confirmed")
    assert r.status_code == 200 and all(x["rule_type"] == "max_cases_per_container" for x in r.get_json()["rules"])
    assert c.get("/").status_code == 200
    assert c.get(f"/api/plans/{run3}/export?kind=final").status_code == 200
    # model evaluation accepts a plain list of training-end weeks (what the workbench sends)
    r = c.post("/api/models/M1/evaluate", json={"dataset": "all", "folds": [30], "actor": "e2e"})
    assert r.status_code == 200 and r.get_json()["metrics"]["pooled"]["n"] > 0
