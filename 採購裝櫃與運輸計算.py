from math import ceil, floor, isfinite
from 補貨與合併計算 import plan
from itertools import groupby
from collections import defaultdict


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def positive(obj, keys):
    for k in keys.split():
        v = obj[k]
        require(isfinite(v) and v > 0, k + " 必须大于零")


def procure(x):
    require(x.get("ShelfWeeks") != 0, "剩余寿命为零不可采购")
    positive(x, "UnitPrice")
    require(
        x["LeadDays"] > 0 and 1 <= x["ReadyWeek"] <= ceil(x["LeadDays"] / 7) + 1,
        "备妥周或交期不合理",
    )
    p = plan(
        x["Forecast"],
        x["Stock"],
        x["Reserved"],
        x["LeadDays"],
        x["Review"],
        x["Safety"],
        0,
        x["CasePack"],
        [
            ("P", "PO", "预计", x["POWeek"], x["PO"]),
            ("G", "GIT", "预计", x["GITWeek"], x["GIT"]),
        ],
    )
    # Cover every prefix after first possible receipt, including gaps before a late PO.
    need = max([0] + [-r["期末"] for r in p["明细"][p["交期周"] : p["计划周"]]])
    n = ceil(need / x["CasePack"])
    return dict(p, 净需求=need, 整箱=n, 采购箱=max(n, x["MOQ"]) if n else 0)


