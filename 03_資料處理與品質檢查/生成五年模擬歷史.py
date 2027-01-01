#!/usr/bin/env python3
"""Generate five years of mock history (2021-2025 demand, 2020-2025 orders, 2021-2025 costing)
derived from the provided competition workbook.

Source of truth for 2025: 'Forecast vs Sales Table', 'Item Master' and the MOQ Sample blocks of
the provided xlsx. Everything before 2025 is generated backwards from that anchor with seeded
manipulations (trend, seasonality, promo blocks, launch/delist lifecycle, noise, price/cost
inflation). Orders come from a simulated incumbent planner that orders off its own (PnS-style)
forecast; costs come from explicit rate tables.

Usage:
    python 03_資料處理與品質檢查/生成五年模擬歷史.py            # full run
    python 03_資料處理與品質檢查/生成五年模擬歷史.py --limit 80  # quick subset (testing)
    python 03_資料處理與品質檢查/生成五年模擬歷史.py --verify-only --out mock_history_5y
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
for _p in sorted(ROOT.iterdir()):
    if _p.is_dir() and _p.name[:2].isdigit():
        sys.path.insert(0, str(_p))

from 規劃共用工具 import sha256_file  # noqa: E402
import MOQ規則導入服務 as ingest  # noqa: E402

# The provided workbook is never committed; point NEXUX_WORKBOOK at a local copy.
DEFAULT_SOURCE = (Path(os.environ["NEXUX_WORKBOOK"])
                  if os.environ.get("NEXUX_WORKBOOK")
                  else ROOT.parent / "provided_workbook.xlsx")
DEFAULT_OUT = ROOT / "mock_history_5y"
SEED = 20261230

YEARS = [2021, 2022, 2023, 2024, 2025]
SIM_YEARS = [2020] + YEARS          # 2020 is warm-up only (orders, opening stock)
WEEKS = 52
T_SIM = len(SIM_YEARS) * WEEKS      # 312 simulated weeks: 2020W01 .. 2025W52
T_OUT = len(YEARS) * WEEKS          # 260 reported weeks: 2021W01 .. 2025W52
T_OFFSET = 51                       # t (1-based) = sim_index - 51, so 2021W01 -> t=1

# --------------------------------------------------------------------------- assumptions
# Generic synthetic defaults chosen for the generator. None of them is taken from the sponsor's
# data, workbook or materials: there is no per-BU margin table and no per-year cost-rate table.
# Change the single values here (or override in a local copy) to explore another regime.
DEFAULT_MARGIN = 0.28               # gross margin (retail ASP -> WAC) for every BU; SKU deviation +-2.5pp
# Annual category growth (2021 -> 2025); used backwards.
BU_GROWTH = {"15": 0.030, "16": 0.035, "17": 0.045, "18": 0.025, "20": 0.015,
             "21": 0.015, "26": 0.040, "27": 0.035, "10": 0.030}
DEFAULT_GROWTH = 0.030

ASP_INDEX = {2020: 0.907, 2021: 0.925, 2022: 0.945, 2023: 0.965, 2024: 0.982, 2025: 1.0}
POG_INDEX = {2020: 0.905, 2021: 0.923, 2022: 0.943, 2023: 0.962, 2024: 0.981, 2025: 1.0}
COST_INDEX = {2020: 0.835, 2021: 0.865, 2022: 0.905, 2023: 0.945, 2024: 0.975, 2025: 1.0, 2026: 1.03}

FREIGHT_YEAR_FACTOR = {2020: 1.15, 2021: 1.30, 2022: 1.55, 2023: 1.20, 2024: 1.05, 2025: 1.00, 2026: 1.02}
FREIGHT_BASE_2025 = {  # HKD per 20ft container, 2025 level
    "China": 6500, "Hong Kong": 4500, "Macau": 5000, "Taiwan, Province Of China": 6800,
    "Viet Nam": 6500, "Malaysia": 6500, "Thailand": 6500, "Indonesia": 6800,
    "Philippines": 6500, "Singapore": 6000, "Japan": 9000, "Korea,Republic Of": 9000,
    "India": 9500, "Sri Lanka": 9500, "Australia": 11500, "New Zealand": 11500, "Tonga": 13000,
    "United Kingdom": 21000, "France": 21000, "Italy": 21000, "Spain": 21000, "Germany": 21000,
    "Netherlands": 21000, "Belgium": 21000, "Greece": 21000, "Ireland": 21000, "Estonia": 21000,
    "Hungary": 21000, "Denmark": 21000, "Switzerland": 21000, "Portugal": 21000, "Sweden": 21000,
    "Austria": 21000, "Slovakia, Slovak Republic": 21000, "Slovenia": 21000, "Turkey": 19000,
    "Russian Federation": 19000, "United States": 23000, "Canada": 23000, "Chile": 20000,
    "Argentina": 20000, "Peru": 20000, "Guatemala": 20000, "South Africa": 17000, "Egypt": 17000,
    "United Arab Emirates": 16000, "Israel": 16000, "Morocco": 16000, "Niger": 17000, "Multiple": 16000,
}
DEFAULT_FREIGHT = 16000
HANDLING_PER_PALLET = 150.0        # HKD per pallet
HOLDING_ANNUAL_PCT = 0.18          # annual holding cost as a share of WAC
ORDER_COST = 500.0                 # HKD per purchase order
WASTE_PCT = 0.015                  # waste as a share of received WAC
GOODWILL_PCT = 0.25
TIER_MULT = {"critical": 3.0, "normal": 1.0, "low": 0.5}
DEFAULT_PALLET_CASES = 100.0
DEFAULT_CONTAINER_CASES = 850.0
SERVICE_SAFETY_WEEKS = 1            # incumbent planner keeps 1 week of safety cover
PNES_BIAS_MEAN, PNES_BIAS_SD = 0.05, 0.24   # per-SKU bias spread matches the 2025 forecast dispersion
PNES_BIAS_CLIP = (-0.45, 0.80)
PNES_NOISE_SD = 0.11
LAUNCH_PROBS = (("pre2021", 0.87), ("2022", 0.05), ("2023", 0.04), ("2024", 0.04))
DELIST_2025_SHARE = 0.60            # of dead-in-2025 SKUs, 60% stopped selling in 2025, 40% in 2024
PAD = 40                            # forecast extension weeks beyond the last observed week


def _num(x, default=None):
    if x is None or x == "":
        return default
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def load_source(path: str):
    """Parse the workbook with the app's own ingest service (same rules the app uses)."""
    d = ingest.discover(path)
    master = d["master"]
    sales = d["sales"]
    master_map = {m["sku"]: m for m in master}
    rules = []
    for b in d["blocks"]:
        kind = b.get("suggested_kind") or ""
        scope = b.get("scope_type") or "supplier"
        if not kind or kind == "unclassified":
            continue
        rs, _issues = ingest.extract_rules(b, kind, scope, master_map, "MOCK5Y", "mock",
                                           os.path.basename(path))
        rules.extend(r.to_dict() for r in rs)
    return master, sales, rules


