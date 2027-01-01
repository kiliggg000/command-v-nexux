"""Demand forecasting v0.4.1. Read-only company data, process-local model."""

import sys, hashlib, math, os, json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from 銷量來源 import TEST_ONLY, SOURCE, read_a, prepare
from 每週預測 import rolling, scores

VERSION = "0.4.1"
NAMES = ["Naive", "MA4", "MA8", "WMA4", "SES", "SBA", "Ridge-W"]
HORIZONS = (1, 4, 8, 12, 16)
CUT = 32
MIN_VALID = 8
HK = ZoneInfo("Asia/Hong_Kong")


def now():
    return datetime.now(HK).isoformat(timespec="seconds")


def metrics(pred, y):
    d = pred - y
    n = len(y)
    total = float(y.sum())
    return dict(
        n=n,
        wape=float(np.abs(d).sum() * 100 / total) if total else None,
        bias=float(d.sum() * 100 / total) if total else None,
        mae=float(np.abs(d).mean()) if n else None,
        rmse=float(np.sqrt((d * d).mean())) if n else None,
    )


def fixed(x):
    """Simple exponential level and SBA; restart on an unobserved week."""
    level = np.zeros(len(x))
    z = level.copy()
    p = level.copy()
    gap = level.copy()
    for v in x.T:
        valid = np.isfinite(v)
        hit = v > 0
        level = np.where(valid, np.where(gap + p == 0, v, 0.3 * v + 0.7 * level), 0.0)
        gap += 1
        z = np.where(hit, np.where(p > 0, 0.2 * v + 0.8 * z, v), z)
        p = np.where(hit, np.where(p > 0, 0.2 * gap + 0.8 * p, gap), p)
        gap[hit] = 0
        for a in (z, p, gap):
            a[~valid] = 0
    return level, 0.9 * z / np.where(p > 0, p, 1.0)


def ridge_fit(x):
    """Pooled ridge regression on scaled lags. Only labels inside the prefix."""
    windows = np.lib.stride_tricks.sliding_window_view(x, 9, axis=1)
    rows = windows[np.isfinite(windows).all(axis=2)]
    if not len(rows):
        return np.full(8, 1 / 8)
    scale = np.maximum(rows[:, :8].mean(axis=1), 1)
    features = rows[:, :8] / scale[:, None]
    target = rows[:, 8] / scale
    # A convex lag blend cannot compound its own growth on recursive rollout.
    beta = np.maximum(
        0, np.linalg.solve(features.T @ features + 10 * np.eye(8), features.T @ target)
    )
    return beta / beta.sum() if beta.sum() > 0 else np.full(8, 1 / 8)


def predict(x, h):
    """n SKU x model x lead. Caller passes only data through the origin."""
    if h < 1 or x.shape[1] < 9:
        raise ValueError("origin")
    ses, sba = fixed(x)
    beta = ridge_fit(x)
    out = np.full((len(x), len(NAMES), h), np.nan)
    out[:, 0] = x[:, [-1]]
    out[:, 4] = ses[:, None]
    out[:, 5] = sba[:, None]
    for i, n, w in [
        (1, 4, None),
        (2, 8, None),
        (3, 4, np.arange(1, 5) / 10),
        (6, 8, beta),
    ]:
        history = np.empty((len(x), h + n))
        history[:, :n] = x[:, -n:]
        for j in range(h):
            lag = history[:, j : j + n]
            y = lag.mean(axis=1) if w is None else (lag * w).sum(axis=1)
            history[:, j + n] = np.maximum(0, y)
        out[:, i] = history[:, n:]
    out[~np.isfinite(x[:, -8:]).all(axis=1)] = np.nan
    return out


def choose(cube, y, cut=CUT):
    # cube[t] uses weeks 1..t, y[:,t] is week t+1
    err = np.abs(cube[12:cut, :, :, 0] - y[:, 12:cut].T[:, :, None])
    ok = np.isfinite(err).all(axis=2)
    count = ok.sum(axis=0)
    sums = np.where(ok[:, :, None], err, 0).sum(axis=0)
    if count.sum() == 0:
        raise ValueError("No calibration data")
    pooled = sums.sum(axis=0).argmin()
    return np.where(count >= MIN_VALID, sums.argmin(axis=1), pooled), count, int(pooled)


def serial(a):
    return [None if not np.isfinite(v) else float(v) for v in a]


