"""Accounting adapter for the existing 40-week supply trace and freight.compare outputs."""

from collections import defaultdict
from 補貨引擎 import trace, H
from 集運 import compare, fingerprint
from 評估 import div

ITEMS = {
    "goods": ("fixed", "case × pack × unit price", "Quote / scenario", "EA"),
    "freight": ("fixed", "loads × FCL or Σ max(t, m³) × LCL", "05", "load"),
    "pallet": ("fixed", "pallets × rate", "05", "pallet"),
    "handling": ("fixed", "cases × rate", "05", "case"),
    "other": ("fixed", "dispatches × extra rate", "07", "dispatch"),
    "hold": ("increment", "Σ (week end − no-order end) × rate", "03", "EA·week"),
    "wait": ("increment", "Σ cases × wait weeks × rate", "05", "case·week"),
    "emergency": (
        "increment",
        "extra emergency fee outside PO and freight",
        "07",
        "basket",
    ),
    "loss": ("increment", "(lost + distinct early exposure) × rate", "05", "EA"),
    "risk": ("risk", "dispatches × probability × independent loss", "07", "dispatch"),
}


def cents(x):
    return int(round(x * 100))


def opt(x, maximum=1e9):
    if x is None:
        return None
    if type(x) not in (int, float) or not 0 <= x <= maximum:
        raise ValueError("parameter")
    return x


def price_at(quote, when):
    # Never fall back to ASP, WAC or an expired/non-HKD quotation.
    if (
        not quote
        or quote.get("currency") != "HKD"
        or not quote.get("validFrom")
        or not quote.get("validTo")
    ):
        return None
    from datetime import date

    try:
        valid = (
            date.fromisoformat(quote["validFrom"])
            <= date.fromisoformat(when)
            <= date.fromisoformat(quote["validTo"])
        )
    except (ValueError, TypeError):
        return None
    if valid and quote.get("approved") is True:
        return opt(quote.get("unitPrice"))
    return None


def ledger(entries, version):
    out = []
    known = 0
    missing = []
    for k, (kind, formula, src, unit) in ITEMS.items():
        v = entries.get(k, {})
        embedded = v.get("includedIn")
        if embedded and (
            embedded == k
            or embedded not in ITEMS
            or entries.get(embedded, {}).get("amount") is None
            or entries[embedded].get("includedIn")
        ):
            raise ValueError("invalid cost parent")
        amount = v.get("amount")
        if amount is not None:
            opt(amount, 1e20)
        if not embedded:
            if amount is None:
                missing.append(k)
            else:
                known += cents(amount)
        out.append(
            dict(
                key=k,
                category=kind,
                formula=formula,
                origin=src,
                unit=unit,
                amount=amount,
                currency="HKD",
                version=version,
                includedIn=embedded,
                detail=v.get("detail", {}),
                source=v.get(
                    "source", "Simulated" if amount is not None else "Pending Data"
                ),
            )
        )
    return dict(
        items=out,
        known=known / 100,
        total=None if missing else known / 100,
        missing=missing,
    )


def fair(base, p):
    # Do not reward different scope, deferred orders, ending-stock depletion or lower service.
    reasons = []
    for k in (
        "demand",
        "opening",
        "ordered",
        "unfilledCommitments",
        "scope",
        "missing",
    ):
        if base[k] != p[k]:
            reasons.append(k)
    if p["lost"] > base["lost"] + 1e-6 or p["exposure"] > base["exposure"] + 1e-6:
        reasons.append("service")
    if p["ending"] + 1e-6 < base["ending"]:
        reasons.append("ending")
    for sku, line in base.get("lines", {}).items():
        other = p["lines"].get(sku)
        if other and (
            line["units"] != other["units"]
            or other["exposure"] > line["exposure"] + 1e-6
            or other["unmet"] > line["unmet"] + 1e-6
            or other["ending"] + 1e-6 < line["ending"]
            or other["outstanding"] != line["outstanding"]
        ):
            reasons.append("sku")
            break
    if base["issues"] or p["issues"]:
        reasons.append("rules")
    return reasons


def split(amount, weights):
    if amount is None:
        return {k: None for k in weights}
    denom = sum(weights.values())
    if not denom:
        if amount:
            raise ValueError("empty allocation")
        return dict.fromkeys(weights, 0)
    remaining = cents(amount)
    out = {}
    for i, (k, w) in enumerate(weights.items()):
        value = remaining if i == len(weights) - 1 else round(cents(amount) * w / denom)
        out[k] = value
        remaining -= value
    return out