def generate(source: str, out_dir: str, limit: int | None = None, seed: int = SEED) -> dict:
    t_start = time.time()
    rng = np.random.default_rng(seed)
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    master, sales, rules = load_source(source)
    if limit:
        master = master[:limit]
    skus = [m["sku"] for m in master]
    n = len(skus)
    idx = {s: i for i, s in enumerate(skus)}
    bu = np.array([m.get("bu") or "" for m in master])
    dept = np.array([m.get("dept") or "" for m in master])
    brand = np.array([str(m.get("brand") or "") for m in master])
    supplier = np.array([m.get("supplier") or "" for m in master])
    coo = np.array([m.get("coo") or "" for m in master])
    case_pack = np.array([max(1, int(math.ceil(_num(m.get("case_pack"), 1.0) or 1.0))) for m in master], dtype=np.int64)
    lead_days = np.array([_num(m.get("lead_days"), 7.0) or 7.0 for m in master], dtype=float)
    L = np.maximum(1, np.ceil(lead_days / 7.0)).astype(np.int64)

    src25 = [r for r in sales if r["sku"] in idx]
    source_2025 = {
        "rows": len(src25),
        "sales": float(sum(float(r["sales_qty"]) for r in src25 if r["sales_qty"] != "")),
        "forecast": float(sum(float(r["forecast_qty"]) for r in src25 if r["forecast_qty"] != "")),
    }

    # ------------------------------------------------------------ 2025 anchor matrices
    qty25 = np.full((n, WEEKS), np.nan)
    fc25 = np.full((n, WEEKS), np.nan)
    asp25 = np.full((n, WEEKS), np.nan)
    pog25 = np.full((n, WEEKS), np.nan)
    has25 = np.zeros((n, WEEKS), dtype=bool)
    promo25 = np.zeros((n, WEEKS), dtype=bool)
    for r in sales:
        i = idx.get(r["sku"])
        if i is None:
            continue
        w = int(r["week"]) - 1
        has25[i, w] = True
        if r["sales_qty"] != "":
            qty25[i, w] = float(r["sales_qty"])
        if r["forecast_qty"] != "":
            fc25[i, w] = float(r["forecast_qty"])
        if r["asp"] != "":
            asp25[i, w] = float(r["asp"])
        if r["pog"] != "":
            pog25[i, w] = float(r["pog"])
        promo25[i, w] = r["kind"] == "Promotion"

    def masked_mean(a, mask):
        cnt = mask.sum(axis=1)
        s = np.where(mask, np.nan_to_num(a, nan=0.0), 0.0).sum(axis=1)
        return np.where(cnt > 0, s / np.maximum(cnt, 1), np.nan), cnt

    normal_mask = has25 & ~promo25
    lev_n, cnt_n = masked_mean(qty25, normal_mask)
    lev_a, _ = masked_mean(qty25, has25)
    level25 = np.nan_to_num(np.where(cnt_n >= 4, lev_n, lev_a), nan=0.0)

    mn = np.nan_to_num(lev_n, nan=0.0)
    var = np.where(normal_mask, (np.nan_to_num(qty25, nan=0.0) - mn[:, None]) ** 2, 0.0).sum(axis=1) / np.maximum(cnt_n - 1, 1)
    cv = np.where((cnt_n >= 8) & (mn > 0), np.sqrt(var) / np.maximum(mn, 1e-9), 0.45)
    cv = np.clip(cv, 0.15, 0.75)

    asp_pos = np.where(has25 & (asp25 > 0), asp25, np.nan)
    asp_base, _ = masked_mean(asp_pos, ~np.isnan(asp_pos))
    pog_base, _ = masked_mean(pog25, has25)
    pog_base = np.nan_to_num(pog_base, nan=0.0)
    total25 = np.nansum(qty25, axis=1)
    dead = total25 <= 0

    # promo runs, lifts and promo ASP ratios observed in 2025
    run_lengths = []
    lift25 = np.full(n, np.nan)
    asp_ratio25 = np.full(n, np.nan)
    has_promo25 = promo25.any(axis=1)
    all_promo25 = (promo25 & has25).sum(axis=1) == np.maximum(has25.sum(axis=1), 1)
    for i in range(n):
        if not has25[i].any():
            continue
        p = promo25[i] & has25[i]
        runs, j = [], 0
        while j < WEEKS:
            if p[j]:
                k = j
                while k + 1 < WEEKS and p[k + 1]:
                    k += 1
                runs.append((j, k))
                run_lengths.append(k - j + 1)
                j = k + 1
            else:
                j += 1
        q = np.nan_to_num(qty25[i], nan=0.0)
        ratios = []
        for a, b in runs:
            near = [w for w in range(max(0, a - 4), min(WEEKS, b + 5)) if normal_mask[i, w]]
            if len(near) >= 2 and q[a:b + 1].mean() > 0 and q[near].mean() > 0:
                ratios.append(q[a:b + 1].mean() / q[near].mean())
        if ratios:
            lift25[i] = float(np.clip(np.median(ratios), 0.75, 3.5))
        pa = asp25[i][p & (asp25[i] > 0)]
        na = asp25[i][normal_mask[i] & (asp25[i] > 0)]
        if len(pa) and len(na) and na.mean() > 0:
            asp_ratio25[i] = float(np.clip(pa.mean() / na.mean(), 0.80, 1.02))
    run_lengths_clipped = np.clip(np.array(run_lengths or [4]), 1, 30)

    # dept / BU medians used for dead-in-2025 SKUs and any missing ASP
    dfm = pd.DataFrame({"dept": dept, "bu": bu, "level": level25, "asp": asp_base})
    live_rows = dfm[(dfm["level"] > 0) & dfm["asp"].notna()]
    dept_level = live_rows.groupby("dept")["level"].median()
    dept_asp = live_rows.groupby("dept")["asp"].median()
    bu_level = live_rows.groupby("bu")["level"].median()
    bu_asp = live_rows.groupby("bu")["asp"].median()
    glob_level = float(live_rows["level"].median()) if len(live_rows) else 1.0
    glob_asp = float(live_rows["asp"].median()) if len(live_rows) else 1.0

    dead_level = np.zeros(n)
    dead_asp = np.full(n, glob_asp)
    delist = np.full(n, 9999, dtype=int)
    for i in np.where(dead)[0]:
        dl = dept_level.get(dept[i], bu_level.get(bu[i], glob_level))
        da = dept_asp.get(dept[i], bu_asp.get(bu[i], glob_asp))
        dead_level[i] = float(dl) * rng.uniform(0.25, 0.90)
        dead_asp[i] = float(da)
        delist[i] = 2025 if rng.random() < DELIST_2025_SHARE else 2024
    last_sales_year = np.where(dead, delist - 1, 2025)

    # lifecycle: pre-2021 / launch 2022-2024 / launch 2025 (partial 2025 rows)
    launch = np.zeros(n, dtype=int)      # 0 == existed before 2021
    first_week = np.ones(n, dtype=int)
    new25 = has25.any(axis=1) & (has25.sum(axis=1) < WEEKS)
    first25 = np.where(has25.any(axis=1), has25.argmax(axis=1) + 1, 1)
    names = [p[0] for p in LAUNCH_PROBS]
    probs = [p[1] for p in LAUNCH_PROBS]
    for i in range(n):
        if dead[i]:
            continue
        if new25[i]:
            launch[i] = 2025
            first_week[i] = int(first25[i])
            continue
        pick = names[int(rng.choice(len(names), p=probs))]
        if pick == "pre2021":
            launch[i] = 0
        else:
            launch[i] = int(pick)
            first_week[i] = int(rng.integers(1, 21))
    active_from = np.where(launch == 0, 2020, launch)

    g_bu = np.array([BU_GROWTH.get(b, DEFAULT_GROWTH) for b in bu])
    g_sku = np.clip(g_bu + rng.normal(0, 0.025, n), -0.04, 0.12)

    asp_ref = np.where(dead, dead_asp, asp_base)
    asp_ref = np.where(np.isnan(asp_ref), glob_asp, asp_ref)

    # per-year level, ASP, POG (index 0 == 2020 ... 5 == 2025)
    level_year = np.zeros((n, len(SIM_YEARS)))
    asp_year = np.zeros((n, len(SIM_YEARS)))
    pog_year = np.zeros((n, len(SIM_YEARS)))
    for yi, yr in enumerate(SIM_YEARS):
        anchor = np.where(dead, last_sales_year, 2025)
        lv = np.where(dead, dead_level, level25) / (1.0 + g_sku) ** np.maximum(0, anchor - yr)
        level_year[:, yi] = np.where(dead & (yr > last_sales_year), 0.0, lv)
        asp_year[:, yi] = asp_ref * ASP_INDEX[yr] * rng.normal(1.0, 0.015, n)
        pog_year[:, yi] = np.where(dead, 0.0, pog_base) * POG_INDEX[yr] * rng.normal(1.0, 0.03, n)

    # seasonality from the 2025 weekly totals (smoothed, mean 1)
    wk_tot = np.nansum(np.where(has25, qty25, 0.0), axis=0)
    if wk_tot.sum() <= 0:
        season = np.ones(WEEKS)
    else:
        season = wk_tot / wk_tot.mean()
        season = (season + np.roll(season, 1) + np.roll(season, -1)) / 3.0
        season = season / season.mean()
    shock = {yr: rng.normal(1.0, 0.035, WEEKS) for yr in SIM_YEARS if yr != 2025}

    # ------------------------------------------------------------ promo plans 2020-2024
    promo_all = np.zeros((n, T_SIM), dtype=bool)
    lift_all = np.ones((n, T_SIM))
    for yi, yr in enumerate(SIM_YEARS):
        if yr == 2025:
            continue
        t0 = yi * WEEKS
        for i in range(n):
            if yr < active_from[i] or (dead[i] and yr > last_sales_year[i]):
                continue
            if np.isnan(lift25[i]):
                li = float(np.clip(np.exp(rng.normal(math.log(1.35), 0.30)), 1.0, 3.0))
            else:
                li = float(np.clip(lift25[i] * math.exp(rng.normal(0, 0.12)), 0.7, 3.5))
            if all_promo25[i] and rng.random() < 0.7:      # permanently promoted items
                promo_all[i, t0:t0 + WEEKS] = True
                lift_all[i, t0:t0 + WEEKS] = li
                continue
            n_blocks = 0
            if has_promo25[i]:
                n_blocks = 1 if rng.random() < 0.55 else 2
            elif rng.random() < 0.10:
                n_blocks = 1
            if n_blocks == 0:
                continue
            for _ in range(n_blocks):
                ln = int(rng.choice(run_lengths_clipped)) if has_promo25[i] else int(rng.integers(2, 9))
                ln = min(ln, 30)
                st = int(rng.integers(1, WEEKS - ln + 2))
                promo_all[i, t0 + st - 1: t0 + st - 1 + ln] = True
                lift_all[i, t0 + st - 1: t0 + st - 1 + ln] = li
    promo_all[:, 260:312] = promo25
    lift_all[:, 260:312] = 1.0

    # ------------------------------------------------------------ demand 2020-2024 + 2025 anchor
    has_all = np.zeros((n, T_SIM), dtype=bool)
    qty_all = np.full((n, T_SIM), np.nan)
    asp_all = np.full((n, T_SIM), np.nan)
    pog_all = np.zeros((n, T_SIM))
    weeks = np.arange(1, WEEKS + 1)
    asp_ratio_eff = np.where(np.isnan(asp_ratio25), 0.95, asp_ratio25)
    for yi, yr in enumerate(SIM_YEARS):
        if yr == 2025:
            continue
        t0 = yi * WEEKS
        active = active_from <= yr
        start_w = np.where(active_from == yr, first_week, 1)
        valid = active[:, None] & (weeks[None, :] >= start_w[:, None])
        ramp = np.where((active_from == yr)[:, None],
                        np.clip(0.35 + 0.65 * (weeks[None, :] - start_w[:, None] + 1) / 10.0, 0.0, 1.0), 1.0)
        pm = promo_all[:, t0:t0 + WEEKS]
        base = (level_year[:, yi][:, None] * season[None, :] * ramp
                * np.where(pm, lift_all[:, t0:t0 + WEEKS], 1.0) * shock[yr][None, :])
        sigma = cv[:, None]
        noise = np.exp(rng.normal(-0.5 * sigma ** 2, sigma, (n, WEEKS)))
        q = np.where(valid, np.floor(np.maximum(0.0, base * noise) + 0.5), np.nan)
        asp_w = (asp_year[:, yi][:, None] * rng.normal(1.0, 0.03, (n, WEEKS))
                 * np.where(pm, asp_ratio_eff[:, None], 1.0))
        asp_w = np.where(valid, np.round(asp_w, 4), np.nan)
        pog_w = np.where(valid & (pog_year[:, yi][:, None] > 0),
                         np.maximum(0.0, np.floor(pog_year[:, yi][:, None] * rng.normal(1.0, 0.06, (n, WEEKS)) + 0.5)),
                         0.0)
        has_all[:, t0:t0 + WEEKS] = valid
        qty_all[:, t0:t0 + WEEKS] = q
        asp_all[:, t0:t0 + WEEKS] = asp_w
        pog_all[:, t0:t0 + WEEKS] = pog_w
    has_all[:, 260:312] = has25
    qty_all[:, 260:312] = np.where(has25, qty25, np.nan)
    asp_all[:, 260:312] = np.where(has25, asp25, np.nan)
    pog_all[:, 260:312] = np.where(has25, np.nan_to_num(pog25, nan=0.0), 0.0)

    # ------------------------------------------------------------ incumbent (PnS-style) forecast, causal
    bias = np.clip(rng.normal(PNES_BIAS_MEAN, PNES_BIAS_SD, n), *PNES_BIAS_CLIP)
    dem0 = np.nan_to_num(qty_all, nan=0.0)
    fc_past = np.full((n, 260), np.nan)
    for t in range(260):
        valid = has_all[:, t]
        if not valid.any():
            continue
        w = t % WEEKS
        yi = t // WEEKS
        base = level_year[:, yi] * season[w]
        if t >= 4:
            sl = slice(t - 4, t)
            ph = has_all[:, sl]
            cnt = ph.sum(axis=1)
            lag = (dem0[:, sl] * ph).sum(axis=1) / np.maximum(cnt, 1)
            pseas = (season[np.arange(t - 4, t) % WEEKS][None, :] * ph).sum(axis=1) / np.maximum(cnt, 1)
            base = np.where(cnt >= 3, lag * season[w] / np.maximum(pseas, 1e-6), base)
        expected = (base * np.where(promo_all[:, t], lift_all[:, t], 1.0) * (1.0 + bias)
                    * np.exp(rng.normal(-0.5 * PNES_NOISE_SD ** 2, PNES_NOISE_SD, n)))
        fc_past[:, t] = np.where(valid, np.floor(np.maximum(0.0, expected) + 0.5), np.nan)
    fc_all = np.concatenate([fc_past, np.where(has25, fc25, np.nan)], axis=1)

    # ------------------------------------------------------------ rules used by the incumbent planner
    brand_idx: dict[str, list[int]] = {}
    for i, b in enumerate(brand):
        brand_idx.setdefault(b, []).append(i)
    moq_sku = np.zeros(n)
    moq_brand = np.zeros(n)
    mov_brand = np.zeros(n)
    cap_sku = np.full(n, np.nan)
    pallet_sku = np.full(n, np.nan)
    wac_rule = np.full(n, np.nan)
    for r in rules:
        if r.get("status") != "confirmed":
            continue
        rt, sc = r.get("rule_type"), r.get("scope_type")
        try:
            val = float(r.get("value"))
        except (TypeError, ValueError):
            continue
        if rt == "moq" and sc == "sku":
            i = idx.get(r.get("sku") or "")
            if i is not None:
                moq_sku[i] = val
        elif rt == "moq" and sc == "brand":
            for i in brand_idx.get(str(r.get("brand") or ""), []):
                moq_brand[i] = val
        elif rt == "mov" and sc == "brand":
            for i in brand_idx.get(str(r.get("brand") or ""), []):
                mov_brand[i] = val
        elif rt == "max_cases_per_container" and (r.get("container") or "20ft") == "20ft":
            i = idx.get(r.get("sku") or "")
            if i is not None:
                cap_sku[i] = val
        elif rt == "cases_per_pallet":
            i = idx.get(r.get("sku") or "")
            if i is not None:
                pallet_sku[i] = val
        elif rt == "wac":
            i = idx.get(r.get("sku") or "")
            if i is not None:
                wac_rule[i] = val

    margin = np.clip(DEFAULT_MARGIN + rng.normal(0, 0.025, n), 0.10, 0.45)
    wac2025 = np.round(asp_ref * (1.0 - margin), 2)
    wac2025 = np.where(np.isnan(wac_rule), wac2025, wac_rule)
    margin = np.where(np.isnan(wac_rule), margin, 1.0 - wac2025 / np.maximum(asp_ref, 1e-9))
    wac_by_year = {yr: np.round(wac2025 * COST_INDEX[yr], 2) for yr in SIM_YEARS + [2026]}

    # ------------------------------------------------------------ incumbent orders + weekly stock ledger
    # review cadence is set per supplier x COO group (suppliers ship their SKUs on one cycle)
    grp_key = [f"{supplier[i]}||{coo[i]}" for i in range(n)]
    groups: dict[str, list[int]] = {}
    for i, k in enumerate(grp_key):
        groups.setdefault(k, []).append(i)
    R = np.zeros(n, dtype=np.int64)
    offset = np.zeros(n, dtype=np.int64)
    for _k, members in groups.items():
        gl = float(level25[members].sum())
        r = 2 if gl >= 2000 else (3 if gl >= 500 else 4)
        off = int(rng.integers(0, r))
        R[members] = r
        offset[members] = off
    H_inc = L + R + SERVICE_SAFETY_WEEKS

    fc_filled = np.nan_to_num(fc_all, nan=0.0)
    for i in range(n):
        cols = np.where(~np.isnan(fc_all[i]))[0]
        if len(cols) == 0:
            continue
        last = cols[-1]
        tail = fc_filled[i, max(0, last - 3): last + 1].mean()
        fc_filled[i, last + 1:] = tail
    fc_ext = np.concatenate([fc_filled, np.repeat(fc_filled[:, -1:], PAD, axis=1)], axis=1)
    fc_cum = np.concatenate([np.zeros((n, 1)), np.cumsum(fc_ext, axis=1)], axis=1)

    # new items get a pre-launch opening buy so they do not start with zero stock
    launch_sim = np.where(active_from >= 2022, (active_from - 2020) * WEEKS + first_week - 1, -1)
    launch_cases = np.zeros(n, dtype=np.int64)
    for i in np.where(launch_sim >= 0)[0]:
        t0 = int(launch_sim[i])
        fc_win = fc_cum[i, t0 + H_inc[i]] - fc_cum[i, t0]
        launch_cases[i] = int(math.ceil(fc_win / case_pack[i])) if fc_win > 0 else 0

    arrivals = np.zeros((n, T_SIM + PAD + 1), dtype=np.int64)
    for i in np.where(launch_cases > 0)[0]:
        arrivals[i, int(launch_sim[i])] += int(launch_cases[i]) * int(case_pack[i])
    stock = np.zeros(n)
    sold_led = np.zeros((n, T_OUT))
    lost_led = np.zeros((n, T_OUT))
    close_led = np.zeros((n, T_OUT))
    order_chunks = []
    stock_2020_end = None
    for t in range(T_SIM):
        avail = stock + arrivals[:, t]
        dem = np.nan_to_num(qty_all[:, t], nan=0.0)
        sold = np.minimum(dem, avail)
        lost = dem - sold
        stock = avail - sold
        if t >= 52:
            k = t - 52
            sold_led[:, k] = sold
            lost_led[:, k] = lost
            close_led[:, k] = stock
        if t == 51:
            stock_2020_end = stock.copy()
        dec = ((t % WEEKS + 1 + offset) % R) == 0
        if not dec.any():
            continue
        idxs = np.where(dec)[0]
        H = H_inc[idxs]
        fc_win = fc_cum[idxs, t + H] - fc_cum[idxs, t]
        wc = np.cumsum(arrivals[idxs, t + 1: t + 29], axis=1)
        inbound = wc[np.arange(len(idxs)), np.minimum(H - 2, 27)]
        raw = np.maximum(0.0, fc_win - avail[idxs] - inbound)
        cp = case_pack[idxs]
        raw_cases = np.ceil(raw / cp)
        moq_eff = np.where(moq_sku[idxs] > 0, moq_sku[idxs], moq_brand[idxs])
        moq_flag = (raw_cases > 0) & (moq_eff > 0) & (raw_cases < moq_eff)
        after_moq = np.where(moq_flag, moq_eff, raw_cases)
        mov_eff = mov_brand[idxs]
        val = after_moq * cp * wac2025[idxs]
        mov_flag = (after_moq > 0) & (mov_eff > 0) & (val < mov_eff)
        cases = np.where(mov_flag, np.ceil(mov_eff / np.maximum(wac2025[idxs] * cp, 1e-9)), after_moq)
        mask = cases > 0
        if not mask.any():
            continue
        ii = idxs[mask]
        cs = cases[mask].astype(np.int64)
        un = cs * cp[mask]
        at = t + L[ii]
        np.add.at(arrivals, (ii, at), un)
        order_chunks.append(pd.DataFrame({
            "t_sim": np.full(len(ii), t), "sku_idx": ii, "cases": cs, "units": un, "arr_sim": at,
            "moq_applied": moq_flag[mask].astype(int), "mov_applied": mov_flag[mask].astype(int),
            "initial_launch": 0,
        }))

    init_mask = launch_cases > 0
    if init_mask.any():
        ii = np.where(init_mask)[0]
        order_chunks.append(pd.DataFrame({
            "t_sim": launch_sim[ii] - L[ii], "sku_idx": ii, "cases": launch_cases[ii].astype(np.int64),
            "units": launch_cases[ii] * case_pack[ii], "arr_sim": launch_sim[ii],
            "moq_applied": 0, "mov_applied": 0, "initial_launch": 1,
        }))
    odf = pd.concat(order_chunks, ignore_index=True) if order_chunks else pd.DataFrame(
        columns=["t_sim", "sku_idx", "cases", "units", "arr_sim", "moq_applied", "mov_applied", "initial_launch"])
    odf["sku"] = [skus[i] for i in odf["sku_idx"]]
    odf["supplier"] = supplier[odf["sku_idx"]]
    odf["coo"] = coo[odf["sku_idx"]]
    odf["order_year"] = 2020 + odf["t_sim"] // WEEKS
    odf["order_week"] = odf["t_sim"] % WEEKS + 1
    odf["arrival_year"] = 2020 + odf["arr_sim"] // WEEKS
    odf["arrival_week"] = odf["arr_sim"] % WEEKS + 1
    odf["t_order"] = odf["t_sim"] - T_OFFSET
    odf["t_arrival"] = odf["arr_sim"] - T_OFFSET
    odf["is_warmup"] = (odf["order_year"] == 2020).astype(int)
    odf["case_pack"] = case_pack[odf["sku_idx"]]
    odf["lead_days"] = lead_days[odf["sku_idx"]]
    odf["review_weeks"] = R[odf["sku_idx"]]
    odf["wac_hkd"] = np.round(wac2025[odf["sku_idx"]] * odf["order_year"].map(COST_INDEX).astype(float), 2)
    odf["value_hkd"] = (odf["units"] * odf["wac_hkd"]).round(2)

    # purchase order grouping: (order year, order week, supplier, coo)
    odf = odf.sort_values(["order_year", "order_week", "supplier", "coo", "sku"]).reset_index(drop=True)
    key = (odf["order_year"].astype(str) + "|" + odf["order_week"].astype(str) + "|"
           + odf["supplier"] + "|" + odf["coo"])
    codes, _uniques = pd.factorize(key, sort=True)
    odf["po_key"] = codes
    po_meta = (odf[["po_key", "order_year", "order_week", "supplier", "coo"]].drop_duplicates()
               .sort_values(["order_year", "order_week", "supplier", "coo"]).reset_index(drop=True))
    po_meta["seq"] = po_meta.groupby(["order_year", "order_week"]).cumcount() + 1
    po_meta["po_id"] = ("PO-" + po_meta["order_year"].astype(str) + "W"
                        + po_meta["order_week"].map(lambda w: f"{int(w):02d}") + "-"
                        + po_meta["seq"].map(lambda s: f"{int(s):02d}"))
    odf = odf.merge(po_meta[["po_key", "po_id"]], on="po_key", how="left")

    # PO aggregates
    odf["cap_i"] = np.where(np.isnan(cap_sku[odf["sku_idx"]]), DEFAULT_CONTAINER_CASES, cap_sku[odf["sku_idx"]])
    odf["pallet_i"] = np.where(np.isnan(pallet_sku[odf["sku_idx"]]), DEFAULT_PALLET_CASES, pallet_sku[odf["sku_idx"]])
    odf["w_cap"] = odf["cases"] * odf["cap_i"]
    odf["w_arr"] = odf["cases"] * odf["arr_sim"]
    odf["w_pal"] = odf["cases"] / odf["pallet_i"]
    po = odf.groupby("po_id", sort=True).agg(
        order_year=("order_year", "first"), order_week=("order_week", "first"),
        supplier=("supplier", "first"), coo=("coo", "first"),
        lines=("sku", "size"), cases=("cases", "sum"), units=("units", "sum"),
        value_hkd=("value_hkd", "sum"), w_cap=("w_cap", "sum"), w_arr=("w_arr", "sum"),
        w_pal=("w_pal", "sum"))
    po["capacity_cases"] = np.round(po["w_cap"] / po["cases"], 0).astype(int)
    po["containers"] = np.maximum(1, np.ceil(po["cases"] / po["capacity_cases"])).astype(int)
    po["pallets"] = np.maximum(1, np.ceil(po["w_pal"] - 1e-9)).astype(int)
    po["arr_sim"] = np.floor(po["w_arr"] / po["cases"] + 0.5).astype(int)
    po["arrival_year"] = 2020 + po["arr_sim"] // WEEKS
    po["arrival_week"] = po["arr_sim"] % WEEKS + 1
    po["t_order"] = po["order_year"].sub(2021).mul(WEEKS).add(po["order_week"])
    po["t_arrival"] = po["arr_sim"] - T_OFFSET
    po["container_type"] = "20ft"
    po["value_hkd"] = po["value_hkd"].round(2)

    def freight_rate(coo_name: str, year: int) -> float:
        base = FREIGHT_BASE_2025.get(coo_name, DEFAULT_FREIGHT)
        return round(base * FREIGHT_YEAR_FACTOR.get(year, 1.0), 2)

    po["freight_hkd"] = [freight_rate(c, int(y)) * int(k) for c, y, k in
                         zip(po["coo"], po["arrival_year"], po["containers"])]
    po["handling_hkd"] = [HANDLING_PER_PALLET * int(p) for y, p in
                          zip(po["arrival_year"], po["pallets"])]
    po["order_cost_hkd"] = [ORDER_COST for _y in po["arrival_year"]]
    po["po_arrival_year"] = po["arrival_year"]

    odf = odf.merge(po[["cases", "freight_hkd", "handling_hkd", "order_cost_hkd", "po_arrival_year"]]
                    .rename(columns={"cases": "po_cases"}), left_on="po_id", right_index=True, how="left")
    odf["share"] = odf["cases"] / odf["po_cases"]
    odf["freight_share"] = odf["freight_hkd"] * odf["share"]
    odf["handling_share"] = odf["handling_hkd"] * odf["share"]
    odf["order_share"] = odf["order_cost_hkd"] * odf["share"]

    # ------------------------------------------------------------ cost summary per SKU-year
    rec = odf[(odf["arrival_year"] >= 2021) & (odf["arrival_year"] <= 2025)].copy()
    rec["wac_arr"] = wac2025[rec["sku_idx"]] * rec["arrival_year"].map(COST_INDEX).astype(float)
    rec["purchase_cost"] = rec["units"] * rec["wac_arr"]
    rec["waste_cost"] = rec["purchase_cost"] * float(WASTE_PCT)
    p1 = rec.groupby(["sku_idx", "arrival_year"]).agg(
        received_units=("units", "sum"), purchase_cost=("purchase_cost", "sum"),
        waste_cost=("waste_cost", "sum")).reset_index().rename(columns={"arrival_year": "year"})
    pc = odf[(odf["po_arrival_year"] >= 2021) & (odf["po_arrival_year"] <= 2025)]
    p2 = pc.groupby(["sku_idx", "po_arrival_year"]).agg(
        freight_cost=("freight_share", "sum"), handling_cost=("handling_share", "sum"),
        order_cost=("order_share", "sum")).reset_index().rename(columns={"po_arrival_year": "year"})
    cost_parts = p1.merge(p2, on=["sku_idx", "year"], how="outer").fillna(0.0)

    order_units_year = odf.groupby(["sku_idx", "order_year"])["units"].sum().reset_index().rename(
        columns={"order_year": "year", "units": "ordered_units"})

    ss_rows = []
    for yi, yr in enumerate(YEARS):
        sl = slice(yi * WEEKS, (yi + 1) * WEEKS)
        dem_y = np.nansum(np.where(has_all[:, 52 + yi * WEEKS: 52 + (yi + 1) * WEEKS], qty_all[:, 52 + yi * WEEKS: 52 + (yi + 1) * WEEKS], 0.0), axis=1)
        sold_y = sold_led[:, sl].sum(axis=1)
        lost_y = lost_led[:, sl].sum(axis=1)
        sowk_y = (lost_led[:, sl] > 0).sum(axis=1)
        wac_yr = wac_by_year[yr]
        hold_y = close_led[:, sl].sum(axis=1) * wac_yr * HOLDING_ANNUAL_PCT / 52.0
        margin_yr = np.maximum(0.0, asp_year[:, yi] - wac_yr)
        short_y = lost_led[:, sl].sum(axis=1) * margin_yr * (1.0 + GOODWILL_PCT) * TIER_MULT["normal"]
        dfy = pd.DataFrame({
            "sku_idx": np.arange(n), "year": yr, "demand_units": dem_y, "sold_units": sold_y,
            "lost_units": lost_y, "stockout_weeks": sowk_y, "avg_closing_stock_units": close_led[:, sl].mean(axis=1),
            "wac_hkd": wac_yr, "holding_cost": hold_y, "shortage_cost": short_y,
        })
        ss_rows.append(dfy)
    ss = pd.concat(ss_rows, ignore_index=True)
    ss = ss.merge(cost_parts, on=["sku_idx", "year"], how="left")
    ss = ss.merge(order_units_year, on=["sku_idx", "year"], how="left")
    for c in ("received_units", "purchase_cost", "freight_cost", "handling_cost", "order_cost", "waste_cost", "ordered_units"):
        ss[c] = ss[c].fillna(0.0)
    ss["total_cost"] = (ss["purchase_cost"] + ss["freight_cost"] + ss["handling_cost"] + ss["order_cost"]
                        + ss["holding_cost"] + ss["shortage_cost"] + ss["waste_cost"])
    ss["sku"] = [skus[i] for i in ss["sku_idx"]]
    ss["bu"] = [bu[i] for i in ss["sku_idx"]]
    ss["supplier"] = [supplier[i] for i in ss["sku_idx"]]
    ss["coo"] = [coo[i] for i in ss["sku_idx"]]
    ss = ss.sort_values(["year", "sku"]).reset_index(drop=True)

    # ------------------------------------------------------------ yearly summary + PO/orders files
    year_rows = []
    for yr in YEARS:
        y = ss[ss["year"] == yr]
        d = float(y["demand_units"].sum())
        s = float(y["sold_units"].sum())
        yr_po = po[po["arrival_year"] == yr]
        year_rows.append({
            "year": yr, "skus": int((y["demand_units"] > 0).sum()),
            "demand_units": d, "sold_units": s, "lost_units": float(y["lost_units"].sum()),
            "fill_rate": (s / d) if d else None,
            "stockout_weeks": int(y["stockout_weeks"].sum()),
            "stockout_week_share": float(y["stockout_weeks"].sum()) / (WEEKS * max(1, (y["demand_units"] > 0).sum())),
            "avg_closing_stock_units": float(y["avg_closing_stock_units"].mean()),
            "orders": int(len(yr_po)), "containers": int(yr_po["containers"].sum()),
            "purchase_cost": float(y["purchase_cost"].sum()), "freight_cost": float(y["freight_cost"].sum()),
            "handling_cost": float(y["handling_cost"].sum()), "order_cost": float(y["order_cost"].sum()),
            "holding_cost": float(y["holding_cost"].sum()), "shortage_cost": float(y["shortage_cost"].sum()),
            "waste_cost": float(y["waste_cost"].sum()), "total_cost": float(y["total_cost"].sum()),
        })
    ys = pd.DataFrame(year_rows)
    ys["cost_per_unit_sold"] = ys["total_cost"] / ys["sold_units"]

    # opening state 2021
    inbound_2021 = (odf[(odf["order_year"] == 2020) & (odf["arrival_year"] == 2021)]
                    .groupby("sku_idx")["units"].sum())
    opening = pd.DataFrame({
        "sku": skus, "stock_units": np.rint(stock_2020_end).astype(np.int64), "reserved_units": 0,
        "inbound_2021_units": [int(inbound_2021.get(i, 0)) for i in range(n)],
        "wac_hkd": wac_by_year[2021], "as_of_week": 1,
    })

    # ------------------------------------------------------------ write files
    # 1) demand_history.csv (2021-2025, only weeks that exist for the SKU)
    mask = has_all[:, 52:]
    si, ti = np.nonzero(mask)
    t_abs = ti + 52
    t_out = t_abs - T_OFFSET
    year_out = 2020 + t_abs // WEEKS
    week_out = t_abs % WEEKS + 1
    q = qty_all[si, t_abs]
    fc = fc_all[si, t_abs]
    asp = asp_all[si, t_abs]
    pog = pog_all[si, t_abs]
    kind = np.where(promo_all[si, t_abs], "Promotion", "Normal")
    dem = pd.DataFrame({
        "t": t_out, "year": year_out, "week": week_out,
        "sku": [skus[i] for i in si], "kind": kind,
        "sales_qty": pd.array(np.where(np.isnan(q), np.nan, np.rint(q)), dtype="Float64").astype("Int64"),
        "forecast_qty": pd.array(np.where(np.isnan(fc), np.nan, np.rint(fc)), dtype="Float64").astype("Int64"),
        "asp": asp,
        "pog_stores": pd.array(np.where(np.isnan(pog), np.nan, np.rint(pog)), dtype="Float64").astype("Int64"),
    })
    # keep the provided 2025 values untouched; generated years are already rounded
    dem.to_csv(out / "demand_history.csv", index=False, encoding="utf-8")

    # 2) past_orders.csv
    po_cols = ["po_id", "order_year", "order_week", "t_order", "sku", "supplier", "coo", "cases", "units",
               "case_pack", "lead_days", "review_weeks", "arrival_year", "arrival_week", "t_arrival",
               "wac_hkd", "value_hkd", "moq_applied", "mov_applied", "initial_launch", "is_warmup"]
    odf[po_cols].to_csv(out / "past_orders.csv", index=False, encoding="utf-8")

    # 3) purchase_orders.csv
    po_out = po.reset_index()[["po_id", "order_year", "order_week", "t_order", "supplier", "coo",
                               "container_type", "containers", "capacity_cases", "pallets", "lines",
                               "cases", "units", "value_hkd", "arrival_year", "arrival_week", "t_arrival",
                               "freight_hkd", "handling_hkd", "order_cost_hkd"]]
    po_out.to_csv(out / "purchase_orders.csv", index=False, encoding="utf-8")

    # 4) unit_costs.csv
    uc_rows = []
    for yi, yr in enumerate(YEARS):
        uc_rows.append(pd.DataFrame({
            "sku": skus, "year": yr, "bu": bu, "supplier": supplier, "coo": coo,
            "asp_mean_hkd": np.round(asp_year[:, yi], 2),
            "wac_hkd": wac_by_year[yr],
            "gross_margin_pct": np.round(1.0 - wac_by_year[yr] / np.maximum(asp_year[:, yi], 1e-9), 4),
        }))
    pd.concat(uc_rows, ignore_index=True).to_csv(out / "unit_costs.csv", index=False, encoding="utf-8")

    # 5) cost_rates.csv + freight_rates.csv
    cr = pd.DataFrame({
        "year": YEARS, "container_type": "20ft", "currency": "HKD",
        "handling_per_pallet_hkd": [HANDLING_PER_PALLET for _y in YEARS],
        "holding_cost_annual_pct": [HOLDING_ANNUAL_PCT for _y in YEARS],
        "shortage_goodwill_pct": GOODWILL_PCT,
        "stockout_tier_critical_mult": TIER_MULT["critical"],
        "stockout_tier_normal_mult": TIER_MULT["normal"],
        "stockout_tier_low_mult": TIER_MULT["low"],
        "order_cost_per_order_hkd": [ORDER_COST for _y in YEARS],
        "waste_pct_of_wac": [WASTE_PCT for _y in YEARS],
    })
    cr.to_csv(out / "cost_rates.csv", index=False, encoding="utf-8")
    coos = sorted(set(coo))
    fr = pd.DataFrame([{"year": yr, "coo": c, "container_type": "20ft",
                        "freight_per_container_hkd": freight_rate(c, yr)}
                       for yr in YEARS for c in coos])
    fr.to_csv(out / "freight_rates.csv", index=False, encoding="utf-8")

    # 6) cost summaries
    ss_out = ss[["sku", "year", "bu", "supplier", "coo", "demand_units", "sold_units", "lost_units",
                 "stockout_weeks", "ordered_units", "received_units", "avg_closing_stock_units", "wac_hkd",
                 "purchase_cost", "freight_cost", "handling_cost", "order_cost", "holding_cost",
                 "shortage_cost", "waste_cost", "total_cost"]].copy()
    for c in ("demand_units", "sold_units", "lost_units"):
        ss_out[c] = np.rint(ss_out[c]).astype(np.int64)
    for c in ("purchase_cost", "freight_cost", "handling_cost", "order_cost", "holding_cost",
              "shortage_cost", "waste_cost", "total_cost", "avg_closing_stock_units"):
        ss_out[c] = ss_out[c].round(2)
    ss_out.to_csv(out / "cost_summary_sku_year.csv", index=False, encoding="utf-8")
    ys.round(2).to_csv(out / "cost_summary_year.csv", index=False, encoding="utf-8")

    # 7) opening state, master and rules copies
    opening.to_csv(out / "opening_state_2021.csv", index=False, encoding="utf-8")
    mdf = pd.DataFrame(master)[["sku", "bu", "bu_name", "dept", "dept_name", "cls", "brand", "split",
                                "inner", "case_pack", "supplier", "lead_days", "coo"]]
    mdf.to_csv(out / "sku_master.csv", index=False, encoding="utf-8")
    if rules:
        rdf = pd.DataFrame(rules)
        keep = [c for c in ["rule_id", "rule_type", "scope_type", "value", "unit", "supplier", "coo",
                            "brand", "sku", "container", "mix_rule", "effective_from", "effective_to",
                            "source_file", "source_sheet", "source_section", "source_row", "status",
                            "confirmed_by", "note"] if c in rdf.columns]
        rdf[keep].to_csv(out / "rules.csv", index=False, encoding="utf-8")

    # ------------------------------------------------------------ summary + verification
    summary = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "seed": seed, "limit": limit, "source": os.path.abspath(source),
        "source_sha256": sha256_file(source),
        "years_demand": YEARS, "years_orders": [2020] + YEARS,
        "skus": n, "rows": {
            "demand_history": int(len(dem)), "past_orders": int(len(odf)),
            "purchase_orders": int(len(po)), "unit_costs": int(n * len(YEARS)),
            "cost_summary_sku_year": int(len(ss_out)),
        },
        "source_2025": source_2025,
        "totals_by_year": ys.to_dict(orient="records"),
        "assumptions": {
            "margin": DEFAULT_MARGIN, "bu_growth": BU_GROWTH,
            "asp_index": ASP_INDEX, "pog_index": POG_INDEX, "cost_index": COST_INDEX,
            "freight_year_factor": FREIGHT_YEAR_FACTOR,
            "handling_per_pallet": HANDLING_PER_PALLET, "holding_annual_pct": HOLDING_ANNUAL_PCT,
            "order_cost": ORDER_COST, "waste_pct": WASTE_PCT, "goodwill_pct": GOODWILL_PCT,
            "tier_mult": TIER_MULT, "default_pallet_cases": DEFAULT_PALLET_CASES,
            "default_container_cases": DEFAULT_CONTAINER_CASES,
            "incumbent_review_weeks": "per supplier x COO group: 2 if group weekly level>=2000, 3 if >=500, else 4",
            "incumbent_horizon": "L + R + 1 week safety, orders off PnS-style forecast",
            "launch_initial_buy": "new items get H weeks of forecast stock arriving at launch",
            "pns_bias": [PNES_BIAS_MEAN, PNES_BIAS_SD, list(PNES_BIAS_CLIP)], "pns_noise_sd": PNES_NOISE_SD,
            "launch_probs": dict(LAUNCH_PROBS), "delist_2025_share": DELIST_2025_SHARE,
        },
    }
    with open(out / "summary.json", "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2, default=float)

    checks = verify(out)
    summary["checks"] = checks
    with open(out / "summary.json", "w", encoding="utf-8") as fh:
        json.dump(summary, fh, ensure_ascii=False, indent=2, default=float)
    write_readme(out, summary)
    summary["elapsed_s"] = round(time.time() - t_start, 1)
    return summary


def verify(out_dir) -> dict:
    """Reconcile the written files. Raises AssertionError when a check fails."""
    out = Path(out_dir)
    dem = pd.read_csv(out / "demand_history.csv")
    odf = pd.read_csv(out / "past_orders.csv")
    po = pd.read_csv(out / "purchase_orders.csv")
    ss = pd.read_csv(out / "cost_summary_sku_year.csv")
    ys = pd.read_csv(out / "cost_summary_year.csv")
    op = pd.read_csv(out / "opening_state_2021.csv")
    checks = {}

    # 2025 demand == source rows (within the selected universe)
    d25 = dem[dem["year"] == 2025]
    checks["demand_2025_rows"] = int(len(d25))
    checks["demand_2025_sales"] = float(d25["sales_qty"].fillna(0).sum())
    checks["demand_2025_forecast"] = float(d25["forecast_qty"].fillna(0).sum())
    checks["demand_rows_total"] = int(len(dem))
    checks["demand_years"] = sorted(int(y) for y in dem["year"].unique())
    summary_path = out / "summary.json"
    if summary_path.exists():
        src = json.loads(summary_path.read_text(encoding="utf-8")).get("source_2025") or {}
        if src:
            assert checks["demand_2025_rows"] == src["rows"], "2025 row count differs from source"
            assert abs(checks["demand_2025_sales"] - src["sales"]) < 0.5, "2025 sales differ from source"
            assert abs(checks["demand_2025_forecast"] - src["forecast"]) < 0.5, "2025 forecast differs from source"
            checks["demand_2025_matches_source"] = True

    # demand == sold + lost for every year
    rec = d25["sales_qty"].fillna(0).sum()
    for yr in YEARS:
        y = ys[ys["year"] == yr].iloc[0]
        assert abs(y["demand_units"] - (y["sold_units"] + y["lost_units"])) < 1.0, f"demand split {yr}"
        assert y["total_cost"] == y["total_cost"]  # not NaN
    checks["demand_split_ok"] = True

    # cost components sum to total
    comps = ss[["purchase_cost", "freight_cost", "handling_cost", "order_cost", "holding_cost",
                "shortage_cost", "waste_cost"]].sum(axis=1)
    assert np.allclose(comps, ss["total_cost"], atol=0.05), "total_cost != sum of components"
    checks["cost_sum_ok"] = True

    # order lines are whole cases and positive
    assert (odf["cases"] > 0).all() and (odf["units"] == odf["cases"] * odf["case_pack"]).all(), "order units"
    assert (odf["cases"] * odf["case_pack"] == odf["units"]).all()
    checks["orders_are_case_multiples"] = True
    checks["orders_lines"] = int(len(odf))
    checks["orders_units"] = int(odf["units"].sum())
    checks["purchase_orders"] = int(len(po))

    # PO totals equal their lines
    by_po = odf.groupby("po_id")["cases"].sum()
    assert (po.set_index("po_id")["cases"] == by_po.reindex(po["po_id"]).values).all(), "PO cases mismatch"
    checks["po_reconciles"] = True

    # stock roll-forward: opening 2021 + receipts 2021-2025 - sold 2021-2025 = closing at 2025W52
    opening = float(op["stock_units"].sum())
    receipts = float(ss["received_units"].sum())
    sold = float(ss["sold_units"].sum())
    close_2025 = float(ss[ss["year"] == 2025]["avg_closing_stock_units"].sum())  # not the end stock; recompute below
    # end stock is not in the summary: rebuild from demand/orders is the caller's job; check totals instead
    checks["opening_stock_2021"] = opening
    checks["receipts_2021_2025"] = receipts
    checks["sold_2021_2025"] = sold
    checks["implied_end_stock"] = opening + receipts - sold
    assert checks["implied_end_stock"] >= -1.0, "negative end stock"

    # no negative demand / stock
    assert (dem["sales_qty"].fillna(0) >= 0).all()
    assert (ss["avg_closing_stock_units"] >= -1e-6).all()
    checks["non_negative_ok"] = True

    # cost per year
    checks["years"] = ys[["year", "demand_units", "fill_rate", "total_cost"]].round(2).to_dict(orient="records")
    return checks


def write_readme(out: Path, s: dict) -> None:
    tot = {int(r["year"]): r for r in s["totals_by_year"]}
    lines = []
    a = lines.append
    a("# Mock 5-year history — demand, past orders, costing (2021–2025)")
    a("")
    a("Generated by `03_資料處理與品質檢查/生成五年模擬歷史.py` from the provided workbook")
    a(f"`{os.path.basename(s['source'])}` (sha256 `{s['source_sha256'][:16]}…`), seed **{s['seed']}**.")
    a(f"Universe: **{s['skus']} SKUs** (the workbook's Item Master). 2025 is the workbook data unchanged;")
    a("2020–2024 are generated backwards from it. Everything is deterministic for a given seed.")
    a("")
    a("## Files")
    a("")
    a("| File | Rows | What it is |")
    a("|---|---:|---|")
    rows = s["rows"]
    a(f"| `demand_history.csv` | {rows['demand_history']:,} | Weekly demand 2021–2025 (t=1…260). 2025 rows are the source rows. |")
    a(f"| `past_orders.csv` | {rows['past_orders']:,} | Historical purchase-order lines 2020W01–2025W52 (2020 = warm-up, `is_warmup=1`). |")
    a(f"| `purchase_orders.csv` | {rows['purchase_orders']:,} | PO header per (week × supplier × COO) with containers, freight, handling. |")
    a(f"| `unit_costs.csv` | {rows['unit_costs']:,} | WAC and ASP per SKU per year, with gross margin. |")
    a("| `cost_rates.csv` | 5 | Holding %, handling/pallet, order cost, waste %, goodwill, tier multipliers. |")
    a("| `freight_rates.csv` | 5 × COOs | Freight per 20ft container by year × country of origin. |")
    a(f"| `cost_summary_sku_year.csv` | {rows['cost_summary_sku_year']:,} | Cost outcome per SKU-year (demand, lost, stock, cost components). |")
    a("| `cost_summary_year.csv` | 5 | Year totals + fill rate, stockout share, cost per unit sold. |")
    a("| `opening_state_2021.csv` | SKUs | Stock at end of 2020W52, inbound arriving in 2021, 2021 WAC. |")
    a("| `sku_master.csv`, `rules.csv` | SKUs / rules | Copies of the workbook master and the confirmed MOQ/container rules used. |")
    a("| `summary.json` | — | Seed, assumptions, totals and the reconciliation checks. |")
    a("")
    a("## Column reference")
    a("")
    a("**demand_history.csv** — `t` global week (1 = 2021W01, 52 = 2021W52, 260 = 2025W52), `year`, `week` (1–52),")
    a("`sku`, `kind` (Normal/Promotion), `sales_qty` (units demanded), `forecast_qty` (incumbent PnS-style forecast;")
    a("2025 = provided forecast), `asp` (HKD per unit), `pog_stores` (number of stores carrying the item).")
    a("")
    a("**past_orders.csv** — `po_id`, `order_year`, `order_week`, `t_order`, `sku`, `supplier`, `coo`, `cases`,")
    a("`units` (= cases × case_pack), `case_pack`, `lead_days`, `review_weeks`, `arrival_year`, `arrival_week`,")
    a("`t_arrival` (arrival week, global index; can be 261+ for orders placed late 2025), `wac_hkd` (WAC of the")
    a("order year), `value_hkd`, `moq_applied`, `mov_applied`, `initial_launch` (1 = pre-launch opening buy),")
    a("`is_warmup` (1 = placed in 2020).")
    a("")
    a("**purchase_orders.csv** — one row per PO: `containers`, `capacity_cases` (weighted max cases per 20ft")
    a("container; rule value where present, else 850), `pallets` (Σ cases / cases-per-pallet, default 100,")
    a("rounded up), `freight_hkd`, `handling_hkd`, `order_cost_hkd`.")
    a("")
    a("**cost_summary_sku_year.csv** — per SKU-year: `demand_units`, `sold_units`, `lost_units`,")
    a("`stockout_weeks`, `ordered_units` (placed in year), `received_units` (arrived in year),")
    a("`avg_closing_stock_units`, `wac_hkd`, then `purchase_cost` (units received × WAC), `freight_cost`,")
    a("`handling_cost`, `order_cost` (PO costs split across lines by cases), `holding_cost`")
    a("(Σ weekly closing stock × WAC × holding% / 52), `shortage_cost` (lost units × max(0, ASP − WAC) ×")
    a("(1 + goodwill) × tier 1.0), `waste_cost` (received units × WAC × waste%), `total_cost`.")
    a("")
    a("## How the past 5 years were made (manipulations)")
    a("")
    a("**2025 = anchor.** `demand_history` 2025 rows are the workbook's `Forecast vs Sales Table` exactly")
    a("(same row count, sales and forecast). Master, case pack = Split × Inner, lead time and MOQ/container")
    a("rules come from `Item Master` and the `MOQ Sample` blocks (via the app's own importer).")
    a("")
    a("**Backward extension 2021–2024 (demand):**")
    a("- Level: each SKU's 2025 normal-week mean divided by (1 + g)^(2025 − year), g = BU growth")
    a("  (1.5%–4.5%/yr) + SKU deviation N(0, 2.5pp).")
    a("- Seasonality: weekly profile from the 2025 weekly totals (3-week smoothed, mean 1); a shared")
    a("  year-week shock N(1, 3.5%).")
    a("- Noise: SKU-week lognormal with the SKU's own 2025 normal-week CV (clipped 0.15–0.75), mean 1.")
    a("- Promotions: contiguous blocks sampled from the 2025 block lengths (capped 30 weeks). Permanently")
    a("  promoted SKUs (all-promo in 2025) are full-year promo in a past year with p=0.7; other 2025-promo")
    a("  SKUs get 1–2 blocks with p=0.55/0.45; others 10% chance of one block. Lift = the SKU's estimated")
    a("  2025 local lift (promo mean ÷ nearby normal mean) × lognormal(0, 0.12), clipped 0.7–3.5; no 2025")
    a("  promo → lift ~ lognormal(ln 1.35, 0.30), clipped 1.0–3.0. Promo ASP = normal ASP × the SKU's 2025")
    a("  promo/normal ASP ratio (default 0.95). Promo weeks end up ~17–18% of rows (20.8% in 2025).")
    a("- Lifecycle: SKUs with partial 2025 rows (235) are treated as launched in 2025 at their first")
    a("  observed week. Of the rest, 5% / 4% / 4% launched in 2022 / 2023 / 2024 (random first week 1–20,")
    a("  10-week ramp 0.35→1.0). 43 SKUs with zero 2025 sales are treated as delisted (60% stopped in 2025,")
    a("  40% in 2024) with pre-delist volume = department median × U(0.25, 0.90).")
    a("- ASP: 2025 mean × price index (0.925 / 0.945 / 0.965 / 0.982 for 2021–24) × SKU-year noise 1.5% ×")
    a("  weekly noise 3% (× promo ratio in promo weeks).")
    a("- POG stores: 2025 mean × store index (0.923 / 0.943 / 0.962 / 0.981) × 3% × weekly noise 6%.")
    a("- Incumbent forecast (`forecast_qty`): causal — last-4-week mean × seasonal adjustment × promo")
    a("  anticipation × (1 + SKU bias, N(5%, 24pp), clipped −45%…+80%) × lognormal noise 11%. Never sees")
    a("  future demand. Its WAPE lands at ~52–60% (the provided 2025 forecast is 46.5%).")
    a("")
    a("**Past orders (2020–2025):** a simulated incumbent planner, not the AI policy.")
    a("- Review cycle R is per supplier × COO group: 2 weeks if the group's 2025 weekly level ≥ 2,000 units,")
    a("  3 if ≥ 500, else 4; one random phase per group so a supplier's SKUs order together.")
    a("- Lead time L = ceil(lead_days / 7) weeks (missing → 7 days); horizon H = L + R + 1 week safety.")
    a("- Every review week: cases = ceil(max(0, Σ PnS forecast over H − stock − inbound within H) / case_pack);")
    a("  then MOQ top-up (SKU rule overrides brand) and MOV top-up where a confirmed rule exists.")
    a("- New items get an opening buy: H weeks of forecast arriving at their launch week (`initial_launch=1`).")
    a("- Arrivals at order week + L; lost sales when stock runs out (closing = 0, lost = demand − sold).")
    a("- POs = order week × supplier × COO. Containers = ceil(cases ÷ weighted max-cases-per-container)")
    a("  (rule where present, else 850); pallets = ceil(Σ cases ÷ cases-per-pallet) (rule else 100). The")
    a("  incumbent is not container-aware, so container rounding waste is part of its cost.")
    a("- 2020 is warm-up: its orders are included (`is_warmup=1`) so the 2021 opening stock reconciles.")
    a("")
    a("**Costing** (all rates are generic synthetic defaults, not sponsor figures):")
    a("- WAC 2025 = 2025 ASP × (1 − 28% gross margin, SKU ±2.5pp); explicit `wac` rules override.")
    a("  Earlier years: WAC × cost index (0.865 / 0.905 / 0.945 / 0.975).")
    a("- Flat rates for every year: holding 18% of WAC/yr, handling HKD 150/pallet, order cost HKD 500,")
    a("  waste 1.5% of received WAC, shortage goodwill +25%, tier multipliers 3× / 1× / 0.5×.")
    a("- Freight per 20ft container: base by COO (China/SE Asia ~6,500; Japan/Korea 9,000; Australia/NZ")
    a("  11,500; Europe/UK 21,000; N. America 23,000; default 16,000) × year factor (1.30 / 1.55 / 1.20 /")
    a("  1.05 / 1.00 for 2021–25 — the 2021–22 freight spike).")
    a("- `sales_qty` is treated as demand; `sold_units` is what the simulated stock could serve, so")
    a("  `lost_units` is a modelled stockout outcome. 2025 sales in the workbook are not restated.")
    a("")
    a("## Results (reconciliation: " + ("all checks passed" if s.get("checks") else "see summary.json") + ")")
    a("")
    a("| Year | Demand units | Fill rate | Lost units | Orders | Containers | Purchase (HKD) | Freight | Handling | Order | Holding | Shortage | Waste | Total |")
    a("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for yr in YEARS:
        r = tot[yr]
        a(f"| {yr} | {r['demand_units']:,.0f} | {r['fill_rate']:.2%} | {r['lost_units']:,.0f} | {r['orders']:,} | "
          f"{r['containers']:,} | {r['purchase_cost']:,.0f} | {r['freight_cost']:,.0f} | {r['handling_cost']:,.0f} | "
          f"{r['order_cost']:,.0f} | {r['holding_cost']:,.0f} | {r['shortage_cost']:,.0f} | {r['waste_cost']:,.0f} | "
          f"{r['total_cost']:,.0f} |")
    a("")
    a("## Using it with the fix list (decision backtest)")
    a("")
    a("- `demand_history.csv` → the 260-week demand panel (`t` is the global week; `year`/`week` for display).")
    a("- `past_orders.csv` → `real_orders` mode reference: join on `(sku, t_order)` for cases, or use")
    a("  `(arrival_year, arrival_week)` for receipts. `is_warmup=1` rows are 2020 orders.")
    a("- `cost_rates.csv` + `freight_rates.csv` + `unit_costs.csv` → the rates for the backtest cost formula.")
    a("- `opening_state_2021.csv` → starting stock/inbound for a backtest that begins at 2021W01.")
    a("- `cost_summary_year.csv` is the outcome of the **incumbent** policy, not a target for the AI.")
    a("")
    a("## Regenerate")
    a("")
    a("```")
    a("python 03_資料處理與品質檢查/生成五年模擬歷史.py")
    a("python 03_資料處理與品質檢查/生成五年模擬歷史.py --limit 80 --out tmp/mock_small  # quick subset")
    a("```")
    (out / "README.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", default=str(DEFAULT_SOURCE))
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--verify-only", action="store_true")
    args = ap.parse_args()
    if args.verify_only:
        print(json.dumps(verify(args.out), ensure_ascii=False, indent=2, default=float))
        return
    s = generate(args.source, args.out, limit=args.limit, seed=args.seed)
    print(json.dumps({
        "out": os.path.abspath(args.out), "skus": s["skus"], "rows": s["rows"],
        "elapsed_s": s["elapsed_s"],
        "years": [{"year": int(r["year"]), "demand_units": round(r["demand_units"]),
                   "fill_rate": round(r["fill_rate"], 4), "total_cost": round(r["total_cost"])}
                  for r in s["totals_by_year"]],
        "checks": s["checks"],
    }, ensure_ascii=False, indent=2, default=float))


if __name__ == "__main__":
    main()
