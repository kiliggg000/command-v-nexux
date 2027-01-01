"""Scenario-isolated internal purchase orders. Nothing leaves loopback."""

from 集運 import *
from 補貨引擎 import plan
from 需求預測 import now
from 績效 import approved


def init(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS simulation(scenario TEXT PRIMARY KEY, revision INTEGER NOT NULL, content TEXT NOT NULL)"
    )


def ledger(conn, key):
    a = conn.execute(
        "select revision,content from simulation where scenario=?", (key,)
    ).fetchone()
    return (a[0], json.loads(a[1])) if a else (0, [])


def commit(db, key, rev, records):
    if rev:
        check(
            db.execute(
                "update simulation set revision=?,content=? where scenario=? and revision=?",
                (rev + 1, json.dumps(records), key, rev),
            ).rowcount
            == 1,
            "stale",
        )
    else:
        db.execute(
            "insert into simulation values(?,?,?)", (key, 1, json.dumps(records))
        )


def activate(plan_id, id, comparison, params, rev):
    p = next((x for x in comparison["plans"] if x["id"] == plan_id), None)
    check(p and not p["issues"], "blocked")
    base = next(
        (
            a
            for a in comparison["plans"]
            if a["id"] == "separate-20ft" and not a["issues"]
        ),
        None,
    )
    p = dict(p, saving=round(base["total"] - p["total"], 2) if base else None)
    lines = []
    for i, s in enumerate(comparison["lines"]):
        timing = next(a for a in p["timing"] if a["sku"] == s["sku"])
        po = next(
            j
            for j, g in enumerate(comparison["suppliers"])
            if (s["supplier"], s["order"], s["coo"])
            == (g["supplier"], g["order"], g["coo"])
        )
        prefix = f"SIM-{id:04d}"
        allocation = [
            dict(
                container=f"{prefix}-K{j+1}",
                boxes=sum(it["cases"] for it in z["items"] if it["sku"] == s["sku"]),
            )
            for j, z in enumerate(p["bins"])
        ]
        allocation = [a for a in allocation if a["boxes"]]
        group = f"{prefix}-S{timing['group']+1}"
        lines.append(
            dict(
                sku=s["sku"],
                supplier=s["supplier"],
                pack=s["pack"],
                boxes=s["boxes"],
                price=s["price"],
                po=f"{prefix}-P{po+1}",
                shipment=group,
                allocation=allocation,
                ordered=s["boxes"] * s["pack"],
                expect=s["boxes"] * s["pack"],
                order=s["order"],
                planned=timing["depart"],
                depart=timing["depart"],
                promise=timing["eta"],
                eta=timing["eta"],
                confirmed=False,
                lots=[],
                received=[],
            )
        )
    return dict(
        id=id,
        created=False,
        consumed=rev,
        params=params,
        plan={k: v for k, v in p.items() if k != "bins"},
        lines=lines,
        log=[dict(time=now(), op="approved")],
    )


def received(l):
    return sum(a["qty"] for a in l["received"])


def inroad(l):
    return sum(a["left"] for a in l["lots"])


def pending(l):
    return l["expect"] - received(l) - inroad(l)


def delayed(l):
    return (
        (l["eta"] > l["promise"] and pending(l) > 0)
        or any(x["eta"] > l["promise"] and x["left"] for x in l["lots"])
        or any(x["week"] > l["promise"] for x in l["received"])
    )


