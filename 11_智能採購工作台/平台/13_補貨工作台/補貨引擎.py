"""Local, weekly, lost-sales scenario planning. All dates are relative to W52."""

import sys, math, hashlib, json
from pathlib import Path
from datetime import date, timedelta
from statistics import NormalDist
from collections import defaultdict
import numpy as np

HERE = Path(__file__).resolve().parent
FOLDER = HERE.parent / "12_需求預測"
sys.path.insert(0, str(FOLDER))
from 需求預測 import predict, CUT

START = date(2025, 12, 29)
H = 40
VERSION = "0.5.0"
# default, lower, upper
SPEC = dict(
    sim=(1, 0, 1),
    seed=(41, 0, 999999),
    stock=(1.0, 0, 10),
    po=(1.0, 0, 10),
    review=(2, 1, 8),
    service=(95.0, 50, 99.99),
    floor=(0, 0, 100000),
    policy=(0, 0, 2),
    weeks=(1, 0, 5),
    pack=(12, 1, 500),
    itemQ=(1, 0, 500),
    itemV=(0, 0, 100000),
    supQ=(60, 0, 100000),
    supV=(8000, 0, 1000000),
    price=(8.0, 0.01, 1000),
    capacity=(800, 1, 5000),
    freight=(1500.0, 0, 50000),
    carry=(0.04, 0, 10),
    rush=(600.0, 0, 10000),
)


def config(raw):
    if not isinstance(raw, dict) or raw.keys() - SPEC.keys():
        raise ValueError
    c = {}
    for k, (v, lo, hi) in SPEC.items():
        x = raw.get(k, v)
        if (
            type(x) not in (float, int)
            or not lo <= x <= hi
            or (type(v) == int and int(x) != x)
            or round(x, 2) != x
        ):
            raise ValueError
        c[k] = type(v)(x)
    return c


def monday(t):
    return (START + timedelta(weeks=t)).isoformat() if t is not None else None


def net_orders(lines):
    # One cumulative shipment state per PO line. Shipped includes received.
    seen = {}
    receipts = [0] * H
    onroad = pending = late = 0
    for line in lines:
        k = line["id"]
        if k in seen:
            if seen[k] != line:
                raise ValueError("line conflict")
            continue
        seen[k] = line
        q, s, r = line["ordered"], line["shipped"], line["received"]
        if not 0 <= r <= s <= q:
            raise ValueError("order balance")
        pending += q - s
        onroad += s - r
        late += int(q > r and line["due"] < 0)
        for units, eta in [(q - s, line["openETA"]), (s - r, line["gitETA"])]:
            if eta is not None and 0 <= eta < H:
                receipts[eta] += units
    return receipts, pending, onroad, late


