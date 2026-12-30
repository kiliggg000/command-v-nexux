import os as _os, sys as _sys
_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _n in sorted(_os.listdir(_ROOT)):
    _p = _os.path.join(_ROOT, _n)
    if _os.path.isdir(_p) and _n[:2].isdigit() and _p not in _sys.path:
        _sys.path.insert(0, _p)

"""TEST ONLY deterministic synthetic records. No company source."""

from pathlib import Path
from datetime import date, timedelta
from collections import defaultdict
import csv, io

ROOT = Path(__file__).resolve().parents[1] / "03_資料處理與品質檢查" / "TEST_ONLY"
LABEL = "TEST ONLY"
CSV_NAMES = {'ActualLoading': '實際裝櫃明細', 'ContainerRecords': '貨櫃紀錄', 'ContainerSpec': '貨櫃規格', 'CostRecords': '成本費率', 'Events': '決策日期與補貨條件', 'HistoricalForecasts': '歷史需求預測', 'InventoryTransactions': '庫存異動紀錄', 'POLines': '採購單明細', 'Pallet': '托盤規格', 'PurchaseOrders': '採購訂單', 'SKUMaster': '商品與紙箱規格', 'ShipmentLines': '發貨單明細', 'ShipmentRecords': '發貨紀錄', 'SupplierMaster': '供應商主檔'}


