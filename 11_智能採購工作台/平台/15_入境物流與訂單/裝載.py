"""Offline deterministic packing. Millimetres, kilograms, HKD. No warehouse allocation."""

from itertools import permutations
from math import ceil, floor, isfinite
from collections import defaultdict, deque
from 裝運驗證 import palletize, load


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def number(v, low=0, high=1e8, integer=False):
    check(
        type(v) in (int, float)
        and isfinite(v)
        and low <= v <= high
        and (not integer or int(v) == v),
        "input",
    )
    return int(v) if integer else v


def dims(values, n):
    check(len(values) == n, "dimensions")
    return [number(x, 1, 50000, True) for x in values]


def axes(line):
    l, w, h = dims(line["dim"], 3)
    a = line["rotate"]
    check(a in ("fixed", "upright", "free"), "rotation")
    return (
        sorted(set(permutations((l, w, h))))
        if a == "free"
        else [(l, w, h), (w, l, h)] if a == "upright" else [(l, w, h)]
    )


def overlap(a, b):
    return all(
        a["pos"][i] < b["pos"][i] + b["dim"][i]
        and b["pos"][i] < a["pos"][i] + a["dim"][i]
        for i in range(3)
    )


def validate(items, box, lines, mode):
    L, W, H, D, E = dims(box["dim"], 5)
    total = sum(x["kg"] for x in items)
    check(0 < total <= box["kg"] + 1e-7, "payload")
    stacks = defaultdict(list)
    for a in items:
        x, y, z = a["pos"]
        l, w, h = a["dim"]
        check(
            min(x, y, z) >= 0 and x + l <= L and y + w <= W and z + h <= H, "boundary"
        )
        check(w <= D and h <= E, "door")
        if mode == "C":
            row = lines[a["sku"]]
            check(tuple(a["dim"]) in axes(row) and a["kg"] == row["kg"], "rotation")
        stacks[x, y, l, w].append(a)
    # Only fully supported, aligned single-SKU towers are allowed.
    bases = []
    for pile in stacks.values():
        z = 0
        for i, item in enumerate(sorted(pile, key=lambda p: p["pos"][2])):
            check(item["pos"][2] >= z, "collision")
            check(item["pos"][2] == z and item["sku"] == pile[0]["sku"], "support")
            if mode == "C":
                v = lines[item["sku"]]
                check(
                    len(pile) <= v["layers"] and (not v["fragile"] or len(pile) == 1),
                    "layers",
                )
                check((len(pile) - 1 - i) * v["kg"] <= v["top"] + 1e-7, "crush")
            z += item["dim"][2]
        bases.append(min(pile, key=lambda a: a["pos"][2]))
    active = []
    for a in sorted(bases, key=lambda a: a["pos"][0]):
        active = [b for b in active if b["pos"][0] + b["dim"][0] > a["pos"][0]]
        check(not any(overlap(a, b) for b in active), "collision")
        active.append(a)
    centre = [
        sum(a["kg"] * (a["pos"][i] + a["dim"][i] / 2) for a in items) / total
        for i in range(3)
    ]
    offset = max(abs(centre[0] / L - 0.5), abs(centre[1] / W - 0.5)) * 100
    return dict(
        kg=total,
        cbm=sum(a["dim"][0] * a["dim"][1] * a["dim"][2] for a in items) / 1e9,
        center=centre,
        offset=offset,
        balanced=offset <= box["balance"] + 1e-8,
        items=items,
    )


def materialize(items, box, lines, mode):
    # Shift the rigid load to centre its mass within remaining clearances.
    for i in (0, 1):
        centre = sum(a["kg"] * (a["pos"][i] + a["dim"][i] / 2) for a in items) / sum(
            a["kg"] for a in items
        )
        shift = min(
            box["dim"][i] - max(a["pos"][i] + a["dim"][i] for a in items),
            max(0, round(box["dim"][i] / 2 - centre)),
        )
        for a in items:
            a["pos"][i] += shift
    return validate(items, box, lines, mode)


