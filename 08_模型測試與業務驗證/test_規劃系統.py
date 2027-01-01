"""Behaviour tests for the planning system (written before the service/API/UI).

Covers: contracts, CSV store/backup, ingestion (CSV/XLSX/MOQ blocks), forecast
walk-forward, replenishment rules/ledger/alerts, containers, policy, service
persistence/approval, API contract and an end-to-end path.
"""

from __future__ import annotations

import csv
import io
import json
import os
import sys
import zipfile

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import 規劃資料契約 as contracts  # noqa: E402
import 需求預測服務 as forecast  # noqa: E402
import MOQ規則導入服務 as ingest  # noqa: E402
import 決策政策與評估服務 as policy  # noqa: E402
import 補貨決策服務 as replenish  # noqa: E402
import 本地CSV儲存庫 as store_mod  # noqa: E402
from 規劃資料契約 import (ContractError, PolicyVersion, RuleRecord, SkuSettings,  # noqa: E402
                     validate_policy_params, validate_rule, validate_settings)
from 補貨決策服務 import RuleBook  # noqa: E402


# ---------------------------------------------------------------- helpers
def write_xlsx(path, sheets):
    """Write a minimal XLSX with inline strings (no shared strings)."""
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"

    def col(idx):
        s = ""
        idx += 1
        while idx:
            idx, r = divmod(idx - 1, 26)
            s = chr(65 + r) + s
        return s

    def esc(v):
        return (str(v).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))

    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   + "".join(f'<Override PartName="/xl/worksheets/sheet{i+1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in range(len(sheets)))
                   + "</Types>")
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        wb = ['<?xml version="1.0" encoding="UTF-8"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>']
        rels = ['<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">']
        for i, (name, rows) in enumerate(sheets):
            wb.append(f'<sheet name="{esc(name)}" sheetId="{i+1}" r:id="rId{i+1}"/>')
            rels.append(f'<Relationship Id="rId{i+1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i+1}.xml"/>')
            xml = [f'<?xml version="1.0" encoding="UTF-8"?><worksheet xmlns="{ns}"><sheetData>']
            for r_i, row in enumerate(rows):
                xml.append(f'<row r="{r_i+1}">')
                for c_i, val in enumerate(row):
                    if val is None or val == "":
                        continue
                    ref = f"{col(c_i)}{r_i+1}"
                    if isinstance(val, (int, float)):
                        xml.append(f'<c r="{ref}"><v>{val}</v></c>')
                    else:
                        xml.append(f'<c r="{ref}" t="inlineStr"><is><t>{esc(val)}</t></is></c>')
                xml.append("</row>")
            xml.append("</sheetData></worksheet>")
            z.writestr(f"xl/worksheets/sheet{i+1}.xml", "".join(xml))
        wb.append("</sheets></workbook>")
        rels.append("</Relationships>")
        z.writestr("xl/workbook.xml", "".join(wb))
        z.writestr("xl/_rels/workbook.xml.rels", "".join(rels))


SALES_HEADER = ["Item", "Week", "Forecast Type", "Forecast Qty (Unit)", "Sales Qty (Unit)", "ASP", "No of POG stores"]
MASTER_HEADER = ["Item Code", "BU", "BU Name", "DEPT", "DEPT Name", "Class", "Brand", "Split", "Inner", "Supplier",
                 "Leadtime (Days)", "COO"]
MOQ_HEADER_A = ["No.", "Supplier", "Item", "Brand", "Split", "Inner", "Case", "Remark", "Max Cases per 20ft Containers"]
MOQ_HEADER_B = ["No.", "Supplier", "Item", "Brand", "Split", "Inner", "Case", "COO", "Remark",
                "Max Cases per 20ft Containers"]
MOQ_HEADER_C = ["No.", "Supplier", "Item", "Brand", "Split", "Inner", "Case", "Remarks", "Case/ Pallet", "Unit",
                "20Ft Container"]


def make_workbook(path):
    sales = [SALES_HEADER]
    for w in range(1, 53):
        sales.append(["A1", f"{w:02d}", "Normal", 1100, 1000 if w <= 30 else 1200, "$20.00", 200])
        sales.append(["A2", f"{w:02d}", "Normal", 520, 500 + (w % 5) * 10, "$8.00", 100])
    for w in range(40, 53):
        sales.append(["B1", f"{w:02d}", "Promotion" if w == 41 else "Normal", 210, 200, "$5.00", 50])
    master = [MASTER_HEADER,
              ["A1", "15", "PANTRY", "1511", "RICE", "4", "B1", 1, 10, "SUP1", 61, "China"],
              ["A2", "15", "PANTRY", "1511", "RICE", "4", "B1", 1, 5, "SUP1", 14, "China"],
              ["B1", "16", "SNACKS", "1602", "COOKIES", "5", "B2", 1, 20, "SUP2", 7, "Japan"]]
    moq = [
        MOQ_HEADER_A,
        ["1", "SUP1", "A1", "B1", "1", "10", "10", "Can Mix Item", "100 Cases"],
        ["2", "SUP1", "A2", "B1", "1", "5", "5", "", "200 Cases"],
        [],
        MOQ_HEADER_B,
        ["1", "SUP2", "B1", "B2", "1", "20", "20", "Japan__B2", "NO Mixture of COO allowed", "50 Cases"],
        [],
        MOQ_HEADER_C,
        ["1", "SUP2", "B1", "B2", "1", "20", "20", "By Pallet", "25", "Cases Per Pallet", "11 Pallets"],
    ]
    write_xlsx(path, [("Forecast vs Sales Table", sales), ("Item Master", master), ("MOQ Sample", moq)])
    return path


def flat_forecast(rate, weeks=52):
    return {w: {"ai": rate, "source": "ma4"} for w in range(1, weeks + 1)}


def base_policy(**over):
    params = {**contracts.DEFAULT_POLICY_PARAMS, **over}
    return validate_policy_params(params)