def action(rec, event):
    op = event["action"]
    log = dict(op=op, time=now())
    if op == "create":
        check(not rec["created"], "state")
        rec["created"] = True
    else:
        check(rec["created"], "state")
        l = next((x for x in rec["lines"] if x["sku"] == event["sku"]), None)
        check(l and received(l) < l["ordered"], "state")
        log["sku"] = l["sku"]
        if op == "confirm":
            check(not l["confirmed"], "state")
            l["confirmed"] = True
        else:
            check(l["confirmed"], "state")
            if op == "revise":
                qty = number(event["qty"], received(l) + inroad(l), l["ordered"], True)
                depart = number(event["depart"], l["order"], H - 1, True)
                eta = number(event["eta"], depart, H - 1, True)
                l.update(expect=qty, depart=depart, eta=eta)
                log.update(qty=qty, depart=depart, eta=eta)
            elif op == "ship":
                qty = number(event["qty"], 1, pending(l), True)
                depart = number(event["depart"], l["order"], H - 1, True)
                eta = number(event["eta"], depart, H - 1, True)
                batch = dict(
                    id=len(l["lots"]) + 1,
                    qty=qty,
                    left=qty,
                    depart=depart,
                    eta=eta,
                    transit=False,
                )
                l["lots"].append(batch)
                log.update(batch)
            else:
                lot = next((a for a in l["lots"] if a["id"] == event["lot"]), None)
                check(lot and lot["left"], "state")
                log["lot"] = lot["id"]
                if op == "transit":
                    check(not lot["transit"], "state")
                    lot["transit"] = True
                elif op == "eta":
                    lot["eta"] = number(event["eta"], lot["depart"], H - 1, True)
                    log["eta"] = lot["eta"]
                elif op == "receive":
                    check(lot["transit"], "state")
                    qty = number(event["qty"], 1, lot["left"], True)
                    week = number(event["week"], lot["depart"], H - 1, True)
                    lot["left"] -= qty
                    l["received"].append(dict(lot=lot["id"], qty=qty, week=week))
                    log.update(week=week, qty=qty)
                else:
                    raise ValueError("state")
    rec["log"].append(log)


def schedule(l):
    a = [0] * H
    for x in l["received"]:
        a[x["week"]] += x["qty"]
    for x in l["lots"]:
        a[x["eta"]] += x["left"]
    a[l["eta"]] += pending(l)
    check(sum(a) == l["expect"], "balance")
    return a


def apply_orders(data, c, records):
    base, details = data[0].copy(), data[1].copy()
    for rec in records:
        if not rec["created"]:
            continue
        for l in rec["lines"]:
            k = l["sku"]
            r = base[k] = base[k].copy()
            d, arr, hist = details[k]
            arr = list(map(sum, zip(arr, schedule(l))))
            details[k] = (d, arr, hist)
            p = plan(d, arr, r["dc"], r["ss"], r["lead"], c, r["pack"])
            late = r["late"] + int(delayed(l) and received(l) < l["ordered"])
            r.update(
                p,
                pending=r["pending"] + pending(l),
                git=r["git"] + inroad(l),
                late=late,
                out=monday(p["risk"]),
                original=monday(p["order"]),
                initial=p["boxes"],
                level=(
                    "urgent"
                    if p["risk"] is not None and p["risk"] < 2
                    else "watch" if p["order"] == 0 or late else "normal"
                ),
            )
    return base, details


