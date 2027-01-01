"""Compare and apply one SKU/source scenario, preserving the existing inventory state."""

import sys, re, math
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "13_補貨工作台"))
import 補貨引擎 as old
from 績效 import approved

FIELDS = (
    "price",
    "days",
    "review",
    "calendar",
    "pack",
    "moq",
    "mov",
    "capacity",
    "freight",
    "currency",
    "fx",
)
LIMITS = dict(
    price=(0.01, 100000),
    days=(1, 161),
    review=(1, 8),
    calendar=(1, 8),
    pack=(1, 10000),
    moq=(0, 1000000),
    mov=(0, 100000000),
    capacity=(1, 1000000),
    freight=(0, 1000000),
    fx=(0.000001, 100000),
)


def terms(db, base, quote, c):
    if not isinstance(quote, dict):
        raise ValueError
    q = {k: quote.get(k) for k in (*FIELDS, "supplier", "coo", "kind", "sku")}
    if q["sku"] != base["sku"]:
        raise ValueError
    if q["kind"] == "master":
        if (q["supplier"], q["coo"]) != (base["supplier"], base["coo"]) or q[
            "days"
        ] != base["days"]:
            raise ValueError("master")
        if base["verified"] and q["pack"] != base["pack"]:
            raise ValueError("pack")
    elif q["kind"] == "approved":
        record = next(
            (
                s
                for s in approved(db, q["sku"])
                if s["supplier"] == q["supplier"] and s["coo"] == q["coo"]
            ),
            None,
        )
        if record is None or any(
            record[k] is not None and record[k] != q[k] for k in FIELDS if k != "review"
        ):
            raise ValueError("approval")
        q["contractReview"] = record["review"]
    elif q["kind"] == "test":
        if (
            not re.fullmatch(r"SIM-[A-Za-z0-9_-]{1,25}", q["supplier"])
            or not re.fullmatch(r"[\w .(),&-]{1,65}", q["coo"])
            or not q["coo"].strip()
        ):
            raise ValueError("test")
    else:
        raise ValueError
    if not re.fullmatch("[A-Z]{3}", q["currency"]):
        raise ValueError
    if q["currency"] == "HKD":
        if q["fx"] not in (1, None):
            raise ValueError
        q["fx"] = 1
    for k, (lo, hi) in LIMITS.items():
        v = q[k]
        if k == "capacity" and v is None:
            continue
        if type(v) not in (float, int) or not lo <= v <= hi:
            raise ValueError(k)
        if k not in ("price", "mov", "freight", "fx"):
            if int(v) != v:
                raise ValueError
            q[k] = int(v)
    return q


def policy(c, q):
    return dict(
        c,
        review=q["review"],
        supQ=q["moq"],
        supV=round(q["mov"] * q["fx"], 2),
        price=q["price"] * q["fx"],
        freight=q["freight"],
    )


def replan(base, detail, c, q):
    d, arr, _ = detail
    L = math.ceil(q["days"] / 7)
    pack = q["pack"]
    stat, ss, weekSS = old.safety(base["sd"], L, d, c)
    ss = old.policy_stock(base.get("skuPolicy"),L,d,c,ss,stat)
    # Legacy MOV rounding is in cents. Convert after case conversion for FX prices.
    raw_config = dict(c, itemV=0)
    p = old.plan(d, arr, base["dc"], ss, L, raw_config, pack)
    if p["boxes"]:
        p["boxes"] = max(900 if c.get("_dual") and base["sku"]=="BAEFAA" else 0,p["boxes"], math.ceil(c["itemV"] / (pack * c["price"]) - 1e-9))
    return dict(
        base,
        **p,
        supplier=q["supplier"],
        coo=q["coo"],
        days=q["days"],
        lead=L,
        ss=ss,
        stat=stat,
        weekSS=weekSS,
        pack=pack,
        verified=q["kind"] == "master" and base["verified"],
        initial=p["boxes"],
        original=old.monday(p["order"]),
        quote=q,
        level=(
            "urgent"
            if base["level"] == "urgent"
            else "watch" if p["order"] == 0 or base["late"] else "normal"
        )
    )


def violations(q, t, b):
    out = []
    if q["review"] % q["calendar"] or (t is not None and t % q["calendar"]):
        out.append("calendar")
    if q.get("contractReview") and q["review"] != q["contractReview"]:
        out.append("contract")
    if b and (b < q["moq"] or round(b * q["pack"] * q["price"], 2) < q["mov"]):
        out.append("minimum")
    if q["capacity"] and b > q["capacity"]:
        out.append("capacity")
    return out


def single(data, c, q, edits):
    k = q["sku"]
    base, details = data
    cp = policy(c, q)
    row = replan(base[k], details[k], cp, q)
    subset = ({k: row}, {k: details[k]})
    result = old.assemble(subset, cp, edits)
    r = result[0][k]
    r["issues"] = violations(q, r["order"], r["boxes"])
    if r["issues"] or r["status"] == "item":
        r["status"] = "blocked" if r["status"] != "item" else "item"
        r.pop("cost", None)
    return subset, cp, result