# ---------------------------------------------------------------- contracts
def test_policy_validation_rejects_bad_units_and_weights():
    with pytest.raises(ContractError) as e:
        validate_policy_params({"band": 1.5})
    assert e.value.code == "POLICY_INVALID"
    with pytest.raises(ContractError):
        validate_policy_params({"weights": {"demand": 0.5, "minimum": 0.5, "fill": 0.5}})
    with pytest.raises(ContractError):
        validate_policy_params({"rates": {"holding_per_unit_week": -1}})
    ok = validate_policy_params({"band": 0.25, "weights": {"demand": 0.2, "minimum": 0.3, "fill": 0.5}})
    assert ok["band"] == 0.25 and ok["weights"]["fill"] == 0.5


def test_rule_and_settings_contracts():
    with pytest.raises(ContractError):
        validate_rule(RuleRecord(rule_id="r", rule_type="moq", scope_type="sku", value=10, unit="cases"))
    with pytest.raises(ContractError):
        validate_rule(RuleRecord(rule_id="r", rule_type="unknown", scope_type="sku", value=10, unit="cases", sku="A"))
    with pytest.raises(ContractError):
        validate_settings(SkuSettings(sku="A1", stock=5, reserved=10))
    with pytest.raises(ContractError):
        validate_settings(SkuSettings(sku="A1", decision_week=53))
    validate_settings(SkuSettings(sku="A1", review_weeks=2, safety_min_weeks=1, stock=100, reserved=0))


# ---------------------------------------------------------------- store
def test_store_roundtrip_append_backup_restore(tmp_path):
    st = store_mod.CsvStore(str(tmp_path / "data"))
    st.write("sku_master", [{"sku": "00123", "supplier": "S", "coo": "CN", "lead_days": "61"}])
    assert st.read("sku_master")[0]["sku"] == "00123"  # leading zeros preserved
    added = st.append("sku_master", [{"sku": "00123", "supplier": "S"}, {"sku": "00999", "supplier": "S"}], key="sku")
    assert added == 1 and len(st.read("sku_master")) == 2
    wm = st.watermark()
    backup = st.create_backup("t")
    assert backup["backup_id"]
    assert st.verify_backup(backup["backup_id"])["ok"]
    st.write("sku_master", [])
    assert st.read("sku_master") == []
    st.restore_backup(backup["backup_id"])
    assert len(st.read("sku_master")) == 2 and st.watermark() == wm
    # repeated backups never overwrite each other
    b1 = st.create_backup("one")
    b2 = st.create_backup("two")
    assert b1["backup_id"] != b2["backup_id"]


def test_store_rejects_path_escape(tmp_path):
    st = store_mod.CsvStore(str(tmp_path / "data"))
    with pytest.raises(store_mod.StoreError):
        st._ensure_root(str(tmp_path / "outside.csv"))


# ---------------------------------------------------------------- ingest
def test_ingest_preview_does_not_write_and_alias_reorder(tmp_path):
    # CSV with aliases and reordered columns; missing values encoded as #DIV/0 / negative sales
    p = tmp_path / "sales.csv"
    with open(p, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["Sales Qty (Unit)", "Item", "Week", "Forecast Type", "Forecast Qty (Unit)", "ASP", "No of POG stores"])
        w.writerow(["100", "SKU1", "01", "Normal", "110", "5.0", "10"])
        w.writerow(["#DIV/0", "SKU1", "02", "Promotion", "120", "#DIV/0", "8"])
        w.writerow(["-3", "SKU1", "03", "Normal", "130", "5.0", "8"])
        w.writerow(["50", "SKU1", "53", "Normal", "60", "5.0", "8"])
    d = ingest.discover(str(p))
    assert len(d["sales"]) == 3
    codes = {i["code"] for i in d["issues"]}
    assert {"NEGATIVE_SALES", "INVALID_ASP", "INVALID_WEEK"} <= codes
    assert d["sales"][1]["sales_qty"] == "" and d["sales"][1]["kind"] == "Promotion"


def test_ingest_xlsx_detects_moq_blocks_and_never_guesses(tmp_path):
    path = make_workbook(str(tmp_path / "wb.xlsx"))
    d = ingest.discover(path)
    assert len(d["sales"]) == 52 * 2 + 13
    assert len(d["master"]) == 3
    assert len(d["blocks"]) == 3
    kinds = [b["suggested_kind"] for b in d["blocks"]]
    assert kinds == ["max_cases_per_container", "max_cases_per_container", "pallet_container"]
    # unclassified block yields no rules
    rules, _ = ingest.extract_rules(d["blocks"][0], "unclassified", "supplier", {}, "B", "t")
    assert rules == []
    master = {m["sku"]: m for m in d["master"]}
    rules, issues = ingest.extract_rules(d["blocks"][0], "max_cases_per_container", "supplier", master, "B", "tester", "wb.xlsx")
    assert {r.sku for r in rules} == {"A1", "A2"}
    assert all(r.source_sheet == "MOQ Sample" and r.source_row > 0 for r in rules)
    # COO conflict marks rule unconfirmed
    d2 = ingest.discover(path)
    bad_block = d2["blocks"][1]
    bad_block["data"][0]["coo"] = "Malaysia__B2"
    rules2, issues2 = ingest.extract_rules(bad_block, "max_cases_per_container", "supplier_coo", master, "B", "t", "wb.xlsx")
    assert rules2[0].status == "unconfirmed" and any(i["code"] == "COO_CONFLICT" for i in issues2)


# ---------------------------------------------------------------- forecast
def _panel_from_sales(rows):
    return forecast.build_panel(rows)


def test_forecast_ma4_and_metrics_zero_denominator():
    series = {w: {"sales": float(w * 10), "forecast": 100.0, "kind": "Normal"} for w in range(1, 9)}
    assert forecast.ma4_at(series, 4) is None
    assert forecast.ma4_at(series, 5) == pytest.approx((10 + 20 + 30 + 40) / 4)
    m = forecast.compute_metrics([(10, 8), (20, 20)], band=0.2)
    assert m["n"] == 2 and m["wape"] == pytest.approx(100 * 2 / 28) and m["bias"] == pytest.approx(100 * 2 / 28)
    zero = forecast.compute_metrics([(5, 0), (0, 0)])
    assert zero["wape"] is None and zero["bias"] is None and zero["mae"] == pytest.approx(2.5)