def moq_blocks():
    # Scan beyond A:I. Only the original, verified parser can promote a capacity.
    sheet = pd.read_excel(SOURCE, sheet_name="MOQ Sample", header=None, dtype=str)
    heads = [
        i
        for i, row in sheet.iterrows()
        if str(row[1]).strip() == "Supplier" and str(row[2]).strip() == "Item"
    ]
    result = []
    for start, stop in zip(heads, heads[1:] + [len(sheet)]):
        raw = sheet.iloc[start + 1 : stop]
        lines = raw[raw[2].notna()]
        fields = {
            str(v).strip(): int(lines[j].isna().sum())
            for j, v in sheet.loc[start].items()
            if pd.notna(v)
        }
        result.append(dict(header=start + 1, rows=len(lines), nulls=fields))
    return result


class Forecasts:
    def __init__(self):
        a, b, c = read_a()
        d, m = prepare(a, b, c)
        self.hash = hashlib.sha256(SOURCE.read_bytes()).hexdigest()
        self.ids = sorted(d.sku.unique())
        self.idx = {k: i for i, k in enumerate(self.ids)}
        self.m = m.loc[self.ids]
        self.leads = np.ceil(self.m.days.to_numpy() / 7).astype(int)

        def matrix(col):
            return (
                d.pivot(index="sku", columns="week", values=col)
                .reindex(index=self.ids, columns=range(1, 53))
                .to_numpy(float)
            )

        self.y = matrix("sales")
        self.co = matrix("company")
        r = scores(rolling(d))
        baseline = r[r["类型"] == "全部"].values.tolist()
        bad = a[pd.to_numeric(a["Sales Qty (Unit)"]) < 0]
        check = (
            int(d.week.nunique()),
            len(self.ids),
            len(d),
            len(bad),
            int(baseline[0][2]),
            *[round(float(v), 2) for row in baseline for v in row[3:5]],
        )
        if not TEST_ONLY and check != tuple(json.loads(os.environ["PNS_BASELINE"])):
            raise ValueError(f"Baseline mismatch {check}")
        self.base = [
            dict(
                model=row[1],
                n=int(row[2]),
                wape=row[3],
                bias=row[4],
                mae=row[5],
                rmse=row[6],
            )
            for row in baseline
        ]
        self.base[0]["model"] = "MA4"
        n = len(self.ids)
        self.cube = np.full((52, n, len(NAMES), 16), np.nan)
        for t in range(12, 52):
            self.cube[t, :, :, : min(16, 52 - t)] = predict(
                self.y[:, :t], min(16, 52 - t)
            )
        self.choice, self.val_n, self.pooled = choose(self.cube, self.y)
        self.full = predict(self.y, max(16, int(self.leads.max())))
        self.active = self.full[np.arange(n), self.choice].copy()
        self.models = np.array(NAMES, dtype=object)[self.choice]
        fallback = ~np.isfinite(self.active[:, 0]) & np.isfinite(self.y[:, -4:]).all(
            axis=1
        )
        for i in np.flatnonzero(fallback):
            self.models[i] = "MA4*"
            v = list(self.y[i, -4:])
            for j in range(self.active.shape[1]):
                v.append(sum(v[-4:]) / 4)
                self.active[i, j] = v[-1]
        self.models[~np.isfinite(self.active[:, 0])] = None
        self.stamp = now()
        iso = bad[["Item", "Week", "Sales Qty (Unit)"]].values.tolist()
        self.rows = []
        valid = np.isfinite(self.y)
        for i, k in enumerate(self.ids):
            values = self.y[i, valid[i]]
            item = self.m.iloc[i]
            self.rows.append(
                dict(
                    sku=k,
                    dept=str(item["DEPT Name"]),
                    brand=str(item["Brand"]),
                    supplier=str(item.Supplier),
                    coo=str(item.COO),
                    days=int(item.days),
                    lead=int(self.leads[i]),
                    weeks=len(values),
                    missing=int(np.isnan(self.co[i]).sum()),
                    negative=int((~valid[i] & np.isfinite(self.co[i])).sum()),
                    sd=float(values.std()) if len(values) else None,
                    mean=float(values.mean()) if len(values) else None,
                    zero=float((values == 0).mean() * 100) if len(values) else None,
                    model=self.models[i],
                    calibration=int(self.val_n[i]),
                    next4=float(self.active[i, :4].sum()) if self.models[i] else None,
                )
            )
        self.quality = dict(
            baseline=self.base,
            sku=n,
            weeks=int(d.week.nunique()),
            raw=len(a),
            valid=int(valid.sum()),
            missing=int(np.isnan(self.co).sum()),
            complete=int(valid.all(axis=1).sum()),
            available=int(np.isfinite(self.active[:, 0]).sum()),
            fallback=int(fallback.sum()),
            long=int((self.leads > 16).sum()),
            maxLead=int(self.leads.max()),
            isolated=iso,
            hash=self.hash,
            loaded=self.stamp,
            modified=datetime.fromtimestamp(SOURCE.stat().st_mtime, HK).isoformat(
                timespec="seconds"
            ),
            fields=[
                dict(
                    sheet=name,
                    rows=len(frame),
                    nulls={str(k): int(v) for k, v in frame.isna().sum().items()},
                )
                for name, frame in zip(
                    ["Forecast vs Sales Table", "Item Master", "MOQ Sample · A:I"],
                    [a, b, c],
                )
            ],
            blocks=moq_blocks(),
            mapped=int(self.m.Case.count()),
            pooled=NAMES[self.pooled],
            version=VERSION,
        )
        self.summary = {
            (phase, h): self.report(phase, h)
            for phase in ("selection", "test")
            for h in HORIZONS
        }

    def sample(self, phase, h, i=None):
        start, end = {"selection": (12, CUT), "test": (CUT, 52)}[phase]
        if h not in HORIZONS:
            raise ValueError("horizon")
        sl = slice(None) if i is None else slice(i, i + 1)
        p = self.cube[start : end - h + 1, sl, :, :h]
        y = np.lib.stride_tricks.sliding_window_view(
            self.y[sl, start:end], h, axis=1
        ).transpose(1, 0, 2)
        valid = np.isfinite(y).all(axis=2) & np.isfinite(p).all(axis=(2, 3))
        t, k = np.nonzero(valid)
        t += start
        if i is not None:
            k += i
        pred = p[valid]
        obs = y[valid]
        result = {name: pred[:, j, :] for j, name in enumerate(NAMES)}
        if phase == "test":
            result["Selected"] = pred[np.arange(len(k)), self.choice[k], :]
        if h == 1:
            result["company"] = self.co[k, t, None]
        return t, k, obs, result

    def report(self, phase, h, i=None):
        t, k, y, models = self.sample(phase, h, i)
        return dict(
            phase=phase,
            h=h,
            n=len(t),
            sku=len(np.unique(k)),
            scores=[
                dict(
                    model=name,
                    **metrics(v.sum(axis=1), y.sum(axis=1)),
                    last=metrics(v[:, -1], y[:, -1]),
                )
                for name, v in models.items()
            ],
        )

    def detail(self, i):
        return dict(
            **self.rows[i],
            observed=serial(self.y[i]),
            company=serial(self.co[i]),
            historical={
                n: serial(np.r_[np.full(12, np.nan), self.cube[12:, i, j, 0]])
                for j, n in enumerate(NAMES)
            },
            validation=self.report("selection", 1, i),
            future=serial(self.active[i]),
            test={h: self.report("test", h, i) for h in HORIZONS},
        )

    def output(self, i, h):
        """Weekly procurement contract; relative weeks, not confirmed calendar weeks."""
        if h < 1 or h > self.active.shape[1]:
            raise ValueError("horizon")
        m = self.models[i]
        return dict(
            sku=self.ids[i],
            unit="EA",
            origin="2025-W52",
            generated_at=self.stamp,
            version=VERSION,
            dataset_sha256=self.hash,
            source="CALCULATED",
            input_source="REAL",
            status=(
                "MISSING"
                if m is None
                else ("PROVISIONAL" if m == "MA4*" else "FORECAST")
            ),
            horizon=h,
            lead_weeks=int(self.leads[i]),
            model=m,
            basis=(
                "insufficient"
                if not m
                else (
                    "fallback"
                    if m == "MA4*"
                    else "sku" if self.val_n[i] >= MIN_VALID else "pooled"
                )
            ),
            total=float(self.active[i, :h].sum()) if m else None,
            weekly=[
                dict(offset=j + 1, units=v)
                for j, v in enumerate(serial(self.active[i, :h]))
            ],
        )
