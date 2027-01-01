"""2025 Hybrid Simulation. State advances once per ISO week. Orders are never sent."""

from pathlib import Path
import math, sys, hashlib, random, json
from datetime import date
from collections import defaultdict, Counter
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "16_成本與績效"))
from 中心服務 import server, Forecasts
from 需求預測 import NAMES, now
from 補貨引擎 import plan, net_orders, trace
from 供應方案 import violations
from 集運 import ratios, group, fingerprint
from 追蹤 import schedule
from 成本 import cents

V = "07.3.2"
SPEC = {
    "start": (13, 13, 52, "ISO week"),
    "end": (52, 13, 52, "ISO week"),
    "stock": (4.0, 0, 30, "wk"),
    "po": (1.0, 0, 30, "wk"),
    "poETA": (2, 0, 30, "wk"),
    "lead": (0, 0, 24, "wk · 0=Master"),
    "review": (2, 1, 8, "wk"),
    "safety": (1.0, 0, 10, "wk"),
    "moq": (1, 0, 5000, "cases / SKU"),
    "mov": (0.0, 0, 1e6, "HKD / SKU"),
    "supQ": (1, 0, 10000, "cases / PO"),
    "supV": (0.0, 0, 1e6, "HKD / PO"),
    "price": (8.0, 0.01, 10000, "HKD / unit"),
    "freight": (1500.0, 0, 1e6, "HKD / 20ft"),
    "hold": (0.04, 0, 100, "HKD / unit / wk"),
    "loss": (5.0, 0, 10000, "HKD / unit"),
    "service": (90.0, 0, 100, "%"),
    "pack": (12, 1, 500, "units / case"),
    "capacity": (800, 50, 5000, "cases / 20ft"),
    "delay": (1, 0, 8, "wk"),
    "prob": (20.0, 0, 100, "%"),
    "partial": (0.0, 0, 95, "%"),
    "jitter": (0, 0, 4, "wk"),
    "fuel": (10.0, 0, 100, "%"),
    "error": (10.0, 0, 100, "%"),
    "scale": (100.0, 1, 300, "%"),
    "seed": (41, 0, 999999, "seed"),
    "runs": (20, 1, 500, "paths"),
}
OPTIONS = {
    "volatility": ["prior", "assumed"],
    "model": ["MA4", "MA8", "WMA4", "Naive", "SES", "SBA", "Ridge-W", "Selected"],
    "policy": ["batch", "buffer"],
    "short": ["lost", "backorder"],
    "rule": ["cap", "both", "min"],
    "mode": ["core", "sweep", "mc"],
}


def profile(raw):
    if not isinstance(raw, dict) or raw.keys() - SPEC.keys() - OPTIONS.keys() - {
        "sku",
        "supplier",
        "coo",
    }:
        raise ValueError("profile")
    p = {}
    for k, (d, lo, hi, unit) in SPEC.items():
        v = raw.get(k, d)
        if (
            type(v) not in (int, float)
            or not lo <= v <= hi
            or isinstance(d, int)
            and v != int(v)
        ):
            raise ValueError(k)
        p[k] = type(d)(v)
        if k == "price" and round(v, 2) != v:
            raise ValueError(k)
    for k, opts in OPTIONS.items():
        p[k] = raw.get(k, opts[0])
        if p[k] not in opts:
            raise ValueError(k)
    for k in ["sku", "supplier", "coo"]:
        p[k] = str(raw.get(k, "BAEFAA,BAEFAB" if k == "sku" else "")).strip()
        if len(p[k]) > 40000:
            raise ValueError(k)
    if p["end"] < p["start"] or (p["model"] == "Selected" and p["start"] <= 32):
        raise ValueError("weeks")
    return p