def account(p, raw, rows, details, c, a, version):
    delay = a.get("delay", 0)
    if type(delay) != int or delay not in range(5):
        raise ValueError("delay")
    lines = {l["sku"]: l for l in raw["lines"]}
    weights = {k: l["boxes"] for k, l in lines.items()}
    horizon=a.get("weeks",H)
    if type(horizon)!=int or not 1<=horizon<=H: raise ValueError("weeks")
    period = [0] * horizon
    running = defaultdict(float)
    individual = {}
    qty = ending = opening = outstanding = total_demand = lost = early = hold0 = 0
    positions = {x["sku"]: x for x in p["timing"]}
    bygroup = defaultdict(dict)
    bycost = defaultdict(dict)
    for k, l in lines.items():
        row = rows[k]
        t = positions[k]
        d, arr, _ = details[k]
        d,arr=d[:horizon],arr[:horizon]
        n = l["boxes"] * l["pack"]
        eta = t["eta"] + delay
        qty += n
        opening += row["dc"]
        total_demand += sum(d)
        hist, previous, _ = trace(row["dc"], d, arr, row["ss"])
        timeline, holding, unmet = trace(row["dc"], d, arr, row["ss"], eta, n)
        hold0 += previous * c["carry"]
        reference = l["ready"] + l["travel"] + delay
        extra = 0
        if reference < eta:
            fast, _, fastlost = trace(row["dc"], d, arr, row["ss"], reference, n)
            extra = max(
                0,
                sum(v[-1] - u[-1] for v, u in zip(timeline[:eta], fast[:eta]))
                - max(0, unmet - fastlost),
            )
        if eta >= horizon:
            outstanding += n
        ending += timeline[-1][5]
        lost += unmet
        early += extra
        individual[k] = dict(
            supplier=l["supplier"],
            coo=l["coo"],
            ending=timeline[-1][5],
            unmet=unmet,
            exposure=extra,
            units=n,
            outstanding=n if eta >= horizon else 0,
        )
        bygroup[t["group"]][k] = l["boxes"]
        for key, value in dict(
            goods=n * l["price"],
            handling=l["boxes"] * raw["handling"],
            hold=(holding - previous) * c["carry"],
            wait=l["boxes"] * t["waiting"] * raw["waiting"],
            loss=(unmet + extra) * raw["loss"],
        ).items():
            bycost[key][k] = value
            running[key] += value
        for j, (line, old) in enumerate(zip(timeline, hist)):
            period[j] += (line[5] - old[5]) * c["carry"] + line[-1] * raw["loss"]
        period[min(horizon - 1, eta)] += extra * raw["loss"]
        period[min(horizon-1,l["order"])] += bycost["goods"][k]
        period[min(horizon-1,t["depart"])] += bycost["handling"][k] + bycost["wait"][k]
    loads = len(bygroup)
    running["freight"] = p["freight"]
    running["pallet"] = None if raw["mode"] == "A" else p["pallet"]
    included = a.get("included", {})
    if not isinstance(included, dict) or any(
        k not in ("other", "emergency", "risk")
        or v not in ("goods", "freight", "handling")
        for k, v in included.items()
    ):
        raise ValueError("inclusion")
    for key in ("other", "emergency"):
        value = opt(a.get(key))
        running[key] = (
            None
            if value is None or key in included
            else value * (loads if key == "other" else 1)
        )
    prob = opt(a.get("probability"), 1)
    severity = opt(a.get("severity"))
    running["risk"] = (
        prob * severity * loads
        if prob is not None and severity is not None and "risk" not in included
        else None
    )
    units = dict(
        goods=qty,
        handling=sum(weights.values()),
        hold=sum(bycost["hold"].values()) / c["carry"] if c["carry"] else None,
        wait=sum(x["waiting"] * weights[x["sku"]] for x in p["timing"]),
        loss=lost + early,
        pallet=sum(len(b["items"]) for b in p["bins"]) if raw["mode"] == "B" else None,
        freight=p["count"],
        other=loads,
        emergency=1,
        risk=loads,
    )
    rates = dict(
        goods={k: l["price"] for k, l in lines.items()},
        freight=(
            raw["lcl"]
            if p["name"] == "LCL"
            else next(b["fee"] for b in raw["fleet"] if b["name"] == p["name"])
        ),
        handling=raw["handling"],
        pallet=raw["palletFee"],
        other=a.get("other"),
        wait=raw["waiting"],
        hold=c["carry"],
        loss=raw["loss"],
        emergency=a.get("emergency"),
        risk=[prob, severity],
    )
    if p["name"] == "LCL" and raw["lcl"]:
        units["freight"] = p["freight"] / raw["lcl"]
    # Shared charges allocated only within their dispatch. LCL uses the same reference as module 05.
    for g, w in bygroup.items():
        depart = positions[next(iter(w))]["depart"]
        bills = [b for b in p["bins"] if b["group"] == g]
        if p["name"] == "LCL":
            from 集運 import cartons, pallets

            group = {k: lines[k] for k in w}
            bills = (
                pallets(group, raw["fleet"][0], raw["pallet"])
                if raw["mode"] == "B"
                else cartons(group, raw["fleet"][0])
            )
            cost = (
                max(sum(b["cbm"] for b in bills), sum(b["kg"] for b in bills) / 1000)
                * raw["lcl"]
            )
        else:
            cost = len(bills) * rates["freight"]
        for k, n in w.items():
            bycost["freight"][k] = cost * n / sum(w.values())
            bycost["pallet"][k] = (
                sum(1 for b in bills for x in b["items"] if x["sku"] == k)
                * raw["palletFee"]
                if raw["mode"] == "B"
                else 0
            )
            for key in ("risk", "other"):
                bycost[key][k] = (running[key] or 0) / loads * n / sum(w.values())
            period[min(horizon-1,depart)] += sum(
                bycost[kind][k] for kind in ("freight", "pallet", "risk", "other")
            )
    period[0] += running["emergency"] or 0
    book = ledger(
        {
            k: dict(
                amount=round(v, 2) if v is not None else None,
                detail=dict(quantity=units[k], rate=rates[k]),
                includedIn=included.get(k),
                source=(
                    "Assumed"
                    if k in included
                    else (
                        "Pending Data"
                        if v is None
                        else (
                            "Assumed"
                            if k in ("other", "emergency", "risk")
                            else "Calculated"
                        )
                    )
                ),
            )
            for k, v in running.items()
        },
        version,
    )
    allocations = {}
    for entry in book["items"]:
        k = entry["key"]
        if entry["amount"] is not None and not entry["includedIn"]:
            allocations[k] = split(entry["amount"], bycost[k] or weights)
    for k, v in individual.items():
        v["known"] = sum(t[k] for t in allocations.values()) / 100
        wac = opt(a.get("wac", {}).get(k))
        v["endingValue"] = None if wac is None else round(v["ending"] * wac, 2)
    for entry in book["items"]:
        if entry["key"] == "freight" and p["name"] == "LCL":
            entry["unit"] = "W/M"
        if entry["key"] == "pallet" and raw["mode"] == "C":
            entry["detail"]["quantity"] = 0
        if entry["key"] == "goods":
            entry["detail"]["unitsBySKU"] = {
                k: v["units"] for k, v in individual.items()
            }
    if abs(sum(period) - book["known"]) > 0.12:
        raise ValueError("time reconciliation")
    if (
        not delay and horizon==H
        and abs(
            p["total"]
            - hold0
            + sum(running[k] or 0 for k in ("other", "emergency", "risk"))
            - book["known"]
        )
        > 0.12
    ):
        raise ValueError("logistics reconciliation")
    increments = [cents(x) for x in period]
    increments[-1] += cents(book["known"]) - sum(increments)
    return dict(
        **book,
        mode=raw["mode"],
        id=p["id"],
        method=p["method"],
        container=p["name"],
        bins=p["count"],
        issues=p["issues"]
        + [
            "deadline " + k
            for k, t in positions.items()
            if delay and t["eta"] + delay > lines[k]["due"]
        ],
        pending=p["pending"],
        opening=opening,
        demand=total_demand,
        ordered=qty,
        lost=lost,
        exposure=early,
        ending=ending,
        unfilledCommitments=outstanding,
        scope=sorted(lines),
        fill=div(total_demand - lost, total_demand),
        perUnit=div(book["known"], total_demand - lost),
        baseHolding=hold0,
        weeks=horizon, rawTotal=p["total"] if horizon==H else None,
        trend=[i / 100 for i in increments],
        lines=individual,
        endingValue=(
            sum(v["endingValue"] for v in individual.values())
            if all(v["endingValue"] is not None for v in individual.values())
            else None
        )
    )


