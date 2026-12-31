"""Source discovery and import: header aliases, stacked tables, MOQ sub-tables.

`discover(path)` reads a CSV or XLSX without writing anything. `extract_rules`
turns confirmed MOQ blocks into typed rule records. Nothing is guessed from
remarks or unclassified blocks.
"""

from __future__ import annotations

import os
import re

from 規劃資料契約 import RuleRecord, validate_rule, ContractError
from 規劃共用工具 import parse_number, parse_week, sha256_file, split_number_unit
from 規劃共用工具 import read_workbook


def norm(text) -> str:
    return re.sub(r"[^a-z0-9]", "", str(text or "").lower())


SALES_ALIASES = {
    "sku": {"item", "itemcode", "sku", "skuid", "itemno", "itemnumber", "productcode"},
    "week": {"week", "wk", "weekno", "weeknumber"},
    "kind": {"forecasttype", "type", "forecastcategory"},
    "forecast_qty": {"forecastqtyunit", "forecastqty", "forecastunits", "forecast", "pnsforecast"},
    "sales_qty": {"salesqtyunit", "salesqty", "salesunits", "sales", "actualsales"},
    "asp": {"asp", "actualsellingprice", "sellingprice"},
    "pog": {"noofpogstores", "pogstores", "pog", "noofpogstore", "numberofpogstores"},
}
MASTER_ALIASES = {
    "sku": {"itemcode", "item", "sku", "skuid"},
    "bu": {"bu", "bucode"},
    "bu_name": {"buname"},
    "dept": {"dept", "deptcode"},
    "dept_name": {"deptname"},
    "cls": {"class", "classcode"},
    "brand": {"brand", "brandcode"},
    "split": {"split"},
    "inner": {"inner"},
    "supplier": {"supplier", "suppliercode", "vendor", "vendorname"},
    "lead_days": {"leadtimedays", "leadtime", "leaddays", "leadtimeindays"},
    "coo": {"coo", "countryoforigin", "country"},
}
MOQ_ALIASES = {
    "no": {"no", "#", "seq", "sn"},
    "supplier": {"supplier", "suppliercode"},
    "item": {"item", "itemcode", "sku"},
    "brand": {"brand"},
    "split": {"split"},
    "inner": {"inner"},
    "case": {"case", "casepack"},
    "coo": {"coo"},
    "remark": {"remark", "remarks"},
    "max_cases_container": {"maxcasesper20ftcontainers", "maxcasesper20ftcontainer", "maxcasesper20ft",
                            "maxcasesper40ftcontainers", "maxcasesper40ft"},
    "cases_per_pallet": {"casepallet", "casespallet", "casesperpallet", "casepperpallet", "casesperpallet"},
    "cases_per_layer": {"caselayer", "caseslayer", "casesperlayer"},
    "unit": {"unit"},
    "container_20ft": {"20ftcontainer", "20ft"},
    "container_40ft": {"40ftcontainer", "40ft"},
    "moq": {"moq"},
    "mov": {"mov"},
    "wac": {"wacinner", "wac", "wacperinner"},
    "weight_per_case": {"weightbycaseskg", "weightbycases", "weightpercasekg", "weightpercase"},
    "cbm_per_case": {"cbmpercase"},
    "max_weight_20ft": {"20ft"},  # resolved by block kind
    "max_weight_40ft": {"40ft"},
}
LOOKUP_ALIASES = {
    "bu": {"bu", "bucode"},
    "dept": {"dept", "deptcode"},
    "class": {"class", "classcode"},
}


def _match(row, aliases):
    """Map canonical field -> column index for the best matching alias."""
    found = {}
    for idx, cell in enumerate(row):
        key = norm(cell)
        if not key:
            continue
        for canonical, names in aliases.items():
            if key in names and canonical not in found:
                found[canonical] = idx
    return found


_HEADER_TOKENS = set()
for _aliases in (SALES_ALIASES, MASTER_ALIASES, MOQ_ALIASES, LOOKUP_ALIASES):
    for _names in _aliases.values():
        _HEADER_TOKENS |= {n for n in _names if n}