def fixture():
    data = defaultdict(list)

    def add(table, id, ts, **kw):
        data[table].append(dict(Label=LABEL, ID=id, KnownAt=str(ts), **kw))

    start = date(2024, 12, 1)
    for i, k in enumerate("ABC"):
        add(
            "SKUMaster",
            k,
            start,
            Pack=5,
            Preferred="S1" if i < 2 else "S2",
            Length=600,
            Width=400,
            Height=200,
            GrossWeight=10,
            MaxLayers=2,
            Rotate=0,
        )
        add(
            "InventoryTransactions",
            "open" + k,
            start,
            SKU=k,
            EventDate=start,
            Qty=20,
            Unit="EA",
            Kind="opening",
            SL="",
        )
    for i, coo in enumerate(["X", "X", "Y"], 1):
        add(
            "SupplierMaster",
            "S" + str(i),
            start,
            COO=coo,
            UnitPrice=[3, 2, 4][i - 1],
            LeadDays=7,
            MOQ=1,
            MOV=1,
            ReadyWeek=1,
        )
    for coo in "XY":
        add(
            "CostRecords",
            coo,
            start,
            Container="T",
            Freight=100,
            Handling=3,
            Storage=4,
            Other=2,
            Holding=1,
            Shortage=10,
            Waste=5,
        )
    add(
        "Pallet",
        "P",
        start,
        Length=1200,
        Width=800,
        Height=100,
        Tare=10,
        MaxWeight=90,
        MaxHeight=500,
    )
    add(
        "ContainerSpec",
        "T",
        start,
        InternalLength=2400,
        InternalWidth=1600,
        InternalHeight=1500,
        DoorWidth=900,
        DoorHeight=1400,
        MaxPayload=300,
        MaxCBM=5,
        Positions=4,
    )
    for i in range(4):
        t = date(2025, 1, 6) + timedelta(days=35 * i)
        b = "D" + str(i)

        def day(n):
            return t + timedelta(days=n)

        add(
            "Events",
            b,
            day(-2),
            Decision=t,
            Review=2,
            Safety=0,
            Window=1,
            Reserved=0,
            ShelfWeeks=8,
        )
        for k in "ABC":
            add(
                "HistoricalForecasts",
                b + k,
                day(-1),
                Batch=b,
                SKU=k,
                Forecast="" if i == 3 and k == "C" else 10,
            )
            add(
                "HistoricalForecasts",
                b + k + "post",
                day(2),
                Batch=b,
                SKU=k,
                Forecast=999,
            )
        # An older order partially dispatched, still open at decision.
        add(
            "PurchaseOrders",
            b + "prev",
            day(-6),
            Batch="prior",
            Supplier="S1",
            PODate=day(-6),
        )
        add(
            "POLines",
            b + "old",
            day(-6),
            PO=b + "prev",
            SKU="A",
            Qty=4,
            Unit="EA",
            ETA=day(5),
        )
        for suffix, dep in [("pre", -2), ("rest", 2)]:
            sid = b + suffix
            add("ShipmentRecords", sid, day(dep), COO="X", Depart=day(dep), ETA=day(5))
            add(
                "ShipmentLines",
                sid,
                day(dep),
                Shipment=sid,
                Line=b + "old",
                SKU="A",
                Qty=2,
                Unit="EA",
            )
            add(
                "InventoryTransactions",
                sid,
                day(5),
                SKU="A",
                EventDate=day(5),
                Qty=2,
                Unit="EA",
                Kind="receipt",
                SL=sid,
            )
        for j in (1, 2):
            add(
                "PurchaseOrders",
                b + str(j),
                day(1),
                Batch=b,
                Supplier="S" + str(j),
                PODate=day(1),
            )
            add(
                "ShipmentRecords",
                b + "H" + str(j),
                day(3 * j),
                COO="X",
                Depart=day(3 * j),
                ETA=day(10),
            )
            add("ContainerRecords", b + "K" + str(j), day(3 * j), COO="X")
        for k, q in zip("ABC", [10, 10 + i * 5, 15]):
            add(
                "POLines",
                b + k,
                day(1),
                PO=b + ("2" if k == "C" else "1"),
                SKU=k,
                Qty=q // 5,
                Unit="CASE",
                ETA=day(10),
            )
            for j, n in [(1, 5), (2, 5)] if k == "A" else [(1 if k == "C" else 2, q)]:
                sl = b + k + str(j)
                add(
                    "ShipmentLines",
                    sl,
                    day(3 * j),
                    Shipment=b + "H" + str(j),
                    Line=b + k,
                    SKU=k,
                    Qty=n,
                    Unit="EA",
                )
                add(
                    "ActualLoading",
                    sl,
                    day(3 * j),
                    SL=sl,
                    Container=b + "K" + str(j),
                    Qty=n,
                    Unit="EA",
                    Pallets=1,
                    CBM=0.288,
                )
                add(
                    "InventoryTransactions",
                    sl,
                    day(10),
                    SKU=k,
                    EventDate=day(10),
                    Qty=n,
                    Unit="EA",
                    Kind="receipt",
                    SL=sl,
                )
            add(
                "InventoryTransactions",
                b + k + "sale",
                day(21),
                SKU=k,
                EventDate=day(21).strftime("%Y/%m/%d"),
                Qty=-(q + (4 if k == "A" else 0)),
                Unit="EA",
                Kind="sale",
                SL="",
            )
    data["InventoryTransactions"].append(data["InventoryTransactions"][0].copy())
    data["InventoryTransactions"][1]["SKU"] = " b "
    for j, k in enumerate(["", "UNKNOWN", "A"]):
        add(
            "InventoryTransactions",
            "bad" + str(j),
            "2026-01-01",
            SKU=k,
            EventDate="2026-01-01",
            Qty=1,
            Unit="BOX?" if j == 2 else "EA",
            Kind="sale",
            SL="",
        )
    add(
        "ShipmentLines",
        "bad",
        "2026-01-01",
        Shipment="lost",
        Line="missing",
        SKU="C",
        Qty=1,
        Unit="EA",
    )
    add(
        "ActualLoading",
        "bad",
        "2026-01-01",
        SL="missing",
        Container="lost",
        Qty=1,
        Unit="EA",
        Pallets=1,
        CBM=0.1,
    )
    result = {}
    for name, rows in data.items():
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
        result[name] = buf.getvalue().encode()
    return result


if __name__ == "__main__":
    for k, v in fixture().items():
        f = ROOT / (CSV_NAMES[k] + "_" + k + ".csv")
        if f.exists():
            assert f.read_bytes() == v
        else:
            with f.open("xb") as h:
                h.write(v)
            f.chmod(0o444)