def bridge(base, selected, allplans, upstream=None):
    amounts = lambda p: {x["key"]: x["amount"] for x in p["items"]}
    b, e = amounts(base), amounts(selected)
    expense = {
        k: round(b[k] - e[k], 2) if b[k] is not None and e[k] is not None else None
        for k in ITEMS
    }
    # Switch consolidation, window and equipment in order. Alternative views must never be summed.
    path = upstream or [("supplier", base), ("orderDate", base), ("minimum", base)]
    byid = {p["id"]: p for p in allplans}
    method = selected["method"]
    stage = byid.get(("separate" if method == "separate" else "week") + "-20ft")
    second = byid.get(method + "-20ft")
    if selected is base and upstream:
        pass
    elif not stage or not second:
        path.append(("joint", selected))
    else:
        path.extend([("pool", stage), ("dispatch", second), ("equipment", selected)])
    prev = base
    changes = []
    for key, item in path:
        changes.append(
            dict(
                key=key,
                delta=round(prev["known"] - item["known"], 2),
                plan=item["id"],
                cost=item["known"],
                issues=item["issues"],
            )
        )
        prev = item
    lines = []
    suppliers = defaultdict(int)
    for sku, a in base["lines"].items():
        z = selected["lines"][sku]
        diff = cents(a["known"]) - cents(z["known"])
        suppliers[a["supplier"]] += cents(a["known"])
        suppliers[z["supplier"]] -= cents(z["known"])
        lines.append(
            dict(
                sku=sku,
                supplier=z["supplier"],
                originalSupplier=a["supplier"],
                coo=a["coo"],
                base=a["known"],
                current=z["known"],
                delta=diff / 100,
                ending=z["ending"],
                value=z["endingValue"],
            )
        )
    diff = cents(base["known"]) - cents(selected["known"])
    if (
        sum(cents(x["delta"]) for x in changes) != diff
        or sum(suppliers.values()) != diff
        or sum(cents(x) for x in expense.values() if x is not None) != diff
    ):
        raise ValueError("reconciliation")
    return dict(
        expense=expense,
        actions=changes,
        lines=lines,
        suppliers=[dict(name=k, delta=v / 100) for k, v in suppliers.items()],
        diff=diff / 100,
    )


