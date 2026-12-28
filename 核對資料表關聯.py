"""TEST ONLY relational adapter. Foreign keys and quantity conservation."""

import csv, io
from collections import defaultdict, Counter
from 生成模擬資料 import LABEL, CSV_NAMES
from 企業資料匯入與驗證 import stamp

FK = {
    "SKUMaster": {"Preferred": "SupplierMaster"},
    "PurchaseOrders": {"Supplier": "SupplierMaster", "Batch": "Events"},
    "POLines": {"PO": "PurchaseOrders", "SKU": "SKUMaster"},
    "ShipmentLines": {
        "Shipment": "ShipmentRecords",
        "Line": "POLines",
        "SKU": "SKUMaster",
    },
    "ActualLoading": {"SL": "ShipmentLines", "Container": "ContainerRecords"},
    "HistoricalForecasts": {"Batch": "Events", "SKU": "SKUMaster"},
    "InventoryTransactions": {"SKU": "SKUMaster", "SL": "ShipmentLines"},
}
ORDER = "Events SupplierMaster SKUMaster Pallet ContainerSpec CostRecords PurchaseOrders POLines ShipmentRecords ContainerRecords ShipmentLines ActualLoading InventoryTransactions HistoricalForecasts".split()


def validate(files):
    d = {t: {} for t in ORDER}
    report = dict(files=[], duplicates=[], orphans=[], errors=[], links=[])
    for t in ORDER:
        reader = csv.DictReader(io.StringIO(files[t].decode("utf-8-sig")))
        rows = list(reader)
        missing = Counter(k for r in rows for k, v in r.items() if not v)
        report["files"].append(
            dict(
                file=CSV_NAMES[t] + "_" + t + ".csv",
                sheet="CSV",
                count=len(rows),
                mapping=", ".join(reader.fieldnames),
                missing=dict(missing),
            )
        )
        seen = {}
        for i, raw in enumerate(rows, 2):
            if raw.get("Label") != LABEL:
                raise ValueError("仅限 TEST ONLY")
            id = raw["ID"]
            loc = dict(file=t, row=i, ID=id, KnownAt=raw["KnownAt"])
            if id in seen:
                same = raw == seen[id]
                report["duplicates"].append(loc | dict(identical=same))
                if not same:
                    raise ValueError("冲突重复键 " + t + id)
                continue
            seen[id] = raw
            r = raw.copy()
            try:
                for k, v in raw.items():
                    if not v and not (k == "SL" and r["Kind"] != "receipt"):
                        raise ValueError("缺 " + k)
                    if k == "SKU":
                        r[k] = v.strip().upper()
                    elif k in [
                        "KnownAt",
                        "Decision",
                        "EventDate",
                        "Depart",
                        "ETA",
                        "PODate",
                    ]:
                        r[k] = stamp(v, "Asia/Hong_Kong")
                    elif (
                        k
                        in "Pack Length Width Height GrossWeight MaxLayers Rotate LeadDays MOQ MOV ReadyWeek UnitPrice Tare MaxWeight MaxHeight InternalLength InternalWidth InternalHeight DoorWidth DoorHeight MaxPayload MaxCBM Positions Freight Handling Storage Other Holding Shortage Waste Review Safety Window Reserved ShelfWeeks Pallets Forecast Qty".split()
                    ):
                        r[k] = int(v)
                    elif k == "CBM":
                        r[k] = float(v)
                bad = [
                    k
                    for k, parent in FK.get(t, {}).items()
                    if r[k]
                    and r[k] not in d[parent]
                    and not (k == "Batch" and r[k] == "prior" and t == "PurchaseOrders")
                ]
                if bad:
                    report["orphans"].append(loc | dict(fields=",".join(bad)))
                    continue
                if "Unit" in r:
                    sku = r.get("SKU") or d["ShipmentLines"][r["SL"]]["SKU"]
                    if r["Unit"] not in ("CASE", "EA"):
                        raise ValueError("未知单位")
                    r["Units"] = r["Qty"] * (
                        d["SKUMaster"][sku]["Pack"] if r["Unit"] == "CASE" else 1
                    )
                    if r["Units"] <= 0 and r.get("Kind") != "sale":
                        raise ValueError("非法数量")
                if t == "ShipmentLines":
                    line = d["POLines"][r["Line"]]
                    supplier = d["PurchaseOrders"][line["PO"]]["Supplier"]
                    coo = d["SupplierMaster"][supplier]["COO"]
                    if (
                        line["SKU"] != r["SKU"]
                        or coo != d["ShipmentRecords"][r["Shipment"]]["COO"]
                    ):
                        raise ValueError("SKU 或 COO 冲突")
                if (
                    t == "InventoryTransactions"
                    and r["SL"]
                    and d["ShipmentLines"][r["SL"]]["SKU"] != r["SKU"]
                ):
                    raise ValueError("收货商品冲突")
                if t == "ActualLoading":
                    sl = d["ShipmentLines"][r["SL"]]
                    if (
                        d["ContainerRecords"][r["Container"]]["COO"]
                        != d["ShipmentRecords"][sl["Shipment"]]["COO"]
                    ):
                        raise ValueError("混柜产地冲突")
                d[t][id] = r
            except (KeyError, ValueError, TypeError) as exc:
                report["errors"].append(loc | dict(issue=str(exc)))
    for child, parent, fk in [
        ("ShipmentLines", "POLines", "Line"),
        ("InventoryTransactions", "ShipmentLines", "SL"),
        ("ActualLoading", "ShipmentLines", "SL"),
    ]:
        for id, row in d[parent].items():
            q = sum(x["Units"] for x in d[child].values() if x[fk] == id)
            if q > row["Units"]:
                raise ValueError(child + " 超额 " + id)
    for a in d["ActualLoading"].values():
        sl = d["ShipmentLines"][a["SL"]]
        line = d["POLines"][sl["Line"]]
        po = d["PurchaseOrders"][line["PO"]]
        report["links"].append(
            dict(
                PO=po["ID"],
                Line=line["ID"],
                Shipment=sl["Shipment"],
                SL=sl["ID"],
                Container=a["Container"],
                SKU=sl["SKU"],
                Supplier=po["Supplier"],
                COO=d["SupplierMaster"][po["Supplier"]]["COO"],
                Units=a["Units"],
            )
        )
    return d, report