def classify_header(row) -> tuple[str, dict] | None:
    cells = [norm(c) for c in row]
    if sum(1 for c in cells if c) < 2:
        return None
    if sum(1 for c in cells if c in _HEADER_TOKENS) < 2:
        return None
    sales = _match(row, SALES_ALIASES)
    if {"sku", "week"} <= set(sales) and ({"forecast_qty", "sales_qty"} & set(sales)):
        return "sales", sales
    moq = _match(row, MOQ_ALIASES)
    if {"supplier", "item", "brand", "split", "inner"} <= set(moq) and (
        {"case", "max_cases_container", "cases_per_pallet", "cases_per_layer", "cbm_per_case",
         "weight_per_case", "moq", "container_20ft"} & set(moq)
    ):
        return "moq", moq
    master = _match(row, MASTER_ALIASES)
    if {"sku", "supplier"} <= set(master) and ({"lead_days", "coo"} & set(master)):
        return "master", master
    lookup = _match(row, LOOKUP_ALIASES)
    if {"bu", "dept", "class"} <= set(lookup) and "supplier" not in cells:
        return "lookup", lookup
    return None


def _cell(row, mapping, field):
    idx = mapping.get(field)
    if idx is None or idx >= len(row):
        return None
    v = row[idx]
    if v is None:
        return None
    s = str(v).strip()
    return s if s != "" else None


def _nonempty(row):
    return sum(1 for c in row if c is not None and str(c).strip() != "")


def _looks_like_title(row):
    vals = [str(c).strip() for c in row if c is not None and str(c).strip() != ""]
    return len(vals) == 1 and len(vals[0]) > 3 and not re.match(r"^[\d.,$-]+$", vals[0])


def suggest_kind(headers: list[str]) -> str:
    keys = {norm(h) for h in headers}
    if any("maxcasesper" in k for k in keys):
        return "max_cases_per_container"
    if any(k.startswith("cbmpercase") for k in keys):
        return "cbm_limit"
    if any(k.startswith("weightbycases") or k.startswith("weightpercase") for k in keys):
        return "weight_limit"
    if any("caselayer" in k or "casesperlayer" in k for k in keys) or "mov" in keys or "moq" in keys:
        return "brand_mix_moq"
    if any(k.startswith("20ft") or k.startswith("40ft") for k in keys) and any(
            "casepallet" in k or "casespallet" in k or "casepperpallet" in k for k in keys):
        return "pallet_container"
    if any("casepallet" in k or "casespallet" in k or "casepperpallet" in k for k in keys):
        return "pallet_layer"
    return "unclassified"


def suggest_scope(kind: str, headers: list[str]) -> str:
    keys = {norm(h) for h in headers}
    if kind == "max_cases_per_container":
        return "supplier_coo" if "coo" in keys else "supplier"
    if kind == "brand_mix_moq":
        return "brand"
    return "supplier"


def _clean_coo(text: str | None) -> str:
    if not text:
        return ""
    return text.split("__")[0].strip()