def score(plans, role, minimum=None, reference=None, shipment=None):
    base = (
        reference[0]
        if reference
        else next((x for x in plans if x["id"] == "separate-20ft"), None)
    )
    if not base:
        return None
    target = minimum if minimum is not None else base["fill"]
    for p in [base, *plans]:
        reasons = fair(base, p)
        if target is None or p["fill"] is None or p["fill"] + 1e-9 < target:
            reasons.append("target")
        p["reasons"] = reasons
        p["savings"] = (
            None if reasons else (cents(base["known"]) - cents(p["known"])) / 100
        )
        p["reduction"] = div(p["savings"], base["known"]) if not reasons else None
        p["serviceChange"] = (
            p["fill"] - base["fill"]
            if p["fill"] is not None and base["fill"] is not None
            else None
        )
    valid = [p for p in plans if not p["reasons"]]
    roles = dict(
        baseline=base,
        optimized=min(
            valid,
            key=lambda p: (p["known"], p["lost"], bool(p["pending"])),
            default=None,
        ),
        cost=min(valid, key=lambda p: p["known"], default=None),
        balanced=min(
            valid,
            key=lambda p: (bool(p["pending"]), p["exposure"], p["known"], p["lost"]),
            default=None,
        ),
        service=min(
            valid, key=lambda p: (p["lost"], p["exposure"], p["known"]), default=None
        ),
        historical=None,
    )
    if shipment or role == "shipment":
        roles["shipment"] = next((p for p in plans if p["id"] == shipment), None)
    selected = roles[role]
    return dict(
        roles=roles,
        selected=selected,
        baseline=base,
        target=target,
        attribution=(
            bridge(
                base,
                selected,
                plans,
                (
                    reference[1]
                    if reference and selected is not base
                    else ([("joint", base)] if reference else None)
                ),
            )
            if selected
            else None
        ),
        candidates=[
            {
                k: v
                for k, v in p.items()
                if k
                in (
                    "id",
                    "known",
                    "lost",
                    "fill",
                    "reasons",
                    "pending",
                    "issues",
                    "savings",
                )
            }
            for p in plans
        ],
    )


def evaluate_cost(raw, rows, data, c, caps, a, role, stamp, use_rules=False, shipment=None):
    x = compare(raw, rows, data[1], c, caps)
    version = fingerprint([raw, c, a, stamp, use_rules])[:12]
    plans = [account(p, raw, rows, data[1], c, a, version) for p in x["plans"]]
    reference = None
    if use_rules:
        from 拆解 import upstream

        separate = next((p for p in plans if p["id"] == "separate-20ft"), None)
        if not separate:
            return None
        try:
            reference = upstream(raw, data, rows, c, caps, a, version, separate)
        except ValueError:
            return None
    return score(plans, role, opt(a.get("target"), 1), reference, shipment)