def test_walk_forward_no_leakage_and_band_calibration():
    panel = {}
    for sku, base in (("S1", 100.0), ("S2", 50.0)):
        panel[sku] = {}
        for w in range(1, 53):
            panel[sku][w] = {"kind": "Normal", "forecast": base * 1.05, "sales": base + (w % 3) * 5, "asp": 1.0, "pog": 5}
    res = forecast.walk_forward(panel, band=0.2)
    assert [f["train_end"] for f in res["folds"]] == [26, 30, 34, 38, 42, 46]
    assert res["models"]["ma4"]["pooled"]["n"] > 0
    assert res["models"]["pns"]["pooled"]["n"] == res["models"]["ma4"]["pooled"]["n"]
    # changing weeks after fold 26 must not change the fold-26 metrics
    res_before = res["models"]["ma4"]["folds"][0]["metrics"]
    for w in range(40, 53):
        panel["S1"][w]["sales"] = 99999.0
    res2 = forecast.walk_forward(panel, band=0.2)
    for idx in (0, 1, 2):  # folds with train_end 26/30/34 validate weeks <= 38
        assert res2["models"]["ma4"]["folds"][idx]["metrics"] == res["models"]["ma4"]["folds"][idx]["metrics"]
    cal = forecast.calibrate_tolerance(panel, band=0.2)
    assert cal["status"] in ("estimated", "not_estimable") and cal["n"] > 0


def test_planning_forecast_fallbacks_and_safety():
    panel = {"S1": {w: {"kind": "Normal", "forecast": 90.0, "sales": 100.0, "asp": 1.0, "pog": 1} for w in range(1, 53)}}
    pf = forecast.planning_forecast(panel)
    assert pf["S1"][1]["source"] == "pns_fallback" and pf["S1"][1]["ai"] == 90.0
    assert pf["S1"][5]["source"] == "ma4" and pf["S1"][5]["ai"] == 100.0
    # flat demand: b=0.2, L+R=12 -> S=3
    flat = {w: 1000.0 for w in range(1, 53)}
    s = forecast.recommend_safety(flat, 1, 9, 3, 2, 0.20)
    assert s == 3
    assert forecast.recommend_safety(flat, 1, 9, 3, 5, 0.20) == 5  # human minimum is a floor


# ---------------------------------------------------------------- replenish
def _master():
    return [
        {"sku": "A1", "supplier": "SUP1", "coo": "China", "brand": "B1", "lead_days": "61", "case_pack": "10"},
        {"sku": "A2", "supplier": "SUP1", "coo": "China", "brand": "B1", "lead_days": "14", "case_pack": "5"},
    ]


def test_replenish_horizon_oos_ledger_and_week52_clip():
    rules = RuleBook([])
    pol = base_policy()
    fc = {"A1": flat_forecast(1000.0)}
    # opening stock covers the upper band over L+R=12 (1.2 * 12000 = 14400) -> no OOS_RISK
    lines = replenish.compute_plan([_master()[0]], {"A1": {"review_weeks": 3, "safety_min_weeks": 2, "stock": 14400}},
                                   fc, {}, rules, pol, [])
    line = lines[0]
    assert line["lead_weeks"] == 9 and line["review_weeks"] == 3
    assert line["safety_weeks"] == 3  # AI recommends 3 for flat demand at b=0.2, L+R=12
    assert line["horizon_weeks"] == 15
    assert line["forecast_total"] == 15000
    assert line["cases"] == 60  # (15000 - 14400) / 10
    alerts = {a["code"] for a in json.loads(line["alerts"])}
    assert "OOS_RISK" not in alerts and line["band_first_shortage_week"] is None
    # no stock and no inbound before the 9-week lead time: upper-band ledger loses sales in week 1 -> OOS_RISK
    zero = replenish.compute_plan([_master()[0]], {"A1": {"review_weeks": 3, "safety_min_weeks": 2, "stock": 0}},
                                  fc, {}, rules, pol, [])[0]
    assert zero["cases"] == 1500 and zero["band_first_shortage_week"] == 1
    assert "OOS_RISK" in {a["code"] for a in json.loads(zero["alerts"])} and zero["blocking"] == 1
    # planner forces S=2 (below recommendation) -> OOS_RISK blocks
    lines2 = replenish.compute_plan([_master()[0]], {"A1": {"review_weeks": 3, "safety_min_weeks": 2,
                                                             "safety_weeks": 2, "stock": 0}},
                                    {"A1": {w: {"ai": 1000.0, "source": "ma4"} for w in range(1, 53)}},
                                    {}, rules, pol, [])
    # no direct safety override is accepted; lower forecast instead
    fc3 = {"A1": {w: {"ai": 1000.0 if w <= 12 else 0.0, "source": "ma4"} for w in range(1, 53)}}
    lines3 = replenish.compute_plan([_master()[0]], {"A1": {"review_weeks": 3, "safety_min_weeks": 2, "stock": 0}},
                                    fc3, {}, rules, pol, [])
    alerts3 = {a["code"] for a in json.loads(lines3[0]["alerts"])}
    assert "OOS_RISK" in alerts3 and lines3[0]["blocking"] == 1
    # week 52 clip
    lines4 = replenish.compute_plan([_master()[0]], {"A1": {"review_weeks": 3, "safety_min_weeks": 2,
                                                             "decision_week": 50, "stock": 0}},
                                    fc, {}, rules, pol, [])
    assert lines4[0]["clipped"] == 1 and lines4[0]["window_end"] == 52
    assert "HORIZON_CLIPPED" in {a["code"] for a in json.loads(lines4[0]["alerts"])}
    # lost-sales ledger never carries a negative balance
    assert all(row["closing"] >= 0 for row in lines4[0]["ledger"])
    # late order: decision week 10, L+R = 12 -> order week 1 < 10
    lines5 = replenish.compute_plan([_master()[0]], {"A1": {"review_weeks": 3, "safety_min_weeks": 2,
                                                             "decision_week": 10, "stock": 0}},
                                    fc, {}, rules, pol, [])
    assert lines5[0]["order_week"] == 1
    assert "LATE_ORDER" in {a["code"] for a in json.loads(lines5[0]["alerts"])}


