"""Out-of-sample measures. No outcome flows back to the planning functions."""

from datetime import date, timedelta
from functools import lru_cache
import numpy as np
import pandas as pd
from 需求預測 import SOURCE, CUT, HORIZONS, metrics
from 追單演練 import run
from 演練樣本 import fixture


def div(a, b):
    return a / b if b else None


def matches(q, sku, supplier, coo, when=None):
    return (
        (not q.get("sku") or q["sku"].upper() in sku.upper())
        and (not q.get("supplier") or q["supplier"] == supplier)
        and (not q.get("coo") or q["coo"] == coo)
        and (not when or q["start"] <= when <= q["end"])
    )


def classify(y, asp):
    # Freeze classifications before W33, including the entire value ranking.
    y = y[:, :CUT]
    asp = asp[:, :CUT]
    value = np.where((asp >= 0) & np.isfinite(asp) & np.isfinite(y), y * asp, np.nan)
    v = np.nansum(value, axis=1)
    bucket = np.full(len(y), "?", dtype="U1")
    valid = np.isfinite(value).sum(axis=1) >= 8
    ids = np.flatnonzero(valid)
    ids = ids[np.argsort(-v[ids], kind="stable")]
    if v[ids].sum() > 0:
        prior = (np.cumsum(v[ids]) - v[ids]) / v[ids].sum()
        bucket[ids] = np.where(prior < 0.8, "A", np.where(prior < 0.95, "B", "C"))
    out = []
    for i, row in enumerate(y):
        hist = row[np.isfinite(row)]
        if len(hist) < 8:
            out.append(("?", "?", "unknown"))
            continue
        cv = div(float(hist.std()), float(hist.mean()))
        xyz = "Z" if cv is None or cv > 1 else "Y" if cv > 0.5 else "X"
        kind = (
            "zero"
            if not hist.sum()
            else (
                "intermittent"
                if (hist == 0).mean() >= 0.25
                else "variable" if xyz == "Z" else "regular"
            )
        )
        out.append((str(bucket[i]), xyz, kind))
    return out


class Evaluation:
    def __init__(self, f):
        self.f = f
        t = pd.read_excel(
            SOURCE,
            sheet_name="Forecast vs Sales Table",
            usecols=["Item", "Week", "ASP"],
            dtype={"Item": str},
        )
        t.Item = t.Item.str.strip()
        t.Week = pd.to_numeric(t.Week)
        t.ASP = pd.to_numeric(t.ASP, errors="coerce")
        self.types = classify(
            f.y,
            t.pivot(index="Item", columns="Week", values="ASP")
            .reindex(index=f.ids, columns=range(1, 53))
            .to_numpy(float),
        )
        self.weeks = np.array(
            [date.fromisocalendar(2025, w, 1).isoformat() for w in range(1, 53)]
        )

    @lru_cache(3)
    def sample(self, h):
        t, k, y, models = self.f.sample("test", h)
        return t, k, y.sum(1), {n: v.sum(1) for n, v in models.items()}

    def forecast(self, q):
        h = q["h"]
        if h not in HORIZONS:
            raise ValueError("h")
        t, k, y, m = self.sample(h)
        ids = np.array(
            [
                matches(q, r["sku"], r["supplier"], r["coo"])
                and (not q.get("kind") or q["kind"] == self.types[i][2])
                for i, r in enumerate(self.f.rows)
            ]
        )
        valid = (
            ids[k]
            & (self.weeks[t] >= q["start"])
            & (self.weeks[t + h - 1] <= q["end"])
            & np.isfinite(y)
        )
        for v in m.values():
            valid &= np.isfinite(v)
        scores = [dict(model=n, **metrics(v[valid], y[valid])) for n, v in m.items()]
        naive = next(s["wape"] for s in scores if s["model"] == "Naive")
        for a in scores:
            a["fva"] = (
                naive - a["wape"]
                if naive is not None and a["wape"] is not None
                else None
            )
        selected = m["Selected"][valid]
        obs = y[valid]
        idx = k[valid]
        group = q.get("group", "abc")

        def key(i):
            a, x, d = self.types[i]
            return {
                "abc": a + x,
                "kind": d,
                "supplier": self.f.rows[i]["supplier"],
                "coo": self.f.rows[i]["coo"],
                "sku": self.f.ids[i],
            }[group]

        df = pd.DataFrame(
            dict(
                label=[key(i) for i in idx],
                sku=idx,
                y=obs,
                err=abs(obs - selected),
                signed=selected - obs,
                naive=abs(obs - m["Naive"][valid]),
            )
        )
        groups = []
        for label, z in df.groupby("label"):
            total = z.y.sum()
            groups.append(
                dict(
                    label=label,
                    n=len(z),
                    sku=int(z.sku.nunique()),
                    bias=div(float(z.signed.sum()) * 100, float(total)),
                    mae=float(z.err.mean()),
                    rmse=float(np.sqrt((z.err**2).mean())),
                    sales=float(total),
                    wape=div(float(z.err.sum()) * 100, float(total)),
                    fva=div(float(z.naive.sum() - z.err.sum()) * 100, float(total)),
                )
            )
        groups.sort(key=lambda a: -a["sales"])
        trend = []
        for week in np.unique(t[valid]):
            mask = valid & (t == week)
            trend.append(
                dict(week=int(week) + 1, **metrics(m["Selected"][mask], y[mask]))
            )
        return dict(
            period=[str(self.weeks[t[valid].min()]),str(self.weeks[t[valid].max()+h-1])] if valid.any() else [],
            scores=scores,
            groups=groups,
            trend=trend,
            sku=len(set(idx)),
            n=len(idx),
            h=h,
        )


