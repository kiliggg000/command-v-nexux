import hashlib
import os
from pathlib import Path
import pandas as pd

# The provided workbook is never committed. Set NEXUX_WORKBOOK to its local path
# (and optionally NEXUX_WORKBOOK_MD5 to the expected checksum before reading).
SOURCE = (
    Path(os.environ["NEXUX_WORKBOOK"])
    if os.environ.get("NEXUX_WORKBOOK")
    else Path("PROVIDED_WORKBOOK_NOT_CONFIGURED.xlsx")
)
EXPECTED_MD5 = os.environ.get("NEXUX_WORKBOOK_MD5")


def read_a():
    if EXPECTED_MD5 and hashlib.md5(SOURCE.read_bytes()).hexdigest() != EXPECTED_MD5:
        raise ValueError("版本未核验")
    with pd.ExcelFile(SOURCE) as book:
        return [
            book.parse(name, usecols=cols, dtype=str)
            for name, cols in [
                ("Forecast vs Sales Table", "A:G"),
                ("Item Master", "A:L"),
                ("MOQ Sample", "A:I"),
            ]
        ]


def read_b(*args):
    raise ValueError("Dataset B 尚未授权或映射")


def weekly(d):
    d = d.rename(
        columns={
            "Item": "sku",
            "Week": "week",
            "Forecast Type": "kind",
            "Forecast Qty (Unit)": "company",
            "Sales Qty (Unit)": "sales",
        }
    ).copy()
    if not {"sku", "week", "kind", "company", "sales"} <= set(d) or d.empty:
        raise ValueError("周表字段缺失")
    for k in ["sku", "kind"]:
        d[k] = d[k].astype("string").str.strip().replace("", pd.NA)
    for k in ["week", "company", "sales"]:
        d[k] = pd.to_numeric(d[k], errors="coerce")
    if (
        d[["sku", "week", "kind", "company", "sales"]].isna().any().any()
        or not d.week.isin(range(1, 53)).all()
        or d.duplicated(["sku", "week"]).any()
        or (d.company < 0).any()
        or d[["sales", "company"]].abs().isin([float("inf")]).any().any()
    ):
        raise ValueError("缺值、重复 SKU 周、非法周或数量")
    d.loc[d.sales < 0, "sales"] = float("nan")
    return d.sort_values(["sku", "week"])


def approved_csv(file):
    return weekly(pd.read_csv(file, dtype=str))


def prepare(a, b, c):
    d = weekly(a)
    m = b.set_index("Item Code", verify_integrity=True).rename(
        columns={"Leadtime (Days)": "days"}
    )
    if (
        not set(d.sku) <= set(m.index)
        or m[["Supplier", "COO", "days"]].isna().any().any()
    ):
        raise ValueError("主数据映射不完整")
    m["days"] = pd.to_numeric(m.days)
    if ((m.days < 0) | (m.days % 1 != 0)).any():
        raise ValueError("交期异常")
    caps = c.iloc[:, 8].str.extract(r"^(\d+) Cases$")[0]
    sample = (
        c.assign(cap=caps)
        .dropna(subset=["cap"])
        .set_index("Item", verify_integrity=True)
    )
    matched = m.join(sample[["Supplier", "Case", "cap"]], rsuffix="_sample")
    ok = matched.Supplier.eq(matched.Supplier_sample)
    matched.loc[~ok, ["Case", "cap"]] = None
    return d, matched
