"""Proposed contracts only. A mapping selects the role before any join."""

from datetime import datetime, timezone
from decimal import Decimal
from collections import Counter
from pathlib import Path
from io import BytesIO
import pandas as pd
from schema_v2 import tables, schema
from replay_audit import parse
from shipment_audit import require

specs = [
    "Carton Specification",
    "Pallet Specification",
    "Container Specification",
    "Cost Master",
]
fields = {t: ("Batch KnownAt " + tables[t]).split() for t in specs}
fields["Snapshot"] = tables["Snapshot"].split() + ["OrderWeek", "Policy"]
fields["Outcomes"] = (
    "Batch SKU OutcomeKnownAt PODate Quantity Cases Supplier COO ShipmentDate PalletCount CBM ContainerAssignment".split()
)
fields["Future"] = (
    "Batch SKU ObservedAt ActualSales InventoryCorrection Override Exception".split()
)
optional = {"MixGroup", "ShelfWeeks", "Policy", "OrderWeek"}


def required(t, k):
    return (
        k in ("Batch", "SKU")
        or (t == "Future" and k == "ObservedAt")
        or (t not in ("Future", "Outcomes") and k not in optional)
    )


def stamp(v, zone):
    ts = pd.Timestamp(v)
    require(pd.notna(ts), "无效日期")
    return (
        ts.tz_localize(zone, ambiguous="raise", nonexistent="raise")
        if ts.tz is None
        else ts
    ).tz_convert("UTC")


def normalize(t, row, zone):
    for k, v in row.items():
        if v != "" and (
            k.endswith("Date") or k in ["KnownAt", "ObservedAt", "OutcomeKnownAt"]
        ):
            row[k] = stamp(v, zone)
    if t == "Outcomes" and row.get("OutcomeKnownAt"):
        require(
            all(
                not row[k] or row[k] <= row["OutcomeKnownAt"]
                for k in ["PODate", "ShipmentDate"]
            ),
            "结果可见时点早于实际事件",
        )
    if t in specs + ["Snapshot"]:
        dates = {k: row[k] for k in ["KnownAt", "DecisionDate"] if k in row}
        for k in dates:
            row[k] = row[k].tz_localize(None)
        row = parse(t, row)
        row.update(dates)
    for k in [
        "OrderWeek",
        "Quantity",
        "Cases",
        "PalletCount",
        "CBM",
        "ActualSales",
        "InventoryCorrection",
    ]:
        if k in row and row[k] != "":
            n = Decimal(str(row[k]))
            require(
                n.is_finite()
                and (n >= 0 or k == "InventoryCorrection")
                and (k in ["CBM", "ActualSales", "InventoryCorrection"] or n == int(n)),
                k + " 单位或数值无效",
            )
            row[k] = (
                float(n)
                if k in ["CBM", "ActualSales", "InventoryCorrection"]
                else int(n)
            )
    if row.get("OrderWeek") != "" and "OrderWeek" in row:
        require(row["OrderWeek"] >= 1, "OrderWeek 从 1 开始")
    return {k: (None if v == "" else v) for k, v in row.items()}