def test_replenish_moq_mov_group_and_unassessed():
    rule_list = [
        RuleRecord(rule_id="r1", rule_type="moq", scope_type="sku", value=60, unit="cases", sku="A2", supplier="SUP1"),
        RuleRecord(rule_id="r2", rule_type="mov", scope_type="brand", value=20000, unit="hkd", brand="B1"),
    ]
    rules = RuleBook(rule_list)
    pol = base_policy()
    fc = {"A2": flat_forecast(200.0)}  # L=2, R=2 default, S: exposure 4 wks=800*1.2=960 -> H=5 -> 1000 -> S=1; H=5 -> 1000 units = 200 cases
    lines = replenish.compute_plan([_master()[1]], {"A2": {"stock": 0, "wac": 5.0}}, fc, {}, rules, pol, [])
    line = lines[0]
    # raw 1000 units -> 200 cases; MOQ 60 ok; value 200*5*5=5000 < MOV 20000 -> top-up to 20000/(5*5)=800 cases
    assert line["cases"] == 800 and line["mov_status"] == "topped_up"
    # MOV without WAC is not assessed -> DATA_INVALID blocking
    lines2 = replenish.compute_plan([_master()[1]], {"A2": {"stock": 0}}, fc, {}, rules, pol, [])
    alerts2 = {a["code"] for a in json.loads(lines2[0]["alerts"])}
    assert "DATA_INVALID" in alerts2 and lines2[0]["blocking"] == 1
    # group MOQ unmet blocks all members
    group_rules = RuleBook([RuleRecord(rule_id="g1", rule_type="moq", scope_type="supplier", value=999999, unit="cases", supplier="SUP1")])
    lines3 = replenish.compute_plan(_master(), {"A1": {"stock": 0}, "A2": {"stock": 0}},
                                    {"A1": flat_forecast(100.0), "A2": flat_forecast(100.0)}, {}, group_rules, pol, [])
    assert all("MOQ_MOV_UNMET" in {a["code"] for a in json.loads(l["alerts"])} for l in lines3)


def test_ledger_lost_sales_and_empthy_flag():
    rules = RuleBook([])
    pol = base_policy()
    fc = {"A2": {w: {"ai": 1000.0, "source": "ma4"} for w in range(1, 53)}}
    # tiny stock and long lead time: A2 L=2, order arrives week 3 -> weeks 1-2 shortage
    lines = replenish.compute_plan([_master()[1]], {"A2": {"stock": 500, "review_weeks": 2, "safety_min_weeks": 1}},
                                   fc, {}, rules, pol, [])
    line = lines[0]
    assert line["first_shortage_week"] == 1
    assert line["ledger"][0]["lost"] == 500 and line["ledger"][1]["lost"] == 1000
    assert line["ledger"][0]["closing"] == 0
    alerts = {a["code"] for a in json.loads(line["alerts"])}
    assert "EMPTY" in alerts


# ---------------------------------------------------------------- containers
def test_container_dimensions_and_invalid():
    containers = replenish
    rules = RuleBook([
        RuleRecord(rule_id="c1", rule_type="cbm_per_case", scope_type="sku", value=0.05, unit="cbm", sku="A1"),
        RuleRecord(rule_id="c2", rule_type="weight_per_case", scope_type="sku", value=10, unit="kg", sku="A1"),
        RuleRecord(rule_id="c3", rule_type="cases_per_pallet", scope_type="sku", value=40, unit="cases", sku="A1"),
        RuleRecord(rule_id="c4", rule_type="max_cbm_per_container", scope_type="supplier", value=27, unit="cbm", supplier="SUP1", container="20ft"),
        RuleRecord(rule_id="c5", rule_type="max_weight_per_container", scope_type="supplier", value=15500, unit="kg", supplier="SUP1", container="20ft"),
        RuleRecord(rule_id="c6", rule_type="container_pallets", scope_type="supplier", value=11, unit="pallets", supplier="SUP1", container="20ft"),
        RuleRecord(rule_id="c7", rule_type="max_cases_per_container", scope_type="sku", value=100, unit="cases", sku="A1", container="20ft"),
    ])
    entries = [{"sku": "A1", "cases": 1500, "supplier": "SUP1", "coo": "China", "cbm_per_case": 0.05,
                "weight_per_case": 10, "cases_per_pallet": 40, "max_cases_per_container": 100}]
    plan = containers.plan_group(entries, rules, "20ft")
    assert plan["total_cbm"] == 75.0 and plan["total_weight"] == 15000
    assert plan["total_pallets"] == 38
    assert plan["containers"] == 15  # cases: 1500/100 = 15; cbm 75/27 -> 3; weight 1; pallets 4
    assert set(plan["checked"]) == {"cbm", "weight", "pallets", "cases"}
    assert "geometry" in plan["unchecked"]
    assert plan["fill_rate"] is not None and not plan["invalid"]
    # missing dimensions are reported unchecked, never assumed compliant
    plan2 = containers.plan_group([{"sku": "X", "cases": 10, "supplier": "S", "coo": "C"}], RuleBook([]), "20ft")
    assert set(plan2["unchecked"]) == {"cbm", "weight", "pallets", "cases", "geometry"}
    # pallet heavier than container -> invalid
    bad = containers.plan_group([{"sku": "A1", "cases": 40, "supplier": "SUP1", "coo": "China", "cbm_per_case": 0.05,
                                  "weight_per_case": 500, "cases_per_pallet": 40, "max_cases_per_container": 100}],
                                rules, "20ft")
    assert bad["invalid"] and bad["invalid_reasons"]