def remedies(l, r, detail, c, params, db):
    d, arr, _ = detail
    orig = schedule(l)
    bare = [v - u for v, u in zip(arr, orig)]

    def stats(s):
        future = [a + b for a, b in zip(bare, s)]
        _, hold, lost = trace(r["dc"], d, future, r["ss"])
        gap = trace(r["dc"], d[: l["promise"] + 1], future[: l["promise"] + 1], 0)[2]
        return dict(
            lost=lost, gap=gap, cost=round(hold * c["carry"] + lost * params["loss"], 2)
        )

    target = [0] * H
    target[l["promise"]] = l["ordered"]
    before = stats(target)
    options = []

    decision = max(
        [l["order"]]
        + [x["depart"] for x in l["lots"]]
        + [x["week"] for x in l["received"]]
    )

    def option(kind, a=None, fee=0, supplier=None):
        item = dict(kind=kind, supplier=supplier)
        if a is not None:
            x = stats(a)
            # Charge an incremental breach at the promise only if it is not already counted at week 40.
            transient = max(
                0, x["gap"] - before["gap"] - max(0, x["lost"] - before["lost"])
            )
            item.update(
                x,
                extra=round(
                    x["cost"] + fee - before["cost"] + transient * params["loss"], 2
                ),
                fee=fee,
            )
        options.append(item)

    option("wait", orig)
    # A new order is charged once and is not added to any confirmed PO.
    t = r.get("order")
    b = r.get("boxes")
    q = r.get("quote")
    cycle = q["review"] if q else c["review"]
    earliest = ceil(decision / cycle) * cycle
    ok = (
        t is not None
        and t > earliest
        and b
        and r["status"] in ("later", "now")
        and b >= (q["moq"] if q else c["supQ"])
        and r["value"] >= (q["mov"] * q["fx"] if q else c["supV"])
    )
    a = orig.copy()
    if ok:
        a[earliest + r["lead"]] += b * r["pack"]
        option(
            "advance",
            a,
            r["value"]
            + ceil(b / c["capacity"]) * (q["freight"] if q else c["freight"]),
        )
    else:
        option("advance")
    alt = False
    for v in approved(db, l["sku"]):
        if v["supplier"] == l["supplier"] or any(
            v[k] is None
            for k in (
                "price",
                "days",
                "currency",
                "moq",
                "mov",
                "freight",
                "pack",
                "capacity",
                "calendar",
                "review",
            )
        ):
            continue
        fx = 1 if v["currency"] == "HKD" else v["fx"]
        if not fx:
            continue
        lead = ceil(decision / v["calendar"]) * v["calendar"] + ceil(v["days"] / 7)
        need = max(0, l["ordered"] - sum(orig[: l["promise"] + 1]))
        n = ceil(need / v["pack"])
        if (
            not need
            or lead >= H
            or n > v["capacity"]
            or n < max(v["moq"], c["itemQ"])
            or n * v["price"] * v["pack"] < max(v["mov"], c["itemV"] / fx)
        ):
            continue
        a = orig.copy()
        a[lead] += n * v["pack"]
        option(
            "alternative",
            a,
            n * v["pack"] * v["price"] * fx + ceil(n / c["capacity"]) * v["freight"],
            v["supplier"],
        )
        alt = True
    if not alt:
        option("alternative")
    a = orig.copy()
    changed = False
    for x in l["lots"] + [dict(left=pending(l), eta=l["eta"], depart=l["depart"])]:
        if x["eta"] > max(x["depart"], decision) and x["left"]:
            a[x["eta"]] -= x["left"]
            a[x["eta"] - 1] += x["left"]
            changed = True
    option("rush", a if changed else None, c["rush"])
    a = [0] * H
    for x in l["received"]:
        a[x["week"]] += x["qty"]
    for x in l["lots"]:
        a[x["eta"]] += x["left"]
    option("accept", a)
    return dict(
        options=options,
        before=before,
        boxes=r["boxes"],
        date=r["date"],
        out=r["out"],
        cost=r.get("cost"),
    )


def summary(records):
    lines = [l for rec in records if rec["created"] for l in rec["lines"]]
    done = [l for l in lines if received(l) == l["ordered"]]
    plans = [r["plan"] for r in records if r["created"]]
    return dict(
        quoted=round(sum(r["total"] for r in plans), 2) if plans else None,
        saving=(
            round(sum(r["saving"] for r in plans), 2)
            if plans and all(r.get("saving") is not None for r in plans)
            else None
        ),
        created=len(set(l["po"] for l in lines)),
        active=sum(delayed(l) and received(l) < l["ordered"] for l in lines),
        finished=len(done),
        onTime=sum(not delayed(l) for l in done),
        received=sum(received(l) for l in lines),
        ordered=sum(l["ordered"] for l in lines),
    )


def display(records, res, data, c, conn):
    result = []
    for rec in records[::-1]:
        lines = []
        for l in rec["lines"]:
            k = l["sku"]
            impact = (
                remedies(l, res[0][k], data[1][k], c, rec["params"], conn)
                if rec["created"]
                else None
            )
            lines.append(
                dict(
                    l,
                    done=received(l),
                    road=inroad(l),
                    open=pending(l),
                    late=delayed(l),
                    impact=impact,
                )
            )
        result.append(
            dict(
                id=rec["id"],
                created=rec["created"],
                plan=rec["plan"],
                lines=lines,
                log=rec["log"],
            )
        )
    return result