def dataset(f, p):
    ids = set(p["sku"].upper().replace("，", ",").replace(",", " ").split())
    items = []
    excluded = Counter()
    for i, r in enumerate(f.rows):
        k = r["sku"]
        if (
            ids
            and k not in ids
            or any(p[a] and r[a] != p[a] for a in ["supplier", "coo"])
        ):
            continue
        j = p["start"] - 1
        hist = f.y[i, j - 8 : j]
        if not np.isfinite(hist).all():
            excluded["history"] += 1
            continue
        m = f.m.iloc[i]
        pick = f.choice[i] if p["model"] == "Selected" else NAMES.index(p["model"])
        # Freeze a common noise scale using only pre-start MA4 residuals.
        obs = f.y[i, 12:j]
        residual = obs - f.cube[12:j, i, 1, 0]
        valid = np.isfinite(residual)
        sigma = None
        if valid.sum() >= 8 and obs[valid].mean() > 0:
            sigma = float(residual[valid].std(ddof=1) / obs[valid].mean())
        items.append(
            dict(
                sigma=sigma,
                sku=k,
                supplier=r["supplier"],
                coo=r["coo"],
                lead=max(1, r["lead"]),
                pack=int(m.Case) if str(m.Case).isdigit() and int(m.Case) > 0 else None,
                cap=int(m.cap) if str(m.cap).isdigit() and int(m.cap) > 0 else None,
                mean=float(hist[-4:].mean()),
                sales=f.y[i],
                company=f.co[i],
                model=f.cube[:, i, pick, 0],
                champ=f.cube[:, i, 1, 0],
                choice=NAMES[pick],
            )
        )
    if not items:
        raise ValueError("empty")
    return items, dict(excluded)


def div(n, d):
    return n / d if d else None


def noise(seed, *keys):
    return random.Random(
        hashlib.blake2s(json.dumps([seed, *keys]).encode(), digest_size=8).digest()
    )


def weather(p, rep, w, supplier):
    # Common route-wide week or supplier-week event, never sampled in order iteration order.
    global_rng = noise(p["seed"], rep, w)
    shared = global_rng.random() < 0.4
    fee = global_rng.uniform(-1, 1)
    rng = noise(p["seed"], rep, w, "shared" if shared else supplier)
    delay = int(rng.random() * 100 < p["prob"]) * p["delay"]
    if rep:
        delay += rng.randint(0, p["jitter"])
    return delay, 1 + (fee * p["fuel"] / 100 if rep else 0), rng.gauss(0, 1)


def loads(lines, p, mix):
    # The same integer cases as 05. Avoid a quadratic scan for repeated full boxes.
    out = Counter()
    count = 0
    byroute = defaultdict(list)
    for l in lines:
        byroute[(l["supplier"], l["coo"], l["travel"])].append(l)
    for route in byroute.values():
        for batch in group(route, "week" if mix else "separate"):
            left = {}
            n = 0
            for x in batch:
                full, rem = divmod(x["boxes"], x["cap"])
                n += full
                if rem:
                    left[x["sku"]] = dict(x, boxes=rem)
            if left:
                n += len(ratios(left))
            count += n
            volume = sum(x["boxes"] / x["cap"] for x in batch)
            fee = cents(n * p["freight"] * batch[0]["factor"])
            leftfee = fee
            for x in batch[:-1]:
                share = round(fee * (x["boxes"] / x["cap"]) / volume)
                out[x["sku"]] += share
                leftfee -= share
            out[batch[-1]["sku"]] += leftfee
    return count, out


