"""Outcome-only scoring. No feedback to the planner."""

from collections import defaultdict
from itertools import combinations
import pandas as pd


def key(x):
    return x["Batch"], x["SKU"]


def evaluate(pred, actual, future=()):
    truth = {key(r): r for r in actual}
    observed = defaultdict(list)
    for r in future:
        observed[key(r)].append(r)
    errors = []
    findings = []
    pairs = defaultdict(list)
    for p in pred:
        a = truth.get(key(p))
        if not a:
            continue
        base = dict(
            Batch=p["Batch"],
            SKU=p["SKU"],
            Supplier=a.get("Supplier") or "未知",
            COO=a.get("COO") or "未知",
            Period=p["DecisionDate"].strftime("%Y-%m"),
        )
        reasons = set()
        for k in [
            "Quantity",
            "Cases",
            "PalletCount",
            "CBM",
            "PODate",
            "ShipmentDate",
            "Supplier",
            "COO",
        ]:
            y = a.get(k)
            f = p.get(k)
            if y is None or f is None:
                continue
            if k in ["Supplier", "COO"]:
                if (
                    k not in p["预测字段"]
                    or not p["Quantity"]
                    or a.get("Quantity") == 0
                ):
                    continue
                e = int(y != f)
            elif k.endswith("Date"):
                e = (f - y).total_seconds() / 86400
            else:
                e = f - y
            errors.append(
                base | dict(metric=k, error=e, actual=y if k == "Quantity" else None)
            )
            if e:
                reasons.add(
                    dict(
                        Supplier="供应商选择",
                        COO="供应商选择",
                        PODate="采购时点",
                        ShipmentDate="合并发运",
                        PalletCount="托盘化",
                        CBM="装柜",
                    ).get(k, "业务约束待查")
                )
                if k == "Quantity":
                    if y % p["CasePack"]:
                        reasons.add("箱规")
                    if 0 < y < p["MOQ"] * p["CasePack"]:
                        reasons.add("MOQ/MOV")
        if a.get("ContainerAssignment") and p.get("ContainerAssignment"):
            pairs[p["Batch"]].append((base, a, p))
        if reasons:
            for r in observed[key(p)]:
                if r["ObservedAt"] <= p["DecisionDate"]:
                    continue
                if r.get("Override"):
                    reasons.add("人工干预")
                if r.get("Exception"):
                    reasons.add("运营例外")
                if r.get("InventoryCorrection"):
                    reasons.add("库存重建")
                if (
                    r.get("ActualSales") is not None
                    and r["ActualSales"] != p["Forecast"]
                ):
                    reasons.add("预测偏差")
            findings.append(base | dict(待核原因="、".join(sorted(reasons))))

    def share(a, b):
        return bool(
            set(a["ContainerAssignment"].split(","))
            & set(b["ContainerAssignment"].split(","))
        )

    for rows in pairs.values():
        for (base, a, p), (other, b, q) in combinations(
            sorted(rows, key=lambda t: t[0]["SKU"]), 2
        ):
            e = int(share(a, b) != share(p, q))
            pair = base | dict(
                SKU=base["SKU"] + " / " + other["SKU"], Supplier="商品对", COO="商品对"
            )
            errors.append(
                pair | dict(metric="ContainerAssignment", error=e, actual=None)
            )
            if e:
                findings.append(pair | dict(待核原因="装柜、合并发运"))
    stats = []
    if errors:
        frame = pd.DataFrame(errors)
        for dim in ["All", "SKU", "Supplier", "COO", "Period", "Batch"]:
            for group, g in frame.assign(All="全部").groupby([dim, "metric"]):
                label, k = group
                z = g.error
                rec = dict(维度=dim, 分组=label, 字段=k, N=len(z))
                if k in ["ContainerAssignment", "COO", "Supplier"]:
                    rec["一致率"] = 1 - z.mean()
                else:
                    rec.update(
                        MAE=z.abs().mean(),
                        平均偏差=z.mean(),
                        P50=z.abs().median(),
                        P90=z.abs().quantile(0.9),
                    )
                    if k == "Quantity" and g.actual.sum():
                        rec.update(
                            WAPE=z.abs().sum() / g.actual.sum(),
                            Bias=z.sum() / g.actual.sum(),
                        )
                stats.append(rec)
    A = set(truth)
    P = set(map(key, pred))
    return (
        stats,
        errors,
        findings,
        dict(配对=len(A & P), 仅实际=len(A - P), 仅模型=len(P - A)),
    )


def walk_forward(pred, actual):
    # Expanding-window calibration diagnostic. Labels need explicit availability.
    rows = []
    for date in sorted({p["DecisionDate"] for p in pred}):
        known = {
            key(a): a
            for a in actual
            if a.get("OutcomeKnownAt") is not None
            and a["OutcomeKnownAt"] < date
            and a.get("Quantity") is not None
        }
        train = [p for p in pred if p["DecisionDate"] < date and key(p) in known]
        total = sum(p["Quantity"] for p in train)
        factor = (
            sum(known[key(p)]["Quantity"] for p in train) / total if total else None
        )
        truth = {key(a): a["Quantity"] for a in actual if a.get("Quantity") is not None}
        test = [p for p in pred if p["DecisionDate"] == date and key(p) in truth]

        def mae(scale):
            return (
                sum(abs(p["Quantity"] * scale - truth[key(p)]) for p in test)
                / len(test)
                if test and scale is not None
                else None
            )

        rows.append(
            dict(
                决策时点=date,
                历史样本=len(train),
                历史实购预测比=factor,
                验证样本=len(test),
                原始MAE=mae(1),
                比例校准MAE=mae(factor),
            )
        )
    return rows