def discover(path: str) -> dict:
    """Parse a CSV/XLSX into normalized sales/master rows and MOQ blocks."""
    path = os.path.abspath(path)
    if not os.path.exists(path):
        raise ContractError("FILE_NOT_FOUND", f"source not found: {path}", "path")
    digest = sha256_file(path)
    sheets = read_workbook(path)
    issues: list[dict] = []
    sales: list[dict] = []
    master: list[dict] = []
    blocks: list[dict] = []
    sheet_summary = []
    block_counter = 0

    for sheet_idx, (sheet_name, rows) in enumerate(sheets):
        headers = []  # (row_index, type, mapping)
        for i, row in enumerate(rows):
            found = classify_header(row)
            if found:
                headers.append((i, found[0], found[1]))
        sheet_summary.append({"name": sheet_name, "rows": len(rows), "tables": [h[1] for h in headers]})
        for h_idx, (row_index, htype, mapping) in enumerate(headers):
            end = headers[h_idx + 1][0] if h_idx + 1 < len(headers) else len(rows)
            header_row = rows[row_index]
            if htype == "sales":
                for r in range(row_index + 1, end):
                    row = rows[r]
                    if _nonempty(row) == 0:
                        continue
                    if _looks_like_title(row):
                        break
                    sku = _cell(row, mapping, "sku")
                    if not sku:
                        if _nonempty(row) >= 2:
                            issues.append({"sheet": sheet_name, "row": r + 1, "code": "MISSING_SKU",
                                           "message": "sales row without Item", "value": ""})
                        continue
                    week_raw = _cell(row, mapping, "week")
                    week = parse_week(week_raw)
                    if week is None:
                        issues.append({"sheet": sheet_name, "row": r + 1, "code": "INVALID_WEEK",
                                       "message": f"week {week_raw!r} outside 01-52", "value": str(week_raw)})
                        continue
                    kind = _cell(row, mapping, "kind") or "Normal"
                    if kind not in ("Normal", "Promotion"):
                        issues.append({"sheet": sheet_name, "row": r + 1, "code": "UNKNOWN_FORECAST_TYPE",
                                       "message": f"unknown Forecast Type {kind!r}", "value": kind})
                        continue
                    fc = parse_number(_cell(row, mapping, "forecast_qty"))
                    sl = parse_number(_cell(row, mapping, "sales_qty"))
                    if sl is not None and sl < 0:
                        issues.append({"sheet": sheet_name, "row": r + 1, "code": "NEGATIVE_SALES",
                                       "message": f"negative sales {sl} for {sku} week {week}; treated as missing",
                                       "value": str(sl)})
                        sl = None
                    asp_raw = _cell(row, mapping, "asp")
                    asp = parse_number(asp_raw)
                    if asp is None and asp_raw not in (None, ""):
                        issues.append({"sheet": sheet_name, "row": r + 1, "code": "INVALID_ASP",
                                       "message": f"ASP {asp_raw!r} is not numeric; treated as missing",
                                       "value": str(asp_raw)})
                    if asp is not None and asp < 0:
                        issues.append({"sheet": sheet_name, "row": r + 1, "code": "NEGATIVE_ASP",
                                       "message": f"negative ASP {asp} for {sku} week {week}", "value": str(asp)})
                        asp = None
                    pog = parse_number(_cell(row, mapping, "pog"))
                    sales.append({
                        "sheet": sheet_name, "sku": sku, "week": week, "kind": kind,
                        "forecast_qty": "" if fc is None else fc,
                        "sales_qty": "" if sl is None else sl,
                        "asp": "" if asp is None else asp,
                        "pog": "" if pog is None else pog,
                    })
            elif htype == "master":
                for r in range(row_index + 1, end):
                    row = rows[r]
                    if _nonempty(row) == 0:
                        continue
                    if _looks_like_title(row):
                        break
                    sku = _cell(row, mapping, "sku")
                    if not sku:
                        continue
                    split = parse_number(_cell(row, mapping, "split"))
                    inner = parse_number(_cell(row, mapping, "inner"))
                    lead = parse_number(_cell(row, mapping, "lead_days"))
                    supplier = _cell(row, mapping, "supplier") or ""
                    if not supplier:
                        issues.append({"sheet": sheet_name, "row": r + 1, "code": "MISSING_SUPPLIER",
                                       "message": f"master row {sku} without Supplier", "value": sku})
                    if lead is None:
                        issues.append({"sheet": sheet_name, "row": r + 1, "code": "MISSING_LEAD_TIME",
                                       "message": f"master row {sku} without Leadtime (Days)", "value": sku})
                    case_pack = ""
                    if split is not None and inner is not None and split > 0 and inner > 0:
                        case_pack = split * inner
                    else:
                        issues.append({"sheet": sheet_name, "row": r + 1, "code": "INVALID_PACK",
                                       "message": f"master row {sku} has invalid Split/Inner", "value": sku})
                    master.append({
                        "sheet": sheet_name,
                        "sku": sku,
                        "bu": _cell(row, mapping, "bu") or "",
                        "bu_name": _cell(row, mapping, "bu_name") or "",
                        "dept": _cell(row, mapping, "dept") or "",
                        "dept_name": _cell(row, mapping, "dept_name") or "",
                        "cls": _cell(row, mapping, "cls") or "",
                        "brand": _cell(row, mapping, "brand") or "",
                        "split": "" if split is None else split,
                        "inner": "" if inner is None else inner,
                        "case_pack": "" if case_pack == "" else case_pack,
                        "supplier": supplier,
                        "lead_days": "" if lead is None else lead,
                        "coo": _cell(row, mapping, "coo") or "",
                    })
            elif htype == "moq":
                block_counter += 1
                header_cells = [str(c).strip() for c in header_row if c is not None and str(c).strip() != ""]
                block_rows = []
                notes = []
                for r in range(row_index + 1, end):
                    row = rows[r]
                    if _nonempty(row) == 0:
                        continue
                    item = _cell(row, mapping, "item")
                    supplier = _cell(row, mapping, "supplier")
                    if item and supplier:
                        rec = {"row": r + 1, "_raw": [None if c is None else str(c).strip() for c in row]}
                        for field in MOQ_ALIASES:
                            rec[field] = _cell(row, mapping, field)
                        block_rows.append(rec)
                    else:
                        text = " | ".join(str(c).strip() for c in row if c is not None and str(c).strip())
                        if text:
                            notes.append({"row": r + 1, "text": text})
                if not block_rows:
                    continue
                for rec in block_rows:
                    remark = rec.get("remark")
                    if remark:
                        notes.append({"row": rec["row"], "text": str(remark)})
                headers_norm = [norm(h) for h in header_cells]
                suggested = suggest_kind(header_cells)
                scope = suggest_scope(suggested, header_cells)
                block_id = f"B{sheet_idx + 1}-{row_index + 1}"
                blocks.append({
                    "block_id": block_id,
                    "sheet": sheet_name,
                    "section": chr(64 + block_counter) if block_counter <= 26 else f"S{block_counter}",
                    "header_row": row_index + 1,
                    "start_row": block_rows[0]["row"],
                    "end_row": block_rows[-1]["row"],
                    "rows": len(block_rows),
                    "supplier": block_rows[0].get("supplier") or "",
                    "headers": header_cells,
                    "headers_norm": headers_norm,
                    "suggested_kind": suggested,
                    "assigned_kind": "",
                    "scope_type": scope,
                    "status": "unclassified",
                    "notes": notes,
                    "data": block_rows,
                    "mapping": {k: v for k, v in mapping.items()},
                })
    # duplicate keys
    seen = set()
    for row in sales:
        key = (row["sku"], row["week"])
        if key in seen:
            issues.append({"sheet": "", "row": 0, "code": "DUPLICATE_SKU_WEEK",
                           "message": f"duplicate sales row for {key[0]} week {key[1]}", "value": f"{key[0]}/{key[1]}"})
        seen.add(key)
    seen_m = set()
    for row in master:
        if row["sku"] in seen_m:
            issues.append({"sheet": "", "row": 0, "code": "DUPLICATE_SKU",
                           "message": f"duplicate master row for {row['sku']}", "value": row["sku"]})
        seen_m.add(row["sku"])
    return {"path": path, "sha256": digest, "sheets": sheet_summary, "sales": sales, "master": master,
            "blocks": blocks, "issues": issues}