def propose(p, r, stock, back, known, fc, lead, pack, cap, smart):
    review = p["review"]
    ss = math.ceil(p["safety"] * fc)
    minimum = max(p["moq"], 900 if r["sku"] == "BAEFAA" and p["rule"] != "cap" else 0)
    cfg = dict(price=p["price"], review=review, itemQ=minimum, itemV=p["mov"])
    horizon = lead + 2 * review
    d = [fc] * horizon
    d[0] += back

    def sizing(R, buffer):
        # 03 prefix requirements. A backorder remains an obligation until received.
        if p["short"] == "backorder":
            gap = max(
                [0]
                + [
                    sum(d[: t + 1]) + buffer - stock - sum(known[: t + 1])
                    for t in range(lead, lead + R)
                ]
            )
            return (
                max(
                    math.ceil(gap / pack - 1e-9),
                    minimum,
                    math.ceil(p["mov"] / (pack * p["price"]) - 1e-9),
                )
                if gap > 1e-8
                else 0
            )
        res = plan(
            d[: lead + R],
            known[: lead + R],
            stock,
            buffer,
            lead,
            dict(cfg, review=R),
            pack,
        )
        return res["boxes"] if res["order"] == 0 else 0

    normal = sizing(review, ss)
    if not smart:
        return normal, normal, ss
    extra = math.ceil(fc * p["delay"] * p["prob"] / 100)
    bigger = (
        sizing(2 * review, ss) if p["policy"] == "batch" else sizing(review, ss + extra)
    )
    if bigger <= normal or not normal and p["policy"] == "batch":
        return normal, normal, ss
    # Compare advancing required future units versus carrying a second PO. No actual shock exposed.
    future = max(0, sizing(2 * review, ss) - normal)
    saved = (
        math.ceil(normal / cap)
        + math.ceil(future / cap)
        - math.ceil(bigger / cap)
        - math.ceil(max(0, normal + future - bigger) / cap)
    ) * p["freight"]
    carry = (bigger - normal) * pack * p["hold"] * review
    if p["policy"] == "buffer":
        saved = (
            min(extra, (bigger - normal) * pack) * p["loss"] * p["prob"] / 100
            - (math.ceil(bigger / cap) - math.ceil(normal / cap)) * p["freight"]
        )
    return normal, bigger if saved > carry else normal, ss


def state(r, p):
    units = round(r["mean"] * p["scale"] / 100 * p["po"])
    stock = round(r["mean"] * p["scale"] / 100 * p["stock"])
    return dict(
        stock=stock,
        back=0,
        events=[("INIT", units, p["poETA"], p["poETA"])] if units else [],
        initial=stock + units,
        tot=Counter(),
        prior=0,
    )