def simulate(sku, demand, L, pack, c):
    seed = int.from_bytes(
        hashlib.sha256(f"{c['seed']}:{sku}".encode()).digest()[:8], "big"
    )
    cover = (seed % 301) / 100 * (L + c["review"])
    dc = round(cover * demand * c["stock"])
    n = math.ceil(demand * c["po"] / pack) * pack if (seed // 301) % 3 else 0
    due = int(seed // 1000 % (L + 2)) - 1
    lines = (
        []
        if not n
        else [
            dict(
                id="SIM-" + sku,
                ordered=n * 2,
                shipped=n,
                received=0,
                due=due,
                gitETA=due if due >= 0 else None,
                openETA=due + 1 if due >= 0 else None,
            )
        ]
    )
    return dc, lines


def trace(dc, d, arr, ss, eta=None, units=0):
    rows = []
    hold = short = 0
    for t, (need, inbound) in enumerate(zip(d, arr)):
        new = units if t == eta else 0
        bal = dc + inbound + new - need
        end = max(0, bal)
        lost = max(0, -bal)
        hold += end
        short += lost
        rows.append([monday(t), dc, need, inbound, new, end, max(0, ss - end), lost])
        dc = end
    return rows, hold, short


def policy_stock(policy,L,d,c,default,stat=None):
    # Adapted from stage-2 recommend_safety, continuous weeks from decision date.
    if not policy or policy["method"]=="default":
        return default
    if policy["method"]=="stat":
        if stat is None: raise ValueError("missing forecast errors")
        return max(c["floor"],stat)
    start = L+c["review"]
    stop = start+policy["weeks"]
    if stop>len(d):
        raise ValueError("insufficient forecast horizon")
    if policy["method"]=="band":
        target=sum(d[:start])*policy["band"]/100
        while stop<len(d) and sum(d[start:stop])+1e-8<target:
            stop+=1
        if sum(d[start:stop])+1e-8<target:
            raise ValueError("insufficient forecast horizon")
    return max(c["floor"],math.ceil(sum(d[start:stop])))


def safety(sd, L, d, c):
    stat = (
        None
        if sd is None
        else math.ceil(NormalDist().inv_cdf(c["service"] / 100) * sd * math.sqrt(L))
    )
    base = max(c["floor"], stat or 0)
    weeks = math.ceil(sum(d[L + c["review"] : L + c["review"] + c["weeks"]]))
    return stat, [base, max(c["floor"], weeks), base + weeks][c["policy"]], weeks


def plan(d, arr, dc, ss, L, c, pack):
    R = c["review"]
    rows, _, _ = trace(dc, d, arr, ss)
    risk = next((t for t, r in enumerate(rows) if r[-1] > 1e-8), None)
    trigger = next(
        (t for t, r in enumerate(rows[: H - max(R, 2) + 1]) if max(r[-2:]) > 1e-8), None
    )
    if trigger is None:
        return dict(
            risk=risk, trigger=None, order=None, end=L + R, raw=0, rounded=0, boxes=0
        )
    t = max(0, ((trigger - L) // R) * R)
    eta = t + L
    if eta + R > len(d):
        return dict(
            risk=risk,
            trigger=trigger,
            order=None,
            end=len(d),
            raw=None,
            rounded=None,
            boxes=None,
        )
    balance = rows[eta - 1][5] if eta else dc
    # Meet every prefix: late receipts must never mask earlier shortages.
    gap = 0
    for j in range(eta, eta + R):
        balance += arr[j] - d[j]
        gap = max(gap, ss - balance)
    b = math.ceil(max(0, gap - 1e-8) / pack)
    minimum = max(
        c["itemQ"], math.ceil(c["itemV"] * 100 / (pack * round(100 * c["price"])))
    )
    return dict(
        risk=risk,
        trigger=trigger,
        order=t if b else None,
        end=eta + R,
        raw=gap,
        rounded=b,
        boxes=max(b, minimum) if b else 0,
    )


class Book:
    def __init__(self, f):
        self.f = f
        n = len(f.ids)
        extended = predict(f.y, H)[np.arange(n), f.choice]
        self.inputs = {}
        for i, r in enumerate(f.rows):
            data = f.output(i, f.active.shape[1])
            d = [w["units"] for w in data["weekly"]]
            if data["model"] == "MA4*":
                while len(d) < H:
                    d.append(sum(d[-4:]) / 4)
            elif data["model"]:
                d.extend(extended[i, len(d) :].tolist())
            else:
                d = None
            errors = f.y[i, CUT:] - f.cube[CUT:, i, f.choice[i], 0]
            valid = errors[np.isfinite(errors)]
            sd = (
                float(valid.std(ddof=1))
                if len(valid) >= 2 and data["status"] == "FORECAST"
                else None
            )
            case = f.m.iloc[i].Case
            pack = int(case) if str(case).isdigit() else None
            self.inputs[r["sku"]] = (
                dict(
                    sku=r["sku"],
                    supplier=r["supplier"],
                    coo=r["coo"],
                    days=r["days"],
                    lead=r["lead"],
                    model=data["model"],
                    verified=bool(pack),
                    n=len(valid) if sd is not None else None,
                    sd=sd,
                    next4=sum(d[:4]) if d else None,
                ),
                d,
                pack,
            )

    def build(self, c, policies=None):
        base = {}
        details = {}
        for sku, (info, d, case) in self.inputs.items():
            r = base[sku] = info.copy()
            if not c["sim"] or not d:
                r.update(status="missing", pack=case)
                continue
            pack = case or c["pack"]
            policy = (policies or {}).get(sku,{})
            if policy:
                r["modelWeek1"] = d[0]
                d = list(d)
                if policy.get("forecast") is not None:
                    d[0] = policy["forecast"]
                r.update(next4=sum(d[:4]),policyVersion=policy["id"],finalWeek1=d[0])
            L = r["lead"]
            stat, ss, weekSS = safety(r["sd"], L, d, c)
            ss = policy_stock(policy,L,d,c,ss,stat)
            r["skuPolicy"] = policy
            dc, lines = simulate(sku, info["next4"] / 4, L, pack, c)
            if policy.get("stock") is not None:
                dc=policy["stock"]
            arr, pending, git, late = net_orders(lines)
            p = plan(d, arr, dc, ss, L, c, pack)
            risk = p["risk"]
            r.update(
                p,
                dc=dc,
                pack=pack,
                ss=ss,
                stat=stat,
                weekSS=weekSS,
                pending=pending,
                git=git,
                late=late,
                out=monday(risk),
                original=monday(p["order"]),
                initial=p["boxes"],
                level=(
                    "urgent"
                    if risk is not None and risk < 2
                    else "watch" if p["order"] == 0 or late else "normal"
                ),
            )
            details[sku] = (d, arr, lines)
        return base, details


def valid_edit(edit):
    if type(edit) != dict or set(edit) != {"boxes", "date", "reason"}:
        raise ValueError
    b = edit["boxes"]
    reason = edit["reason"]
    if (
        type(b) != int
        or not 0 <= b <= 1000000
        or type(reason) != str
        or len(reason) > 300
        or not isinstance(edit["date"], str)
    ):
        raise ValueError
    delta = (date.fromisoformat(edit["date"]) - START).days
    if not 0 <= delta <= 7 * (H - 1) or delta % 7:
        raise ValueError
    return delta // 7


def evaluate(r, detail, c, t, b, fast=False, delay=0):
    d, arr, _ = detail
    eta = t + r["lead"] - int(fast) + delay
    rows, hold, lost = trace(r["dc"], d, arr, r["ss"], eta, b * r["pack"])
    return rows, dict(
        eta=monday(eta) if b else None,
        hold=round(hold * c["carry"], 2),
        lost=lost,
        ending=rows[-1][5],
        value=round(b * r["pack"] * c["price"], 2),
    )


def totals(items, c):
    return sum(r["boxes"] for r in items), round(sum(r["value"] for r in items), 2)


def fees(b, c, fast=False):
    return round(math.ceil(b / c["capacity"]) * (c["freight"] + fast * c["rush"]), 2)


def assemble(data, c, edits):
    base, details = data
    rows = {}
    groups = defaultdict(list)
    pools = defaultdict(list)
    for k, orig in base.items():
        r = rows[k] = orig.copy()
        if k not in details or r["initial"] is None:
            r["status"] = "missing"
            continue
        if k in edits:
            e = edits[k]
            t = valid_edit(e)
            if t + r["lead"] + max(2, c["review"]) > H:
                raise ValueError
            r.update(order=t, boxes=e["boxes"], reason=e["reason"])
        t = r["order"]
        b = r["boxes"]
        r.update(
            date=monday(t),
            value=round(b * r["pack"] * c["price"], 2),
            status="later" if t else "now",
        )
        if not b:
            r.update(
                status="skip",
                cost=0 if not r["next4"] and not r["dc"] and not r["git"] else None,
            )
            continue
        groups[r["supplier"], r["coo"], t].append(r)
        if (c.get("_dual") and k=="BAEFAA" and b<900) or b < c["itemQ"] or r["value"] < c["itemV"]:
            r["status"] = "item"
    for key, g in groups.items():
        b, v = totals(g, c)
        ok = b >= c["supQ"] and v >= c["supV"] and all(r["status"] != "item" for r in g)
        for r in g:
            r.update(groupQ=b, groupV=v)
            if not ok:
                if r["status"] != "item":
                    r["status"] = "blocked"
            else:
                pools[(r["supplier"],r["coo"]), r["order"], r["lead"]].append(r)
    saving = opps = cost = 0
    for (_, t, _), g in pools.items():
        b, _ = totals(g, c)
        rated = [r for r in g if r.get("caseCapacity") and r.get("quote",{}).get("kind","master")=="master"]
        shared = fees(b, c)
        loads = math.ceil(b / c["capacity"])
        separate = sum(fees(r["boxes"],c) for r in g)
        if c.get("_dual") and rated:
            # Exact same integer case-ratio heuristic used in inbound loading.
            from 裝載 import ratios
            cases={r["sku"]:dict(sku=r["sku"],boxes=r["boxes"],
                     cap=r.get("caseCapacity") if r in rated else c["capacity"]) for r in g}
            loads=len(ratios(cases))
            shared=round(loads*c["freight"],2)
            separate=sum(math.ceil(x["boxes"]/x["cap"]) for x in cases.values())*c["freight"]
        sep = defaultdict(int)
        for r in g:
            sep[r["sku"]] += r["boxes"]
        if t == 0:
            saving += separate - shared
            opps += int(len(sep) > 1)
        for r in g:
            _, a = evaluate(r, details[r["sku"]], c, t, r["boxes"])
            r.update(
                cost=round(a["value"] + a["hold"] + shared * r["boxes"] / b, 2),
                pool=len(sep),
                loads=loads,
                poolQ=b,
            )
            if t == 0:
                cost += a["value"] + a["hold"]
        if t == 0:
            cost += shared
    valid = [r for r in rows.values() if r["status"] != "missing"]
    now = [r for r in valid if r["order"] == 0 and r["boxes"]]
    eligible = [r for r in now if r["status"] == "now"]
    stats = dict(
        covered=len(valid),
        count=len(now),
        amount=round(sum(r["value"] for r in now), 2),
        urgent=sum(r["level"] == "urgent" for r in valid),
        late=sum(r["late"] for r in valid),
        eligible=len(eligible),
        opps=opps if eligible else None,
        cost=round(cost, 2) if eligible else None,
        saving=round(saving, 2) if eligible else None,
    )
    if not valid:
        stats = {k: None if k != "covered" else 0 for k in stats}
    return rows, stats, groups, pools


def alternatives(group, details, c, following=()):
    # Compare the same basket on the same forecast horizon. No auto-accept.
    b, v = totals(group, c)
    first = group[0]
    t = first["order"]
    modes = (
        ["separate", "pool", "rush"]
        if first["status"] in ("now", "later")
        else ["advance", "priority", "wait", "waiver"]
    )
    out = []
    for mode in modes:
        shift = c["review"] if mode == "wait" else 0
        if t + shift + max(r["lead"] for r in group) >= H - 1 and shift:
            out.append(dict(mode=mode, ok=False))
            continue
        amounts = {r["sku"]: r["boxes"] for r in group}
        x, y = b, v
        if mode in ("advance", "priority"):

            def rank(r):
                return (r["risk"] if r["risk"] is not None else H, r["sku"])

            for r in sorted(
                group, key=rank if mode == "priority" else lambda r: -r["next4"]
            ):
                k = r["sku"]
                pack = r["pack"]
                price = pack * c["price"]
                d = details[k][0]
                start = t + r["lead"] + c["review"]
                extra = math.floor(sum(d[start : start + c["review"]]) / pack)
                need = max(0, c["supQ"] - x, math.ceil((c["supV"] - y - 1e-7) / price))
                add = min(extra, need)
                amounts[k] += add
                x += add
                y += add * price
        # Only compare this basket's charges. Existing next-cycle orders
        # may contribute to minimums and share freight when waiting.
        other = following if mode == "wait" else []
        extra_q, extra_v = totals(other, c)
        ok = (
            x + extra_q >= c["supQ"]
            and round(y + extra_v, 2) >= c["supV"]
            and all(z["status"] != "item" for z in other)
        )
        join = defaultdict(int)
        for z in other:
            join[z["lead"]] += z["boxes"]
        loads = defaultdict(int)
        hold = lost = late = 0
        for r in group:
            k = r["sku"]
            q = amounts[k]
            if q < c["itemQ"] or round(q * r["pack"] * c["price"], 2) < c["itemV"]:
                ok = False
            loads[r["sku"] if mode == "separate" else r["lead"]] += q
            ontime, a = evaluate(r, details[k], c, t + shift, q, fast=mode == "rush")
            hold += a["hold"]
            window = t + r["lead"] + 1
            lost += sum(line[-1] for line in ontime[:window])
            delayed = evaluate(
                r, details[k], c, t + shift, q, fast=mode == "rush", delay=1
            )[0]
            late += sum(line[-1] for line in delayed[:window])
        freight = round(
            sum(
                fees(z + join[j], c, mode == "rush") * z / (z + join[j])
                for j, z in loads.items()
            ),
            2,
        )
        out.append(
            dict(
                mode=mode,
                ok=ok,
                boxes=x,
                joining=extra_q,
                joiningValue=extra_v,
                value=round(y, 2),
                freight=freight,
                hold=round(hold, 2),
                total=round(y + freight + hold, 2),
                lost=lost,
                late=late,
                date=monday(t + shift),
                changes={
                    r["sku"]: amounts[r["sku"]] - r["boxes"]
                    for r in group
                    if amounts[r["sku"]] != r["boxes"]
                },
            )
        )
    return out


def explain(result, data, c, k):
    rows, stats, groups, pools = result
    r = rows[k]
    base, details = data
    if k not in details or r["initial"] is None:
        return dict(row=r)
    orig = base[k]
    t = r["order"] or 0
    d, arr, lines = details[k]
    raw = trace(r["dc"], d, arr, r["ss"])[0]
    current, a = evaluate(r, details[k], c, t, r["boxes"])
    origrows, original = evaluate(
        orig, details[k], c, orig["order"] or 0, orig["initial"]
    )
    delayed, delay = evaluate(r, details[k], c, t, r["boxes"], delay=1)
    target = t + r["lead"]
    for series, summary in [(origrows, original), (current, a), (delayed, delay)]:
        summary["weekGap"] = series[target][-1]
        summary["shortByDate"] = sum(line[-1] for line in series[: target + 1])
    start = (orig["order"] or 0) + r["lead"]
    opening = raw[start][1]
    peak = 0
    for j in range(start, orig["end"]):
        gap = sum(d[start : j + 1]) + r["ss"] - opening - sum(arr[start : j + 1])
        if gap > peak:
            peak = gap
            peak_at = j
    formula = (
        None
        if not peak or not orig["initial"]
        else dict(
            start=monday(start),
            end=monday(orig["end"] - 1),
            peak=monday(peak_at),
            dc=opening,
            demand=sum(d[start : peak_at + 1]),
            inbound=sum(arr[start : peak_at + 1]),
        )
    )
    following = groups.get((r["supplier"], r["coo"], t + c["review"]), [])
    basket = (
        (
            pools[(r["supplier"],r["coo"]), t, r["lead"]]
            if r.get("pool")
            else groups[r["supplier"], r["coo"], t]
        )
        if r["boxes"]
        else []
    )
    return dict(
        row=r,
        base=raw,
        timeline=current,
        lines=lines,
        original=original,
        now=a,
        delay=delay,
        members=[z["sku"] for z in basket],
        formula=formula,
        options=alternatives(basket, details, c, following) if basket else [],
    )