def score_decisions(events):
    # Each event represents one frozen review opportunity, including explicit zero orders.
    unique = {}
    for a in events:
        if any(
            v is not None
            and (type(v) not in (float, int) or not np.isfinite(v) or v < 0)
            for v in (a.get("actual"), a.get("pred"))
        ):
            raise ValueError("quantity")
        key = a["id"]
        if key in unique and unique[key] != a:
            raise ValueError("conflicting event")
        unique[key] = a
    complete = [a for a in unique.values() if a["complete"]]
    valid = [
        a for a in complete if a.get("actual") is not None and a.get("pred") is not None
    ]
    yes = [a for a in valid if a["pred"] > 0]
    positive = [a for a in valid if a["actual"] > 0]
    both = [a for a in yes if a["actual"] > 0]
    times = [abs(a["days"]) for a in both if a.get("days") is not None]
    sup = [a["same"] for a in both if a.get("same") is not None]
    legal = [a["legal"] for a in yes if a.get("legal") is not None]
    metrics = dict(
        coverage=(len(complete), len(unique)),
        agreement=(
            sum((a["pred"] > 0) == (a["actual"] > 0) for a in valid),
            len(valid),
        ),
        precision=(len(both), len(yes)),
        recall=(len(both), len(positive)),
        f1=(2 * len(both), len(yes) + len(positive)),
        wape=(
            sum(abs(a["pred"] - a["actual"]) for a in valid),
            sum(a["actual"] for a in valid),
        ),
        timing=(sum(times), len(times)),
        supplier=(sum(sup), len(sup)),
        compliance=(sum(legal), len(legal)),
    )
    return dict(
        n=len(valid),
        negative=len(valid) - len(positive),
        metrics=[
            dict(key=k, num=a, den=b, value=div(a, b)) for k, (a, b) in metrics.items()
        ],
    )


@lru_cache(1)
def drill_events():
    z = run(fixture())["auto"]

    def index(rows):
        out = {}
        for r in rows:
            k = r["Batch"], r["SKU"]
            if k in out and out[k] != r:
                raise ValueError("duplicate")
            out[k] = r
        return out

    # outcomes() has already joined split shipments to the unique PO line.
    truth = index(z["actual"])
    pred = index(z["pred"])
    events = []
    for a in z["snapshots"]:
        k = a["Batch"], a["SKU"]
        x = truth.get(k, {})
        p = pred.get(k, {})
        when = pd.Timestamp(a["At"]).tz_convert("Asia/Hong_Kong").date().isoformat()
        e = dict(
            id="/".join(k),
            date=when,
            sku=k[1],
            supplier=x.get("Supplier"),
            coo=x.get("COO"),
            complete=a["complete"],
            pred=p.get("Quantity"),
            actual=x.get("Quantity"),
        )
        if p.get("PODate") and x.get("PODate"):
            e["days"] = (p["PODate"] - x["PODate"]).total_seconds() / 86400
        if (
            "Supplier" in p.get("预测字段", [])
            and x.get("Supplier")
            and p.get("Supplier")
        ):
            e["same"] = p["Supplier"] == x["Supplier"]
        if p.get("CasePack") and p.get("MOQ") is not None:
            e["legal"] = p["Quantity"] % p["CasePack"] == 0 and p["Cases"] >= p["MOQ"]
        events.append(e)
    return events


def decisions(q):
    events = [
        r
        for r in drill_events()
        if matches(q, r["sku"], r["supplier"], r["coo"], r["date"])
    ]
    return dict(events=events, **score_decisions(events))
