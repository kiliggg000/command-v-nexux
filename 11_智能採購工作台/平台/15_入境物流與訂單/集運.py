from 裝載 import *
from 補貨引擎 import trace, H, monday
import json, hashlib, copy

# Synthetic rates and dimensions, not commercial quotes.
DEFAULT = dict(
    mode="A",
    rule="cap",
    geometry="missing",
    waiting=2,
    handling=1,
    palletFee=30,
    loss=5,
    lcl=450,
    pallet=dict(
        Length=1200, Width=1000, Height=140, Tare=22, MaxHeight=2000, MaxWeight=1000
    ),
    fleet=[
        dict(name=k, dim=d, kg=kg, fee=fee, balance=20)
        for k, d, kg, fee in [
            ("20ft", [5900, 2350, 2390, 2330, 2270], 24000, 3000),
            ("40ft", [12000, 2350, 2390, 2330, 2270], 26000, 4800),
            ("40HQ", [12000, 2350, 2690, 2330, 2570], 26000, 5300),
            ("Other", [8000, 2300, 2300, 2200, 2150], 18000, 4200),
        ]
    ],
)


def fingerprint(obj):
    return hashlib.sha256(
        json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def seed(rows, ids, c, caps):
    check(c["sim"] and 0 < len(ids) <= 16 and len(set(ids)) == len(ids), "basket")
    result = copy.deepcopy(DEFAULT)
    lines = []
    for k in ids:
        r = rows[k]
        check(r["status"] != "missing", "missing")
        q = r.get("quote", {})
        order = r["order"] or 0
        lead = r["lead"]
        lines.append(
            dict(
                sku=k,
                supplier=r["supplier"],
                coo=r["coo"],
                cap=caps.get(k) if q.get("kind", "master") == "master" else None,
                pack=r["pack"],
                price=q["price"] * q["fx"] if q else c["price"],
                boxes=r["boxes"],
                order=order,
                moq=q.get("moq", c["supQ"]),
                mov=round(q["mov"] * q["fx"], 2) if q else c["supV"],
                ready=order + lead - 1,
                travel=1,
                wait=1,
                due=order + lead + 1,
                route="",
                pickup="",
                compat="",
                dim=[None] * 3,
                kg=None,
                rotate="fixed",
                layers=1,
                fragile=False,
                top=0,
                support=100,
            )
        )
    result["lines"] = lines
    return result


def normalize(rows, raw, c, caps):
    check(isinstance(raw, dict) and isinstance(raw["lines"], list), "input")
    default = seed(rows, [l["sku"] for l in raw["lines"]], c, caps)
    mode = raw["mode"]
    check(mode in ("A", "B", "C") and raw["rule"] in ("cap", "min", "both"), "mode")
    check(raw["geometry"] in ("missing", "sim", "entered"), "dimensions")
    for key in ("waiting", "handling", "palletFee", "loss", "lcl"):
        number(raw[key])
    for k in default["pallet"]:
        number(raw["pallet"][k], 1, 10000, True)
    check(
        [b["name"] for b in raw["fleet"]] == [b["name"] for b in default["fleet"]],
        "fleet",
    )
    for b in raw["fleet"]:
        dims(b["dim"], 5)
        number(b["kg"], 1)
        number(b["fee"])
        number(b["balance"], 0, 50)
    suppliers = {}
    issues = []
    goods = 0
    lines = []
    for original, line in zip(default["lines"], raw["lines"]):
        s = {k: line[k] for k in original}
        for k in ("sku", "supplier", "coo", "price", "pack", "cap"):
            check(s[k] == original[k], "stale")
        for k in ("order", "ready", "wait", "travel", "due"):
            number(s[k], 0, H - 1, True)
        check(s["ready"] >= s["order"] and s["ready"] + s["travel"] < H, "dates")
        for k in ("pickup", "compat", "route"):
            check(isinstance(s[k], str) and len(s[k]) < 90, "input")
            s[k] = s[k].strip()
        n = number(s["boxes"], 1, 50000, True)
        s["boxes"] = n
        number(s["moq"], 0, 1000000, True)
        number(s["mov"], 0, 1e12)
        value = n * s["pack"] * s["price"]
        goods += value
        r = rows[s["sku"]]
        q = r.get("quote")
        if s["ready"] + s["travel"] < s["order"] + r["lead"]:
            issues.append("lead " + s["sku"])
        if n < c["itemQ"] or value < c["itemV"]:
            issues.append("item " + s["sku"])
        if q:
            if s["moq"] < q["moq"] or s["mov"] < round(q["mov"] * q["fx"], 2):
                issues.append("contract " + s["sku"])
            if (
                q["capacity"]
                and n > q["capacity"]
                or s["order"] % q["calendar"]
                or q["review"] % q["calendar"]
            ):
                issues.append("contract " + s["sku"])
        key = (s["supplier"], s["order"], s["coo"])
        g = suppliers.setdefault(
            key,
            dict(
                supplier=s["supplier"],
                order=s["order"],
                coo=s["coo"],
                boxes=0,
                value=0,
                moq=s["moq"],
                mov=s["mov"],
            ),
        )
        check((g["moq"], g["mov"]) == (s["moq"], s["mov"]), "terms")
        g["boxes"] += n
        g["value"] += value
        if s["sku"] == "BAEFAA" and (s["cap"] == 900 or c.get("_dual")) and raw["rule"] != "cap":
            if n < 900:
                issues.append("MOQ900 BAEFAA")
            if raw["rule"] == "min":
                s["cap"] = None
        if mode != "A":
            check(raw["geometry"] != "missing", "dimensions")
            dims(s["dim"], 3)
            axes(s)
            number(s["kg"], 0.001)
            number(s["layers"], 1, 1000, True)
            number(s["top"])
            number(s["support"], 1, 100)
            check(type(s["fragile"]) == bool, "input")
        lines.append(s)
    for g in suppliers.values():
        g["value"] = round(g["value"], 2)
        if g["boxes"] < g["moq"] or g["value"] < g["mov"]:
            issues.append("MOQ/MOV " + g["supplier"])
    check(sum(s["boxes"] for s in lines) <= (3000 if mode == "C" else 15000), "limit")
    return lines, list(suppliers.values()), issues, round(goods, 2)


def group(lines, method):
    groups = []
    for s in sorted(lines, key=lambda s: (s["ready"], s["sku"])):

        def fits(g):
            if method == "separate":
                return False
            for a in g:
                if not s.get("supplier") or not s.get("coo") or a.get("supplier") != s["supplier"] or a["coo"] != s["coo"] or a["travel"] != s["travel"]:
                    return False
                if method == "week" and a["ready"] != s["ready"]:
                    return False
                if (
                    s["ready"] - a["ready"] > a["wait"]
                    or s["ready"] + a["travel"] > a["due"]
                ):
                    return False
                for k in ("route", "pickup", "compat"):
                    if s[k] and a[k] and s[k] != a[k]:
                        return False
            return s["ready"] + s["travel"] <= s["due"]

        dest = next((g for g in groups if fits(g)), None)
        if dest is None:
            dest = []
            groups.append(dest)
        dest.append(s)
    return groups


def metrics(s, details, row, c, eta):
    d, arr, _ = details
    rows, hold, lost = trace(row["dc"], d, arr, row["ss"], eta, s["boxes"] * s["pack"])
    return hold * c["carry"], lost


def compare(raw, rows, details, c, caps):
    lines, suppliers, issues, goods = normalize(rows, raw, c, caps)
    output = []
    errors = []
    mode = raw["mode"]
    memo = {}
    for method in ("separate", "week", "window"):
        batches = group(lines, method)
        for b in raw["fleet"][: 1 if mode == "A" else 4]:
            try:
                blocked = issues.copy()
                pending = []
                bins = []
                timing = []
                wait = lost = hold = lateqty = 0
                for j, g in enumerate(batches):
                    depart = max(s["ready"] for s in g)
                    for s in g:
                        k = s["sku"]
                        eta = depart + s["travel"]
                        offset = depart - s["ready"]
                        if eta > s["due"]:
                            blocked.append("deadline " + k)
                        if len(g) > 1 and not all(
                            s[t] for t in ("route", "pickup", "compat")
                        ):
                            pending.append(k)
                        h, l = metrics(s, details[k], rows[k], c, eta)
                        h0, l0 = metrics(
                            s, details[k], rows[k], c, s["ready"] + s["travel"]
                        )
                        # Exposure until the delayed arrival (rather than netting away an earlier stockout).
                        d, arr, _ = details[k]
                        if offset:
                            baseline = trace(
                                rows[k]["dc"],
                                d[:eta],
                                arr[:eta],
                                0,
                                s["ready"] + s["travel"],
                                s["boxes"] * s["pack"],
                            )[2]
                            lateqty += max(
                                0,
                                trace(rows[k]["dc"], d[:eta], arr[:eta], 0)[2]
                                - baseline
                                - max(0, l - l0),
                            )
                        hold += h
                        lost += l
                        wait += offset * s["boxes"] * raw["waiting"]
                        timing.append(
                            dict(sku=k, depart=depart, eta=eta, waiting=offset, group=j)
                        )
                    key = (b["name"], tuple(s["sku"] for s in g))
                    if key not in memo:
                        source = {s["sku"]: s for s in g}
                        memo[key] = (
                            ratios(source)
                            if mode == "A"
                            else (
                                pallets(source, b, raw["pallet"])
                                if mode == "B"
                                else cartons(source, b)
                            )
                        )
                    for z in memo[key]:
                        if not z.get("balanced", True):
                            blocked.append("balance")
                        bins.append(dict(z, group=j))
                count = len(bins)
                cbm = sum(z.get("cbm", 0) for z in bins)
                kg = sum(z.get("kg", 0) for z in bins)
                handling = sum(s["boxes"] for s in lines) * raw["handling"]
                pallet = (
                    sum(len(z["items"]) for z in bins) * raw["palletFee"]
                    if mode == "B"
                    else 0
                )
                for is_lcl in (
                    [False, True] if mode != "A" and b["name"] == "20ft" else [False]
                ):
                    freight = (
                        sum(
                            max(
                                sum(z["cbm"] for z in bins if z["group"] == j),
                                sum(z["kg"] for z in bins if z["group"] == j) / 1000,
                            )
                            * raw["lcl"]
                            for j in range(len(batches))
                        )
                        if is_lcl
                        else count * b["fee"]
                    )
                    logistics = freight + handling + pallet
                    loss = (lost + lateqty) * raw["loss"]
                    total = goods + logistics + wait + hold + loss
                    name = "LCL" if is_lcl else b["name"]
                    output.append(
                        dict(
                            id=method + "-" + name,
                            method=method,
                            name=name,
                            count=None if is_lcl else count,
                            timing=timing,
                            goods=goods,
                            freight=freight,
                            handling=handling,
                            pallet=pallet,
                            logistics=logistics,
                            wait=wait,
                            hold=hold,
                            lost=lost,
                            lateqty=lateqty,
                            loss=loss,
                            total=round(total, 2),
                            issues=sorted(set(blocked)),
                            pending=pending,
                            volume=(
                                None
                                if is_lcl or mode == "A"
                                else cbm
                                * 1e9
                                / (count * b["dim"][0] * b["dim"][1] * b["dim"][2])
                            ),
                            weight=(
                                None
                                if is_lcl or mode == "A"
                                else kg / (count * b["kg"])
                            ),
                            ratio=(
                                sum(z["used"] for z in bins) / count
                                if mode == "A"
                                else None
                            ),
                            dim=None if is_lcl or mode == "A" else b["dim"],
                            bins=[] if is_lcl else bins,
                        )
                    )
            except ValueError as e:
                errors.append(dict(method=method, name=b["name"], error=str(e)))
    output.sort(key=lambda a: (bool(a["issues"]), bool(a["pending"]), a["total"]))
    return dict(
        plans=output, errors=errors, suppliers=suppliers, lines=lines, mode=mode
    )