def palletize(n, pack, c, p):
    positive(c, "Length Width Height GrossWeight MaxLayers")
    positive(p, "Length Width Height Tare MaxWeight MaxHeight")
    require(
        n > 0 and int(n) == n and pack > 0 and c["Rotate"] in (0, 1),
        "箱数、包装或方向错误",
    )
    l, w = c["Length"], c["Width"]

    def grid(a, b):
        return (p["Length"] // a) * (p["Width"] // b)

    turn = bool(c["Rotate"] and grid(w, l) > grid(l, w))
    layer = grid(w, l) if turn else grid(l, w)
    layers = min(c["MaxLayers"], (p["MaxHeight"] - p["Height"]) // c["Height"])
    cap = min(layer * layers, floor((p["MaxWeight"] - p["Tare"]) / c["GrossWeight"]))
    require(cap > 0, "单箱无法上托，请检查长宽、高度或重量")
    out = []
    for start in range(0, n, cap):
        q = min(n - start, cap)
        h = p["Height"] + ceil(q / layer) * c["Height"]
        out.append(
            dict(
                箱=q,
                旋转=turn,
                每层箱=layer,
                层数=ceil(q / layer),
                最大层=min(layers, ceil(cap / layer)),
                每托箱上限=cap,
                每托件上限=cap * pack,
                余箱位=cap - q,
                高度=h,
                毛重=p["Tare"] + q * c["GrossWeight"],
                CBM=h * p["Length"] * p["Width"] / 1e9,
            )
        )
    return out


def load(items, p, b):
    positive(
        b,
        "InternalLength InternalWidth InternalHeight DoorWidth DoorHeight MaxPayload MaxCBM Positions",
    )
    l, w = p["Length"], p["Width"]
    cols = b["InternalWidth"] // w
    slots = min(b["Positions"], cols * (b["InternalLength"] // l))
    vol = min(
        b["MaxCBM"],
        b["InternalLength"] * b["InternalWidth"] * b["InternalHeight"] / 1e9,
    )
    bins = []
    for a in sorted(items, key=lambda t: -t["毛重"]):
        require(
            slots
            and w <= b["DoorWidth"]
            and a["高度"] <= min(b["DoorHeight"], b["InternalHeight"]),
            "托位、柜内高度或柜门不通过",
        )
        require(a["毛重"] <= b["MaxPayload"] and a["CBM"] <= vol, "单托超载或超容")
        for g in bins:
            if (
                g["托数"] < slots
                and g["毛重"] + a["毛重"] <= b["MaxPayload"]
                and g["CBM"] + a["CBM"] <= vol
            ):
                break
        else:
            g = dict(托数=0, 毛重=0, CBM=0, 位置=[])
            bins.append(g)
        i = g["托数"]
        g["位置"].append((a["SKU"], i // cols * l, i % cols * w, a["箱"]))
        g["托数"] += 1
        for k in ["毛重", "CBM"]:
            g[k] += a[k]
        g.update(
            体积率=g["CBM"] / vol,
            载重率=g["毛重"] / b["MaxPayload"],
            托位率=g["托数"] / slots,
        )
    return bins


def scenarios(rows, cartons, p, b, costs):
    data = []
    for x in rows:
        r = procure(x)
        n = r["采购箱"]
        pallets = (
            [
                dict(a, SKU=x["SKU"])
                for a in palletize(n, x["CasePack"], cartons[x["SKU"]], p)
            ]
            if n
            else []
        )
        data.append((x, r, pallets))
    totals = defaultdict(float)
    for x, r, _ in data:
        totals[x["Supplier"], x["COO"]] += r["采购箱"] * x["CasePack"] * x["UnitPrice"]
    for x, _, _ in data:
        v = totals[x["Supplier"], x["COO"]]
        require(not v or v >= x["MOV"], "未满足 MOV，请人工复核，不自动加购")
    results = []
    for mode in ["各自发运", "同周合并", "窗口内等货"]:
        groups = []
        for x, r, a in sorted(data, key=lambda t: t[0]["ReadyWeek"]):
            ready = x["ReadyWeek"]
            key = (x["COO"], x["MixGroup"])
            for g in groups:
                if (
                    a
                    and mode != "各自发运"
                    and g[2][0][2]
                    and key[1]
                    and key == g[0]
                    and ready <= g[1]
                ):
                    g[2].append((x, r, a))
                    g[1] = min(g[1], ready + x["Window"])
                    break
            else:
                groups.append(
                    [
                        key,
                        ready + (x["Window"] if mode == "窗口内等货" else 0),
                        [(x, r, a)],
                    ]
                )
        fees = defaultdict(float)
        decisions = []
        boxes = []
        safe = True
        for (coo, _), _, members in groups:
            rate = costs[coo]
            week = max(x["ReadyWeek"] for x, _, _ in members)
            bins = load([t for _, _, a in members for t in a], p, b)
            boxes.extend(dict(g, 产地=coo, 发运周=week) for g in bins)
            fees["运费"] += len(bins) * rate["Freight"]
            fees["其他"] += len(bins) * rate["Other"]
            for x, r, a in members:
                wait = week - x["ReadyWeek"]
                arrival = r["交期周"] + 1 + wait
                units = r["采购箱"] * x["CasePack"]
                fees["采购"] += units * x["UnitPrice"]
                fees["操作"] += len(a) * rate["Handling"]
                fees["等货"] += wait * len(a) * rate["Storage"]
                waste = 0
                shortage = 0
                for t in r["明细"][: r["计划周"]]:
                    w = t["周"]
                    if x.get("ShelfWeeks") and w == arrival + x["ShelfWeeks"]:
                        waste = min(units, max(0, units + r["明细"][w - 2]["期末"]))
                    stock = t["期末"] + (units if w >= arrival else 0) - waste
                    fees["持有"] += max(0, stock) * rate["Holding"]
                    shortage += max(0, -stock)
                fees["过期"] += waste * rate["Waste"]
                fees["缺货"] += shortage * rate["Shortage"]
                safe &= (
                    shortage == 0
                    and not waste
                    and (not units or arrival <= r["计划周"])
                )
                decisions.append(
                    dict(
                        SKU=x["SKU"],
                        Supplier=x["Supplier"],
                        COO=coo,
                        Quantity=units,
                        PalletCount=len(a),
                        CBM=sum(i["CBM"] for i in a),
                        发运周=week if units else None,
                        到货周=arrival if units else None,
                        缺口件周=shortage,
                        过期件=waste,
                        最迟下单周=r["最迟下单周"],
                        原始需求=r["原始件"],
                        净需求=r["净需求"],
                        整箱=r["整箱"],
                        MOQ后箱=r["采购箱"],
                    )
                )
        results.append(
            (
                dict(
                    方案=mode,
                    柜数=len(boxes),
                    服务通过=safe,
                    总相关成本=sum(fees.values()),
                    **fees
                ),
                decisions,
                boxes,
            )
        )
    return results, data
