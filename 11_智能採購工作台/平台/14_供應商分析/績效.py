"""Order cohorts, with dated cancellations and split receipts, independent of scenarios."""

from collections import defaultdict
from datetime import date
from pathlib import Path
import sqlite3, statistics, math

HERE14 = Path(__file__).parent.resolve()


def database(file, f):
    with sqlite3.connect(file) as db:
        db.executescript((HERE14 / "資料結構.sql").read_text())
        db.executemany(
            "INSERT OR IGNORE INTO supplier(supplier) VALUES (?)",
            [(r["supplier"],) for r in f.rows],
        )
        if hasattr(f, "hash"):
            db.executemany(
                "INSERT OR IGNORE INTO item_master VALUES (?,?,?,?,?)",
                [
                    (f.hash, r["sku"], r["supplier"], r["coo"], r["days"])
                    for r in f.rows
                ],
            )
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Orphan record")


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return db


def approved(db, sku):
    return [
        dict(r)
        for r in db.execute(
            "select * from source where sku=? and approved=1 and length(trim(evidence))>0 order by supplier,coo",
            (sku,),
        )
    ]


def day(s):
    dt = date.fromisoformat(s)
    if dt.isoformat() != s:
        raise ValueError("ISO date required")
    return dt


def performance(db, supplier, start, end, asof):
    lo, hi, cut = map(day, (start, end, asof))
    if hi < lo or lo > cut:
        raise ValueError("period")
    events = defaultdict(list)
    for e in db.execute(
        "select * from delivery where supplier=? order by actual,event", (supplier,)
    ):
        if day(e["actual"]) <= cut:
            events[e["po"], e["line"]].append(e)
    orders = defaultdict(list)
    cancelled = set()
    seen = set()
    price = defaultdict(lambda: [0.0, 0])
    missing_price = 0

    for r in db.execute(
        "select * from po join po_line using(supplier,po) where supplier=?", (supplier,)
    ):
        placed = day(r["ordered_on"])
        due = day(r["promised"])
        if placed > cut:
            continue
        po = r["po"]
        seen.add(po)
        lines = events[po, r["line"]]
        if due < placed or any(day(e["actual"]) < placed for e in lines):
            raise ValueError("event before PO")
        net = r["ordered"] - sum(e["quantity"] for e in lines if e["kind"] == "CANCEL")
        if net < 0:
            raise ValueError("over-cancelled")
        if net == 0:
            if any(e["kind"] == "RECEIPT" for e in lines):
                raise ValueError("cancelled receipt conflict")
            cancelled.add(po)
            continue
        rec = [e for e in lines if e["kind"] == "RECEIPT"]
        total = on = 0
        complete = None
        for e in rec:
            total += e["quantity"]
            if day(e["actual"]) <= due:
                on += e["quantity"]
            if complete is None and total >= net:
                complete = (day(e["actual"]) - placed).days
        orders[po].append((due, net, min(net, total), on, complete, rec))
    lead = []
    n = timely = full = ordered = filled = future = 0
    for lines in orders.values():
        last = max(l[0] for l in lines)
        if last > cut:
            future += 1
            continue
        if not lo <= last <= hi:
            continue
        n += 1
        timely += all(l[3] > 0 for l in lines)
        full += all(l[3] >= l[1] for l in lines)
        if all(l[4] != None for l in lines):
            lead.append(max(l[4] for l in lines))
        for due, q, got, on, days, receipts in lines:
            ordered += q
            filled += got
            for e in receipts:
                if (
                    e["amount"] is None
                    or not e["currency"]
                    or not math.isfinite(e["amount"])
                ):
                    missing_price += e["quantity"]
                    continue
                key = e["currency"].strip().upper()
                price[key][0] += e["amount"]
                price[key][1] += e["quantity"]
    return dict(
        start=start,
        end=end,
        asof=asof,
        orders=n,
        completed=len(lead),
        future=future,
        cancelled=len(cancelled - set(orders)),
        lead=statistics.mean(lead) if lead else None,
        sd=statistics.stdev(lead) if len(lead) > 1 else None,
        ontime=timely / n if n else None,
        otCount=timely,
        otif=full / n if n else None,
        fullCount=full,
        fill=filled / ordered if ordered else None,
        filled=filled,
        ordered=ordered,
        purchases={
            k: dict(cost=a / q, units=q, amount=a) for k, (a, q) in price.items()
        },
        unpriced=missing_price,
    )