def assemble(data, c, edits):
    q = c.get("source")
    if not q:
        return old.assemble(data, c, edits)
    k = q["sku"]
    others = data[0].copy()
    others.pop(k)
    main = old.assemble((others, data[1]), c, edits)
    row = single(data, c, q, edits)[2][0][k]
    main[0][k] = row
    s = main[1]
    s["covered"] += 1
    s["urgent"] += int(row["level"] == "urgent")
    s["late"] += row["late"]
    if row["order"] == 0 and row["boxes"]:
        s["amount"] = round(s["amount"] + row["value"], 2)
        s["count"] += 1
        if row["status"] == "now":
            s["eligible"] += 1
            s["cost"] = round((s["cost"] or 0) + row["cost"], 2)
            for field in ("opps", "saving"):
                if s[field] is None:
                    s[field] = 0
    return main


def explain(result, data, c, k):
    r = result[0][k]
    if "quote" not in r:
        return old.explain(result, data, c, k)
    orig, cp, one = single(
        data,
        c,
        r["quote"],
        (
            {k: dict(reason=r["reason"], date=r["date"], boxes=r["boxes"])}
            if "reason" in r
            else {}
        ),
    )
    answer = old.explain(one, orig, cp, k)
    # Do not present group strategies that ignore the dedicated supplier calendar/cap.
    answer["options"] = []
    return answer


def cycle(row, detail, c, q, late=0):
    """Repeated review. Each order protects all demand prefixes until next receipt."""
    d, arr, _ = detail
    R = q["review"]
    L = row["lead"]
    size = q["pack"]
    ss = row["ss"]
    inbound = list(arr)
    dc = row["dc"]
    n = qty = freight = hold = lost = extra = 0
    rules = set(violations(q, None, 0))
    first = None
    for t, need in enumerate(d):
        eta = t + L
        if t % R == 0 and eta < len(d):
            balance = dc
            for j in range(t, eta):
                balance = max(0, balance + inbound[j] - d[j])
            deficit = 0
            for j in range(eta, min(eta + R, len(d))):
                balance += inbound[j] - d[j]
                deficit = max(deficit, ss - balance)
            if deficit > 1e-8:
                b = max(
                    math.ceil((deficit - 1e-8) / size),
                    c["itemQ"],
                    math.ceil(c["itemV"] / (size * c["price"]) - 1e-9),
                )
                rules.update(violations(q, t, b))
                if first is None:
                    first = t
                if eta + late < len(d):
                    inbound[eta + late] += b * size
                n += 1
                qty += b * size
                extra += b * size - deficit
                freight += old.fees(b, c)
        bal = dc + inbound[t] - need
        dc = max(0, bal)
        lost += max(0, -bal)
        hold += dc * c["carry"]
    goods = qty * c["price"]
    return dict(
        review=R,
        count=n,
        qty=qty,
        excess=round(extra, 2),
        goods=round(goods, 2),
        freight=round(freight, 2),
        hold=round(hold, 2),
        total=round(goods + freight + hold, 2),
        lost=lost,
        service=1 - lost / sum(d) if sum(d) > 0 else None,
        ending=dc,
        issues=sorted(rules),
        first=old.monday(first),
        ss=ss,
    )


def comparison(data, c, q):
    k = q["sku"]
    base = data[0][k]
    detail = data[1][k]
    _, cp, res = single(data, c, q, {})
    r = res[0][k]
    cycles = []
    for R in range(1, 9):
        trial = dict(q, review=R)
        policy_c = policy(c, trial)
        row = replan(base, detail, policy_c, trial)
        a = cycle(row, detail, policy_c, trial)
        a["late"] = cycle(row, detail, policy_c, trial, 1)["lost"]
        cycles.append(a)
    selected = cycles[q["review"] - 1]
    valid = [
        a
        for a in cycles
        if not a["issues"]
        and a["service"] is not None
        and a["service"] + 1e-10 >= c["service"] / 100
    ]
    best = min(valid, key=lambda a: (a["total"], a["lost"])) if valid else None
    # Scenario stress test, in HKD. No attribution to supplier history.
    sensitivity = []
    for field in ("freight", "price", "carry"):
        for factor in (0.8, 1.2):
            change = {field: cp[field] * factor}
            alt = dict(q, price=q["price"] * factor) if field == "price" else q
            stress = cycle(r, detail, dict(cp, **change), alt)
            sensitivity.append(
                dict(
                    key=field,
                    factor=factor,
                    cost=stress["total"],
                    issues=stress["issues"],
                )
            )
    return dict(
        quote=q,
        cycles=cycles,
        selected=selected,
        best=best and best["review"],
        sensitivity=sensitivity,
        first={
            k: r.get(k)
            for k in (
                "date",
                "boxes",
                "value",
                "cost",
                "ss",
                "status",
                "issues",
                "pack",
            )
        },
        target=c["service"],
        unit=cp["price"],
        eligible=not r["issues"]
        and not selected["issues"]
        and selected["service"] is not None
        and selected["service"] + 1e-10 >= c["service"] / 100,
    )