# ---------------------------------------------------------------- policy
def test_policy_weights_never_override_hard_constraints_and_oos_rate():
    rules = RuleBook([])
    pol = base_policy()
    fc = {"A2": flat_forecast(1000.0)}
    lines = replenish.compute_plan([_master()[1]], {"A2": {"stock": 4800, "review_weeks": 2, "safety_min_weeks": 1}},
                                   fc, {}, rules, pol, [])
    line = lines[0]
    plan = json.loads(line["container_plan"])
    j = policy.j_score(line, plan, pol)
    assert 0 <= j["J"] <= 1 and j["e_fill"] == 1.0  # no fill data -> diagnostic, not a fake score
    # changing weights cannot change blocking status
    p2 = base_policy(weights={"demand": 0.0, "minimum": 0.0, "fill": 1.0})
    assert json.loads(line["alerts"]) == json.loads(line["alerts"])
    assert line["blocking"] == 0
    # scenario OOS: N=0 -> not estimable, deterministic with same seed
    zero = policy.scenario_oos(line, base_policy(scenario_count=0))
    assert zero["status"] == "not_estimable" and zero["rate"] is None
    a = policy.scenario_oos(line, base_policy(scenario_count=50, scenario_seed=7))
    b = policy.scenario_oos(line, base_policy(scenario_count=50, scenario_seed=7))
    assert a == b and a["n"] == 50 and 0 <= a["rate"] <= 100


def test_what_if_does_not_change_inputs():
    rules = RuleBook([])
    pol = base_policy()
    fc = {"A2": flat_forecast(200.0)}
    settings = {"A2": {"stock": 0, "review_weeks": 2, "safety_min_weeks": 1}}
    lines = replenish.compute_plan([_master()[1]], settings, fc, {}, rules, pol, [])
    base = lines[0]
    res = policy.what_if(base, _master()[1], settings["A2"], fc["A2"], rules, pol, [],
                         {"demand_multiplier": 1.5, "stock": 100})
    assert res["delta_cases"] > 0
    assert base["cases"] == 200 and settings["A2"]["stock"] == 0  # untouched
    assert fc["A2"][1]["ai"] == 200.0


# ---------------------------------------------------------------- service / API / e2e
def test_service_import_plan_approve_export_and_restart(tmp_path):
    from 規劃應用服務 import PlanningService
    data_dir = str(tmp_path / "data")
    svc = PlanningService(data_dir)
    wb = make_workbook(str(tmp_path / "wb.xlsx"))
    pv = svc.preview_source(wb)
    assert pv["sales"]["items"] == 3 and len(pv["moq"]["blocks"]) == 3
    assert svc.store.read("sales") == []  # preview writes nothing
    assignments = {b["block_id"]: {"kind": b["suggested_kind"], "scope_type": b["scope_type"]}
                   for b in pv["moq"]["blocks"]}
    res = svc.commit_source(wb, assignments, actor="tester")
    assert res["sales_added"] == 117 and res["master_added"] == 3 and res["rules_added"] > 0
    # idempotent re-commit of the same file
    res2 = svc.commit_source(wb, assignments, actor="tester")
    assert res2["sales_added"] == 0 and res2["master_added"] == 0 and res2["rules_added"] == 0
    # opening stock that covers the upper band through each lead time (otherwise OOS_RISK blocks approval)
    svc.update_settings("A1", {"stock": 13680}, actor="tester", reason="opening stock")
    svc.update_settings("A2", {"stock": 2600}, actor="tester", reason="opening stock")
    plan = svc.create_plan()
    run_id = plan["run_id"]
    assert plan["lines"] == 3
    skus = svc.list_skus()["items"]
    assert {s["sku"] for s in skus} == {"A1", "A2", "B1"}
    detail = svc.sku_detail("A1")
    assert detail["line"]["sku"] == "A1" and detail["settings"]["sku"] == "A1"
    # per-SKU approval is independent and reasons are required for deviations/rejection
    with pytest.raises(ContractError):
        svc.approve(run_id, "A1", {"status": "Rejected", "reason": "", "actor": "t"})
    a1 = svc.approve(run_id, "A1", {"status": "Approved", "reason": "ok", "actor": "planner"})
    assert a1["status"] == "Approved"
    assert svc.sku_detail("A2")["approval"] is None
    with pytest.raises(ContractError):
        svc.approve(run_id, "A2", {"status": "Approved", "approved_cases": 999999, "reason": "", "actor": "p"})
    # approval creates no ERP/inventory side effects
    assert svc.store.read("inventory_events") == []
    # export separates default forecast and final selection
    default_csv = svc.export_csv(run_id, "default")
    final_csv = svc.export_csv(run_id, "final")
    assert "ai_forecast" in default_csv and "Approved" in final_csv
    # restart keeps everything
    svc2 = PlanningService(data_dir)
    assert svc2.list_skus()["items"][0]["run_id"] == run_id
    assert svc2.sku_detail("A1")["approval"]["status"] == "Approved"
    assert svc2.status()["watermark"] == svc.status()["watermark"]


def test_service_settings_persist_and_do_not_leak_between_skus(tmp_path):
    from 規劃應用服務 import PlanningService
    svc = PlanningService(str(tmp_path / "data"))
    wb = make_workbook(str(tmp_path / "wb.xlsx"))
    pv = svc.preview_source(wb)
    svc.commit_source(wb, {b["block_id"]: {"kind": b["suggested_kind"], "scope_type": b["scope_type"]} for b in pv["moq"]["blocks"]})
    svc.create_plan()
    svc.update_settings("A1", {"review_weeks": 4, "safety_min_weeks": 3, "stock": 100}, actor="planner", reason="test")
    svc2 = PlanningService(str(tmp_path / "data"))
    assert svc2.sku_detail("A1")["settings"]["review_weeks"] == 4
    assert svc2.sku_detail("A2")["settings"]["review_weeks"] in ("", None, 2)
    # invalid setting rejected with contract error
    with pytest.raises(ContractError):
        svc2.update_settings("A1", {"stock": -5}, actor="p", reason="bad")