def cartons(lines, b):
    L, W, H, D, E = b["dim"]
    payload = b["kg"]
    bins = []
    items = []
    x = y = depth = mass = 0
    for s in sorted(lines.values(), key=lambda s: (-s["kg"], s["sku"])):
        check(s["kg"] <= payload, "payload")
        feasible = []
        for l, w, h in axes(s):
            if l > L or w > W or h > H or w > D or h > E:
                continue
            levels = min(
                H // h,
                s["layers"],
                1 if s["fragile"] else 1 + floor(s["top"] / s["kg"] + 1e-9),
            )
            feasible.append(((L // l) * (W // w) * levels, levels, l, w, h))
        check(feasible, "door")
        _, levels, l, w, h = max(feasible)
        remaining = s["boxes"]
        while remaining:
            if y + w > W:
                x += depth
                y = depth = 0
            n = min(remaining, levels, floor((payload - mass) / s["kg"] + 1e-9))
            if x + l > L or n < 1:
                check(items, "payload")
                bins.append(materialize(items, b, lines, "C"))
                x = y = depth = mass = 0
                items = []
                continue
            for j in range(n):
                items.append(
                    dict(
                        sku=s["sku"],
                        pos=[x, y, j * h],
                        dim=[l, w, h],
                        kg=s["kg"],
                        cases=1,
                        layer=j + 1,
                    )
                )
            mass += s["kg"] * n
            remaining -= n
            depth = max(depth, l)
            y += w
    if items:
        bins.append(materialize(items, b, lines, "C"))
    return bins


def pallets(lines, b, p):
    L, W, H, D, E = b["dim"]
    allp = []
    by = defaultdict(deque)
    for s in lines.values():
        l, w, h = dims(s["dim"], 3)
        c = dict(
            Length=l,
            Width=w,
            Height=h,
            GrossWeight=s["kg"],
            Rotate=int(s["rotate"] != "fixed"),
            MaxLayers=(
                1 if s["fragile"] else min(s["layers"], floor(s["top"] / s["kg"]) + 1)
            ),
        )
        spec = dict(p, MaxHeight=min(H, E, p["MaxHeight"]))
        for a in palletize(s["boxes"], s["pack"], c, spec):
            allp.append(dict(a, SKU=s["sku"]))
    for a in sorted(allp, key=lambda a: -a["毛重"]):
        by[a["SKU"], a["箱"]].append(a)
    box = dict(
        InternalLength=L,
        InternalWidth=W,
        InternalHeight=H,
        DoorWidth=D,
        DoorHeight=E,
        MaxPayload=b["kg"],
        MaxCBM=L * W * H / 1e9,
        Positions=100000,
    )
    bins = []
    for g in load(allp, p, box):
        items = []
        for sku, x, y, n in g["位置"]:
            a = by[sku, n].popleft()
            items.append(
                dict(
                    sku=sku,
                    pos=[x, y, 0],
                    dim=[p["Length"], p["Width"], a["高度"]],
                    kg=a["毛重"],
                    cases=n,
                    layer=1,
                    per=a["每层箱"],
                    levels=a["层数"],
                    limit=a["最大层"],
                    turned=a["旋转"],
                )
            )
        bins.append(materialize(items, b, lines, "B"))
    return bins


def ratios(lines):
    # Integer cases only, even when a fractional lower bound cannot be attained.
    from fractions import Fraction

    bins = []
    for s in sorted(lines.values(), key=lambda a: (a["cap"] or 0, a["sku"])):
        cap = s["cap"]
        check(cap, "capacity")
        n = s["boxes"]
        while n:
            slot = next((z for z in bins if (1 - z["used"]) * cap >= 1), None)
            if slot is None:
                slot = dict(used=Fraction(), items=[])
                bins.append(slot)
            q = min(n, int((1 - slot["used"]) * cap))
            slot["items"].append(dict(sku=s["sku"], cases=q, ratio=q / cap))
            slot["used"] += Fraction(q, cap)
            n -= q
    for slot in bins:
        slot["used"] = float(slot["used"])
    return bins
