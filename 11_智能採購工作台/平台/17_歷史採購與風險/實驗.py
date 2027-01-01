from 週期 import *
import 方案比較 as old
from 裝運驗證 import scenarios
import time, gzip, os
from functools import lru_cache


def breakeven(delta, prob, gap):
    if not 0 <= prob <= 1:
        raise ValueError("prob")
    exposure = prob * gap
    value = delta / exposure if exposure else None
    return dict(
        threshold=value if value is not None and value >= 0 else None,
        delta=delta,
        avoided=gap,
        direction=(
            ("below" if exposure < 0 else "above")
            if value is not None and value >= 0
            else (
                "early"
                if delta < 0
                else "tie" if delta == 0 and not exposure else "normal"
            )
        ),
    )


@lru_cache(1)
def references():
    return old.plans({})["plans"][:2]


def risk(raw):
    fields = {
        "lead": (1, 1, 6),
        "delay": (1, 0, 5),
        "prob": (20.0, 0, 100),
        "loss": (5.0, 0, 10000),
        "scale": (100, 10, 250),
        "safety": (0, 0, 4),
        "moq": (1, 0, 50),
        "mov": (1, 0, 5000),
        "freight": (100.0, 0, 99999),
        "hold": (1.0, 0, 100),
    }
    p = {}
    for k, (d, lo, hi) in fields.items():
        v = raw.get(k, d)
        if (
            type(v) not in [int, float]
            or not lo <= v <= hi
            or isinstance(d, int)
            and int(v) != v
        ):
            raise ValueError(k)
        p[k] = type(d)(v)
    rates = {
        v["COO"]: dict(v, Freight=p["freight"], Holding=p["hold"]) for v in old.fees
    }
    opts = []
    for ref in references():
        inputs = []
        for a in ref["items"]:
            row = next(
                x
                for x in old.base
                if x["SKU"] == a["sku"] and x["Supplier"] == a["supplier"]
            )
            lead = a["order"] + p["lead"] - 1
            inputs.append(
                dict(
                    row,
                    Review=3 - a["order"],
                    ReadyWeek=lead,
                    LeadDays=lead * 7,
                    Forecast=a["demand"] * p["scale"] / 100,
                    Safety=p["safety"],
                    MOQ=p["moq"],
                    MOV=p["mov"],
                )
            )
        try:
            result, data = scenarios(inputs, old.cart, old.pal, old.box, rates)
        except ValueError as ex:
            raise ValueError("MOV / D0") from ex
        s, lines, _ = result[1]

        def gap(delay):
            return round(
                sum(
                    max(
                        0,
                        -min(
                            float(v["期末"])
                            + (
                                a["Quantity"]
                                if a["到货周"] and v["周"] >= a["到货周"] + delay
                                else 0
                            )
                            for v in r["明细"][: r["计划周"]]
                        ),
                    )
                    for (_, r, _), a in zip(data, lines)
                ),
                6,
            )

        opts.append(
            dict(
                cost=s["总相关成本"] - s["缺货"],
                on=gap(0),
                late=gap(p["delay"]),
                units=sum(x["Quantity"] for x in lines),
            )
        )
    a, b = opts
    delta = round(b["cost"] - a["cost"], 6)

    def expected(x, pr, rate):
        return x["cost"] + rate * ((1 - pr) * x["on"] + pr * x["late"])

    def point(pr):
        row = breakeven(delta, pr, a["late"] - b["late"])
        exposure = (1 - pr) * (a["on"] - b["on"]) + pr * (a["late"] - b["late"])
        return dict(
            **row,
            prob=pr,
            normal=expected(a, pr, p["loss"]),
            early=expected(b, pr, p["loss"]),
            weighted=breakeven(delta, 1, exposure)["threshold"],
        )

    return dict(
        profile=p,
        options=opts,
        current=point(p["prob"] / 100),
        curve=[point(i / 10) for i in range(11)],
    )


def frontier(plans, target):
    for x in plans:
        x["reasons"] = []
        if x["fill"] is None or x["fill"] < target:
            x["reasons"].append("service")
        if x["blocked"]:
            x["reasons"].append("minimum")
        if x.get("retired"):
            x["reasons"].append("missing")
        x["front"] = (
            x["fill"] is not None
            and not x["blocked"]
            and not any(
                not y["blocked"]
                and y["fill"] is not None
                and y["cost"] <= x["cost"]
                and y["fill"] >= x["fill"]
                and y["gap"] <= x["gap"]
                and (
                    y["cost"] < x["cost"]
                    or y["fill"] > x["fill"]
                    or y["gap"] < x["gap"]
                )
                for y in plans
            )
        )
        if not x["front"] and not x["reasons"]:
            x["reasons"].append("dominated")
    eligible = [x for x in plans if not x["reasons"]]
    safest = min(plans, key=lambda x: (bool(x["blocked"]), x["gap"], x["cost"]))
    return dict(
        best=(
            min(eligible, key=lambda x: (x["cost"], x["gap"]))["arm"]
            if eligible
            else None
        ),
        alternative=safest["arm"],
    )


def dist(values):
    v = np.array(values, dtype=float)
    return dict(
        mean=float(v.mean()),
        sd=float(v.std()),
        p50=float(np.percentile(v, 50)),
        p90=float(np.percentile(v, 90)),
        p95=float(np.percentile(v, 95)),
        low=float(v.min()),
        high=float(v.max()),
    )