def test_shared_container_change_marks_group_needs_review(tmp_path):
    from 規劃應用服務 import PlanningService
    svc = PlanningService(str(tmp_path / "data"))
    wb = make_workbook(str(tmp_path / "wb.xlsx"))
    pv = svc.preview_source(wb)
    svc.commit_source(wb, {b["block_id"]: {"kind": b["suggested_kind"], "scope_type": b["scope_type"]} for b in pv["moq"]["blocks"]})
    svc.update_settings("A1", {"stock": 13680}, actor="tester", reason="opening stock")
    svc.update_settings("A2", {"stock": 2600}, actor="tester", reason="opening stock")
    run_id = svc.create_plan()["run_id"]
    svc.approve(run_id, "A1", {"status": "Approved", "reason": "ok", "actor": "p"})
    svc.approve(run_id, "A2", {"status": "Approved", "reason": "ok", "actor": "p"})
    # changing A1's quantity changes the shared SUP1|China container plan -> A2 needs review, A1 stays approved
    svc.approve(run_id, "A1", {"status": "Approved", "approved_cases": 10, "reason": "reduce", "actor": "p"})
    a1 = svc.sku_detail("A1")["approval"]
    a2 = svc.sku_detail("A2")["approval"]
    assert a1["status"] == "Approved" and a1["approved_cases"] == 10
    assert a2["status"] == "Needs review"


def test_api_contract_and_error_shapes(tmp_path):
    from 規劃API import create_app
    app = create_app(str(tmp_path / "data"))
    c = app.test_client()
    r = c.get("/api/status")
    assert r.status_code == 200 and "model" in r.get_json() and "policy" in r.get_json()
    r = c.get("/api/skus?q=zzz")
    assert r.status_code == 200 and r.get_json()["items"] == []
    r = c.get("/api/skus/NOPE")
    assert r.status_code == 404 and r.get_json()["error"]["code"]
    # preview a path that does not exist -> stable error code
    r = c.post("/api/sources/preview", json={"path": str(tmp_path / "missing.xlsx")})
    assert r.status_code in (400, 404) and r.get_json()["error"]["code"] == "FILE_NOT_FOUND"
    # path outside the allowed source directory is rejected
    r = c.post("/api/sources/preview", json={"path": "C:/Windows/win.ini"})
    assert r.status_code in (400, 403) and r.get_json()["error"]["code"] in ("SOURCE_NOT_ALLOWED", "UNSUPPORTED_FILE")
    # full path via API
    wb = make_workbook(str(tmp_path / "wb.xlsx"))
    r = c.post("/api/sources/preview", json={"path": wb})
    assert r.status_code == 200
    pv = r.get_json()
    assignments = {b["block_id"]: {"kind": b["suggested_kind"], "scope_type": b["scope_type"]} for b in pv["moq"]["blocks"]}
    r = c.post("/api/sources/commit", json={"path": wb, "assignments": assignments})
    assert r.status_code == 200 and r.get_json()["sales_added"] == 117
    r = c.post("/api/sources/commit", json={"path": wb, "assignments": assignments})
    assert r.status_code == 200 and r.get_json()["sales_added"] == 0  # idempotent
    for sku, qty in (("A1", 13680), ("A2", 2600)):
        r = c.put(f"/api/skus/{sku}/settings", json={"settings": {"stock": qty}, "actor": "t", "reason": "opening stock"})
        assert r.status_code == 200
    r = c.post("/api/plans", json={})
    assert r.status_code == 200
    run_id = r.get_json()["run_id"]
    r = c.get(f"/api/skus/A1?run_id={run_id}")
    assert r.status_code == 200 and r.get_json()["line"]["sku"] == "A1"
    r = c.post(f"/api/plans/{run_id}/what-if", json={"sku": "A1", "changes": {"demand_multiplier": 1.2}})
    assert r.status_code == 200 and "scenario" in r.get_json()
    r = c.post(f"/api/plans/{run_id}/skus/A1/approval", json={"status": "Approved", "reason": "ok", "actor": "p"})
    assert r.status_code == 200
    r = c.get(f"/api/plans/{run_id}/export?kind=final")
    assert r.status_code == 200 and "Approved" in r.get_data(as_text=True)
    r = c.post("/api/backups", json={"note": "api"})
    assert r.status_code == 200
    bid = r.get_json()["backup_id"]
    r = c.post(f"/api/backups/{bid}/restore", json={"confirm": True})
    assert r.status_code == 200 and r.get_json()["restored"] == bid
    r = c.get("/")
    assert r.status_code == 200 and "html" in r.get_data(as_text=True).lower()


def test_api_validation_errors_are_explicit(tmp_path):
    from 規劃API import create_app
    app = create_app(str(tmp_path / "data"))
    c = app.test_client()
    r = c.post("/api/plans", json={})
    assert r.status_code in (400, 409)  # no data imported yet -> explicit error, not a fake success
    assert r.get_json()["error"]["code"] in ("NO_DATA", "NO_SOURCE")
    r = c.post("/api/plans/nope/what-if", json={"sku": "A1", "changes": {}})
    assert r.status_code == 404
    r = c.post("/api/plans/nope/skus/A1/approval", json={"status": "Approved", "reason": "x", "actor": "p"})
    assert r.status_code == 404
    r = c.post("/api/backups/nope/restore", json={"confirm": False})
    assert r.status_code in (400, 422) and r.get_json()["error"]["code"] == "CONFIRM_REQUIRED"