def ingest(files, config):
    """files maps local display names to bytes. No source writes."""
    data = {t: [] for t in fields}
    logs = []
    issues = []

    def error(log, line, msg):
        log["status"] = "异常"
        issues.append(dict(file=log["file"], sheet=log["sheet"], row=line, issue=msg))

    for rule in config["sources"]:
        name = rule["file"]
        t = rule["table"]
        log = dict(
            file=name,
            sheet=rule.get("sheet", ""),
            table=t,
            imported=datetime.now(timezone.utc).isoformat(),
            status="通过",
            columns=[],
            mapping={},
            missing={},
            **{
                k: rule.get(k, config.get(k, ""))
                for k in ["owner", "version", "period", "zone"]
            }
        )
        logs.append(log)
        try:
            require(
                all(log[k] for k in ["owner", "version", "period", "zone"]),
                "缺少来源登记",
            )
            raw = BytesIO(files[name])
            df = (
                pd.read_csv(raw, dtype=str, keep_default_na=False, header=None)
                if Path(name).suffix.lower() == ".csv"
                else pd.read_excel(
                    raw,
                    sheet_name=log["sheet"] or t,
                    dtype=str,
                    keep_default_na=False,
                    header=None,
                )
            )
            cols = df.iloc[0].tolist()
            log["columns"] = cols
            mapping = rule.get("map", {k: k for k in cols if k in fields[t]})
            log["mapping"] = mapping
            require(
                len(set(cols)) == len(cols)
                and set(mapping) <= set(cols)
                and len(set(mapping.values())) == len(mapping)
                and set(mapping.values()) <= set(fields[t]),
                "重复列或字段映射错误",
            )
            df = df.iloc[1:].copy()
            df = df[df.apply(lambda col: col.str.strip()).ne("").any(axis=1)]
            df.columns = cols
            log["rows"] = len(df)
            missing = Counter()
            require(len(df) > 0, "空表")
            for i, s in df.iterrows():
                r = {k: "" for k in fields[t]}
                for src, k in mapping.items():
                    r[k] = str(s[src]).strip()
                gaps = [k for k, v in r.items() if not v]
                missing.update(gaps)
                bad = [k for k in gaps if required(t, k)]
                if bad:
                    error(log, i + 1, "缺 " + ",".join(bad))
                    continue
                try:
                    for k in ["SKU", "Supplier", "COO"]:
                        lookup = config.get("codes", {}).get(k)
                        if lookup is not None and r.get(k):
                            require(r[k] in lookup and lookup[r[k]], k + " 未映射")
                            r[k] = str(lookup[r[k]])
                    for k, m in rule.get("scale", {}).items():
                        require(
                            k
                            in "Quantity Stock Reserved PO GIT Forecast UnitPrice Length Width Height Tare MaxHeight MaxWeight GrossWeight InternalLength InternalWidth InternalHeight DoorWidth DoorHeight MaxPayload MaxCBM CBM ActualSales".split()
                            and Decimal(str(m)) > 0,
                            "单位映射非法",
                        )
                        if r[k]:
                            r[k] = str(Decimal(r[k]) * Decimal(str(m)))
                    data[t].append((normalize(t, r, log["zone"]), log, i + 1))
                except Exception as exc:
                    error(log, i + 1, str(exc))
            log["missing"] = dict(missing)
        except Exception as exc:
            error(log, 1, str(exc))
    keys = {
        "Snapshot": "Batch SKU Supplier COO KnownAt OrderWeek",
        "Carton Specification": "Batch SKU KnownAt",
        "Cost Master": "Batch COO KnownAt",
        "Future": "Batch SKU ObservedAt",
        "Outcomes": "Batch SKU",
    }
    valid = {}
    for t, items in data.items():

        def key(r):
            return tuple(r[k] for k in keys.get(t, "Batch KnownAt").split())

        count = Counter(key(r) for r, _, _ in items)
        valid[t] = []
        for r, log, i in items:
            if count[key(r)] > 1:
                error(log, i, "重复键，整组隔离")
            else:
                valid[t].append(r)
    snaps = valid["Snapshot"]
    for t, items in data.items():
        if t == "Snapshot":
            continue
        for r, log, i in items:
            if not any(
                all(
                    x[k] == r[k]
                    for k in [
                        "Batch",
                        (
                            "SKU"
                            if "SKU" in r
                            else "COO" if t == "Cost Master" else "Batch"
                        ),
                    ]
                )
                for x in snaps
            ):
                error(log, i, "无对应决策，保留为未匹配")
    return valid, logs, issues


def template():
    from schema_v2 import labels
    from json import dumps

    names = labels | dict(
        OutcomeKnownAt="结果首次可见时点",
        Cases="实购箱数",
        OrderWeek="允许下单周",
        Policy="政策版本",
        ObservedAt="事后观察时点",
        ActualSales="下一周实销件数",
        InventoryCorrection="库存更正件数",
        Override="人工干预凭据",
        Exception="运营例外凭据",
    )
    previous = {r[1]: (r[3], r[4], r[10]) for r in schema()[1]}
    dictionary = []
    for t, cols in fields.items():
        for k in cols:
            typ, unit, rule = previous.get(k, ("文本", "—", "需业务确认"))
            if k.endswith("At") or k.endswith("Date"):
                typ, rule = "时间戳", "ISO 8601，含时区或声明时区"
            if k in ["OrderWeek", "Cases", "InventoryCorrection", "ActualSales"]:
                typ, unit, rule = (
                    "数字",
                    {"OrderWeek": "周", "Cases": "箱"}.get(k, "件"),
                    (
                        "下单周从 1 开始"
                        if k == "OrderWeek"
                        else "更正允许负数" if k == "InventoryCorrection" else "非负"
                    ),
                )
            dictionary.append(
                [
                    t,
                    k,
                    names[k],
                    typ,
                    unit,
                    "必填" if required(t, k) else "选填",
                    rule,
                    "建议字段，企业待确认",
                    (
                        "实际结果"
                        if t == "Outcomes"
                        else "未来评价" if t == "Future" else "时点输入"
                    ),
                ]
            )
    return dictionary


if __name__ == "__main__":
    import json

    print(json.dumps([fields, template()]))