def preview(path: str) -> dict:
    return summarise(discover(path))


def summarise(d: dict) -> dict:
    sales = d["sales"]
    weeks = sorted({r["week"] for r in sales})
    items = {r["sku"] for r in sales}
    kinds = {}
    for r in sales:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
    zero_sales = sum(1 for r in sales if r["sales_qty"] == "" or r["sales_qty"] == 0)
    short = 0
    counts = {}
    for r in sales:
        counts[r["sku"]] = counts.get(r["sku"], 0) + 1
    if weeks:
        short = sum(1 for v in counts.values() if v < len(weeks))
    master_skus = {r["sku"] for r in d["master"]}
    blocks_public = []
    for b in d["blocks"]:
        blocks_public.append({
            "block_id": b["block_id"], "sheet": b["sheet"], "section": b["section"],
            "header_row": b["header_row"], "start_row": b["start_row"], "end_row": b["end_row"],
            "rows": b["rows"], "supplier": b["supplier"], "headers": b["headers"],
            "suggested_kind": b["suggested_kind"], "scope_type": b["scope_type"],
            "status": b["status"],
            "sample": [{k: v for k, v in row.items() if k not in ("_raw",)} for row in b["data"][:3]],
            "notes": b["notes"][:3],
        })
    return {
        "path": d["path"], "sha256": d["sha256"], "sheets": d["sheets"],
        "sales": {"rows": len(sales), "items": len(items), "weeks": len(weeks),
                  "week_min": weeks[0] if weeks else None, "week_max": weeks[-1] if weeks else None,
                  "kinds": kinds, "zero_sales_rows": zero_sales, "short_history_items": short},
        "master": {"rows": len(d["master"]), "suppliers": len({r["supplier"] for r in d["master"]}),
                   "missing_from_master": len(items - master_skus)},
        "moq": {"blocks": blocks_public, "items": len({row["item"] for b in d["blocks"] for row in b["data"]}),
                "not_in_master": len({row["item"] for b in d["blocks"] for row in b["data"]} - master_skus)},
        "issues": d["issues"][:200],
        "issue_count": len(d["issues"]),
    }