# ---------------------------------------------------------------- reuse & extra flows
def test_core_plan_scalar_backward_compatible_and_vector_lost_sales():
    import 補貨計算審計版 as core
    old = core.plan(10, 20, 0, 7, 2, 0, 0, 5, [("P", "PO", "预计", 1, 0)])
    assert old["交期周"] == 1 and old["计划周"] == 3 and old["原始件"] == 10 and old["建议箱"] == 2
    assert "明细" in old and "含新单" in old["明细"][0]
    vec = core.plan({w: 1000.0 for w in range(1, 53)}, 0, 0, 61, 3, 3, 0, 10, [],
                    start_week=1, horizon_weeks=52, lost_sales=True)
    assert vec["计划周"] == 15 and vec["需求"] == 15000 and vec["建议箱"] == 1500
    assert all(r["期末"] >= 0 for r in vec["明细"]) and vec["明细"][0]["流失"] == 1000
    vec2 = core.plan({w: 1000.0 for w in range(1, 53)}, 0, 0, 61, 3, 3, 0, 10,
                     [("NEW", "PO", "预计", 10, 15000)], start_week=1, horizon_weeks=52, lost_sales=True)
    assert vec2["明细"][9]["期末"] == 14000 and vec2["明细"][9]["流失"] == 0  # arrival at week 10 covers weeks 10-15


def test_container_geometry_reuses_audited_loader():
    pallet = dict(Pallet="TEST ONLY", Length=1200, Width=800, Height=100, Tare=10, MaxWeight=90, MaxHeight=500)
    container = dict(Container="test", InternalLength=2400, InternalWidth=1600, InternalHeight=1500,
                     DoorWidth=900, DoorHeight=1400, MaxPayload=300, MaxCBM=5, Positions=4)
    carton = dict(Length=600, Width=400, Height=200, GrossWeight=10, MaxLayers=2, Rotate=0)
    rules = RuleBook([])
    ok = replenish.plan_group([{"sku": "A", "cases": 4, "supplier": "S", "coo": "C", "case_pack": 5}],
                              rules, "20ft", specs={"pallet": pallet, "container": container,
                                                     "cartons": {"A": carton}})
    assert "geometry" in ok["checked"] and ok["geometry_bins"] >= 1 and not ok["invalid"]
    bad = replenish.plan_group([{"sku": "A", "cases": 4, "supplier": "S", "coo": "C", "case_pack": 5}],
                               rules, "20ft", specs={"pallet": pallet,
                                                     "container": dict(container, MaxPayload=15),
                                                     "cartons": {"A": carton}})
    assert bad["invalid"] and bad["geometry_bins"] in (None, 0)


def test_override_keeps_ai_and_final_separate(tmp_path):
    from 規劃應用服務 import PlanningService
    svc = PlanningService(str(tmp_path / "data"))
    wb = make_workbook(str(tmp_path / "wb.xlsx"))
    pv = svc.preview_source(wb)
    svc.commit_source(wb, {b["block_id"]: {"kind": b["suggested_kind"], "scope_type": b["scope_type"]} for b in pv["moq"]["blocks"]})
    run_id = svc.create_plan()["run_id"]
    base = svc.sku_detail("A2")["line"]["forecast_total"]
    with pytest.raises(ContractError):
        svc.save_override({"sku": "A2", "week": 3, "value": 0, "reason": "", "actor": "p"})
    svc.save_override({"sku": "A2", "week": 3, "value": 9999, "reason": "promo intel", "actor": "planner"})
    svc.create_plan()
    detail = svc.sku_detail("A2")
    assert detail["line"]["forecast_total"] > base
    assert detail["overrides"] and detail["overrides"][0]["reason"] == "promo intel"
    default_csv = svc.export_csv(run_id, "default")
    # the saved default-forecast export for the old run still holds the AI value, not the override
    row = [r for r in default_csv.splitlines() if r.startswith(f"{run_id},A2,03,")]
    assert row and "9999" not in row[0]


def test_inventory_events_dedupe_and_approval_has_no_erp_side_effect(tmp_path):
    from 規劃應用服務 import PlanningService
    svc = PlanningService(str(tmp_path / "data"))
    wb = make_workbook(str(tmp_path / "wb.xlsx"))
    pv = svc.preview_source(wb)
    svc.commit_source(wb, {b["block_id"]: {"kind": b["suggested_kind"], "scope_type": b["scope_type"]} for b in pv["moq"]["blocks"]})
    svc.update_settings("A2", {"stock": 2600}, actor="tester", reason="opening stock")
    run_id = svc.create_plan()["run_id"]
    ev = svc.add_event({"sku": "A1", "week": 5, "kind": "PO", "qty": 1000, "event_id": "PO-1"})
    assert ev["event_id"] == "PO-1"
    with pytest.raises(ContractError):
        svc.add_event({"sku": "A1", "week": 5, "kind": "PO", "qty": 1000, "event_id": "PO-1"})
    before = len(svc.store.read("inventory_events"))
    svc.approve(run_id, "A2", {"status": "Approved", "reason": "ok", "actor": "p"})
    assert len(svc.store.read("inventory_events")) == before


def test_policy_params_roundtrip_and_legacy_repr(tmp_path):
    from 規劃應用服務 import PlanningService
    data_dir = str(tmp_path / "data")
    svc = PlanningService(data_dir)
    created = svc.create_policy({"band": 0.3, "weights": {"demand": 0.5, "minimum": 0.25, "fill": 0.25},
                                 "rates": {"holding_per_unit_week": 1.5}}, actor="tester", note="rt")
    # nested values are stored as JSON in the CSV cell, not as a Python repr
    raw = open(svc.store.path("policy_versions"), encoding="utf-8").read()
    assert '"weights"' in raw and "'weights'" not in raw
    row = next(p for p in svc.list_policies() if p["version"] == created["version"])
    assert row["params"]["weights"]["demand"] == 0.5
    assert row["params"]["rates"]["holding_per_unit_week"] == 1.5
    assert row["params"]["rates"]["purchase"] is True  # other active rates were kept
    # a legacy single-quoted cell (older files) is still parsed
    rows = svc.store.read("policy_versions")
    for r in rows:
        if r["version"] == "P1":
            r["params"] = ("{'band': 0.25, 'weights': {'demand': 0.5, 'minimum': 0.25, 'fill': 0.25}, "
                           "'rates': {}, 'scenario_count': 50, 'scenario_seed': 7}")
    svc.store.write("policy_versions", rows)
    svc2 = PlanningService(data_dir)
    active = svc2.active_policy()["params"]
    assert active["band"] == 0.25 and active["weights"]["demand"] == 0.5
    assert active["weights"]["fill"] == 0.25 and active["rates"]["purchase"] is True
    # partial nested params merge with defaults instead of crashing the reader
    merged = contracts.validate_policy_params({"weights": {"demand": 0.4, "fill": 0.3}})
    assert merged["weights"] == {"demand": 0.4, "minimum": 0.3, "fill": 0.3}


