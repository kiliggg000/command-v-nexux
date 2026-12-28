"""TEST ONLY as-of reconstruction. Outcomes aggregated separately."""

from ingest_v3 import specs, stamp
from math import floor


def build(d, report, auto):
    inputs = {t: [] for t in ["Snapshot", *specs]}
    trace = []
    for batch, event in d["Events"].items():
        at = event["Decision"]

        def take(t):
            return [r for r in d[t].values() if r["KnownAt"] <= at]

        sources = {}

        def mark(t, r):
            sources[t + "/" + r["ID"]] = str(r["KnownAt"])

        start = len(inputs["Snapshot"])
        issues = []
        if event["KnownAt"] > at:
            issues.append("事件未可见")
        for err in report["errors"] + report["orphans"]:
            if (
                err["file"]
                in [
                    "InventoryTransactions",
                    "POLines",
                    "PurchaseOrders",
                    "ShipmentLines",
                    "ShipmentRecords",
                ]
                and stamp(err["KnownAt"], "Asia/Hong_Kong") <= at
            ):
                issues.append(err["file"] + " 存在隔离记录")
        mark("Events", event)
        for name, t in zip(
            ["SKUMaster", "Pallet", "ContainerSpec", "CostRecords"], specs
        ):
            for r in take(name):
                mark(name, r)
                inputs[t].append(
                    r
                    | dict(
                        Batch=batch,
                        SKU=r["ID"],
                        COO=r["ID"],
                        Container=(
                            r["ID"] if name == "ContainerSpec" else r.get("Container")
                        ),
                    )
                )
        for m in take("SKUMaster"):
            k = m["ID"]
            tx = [
                r
                for r in take("InventoryTransactions")
                if r["SKU"] == k and r["EventDate"] <= at
            ]
            for r in tx:
                mark("InventoryTransactions", r)
            opening = [r for r in tx if r["Kind"] == "opening"]
            if len(opening) != 1:
                issues.append(k + " 缺唯一期初")
            else:
                if any(r["EventDate"] < opening[0]["EventDate"] for r in tx):
                    issues.append(k + " 流水早于期初")
            stock = sum(r["Units"] for r in tx) if len(opening) == 1 else None
            if stock is not None and stock < event["Reserved"]:
                issues.append(k + " 可用量异常")
            po = git = 0
            weeks = {"PO": set(), "GIT": set()}

            def eta(kind, r):
                week = 1 + floor((r["ETA"] - at).total_seconds() / 604800)
                weeks[kind].add(week)
                if week < 1 or len(weeks[kind]) > 1:
                    issues.append(k + " 到货周不能可靠映射")

            for l in take("POLines"):
                h = d["PurchaseOrders"][l["PO"]]
                if l["SKU"] != k or h["KnownAt"] > at or h["PODate"] >= at:
                    continue
                mark("PurchaseOrders", h)
                mark("POLines", l)
                rest = l["Units"]
                for sl in take("ShipmentLines"):
                    s = d["ShipmentRecords"][sl["Shipment"]]
                    if sl["Line"] != l["ID"] or s["KnownAt"] > at or s["Depart"] > at:
                        continue
                    mark("ShipmentLines", sl)
                    mark("ShipmentRecords", s)
                    rest -= sl["Units"]
                    transit = sl["Units"] - sum(
                        r["Units"] for r in tx if r["SL"] == sl["ID"]
                    )
                    git += transit
                    if transit:
                        eta("GIT", s)
                po += rest
                if rest:
                    eta("PO", l)
            f = max(
                (
                    r
                    for r in take("HistoricalForecasts")
                    if r["Batch"] == batch and r["SKU"] == k
                ),
                key=lambda r: r["KnownAt"],
                default=None,
            )
            if f:
                mark("HistoricalForecasts", f)
            else:
                issues.append(k + " 缺当时预测")
            trace.append(
                dict(
                    Batch=batch,
                    SKU=k,
                    At=str(at),
                    Stock=stock,
                    PO=po,
                    GIT=git,
                    Forecast=f["Forecast"] if f else None,
                    source="TEST ONLY 重建估计",
                )
            )
            options = [
                s for s in take("SupplierMaster") if auto or s["ID"] == m["Preferred"]
            ]
            if not options:
                issues.append(k + " 无来源")
            for s in options:
                mark("SupplierMaster", s)
                if f:
                    inputs["Snapshot"].append(
                        event
                        | s
                        | dict(
                            Batch=batch,
                            DecisionDate=at,
                            KnownAt=at,
                            SKU=k,
                            Supplier=s["ID"],
                            Forecast=f["Forecast"],
                            CasePack=m["Pack"],
                            Stock=stock,
                            PO=po,
                            GIT=git,
                            POWeek=next(iter(weeks["PO"]), 1),
                            GITWeek=next(iter(weeks["GIT"]), 1),
                            MixGroup="TEST ONLY",
                            OrderWeek=1,
                        )
                    )
        if issues:
            del inputs["Snapshot"][start:]
        for row in trace:
            if row["Batch"] == batch:
                row.update(
                    complete=not issues,
                    issues=sorted(set(issues)),
                    sources=sources.copy(),
                )
    return inputs, trace


def outcomes(d):
    actual = []
    for b in d["Events"]:
        for k in d["SKUMaster"]:
            lines = [
                l
                for l in d["POLines"].values()
                if l["SKU"] == k and d["PurchaseOrders"][l["PO"]]["Batch"] == b
            ]
            if not lines:
                continue
            orders = [d["PurchaseOrders"][l["PO"]] for l in lines]
            sl = [
                r
                for r in d["ShipmentLines"].values()
                if r["Line"] in {x["ID"] for x in lines}
            ]
            ships = [d["ShipmentRecords"][r["Shipment"]] for r in sl]
            loads = [
                a
                for a in d["ActualLoading"].values()
                if a["SL"] in {x["ID"] for x in sl}
            ]
            qty = sum(l["Units"] for l in lines)
            complete = sum(a["Units"] for a in loads) == qty
            suppliers = {h["Supplier"] for h in orders}
            coos = {d["SupplierMaster"][s]["COO"] for s in suppliers}
            actual.append(
                dict(
                    Batch=b,
                    SKU=k,
                    Quantity=qty,
                    PODate=min(h["PODate"] for h in orders),
                    Supplier=next(iter(suppliers)) if len(suppliers) == 1 else None,
                    COO=next(iter(coos)) if len(coos) == 1 else None,
                    OutcomeKnownAt=max(
                        r["KnownAt"] for r in lines + orders + ships + sl + loads
                    ),
                    ShipmentDate=min((s["Depart"] for s in ships), default=None),
                    PalletCount=sum(a["Pallets"] for a in loads) if complete else None,
                    ContainerAssignment=(
                        ",".join(sorted({a["Container"] for a in loads}))
                        if complete
                        else None
                    ),
                )
            )
    return actual