# ---------------------------------------------------------------- rule extraction
def _num(text):
    return parse_number(text)


def _rule(block, row_no, rule_type, scope, value, unit, **kw) -> RuleRecord:
    supplier = kw.pop("supplier", block["supplier"] or "")
    batch_id = kw.pop("batch_id", "")
    prefix = f"{batch_id}-" if batch_id else ""
    return RuleRecord(
        rule_id=f"R-{prefix}{block['block_id']}-{row_no}-{rule_type}-{scope}",
        rule_type=rule_type, scope_type=scope, value=float(value), unit=unit,
        supplier=supplier, coo=kw.pop("coo", ""), brand=kw.pop("brand", ""), sku=kw.pop("sku", ""),
        container=kw.pop("container", ""), mix_rule=kw.pop("mix_rule", ""),
        source_file=kw.pop("source_file", ""), source_sheet=block["sheet"],
        source_section=block["section"], source_row=row_no, status=kw.pop("status", "confirmed"),
        confirmed_by=kw.pop("confirmed_by", ""), note=kw.pop("note", ""), batch_id=batch_id,
    )


def extract_rules(block: dict, kind: str, scope: str, master: dict, batch_id: str,
                  confirmed_by: str = "", source_file: str = ""):
    """Turn one classified MOQ block into typed rules. Returns (rules, issues)."""
    rules: list[RuleRecord] = []
    issues: list[dict] = []
    if not kind or kind == "unclassified":
        return rules, issues
    headers_norm = block.get("headers_norm") or [norm(h) for h in block.get("headers", [])]
    supplier = block.get("supplier", "")
    sheet = block["sheet"]

    def add(row_no, rule_type, scope_type, value, unit, **kw):
        r = _rule(block, row_no, rule_type, scope_type, value, unit, source_file=source_file,
                  batch_id=batch_id, **kw)
        try:
            validate_rule(r)
        except ContractError as exc:
            issues.append({"sheet": sheet, "row": row_no, "code": exc.code, "message": exc.message,
                           "value": str(value)})
            return
        rules.append(r)

    for row in block["data"]:
        row_no = row["row"]
        sku = row.get("item") or ""
        brand = row.get("brand") or ""
        coo = _clean_coo(row.get("coo"))
        coo_mismatch = False
        if kind == "max_cases_per_container":
            m = master.get(sku)
            if m and coo and m.get("coo") and norm(m["coo"]) != norm(coo):
                coo_mismatch = True
                issues.append({"sheet": sheet, "row": row_no, "code": "COO_CONFLICT",
                               "message": f"{sku}: MOQ COO {coo!r} differs from Item Master COO {m['coo']!r}",
                               "value": sku})
            val = _num(row.get("max_cases_container"))
            if val is None:
                issues.append({"sheet": sheet, "row": row_no, "code": "RULE_VALUE_MISSING",
                               "message": f"{sku}: max cases per container missing", "value": sku})
                continue
            container = "40ft" if any("40ft" in h for h in headers_norm if "maxcasesper" in h) else "20ft"
            if not any("40ft" in h for h in headers_norm if "maxcasesper" in h) and not any(
                    "20ft" in h for h in headers_norm if "maxcasesper" in h):
                container = "20ft"
            add(row_no, "max_cases_per_container", "sku", val, "cases", sku=sku, coo=coo, brand=brand,
                container=container, status="unconfirmed" if coo_mismatch else "confirmed",
                confirmed_by=confirmed_by,
                note="COO conflict: needs human confirmation" if coo_mismatch else "")
        elif kind == "brand_mix_moq":
            layer = _num(row.get("cases_per_layer"))
            if layer is not None:
                add(row_no, "cases_per_layer", "sku", layer, "cases", sku=sku, brand=brand, coo=coo)
            moq = _num(row.get("moq"))
            if moq is not None:
                add(row_no, "moq", "brand", moq, "cases", brand=brand)
            mov = _num(row.get("mov"))
            if mov is not None:
                add(row_no, "mov", "brand", mov, "hkd", brand=brand)
            wac_inner = _num(row.get("wac"))
            inner = _num(row.get("inner"))
            if wac_inner is not None and inner:
                add(row_no, "wac", "sku", wac_inner / inner, "hkd_per_unit", sku=sku,
                    note=f"WAC per inner {wac_inner} / Inner {inner:g}")
        elif kind == "pallet_layer":
            cpp = _num(row.get("cases_per_pallet"))
            if cpp is not None:
                add(row_no, "cases_per_pallet", "sku", cpp, "cases", sku=sku, brand=brand, coo=coo)
            for key, container in (("container_20ft", "20ft"), ("container_40ft", "40ft")):
                val, _unit = split_number_unit(row.get(key))
                if val is not None:
                    add(row_no, "container_pallets", "supplier", val, "pallets", container=container,
                        note=f"unit text: {row.get(key)}")
        elif kind == "pallet_container":
            cpp = _num(row.get("cases_per_pallet"))
            if cpp is not None:
                add(row_no, "cases_per_pallet", "sku", cpp, "cases", sku=sku, brand=brand, coo=coo)
            for key, container in (("container_20ft", "20ft"), ("container_40ft", "40ft")):
                val, _unit = split_number_unit(row.get(key))
                if val is not None:
                    add(row_no, "container_pallets", "supplier", val, "pallets", container=container)
        elif kind == "weight_limit":
            wpc = _num(row.get("weight_per_case"))
            if wpc is not None:
                add(row_no, "weight_per_case", "sku", wpc, "kg", sku=sku, brand=brand, coo=coo)
            for key, container in (("container_20ft", "20ft"), ("container_40ft", "40ft")):
                val, _unit = split_number_unit(row.get(key))
                if val is not None:
                    add(row_no, "max_weight_per_container", "supplier", val, "kg", container=container)
        elif kind == "cbm_limit":
            cbm = _num(row.get("cbm_per_case"))
            if cbm is not None:
                add(row_no, "cbm_per_case", "sku", cbm, "cbm", sku=sku, brand=brand, coo=coo)
            moq = _num(row.get("moq"))
            if moq is not None:
                add(row_no, "moq", "sku", moq, "cases", sku=sku, brand=brand, coo=coo)
            for key, container in (("container_20ft", "20ft"), ("container_40ft", "40ft")):
                val, _unit = split_number_unit(row.get(key))
                if val is not None:
                    add(row_no, "max_cbm_per_container", "supplier", val, "cbm", container=container)
    # supplier- and brand-scoped rules repeat on every row of a block; keep one rule per
    # (type, scope, key, container, value) so a filled-down column never becomes a "conflict"
    seen, unique = set(), []
    for r in rules:
        key = (r.rule_type, r.scope_type, r.supplier, r.coo, r.brand, r.sku, r.container, r.mix_rule, r.value)
        if key in seen:
            continue
        seen.add(key)
        unique.append(r)
    return unique, issues
