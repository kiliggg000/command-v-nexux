import pandas as pd
import numpy as np


def rolling(d):
    x = d.copy()
    g = x.groupby("sku")
    x["ma4"] = g.sales.transform(lambda s: s.shift().rolling(4).mean()).where(
        x.week - g.week.shift(4) == 4
    )
    return x


def future(d):
    tail = d[d.week >= 49].groupby("sku").sales.agg(["count", "mean"])
    return tail.loc[tail["count"] == 4, "mean"]


def scores(d):
    z = d.dropna(subset=["ma4", "company", "sales"])
    rows = []
    for label, t in [("全部", z), *z.groupby("kind")]:
        for col in ["ma4", "company"]:
            e = t[col] - t.sales
            s = t.sales.sum()
            rows.append(
                [
                    label,
                    col,
                    len(e),
                    100 * e.abs().sum() / s if s else None,
                    100 * e.sum() / s if s else None,
                    e.abs().mean(),
                    np.sqrt((e**2).mean()),
                ]
            )
    return pd.DataFrame(
        rows, columns=["类型", "基线", "样本", "WAPE %", "Bias %", "MAE", "RMSE"]
    )
