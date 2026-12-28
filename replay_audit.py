import pandas as pd
from schema_v2 import tables, schema
from shipment_audit import require, scenarios
from math import isfinite


def read_book(file):
    with pd.ExcelFile(file) as book:
        out = {}
        for t, cols in tables.items():
            df = book.parse(t, dtype=str, keep_default_na=False)
            require(list(df) == cols.split(), t + " 表头不符")
            out[t] = df.map(lambda x: x.strip())
    return out


def parse(t, record):
    x = dict(record)
    for tab, k, _, typ, unit, req, *rest in schema()[1]:
        if tab != t:
            continue
        v = x[k]
        if v == "" or v is None:
            if req == "选填":
                x[k] = None
                continue
            raise ValueError(t + " 缺 " + k)
        if typ == "日期":
            x[k] = pd.Timestamp(v)
            require(
                pd.notna(x[k]) and x[k].tz is None, k + " 需要有效且统一的本地日期时间"
            )
        elif typ != "文本":
            n = float(v)
            require(
                isfinite(n) and n >= 0 and (typ != "整数" or n.is_integer()),
                k + " 非法",
            )
            x[k] = int(n) if typ == "整数" else n
    return x


def index(df, k):
    require(not df[k].duplicated().any(), k + " 重复，请按批次提供唯一版本")
    return {x[k]: x for x in df.to_dict("records")}


def compare(actual, pred, date):
    metrics = []
    for k in [
        "Quantity",
        "Supplier",
        "COO",
        "PODate",
        "ShipmentDate",
        "PalletCount",
        "CBM",
    ]:
        pairs = [
            (actual[x["SKU"]][k], x[k])
            for x in pred
            if x["SKU"] in actual
            and actual[x["SKU"]].get(k) is not None
            and x.get(k) is not None
            and (
                k not in ("Supplier", "COO")
                or (x.get("Quantity") != 0 and actual[x["SKU"]].get("Quantity") != 0)
            )
        ]
        if not pairs:
            continue
        if k in ("Supplier", "COO"):
            metrics.append(
                [k, "一致率", len(pairs), sum(a == b for a, b in pairs) / len(pairs)]
            )
        else:
            err = sum(
                abs((a - b).total_seconds() / 86400 if k.endswith("Date") else a - b)
                for a, b in pairs
            )
            metrics.append(
                [
                    k,
                    "MAE 天" if k.endswith("Date") else "MAE",
                    len(pairs),
                    err / len(pairs),
                ]
            )
            if k == "Quantity" and sum(a for a, b in pairs):
                metrics.append([k, "WAPE", len(pairs), err / sum(a for a, b in pairs)])
    return metrics


def replay(book, batch):
    def records(t):
        frame = book[t]
        if "Batch" in frame:
            frame = frame[frame.Batch == batch]
        return [parse(t, r) for r in frame.to_dict("records")]

    rows = records("Snapshot")
    require(rows and len({r["SKU"] for r in rows}) == len(rows), "每批每商品仅一条快照")
    date = rows[0]["DecisionDate"]
    require(
        all(r["KnownAt"] <= date == r["DecisionDate"] for r in rows),
        "输入晚于决策或批次日期不一致",
    )

    def unique(t, key):
        lst = records(t)
        require(len({x[key] for x in lst}) == len(lst), t + " 重复")
        return {x[key]: x for x in lst}

    p = records("Pallet Specification")
    b = records("Container Specification")
    require(len(p) == len(b) == 1, "每次提供一种托盘和柜型")
    rates = unique("Cost Master", "COO")
    require(
        all(r["Container"] == b[0]["Container"] for r in rates.values()), "费率柜型不符"
    )
    results, data = scenarios(
        rows, unique("Carton Specification", "SKU"), p[0], b[0], rates
    )
    for _, pred, _ in results:
        for x in pred:
            if x["Quantity"]:
                x.update(
                    PODate=date, ShipmentDate=date + pd.Timedelta(weeks=x["发运周"] - 1)
                )
    best = min(
        (r for r in results if r[0]["服务通过"]),
        key=lambda r: r[0]["总相关成本"],
        default=None,
    )
    actual = {}
    for t in ["Purchase History", "Shipment History", "Actual Loading Records"]:
        seen = set()
        for x in records(t):
            sku = x["SKU"]
            require(sku and sku not in seen, t + " 需每批每商品一行，拆单请先核对汇总")
            seen.add(sku)
            a = actual.setdefault(sku, {})
            for k, v in x.items():
                if v is not None:
                    require(k not in a or a[k] == v, "历史字段冲突 " + k)
                    a[k] = v
    return (
        results,
        data,
        best,
        list(actual.values()),
        compare(actual, results[0][1], date),
    )