def run(f, p, path, progress=lambda *x: None, stop=lambda: None):
    start = time.perf_counter()
    created = now()
    path.mkdir(parents=True, exist_ok=True)
    items, excluded = dataset(f, p)
    grid = {
        "prob": [0, 20, 100],
        "loss": [0, p["loss"], max(10, 2 * p["loss"])],
        "freight": [0, p["freight"], 2 * p["freight"]],
        "safety": [0, 1, 2],
        "lead": [1, 4, 8],
        "review": [1, 2, 4],
        "moq": [1, 50, 100],
        "mov": [0, 1000, 5000],
        "rule": ["cap", "min", "both"],
    }
    arms = "ABCDE"
    mode = p["mode"]
    n = 5 + (
        4 * p["runs"]
        if mode == "mc"
        else 2 * sum(map(len, grid.values())) if mode == "sweep" else 0
    )
    if len(items) * (p["end"] - p["start"] + 1) * n > 9000000:
        raise ValueError("limit")
    plans = []
    weeks = {}
    sku = {}
    done = 0

    def sim(q, k, rep=0, save=False):
        nonlocal done

        def sink(a, w, lines):
            if save:
                for line in lines:
                    line["recID"] = path.name + "-" + line["recID"]
                with gzip.open(path / f"{a}{w}.gz", "wt", compresslevel=2) as file:
                    json.dump(lines, file, allow_nan=False, separators=(",", ":"))
            progress(
                (done + (w - q["start"] + 1) / (q["end"] - q["start"] + 1)) / n, k, w
            )

        z = simulate(items, q, k, rep, sink, stop)
        done += 1
        return z

    for a in arms:
        s, weeks[a], sku[a] = sim(p, a, save=True)
        plans.append(s)
    A, B, C, D, E = plans
    pareto = frontier(plans[:4], p["service"] / 100)

    def compare(a, b):
        reasons = []
        if b["gap"] > a["gap"]:
            reasons.append("gap")
        if b["reserve"] > a["reserve"]:
            reasons.append("reserve")
        if b["back"] > a["back"]:
            reasons.append("back")
        if b["blocked"]:
            reasons.append("minimum")
        if b["retired"]:
            reasons.append("missing")
        if b["fill"] is None or b["fill"] < p["service"] / 100:
            reasons.append("service")
        return dict(
            pair=a["arm"] + "−" + b["arm"],
            difference=a["cost"] - b["cost"],
            gap=a["gap"] - b["gap"],
            reasons=reasons,
        )

    bridge = [compare(a, b) for a, b in [(A, B), (B, C), (C, D), (A, D)]]
    assert sum(x["difference"] for x in bridge[:3]) == bridge[-1]["difference"]
    ranking = sorted(
        [
            dict(
                sku=k,
                delta=v["cost"] - sku["D"][k]["cost"],
                gap=v["gap"] - sku["D"][k]["gap"],
                a=v,
                d=sku["D"][k],
            )
            for k, v in sku["A"].items()
        ],
        key=lambda z: -z["delta"],
    )
    assert sum(x["delta"] for x in ranking) == bridge[-1]["difference"]
    gate = dict(
        forecast=B["wape"] != None and B["wape"] < E["wape"],
        economic=B["cost"] <= E["cost"],
        service=B["gap"] <= E["gap"] and not compare(E, B)["reasons"],
        holdout=p["start"] == 33 and p["end"] == 52 and p["scale"] == 100,
    )
    sweeps = []
    samples = []
    mc = {}
    if mode == "sweep":
        grid["lead"] = [1, 4, 8]
        grid["loss"] = [0, max(1, p["loss"]), max(10, 2 * p["loss"])]
        grid["freight"] = [0, max(1, p["freight"]), max(2, 2 * p["freight"])]
        for field, choices in grid.items():
            for value in choices:
                q = dict(p, **{field: value})
                simple = sim(q, "C")[0]
                mix = sim(q, "D")[0]
                sweeps.append(
                    dict(
                        field=field,
                        value=value,
                        cost=mix["cost"],
                        freight=mix["freight"],
                        saving=simple["freight"] - mix["freight"],
                        fill=mix["fill"],
                        units=mix["units"],
                        extra=mix["units"] - D["units"],
                        cash=mix["cash"],
                        bins=mix["bins"],
                        gap=mix["gap"],
                        blocked=mix["blocked"],
                    )
                )
    if mode == "mc":
        for j in range(1, p["runs"] + 1):
            row = {k: sim(p, k, j)[0] for k in "ABCD"}
            samples.append(row)
        for arm in "ABCD":
            trials = [r[arm] for r in samples]
            worst = max(range(len(trials)), key=lambda j: trials[j]["cost"])
            valid = [x["fill"] for x in trials if x["fill"] != None]
            mc[arm] = dict(
                cost=dist([x["cost"] for x in trials]),
                bad=sum(x["gap"] > 0 for x in trials) / len(trials),
                gap=sum(x["gap"] for x in trials) / len(trials),
                fill=div(sum(valid), len(valid)),
                worst=worst + 1,
                extreme=trials[worst],
                diff=dist([r["A"]["cost"] - r[arm]["cost"] for r in samples]),
            )
    meta = [
        dict(
            sku=r["sku"],
            supplier=r["supplier"],
            coo=r["coo"],
            casePack=r["pack"],
            capacity=r["cap"],
            lead=r["lead"],
            mean=r["mean"],
            model=r["choice"],
            priorSigma=r["sigma"],
        )
        for r in items
    ]
    return dict(
        id=path.name,
        profile=p,
        created=created,
        seconds=time.perf_counter() - start,
        version=V,
        source=f.hash,
        modelVersion="0.4.1",
        assumptions=fingerprint(p)[:16],
        scope=len(items),
        excluded=excluded,
        meta=meta,
        plans=plans,
        pareto=pareto,
        gate=gate,
        weeks=weeks,
        bridge=bridge,
        ranking=ranking,
        sweeps=sweeps,
        mc=mc,
        samples=samples,
        label="Hybrid Simulation",
        units={k: v[3] for k, v in SPEC.items()},
    )
