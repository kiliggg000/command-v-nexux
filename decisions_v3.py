"""Decision boundary: accepts inputs only, never receives actual or future records."""

from itertools import product
from math import prod
from collections import defaultdict
import pandas as pd
from shipment_audit import procure, scenarios, require
from ingest_v3 import specs


def latest(rows):
    return max(rows, key=lambda r: r["KnownAt"]) if rows else None


def reconstruct(inputs):
    batches = defaultdict(list)
    for r in inputs["Snapshot"]:
        batches[r["Batch"]].append(r)
    for batch, rows in batches.items():
        dates = {r["DecisionDate"] for r in rows}
        date = min(dates)
        groups = defaultdict(lambda: defaultdict(list))
        for r in rows:
            groups[r["SKU"]][r["Supplier"], r["COO"], r["OrderWeek"]].append(r)
        choices = {
            k: [
                v
                for values in options.values()
                if (v := latest([r for r in values if r["KnownAt"] <= date]))
            ]
            for k, options in groups.items()
        }
        reasons = []
        if len(dates) != 1:
            reasons.append("决策时点冲突")
        for k, opts in choices.items():
            if not opts:
                reasons.append(k + " 无当时可见快照")
            if (
                len(
                    {
                        tuple(
                            o[f]
                            for f in "Forecast Stock Reserved PO POWeek GIT GITWeek".split()
                        )
                        for o in opts
                    }
                )
                > 1
            ):
                reasons.append(k + " 库存或需求不一致")
        params = []
        for t, key in zip(specs, ["SKU", None, None, "COO"]):
            d = defaultdict(list)
            for r in inputs[t]:
                if r["Batch"] == batch and r["KnownAt"] <= date:
                    d[r[key] if key else None].append(r)
            params.append(
                {k: latest(v) for k, v in d.items()} if key else latest(d[None])
            )
        yield batch, date, choices, params, reasons


def decide(inputs, autonomous=False):
    predictions = []
    status = []
    for batch, date, opts, params, why in reconstruct(inputs):
        state = dict(
            Batch=batch,
            DecisionDate=date,
            SKU数=len(opts),
            完成=False,
            说明="；".join(why),
        )
        status.append(state)
        if why:
            continue
        try:
            require(
                autonomous or all(len(v) == 1 for v in opts.values()),
                "已知约束模式需唯一指定方案",
            )
            require(prod(map(len, opts.values())) <= 512, "候选组合超过枚举上限 512")
            cart, p, b, rates = params
            full = bool(
                p
                and b
                and set(opts) <= cart.keys()
                and all(r["COO"] in rates for v in opts.values() for r in v)
            )
            if full:
                require(
                    all(r["Container"] == b["Container"] for r in rates.values()),
                    "柜型不匹配",
                )
            require(not autonomous or full, "自主比较缺时点有效规格或费率")
            candidates = []
            for combo in product(*opts.values()):
                rows = []
                for x in combo:
                    delay = (x["OrderWeek"] or 1) - 1
                    rows.append(
                        x
                        | dict(
                            LeadDays=x["LeadDays"] + 7 * delay,
                            ReadyWeek=x["ReadyWeek"] + delay,
                            OrderWeek=delay + 1,
                        )
                    )
                # An order delay shifts arrival but must not extend the common coverage horizon.
                horizon = max(
                    (r["LeadDays"] + 6) // 7
                    + (r["OrderWeek"] or 1)
                    - 1
                    + r["Review"]
                    + r["Safety"]
                    for v in opts.values()
                    for r in v
                )
                if autonomous:
                    for r in rows:
                        r["Review"] = horizon - (r["LeadDays"] + 6) // 7 - r["Safety"]
                    if any(r["Review"] < 1 for r in rows):
                        continue
                if not full:
                    totals = defaultdict(float)
                    pred = []
                    for x in rows:
                        q = procure(x)["采购箱"] * x["CasePack"]
                        totals[x["Supplier"], x["COO"]] += q * x["UnitPrice"]
                        pred.append(dict(SKU=x["SKU"], Quantity=q))
                    require(
                        all(
                            not (v := totals[x["Supplier"], x["COO"]]) or v >= x["MOV"]
                            for x in rows
                        ),
                        "MOV 未满足",
                    )
                    candidates.append(
                        (
                            0,
                            rows,
                            pred,
                            [],
                            dict(方案="仅采购，缺有效规格或成本", 服务通过=None),
                        )
                    )
                    continue
                try:
                    results, _ = scenarios(rows, cart, p, b, rates)
                except ValueError as exc:
                    if autonomous:
                        why.append(str(exc))
                        continue
                    raise
                for summary, decisions, bins in results if autonomous else results[:1]:
                    if autonomous and not summary["服务通过"]:
                        continue
                    candidates.append(
                        (summary["总相关成本"], rows, decisions, bins, summary)
                    )
            require(candidates, "无可行候选 " + " ".join(sorted(set(why))))
            cost, rows, decisions, bins, summary = min(candidates, key=lambda c: c[0])
            state.update(
                完成=True,
                说明=summary["方案"],
                柜数=len(bins) if full else None,
                期内服务=summary["服务通过"],
                成本=cost if full else None,
            )
            for x in rows:
                k = x["SKU"]
                d = next(v for v in decisions if v["SKU"] == k)
                ids = [
                    str(i)
                    for i, g in enumerate(bins, 1)
                    if any(pos[0] == k for pos in g["位置"])
                ]
                alternatives = opts[k]
                predictions.append(
                    dict(
                        Batch=batch,
                        DecisionDate=date,
                        SKU=k,
                        Supplier=x["Supplier"],
                        COO=x["COO"],
                        Quantity=d["Quantity"],
                        Cases=d["Quantity"] // x["CasePack"],
                        PODate=(
                            date + pd.Timedelta(weeks=x["OrderWeek"] - 1)
                            if d["Quantity"]
                            else None
                        ),
                        ShipmentDate=(
                            date + pd.Timedelta(weeks=d["发运周"] - 1)
                            if d.get("发运周")
                            else None
                        ),
                        PalletCount=d.get("PalletCount"),
                        CBM=d.get("CBM"),
                        ContainerAssignment=",".join(ids) or None,
                        预测字段=[
                            key
                            for key in ["Supplier", "COO", "OrderWeek"]
                            if autonomous
                            and len({v[key] or 1 for v in alternatives}) > 1
                        ],
                        MOQ=x["MOQ"],
                        CasePack=x["CasePack"],
                        Forecast=x["Forecast"],
                    )
                )
        except (ValueError, KeyError, TypeError) as exc:
            state["说明"] = str(exc)
    return predictions, status