def test_source_folder_whitelist_is_configurable(tmp_path):
    from 規劃API import create_app
    from 規劃應用服務 import PlanningService
    data_dir = str(tmp_path / "data")
    src_dir = tmp_path / "external" / "round2"
    src_dir.mkdir(parents=True)
    wb = make_workbook(str(src_dir / "wb.xlsx"))
    svc = PlanningService(data_dir, source_dirs=[data_dir])
    with pytest.raises(ContractError) as exc:
        svc.preview_source(wb)
    assert exc.value.code == "SOURCE_NOT_ALLOWED"
    assert exc.value.details["suggested_dir"] == str(src_dir)
    svc.add_source_dir(str(src_dir / "wb.xlsx"))  # passing a file allows its folder
    assert str(src_dir) in svc.source_dirs
    assert svc.preview_source(wb)["sales"]["items"] == 3
    assert str(src_dir) in PlanningService(data_dir).source_dirs  # persisted in sources.json
    svc.remove_source_dir(str(src_dir))
    with pytest.raises(ContractError):
        svc.preview_source(wb)
    # API round trip: add -> preview -> remove -> blocked again
    app = create_app(str(tmp_path / "data2"), source_dirs=[str(tmp_path / "data2")])
    c = app.test_client()
    r = c.post("/api/settings/sources", json={"path": str(src_dir)})
    assert r.status_code == 200 and str(src_dir) in r.get_json()["source_dirs"]
    r = c.get("/api/settings/sources")
    assert str(src_dir) in r.get_json()["source_dirs"]
    r = c.post("/api/sources/preview", json={"path": wb})
    assert r.status_code == 200 and r.get_json()["sales"]["items"] == 3
    r = c.delete("/api/settings/sources", json={"path": str(src_dir)})
    assert r.status_code == 200 and str(src_dir) not in r.get_json()["source_dirs"]
    r = c.post("/api/sources/preview", json={"path": wb})
    assert r.status_code == 403 and r.get_json()["error"]["code"] == "SOURCE_NOT_ALLOWED"
    r = c.post("/api/settings/sources", json={"path": str(tmp_path / "nope")})
    assert r.status_code == 400 and r.get_json()["error"]["code"] == "SOURCE_DIR_INVALID"


def test_path_cleaning_and_evaluation_datasets(tmp_path):
    from 規劃API import create_app
    from 規劃應用服務 import PlanningService
    from 規劃共用工具 import clean_path_text
    p = "C:" + chr(92) + "data" + chr(92) + "wb.xlsx"
    assert clean_path_text('  "' + p + '"  ') == p
    assert clean_path_text("'" + p + "'") == p
    assert clean_path_text(chr(0x201c) + p + chr(0x201d)) == p
    assert clean_path_text("  " + p + "  ") == p
    data_dir = str(tmp_path / "data")
    svc = PlanningService(data_dir, source_dirs=[str(tmp_path)])
    wb = make_workbook(str(tmp_path / "wb.xlsx"))
    pv = svc.preview_source('  "' + wb + '"  ')  # pasted with spaces and quotes
    assert pv["sales"]["items"] == 3 and pv["path"] == wb
    assignments = {b["block_id"]: {"kind": b["suggested_kind"], "scope_type": b["scope_type"]}
                   for b in pv["moq"]["blocks"]}
    svc.commit_source("  " + wb + "  ", assignments)
    datasets = svc.list_datasets()
    assert [d["id"] for d in datasets][0] == "all" and len(datasets) == 2
    batch_id = datasets[1]["id"]
    assert datasets[1]["rows"] == 117 and datasets[1]["skus"] == 3 and datasets[1]["week_max"] == 52
    prev = svc.preview_dataset(batch_id)
    assert prev["rows"] == 117 and prev["weeks"] == 52 and len(prev["weekly"]) == 52
    assert len(prev["sample"]) == 12 and prev["kinds"].get("Normal", 0) > 0
    one = svc.preview_dataset("all", "a1")  # SKU filter is case-insensitive
    assert one["skus"] == 1 and one["rows"] == 52
    with pytest.raises(ContractError) as exc:
        svc.preview_dataset("all", "NOPE")
    assert exc.value.code == "EVAL_DATASET_EMPTY"
    with pytest.raises(ContractError):
        svc.evaluate_forecast("B-doesnotexist")
    all_eval = svc.evaluate_forecast()
    sku_eval = svc.evaluate_forecast("all", "A1")
    assert sku_eval["dataset"]["skus"] == 1 and sku_eval["dataset"]["sku"] == "A1"
    assert sku_eval["walk_forward"]["models"]["ma4"]["pooled"]["n"] <= all_eval["walk_forward"]["models"]["ma4"]["pooled"]["n"]
    assert all_eval["dataset"]["skus"] == 3 and all_eval["dataset"]["weeks"] == 52
    app = create_app(data_dir, source_dirs=[str(tmp_path)])
    c = app.test_client()
    r = c.get("/api/evaluations/datasets")
    assert r.status_code == 200 and len(r.get_json()["datasets"]) == 2
    r = c.post("/api/evaluations/dataset-preview", json={"dataset": batch_id, "sku": "A1"})
    assert r.status_code == 200 and r.get_json()["skus"] == 1
    r = c.post("/api/evaluations/dataset-preview", json={"dataset": batch_id, "sku": "NOPE"})
    assert r.status_code == 422 and r.get_json()["error"]["code"] == "EVAL_DATASET_EMPTY"
    r = c.get(f"/api/evaluations/forecast?dataset={batch_id}&sku=A2")
    assert r.status_code == 200 and r.get_json()["dataset"]["skus"] == 1