def simulate(items, p, arm, rep=0, sink=None, stop=lambda: None):
    states = {r["sku"]: state(r, p) for r in items}
    weeks = []
    cum = Counter()
    retired = set()
    for t, w in enumerate(range(p["start"], p["end"] + 1)):
        stop()
        offers = {}
        orders = defaultdict(list)
        shocks = {}
        weekly = Counter()
        for r in items:
            k = r["sku"]
            s = states[k]
            if k in retired:
                continue
            supplier = r["supplier"]
            if supplier not in shocks:
                shocks[supplier] = weather(p, rep, w, supplier)
            drift, factor, z = shocks[supplier]
            lead = p["lead"] or r["lead"]
            pack = r["pack"] or p["pack"]
            cap = (
                r["cap"]
                if r["cap"] and not (k == "BAEFAA" and p["rule"] == "min")
                else p["capacity"]
            )
            # Only receipts already at DC and promised schedules are visible.
            arrivals = [(key, q) for key, q, prom, actual in s["events"] if actual == t]
            s["events"] = [e for e in s["events"] if e[3] > t]
            received = sum(q for _, q in arrivals)
            planned = [
                dict(
                    id=key,
                    ordered=q,
                    shipped=0,
                    received=0,
                    due=due - t,
                    openETA=max(1, due - t),
                    gitETA=None,
                )
                for key, q, due, _ in s["events"]
            ]
            known, openpo, _, _ = net_orders(planned)
            # 06 shipment schedule consistency check, using promises only.
            if planned:
                visible = dict(
                    received=[],
                    lots=[dict(left=a["ordered"], eta=a["openETA"]) for a in planned],
                    eta=0,
                    expect=openpo,
                )
                if schedule(visible) != known:
                    raise ValueError("PO reconciliation")
            fc = r["company" if arm == "A" else "champ" if arm == "E" else "model"][
                w - 1
            ]
            common = [r[a][w - 1] for a in ("company", "model", "champ")]
            if not all(math.isfinite(v) and v >= 0 for v in common):
                retired.add(k)
                continue
            fc = float(fc) * p["scale"] / 100
            opening = s["stock"]
            prior = s["back"]
            basic, qty, ss = (
                propose(
                    p,
                    r,
                    opening + received,
                    prior,
                    known,
                    fc,
                    lead,
                    pack,
                    cap,
                    arm in "CD",
                )
                if t % p["review"] == 0
                else (0, 0, math.ceil(p["safety"] * fc))
            )
            x = dict(
                sku=k,
                actualPO=None,
                supplier=supplier,
                coo=r["coo"],
                week=w,
                arm=arm,
                date=date.fromisocalendar(2025, w, 1).isoformat(),
                opening=opening,
                received=received,
                receipts=arrivals,
                open=openpo,
                scheduled=[[i, q] for i, q in enumerate(known) if q],
                prior=prior,
                fc=fc,
                safety=ss,
                pack=pack,
                cap=cap,
                lead=lead,
                model=(
                    "Company"
                    if arm == "A"
                    else "MA4" if arm == "E" else r.get("choice", p["model"])
                ),
                decisionQty=qty * pack,
                basic=basic,
                boxes=qty,
                review=t % p["review"] == 0,
                blocked=False,
                po=None,
            )
            offers[k] = x
            if qty:
                orders[supplier, r["coo"]].append(x)
        lines = []
        for (sid, coo), batch in orders.items():
            cases = sum(x["boxes"] for x in batch)
            value = sum(x["boxes"] * x["pack"] for x in batch) * p["price"]
            bad = violations(
                dict(
                    review=p["review"],
                    calendar=1,
                    moq=p["supQ"],
                    mov=p["supV"],
                    pack=1,
                    price=value / cases,
                    capacity=None,
                ),
                t,
                cases,
            )
            if bad:
                for x in batch:
                    x.update(blocked=True, boxes=0)
                weekly["blocked"] += 1
                continue
            weekly["orders"] += 1
            for x in batch:
                k = x["sku"]
                qty = x["boxes"] * x["pack"]
                due = t + x["lead"]
                drift, factor, _ = shocks[sid]
                key = f"{arm}-{w}-{sid}-{coo}"
                x["po"] = key
                late = round(
                    qty
                    * p["partial"]
                    / 100
                    * (noise(p["seed"], rep, w, sid, "late").random() if rep else 1)
                )
                for j, n in enumerate((qty - late, late)):
                    if n:
                        states[k]["events"].append(
                            (key + "-" + str(j), n, due, due + drift + j)
                        )
                lines.append(
                    dict(
                        sku=k,
                        boxes=x["boxes"],
                        coo=coo,
                        supplier=sid,
                        travel=x["lead"],
                        ready=0,
                        wait=0,
                        due=x["lead"],
                        compat="",
                        route="",
                        pickup="",
                        cap=x["cap"],
                        factor=factor,
                    )
                )
        bins, fee = loads(lines, p, arm == "D")
        weekly["bins"] = bins
        # Reveal sales only after every PO and shipping decision has been frozen.
        for r in items:
            k = r["sku"]
            if k not in offers:
                continue
            s = states[k]
            x = offers[k]
            sales = float(r["sales"][w - 1])
            if not math.isfinite(sales) or sales < 0:
                # Close the censored line without fabricating demand. Keep committed cash and freight.
                retired.add(k)
                sales = None
            z = shocks[x["supplier"]][2]
            shock = (
                0.7 * z + math.sqrt(0.51) * noise(p["seed"], rep, w, k).gauss(0, 1)
                if rep
                else 0
            )
            sd = r.get("sigma") if p["volatility"] == "prior" else None
            d = (
                0
                if sales is None
                else round(
                    sales
                    * p["scale"]
                    / 100
                    * max(0, 1 + shock * (sd if sd is not None else p["error"] / 100))
                )
            )
            start = x["opening"] + x["received"]
            due = x["prior"]
            served = min(start, due)
            bal, hold, gap = trace(start - served, [d], [0], 0)
            s["stock"] = bal[0][5]
            s["back"] = due - served + gap if p["short"] == "backorder" else 0
            outstanding = sum(a[1] for a in s["events"])
            qty = x["boxes"] * x["pack"]
            metrics = dict(
                units=qty,
                lines=int(qty > 0),
                cash=cents(qty * p["price"]),
                freight=fee[k],
                holding=cents(hold * p["hold"]),
                penalty=cents(
                    (s["back"] if p["short"] == "backorder" else gap) * p["loss"]
                ),
                demand=d,
                gap=gap,
                served=d - gap,
                error=abs(x["fc"] - d) if sales is not None else 0,
            )
            a = s["tot"]
            a.update(metrics)
            position = s["stock"] + outstanding
            assert position - s["back"] == s["initial"] + a["units"] - a["demand"] + (
                a["gap"] if p["short"] == "lost" else 0
            )
            target = math.ceil(r["mean"] * p["scale"] / 100 * (x["lead"] + p["safety"]))
            reserve = max(0, target - position + s["back"])
            # Constant assumed cost makes opening and closing WAC equal. Include prepaid PO assets.
            adj = cents((s["initial"] - position) * p["price"])
            provision = cents(reserve * p["loss"])
            total = (
                a["cash"] + adj + a["freight"] + a["holding"] + a["penalty"] + provision
            )
            x.update(
                metrics,
                recID=f"{arm}-{w}-{k}",
                actualPO=None,
                actualArrival=None,
                actualCost=None,
                sales=sales,
                end=s["stock"],
                back=s["back"],
                outstanding=outstanding,
                reserve=reserve,
                adjust=adj,
                provision=provision,
                cost=total - s["prior"],
                cumulative=total,
            )
            s["prior"] = total
            if sales is None:
                x.update(demand=None, gap=None, served=None, error=None)
            s["last"] = x
            weekly.update(metrics)
            weekly["observed"] += int(sales is not None)
        cum.update(weekly)
        last = [s["last"] for s in states.values() if "last" in s]
        weeks.append(
            dict(
                week=w,
                **{
                    a: weekly[a]
                    for a in [
                        "observed",
                        "bins",
                        "orders",
                        "blocked",
                        "gap",
                        "units",
                        "cash",
                        "freight",
                        "holding",
                        "penalty",
                        "demand",
                    ]
                },
                **{
                    a: sum(x[a] for x in last)
                    for a in [
                        "end",
                        "outstanding",
                        "cumulative",
                        "back",
                        "reserve",
                        "adjust",
                        "provision",
                    ]
                },
                fill=div(cum["served"], cum["demand"]),
            )
        )
        if sink:
            sink(arm, w, list(offers.values()))
    summary = {
        k: cum[k]
        for k in [
            "observed",
            "cash",
            "freight",
            "holding",
            "penalty",
            "bins",
            "orders",
            "lines",
            "demand",
            "gap",
            "units",
            "blocked",
        ]
    }
    summary.update(
        {
            k: weeks[-1][k]
            for k in (
                "end",
                "outstanding",
                "back",
                "reserve",
                "adjust",
                "provision",
                "fill",
            )
        }
    )
    summary.update(
        cost=weeks[-1]["cumulative"],
        wape=div(cum["error"], cum["demand"]),
        retired=len(retired),
        arm=arm,
        inventoryValue=cents(summary["end"] * p["price"]),
        commitments=cents(summary["outstanding"] * p["price"]),
    )
    return (
        summary,
        weeks,
        {
            k: dict(
                cost=s["prior"],
                gap=s["tot"]["gap"],
                units=s["tot"]["units"],
                n=s["tot"]["lines"],
            )
            for k, s in states.items()
        },
    )
