import os as _os, sys as _sys
_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _n in sorted(_os.listdir(_ROOT)):
    _p = _os.path.join(_ROOT, _n)
    if _os.path.isdir(_p) and _n[:2].isdigit() and _p not in _sys.path:
        _sys.path.insert(0, _p)

"""Local decision desk. TEST ONLY, using the existing D0 drill, no ERP."""

from pathlib import Path
from itertools import product
from flask import Flask, request, jsonify, send_file
from 生成模擬資料 import fixture
from 核對資料表關聯 import validate
from 重建決策時點庫存 import build, outcomes
from 採購裝櫃與運輸計算審計版 import scenarios
from 企業資料匯入與驗證 import specs
from 歷史訂購決策模型 import decide
from 歷史決策誤差評估 import evaluate
import math

root = Path(__file__).parent.parent
web = root / "07_互動決策工作台"
app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 32768
data, report = validate(fixture())
inputs, trace = build(data, report, True)
skus = list(data["SKUMaster"])
preferred = [data["SKUMaster"][k]["Preferred"] for k in skus]
cart, pal, box, fees = [[r for r in inputs[t] if r["Batch"] == "D0"] for t in specs]
cart = {r["SKU"]: r for r in cart}
pal, box = pal[0], box[0]
base = [x for x in inputs["Snapshot"] if x["Batch"] == "D0"]
costkeys = ["采购", "运费", "操作", "其他", "等货", "持有", "缺货", "过期"]


def number(x, lo, hi):
    if type(x) != int or not lo <= x <= hi:
        raise ValueError()
    return x


def plans(config):
    horizon = number(config.get("weeks", 3), 3, 5)
    rates = {
        r["COO"]: r
        | dict(
            Freight=number(config.get("freight", 100), 0, 9999),
            Holding=number(config.get("holding", 1), 0, 100),
        )
        for r in fees
    }
    choices = []
    for k in skus:
        overrides = config.get("items", {}).get(k, {})
        options = []
        for x in base:
            if x["SKU"] != k or overrides.get("supplier", "") not in (
                "",
                x["Supplier"],
            ):
                continue
            for delay in [0, 1]:
                if config.get("early") and delay:
                    continue
                options.append(
                    x
                    | dict(
                        Review=horizon - 1 - delay,
                        LeadDays=7 * (1 + delay),
                        ReadyWeek=1 + delay,
                        Stock=number(overrides.get("stock", x["Stock"]), 0, 500),
                        Forecast=number(overrides.get("demand", x["Forecast"]), 1, 100),
                        MixGroup=x["MixGroup"] if config.get("mix", True) else None,
                    )
                )
        if not options:
            raise ValueError()
        choices.append(options)
    groups = {}
    seen = set()
    count = 0
    for combo in product(*choices):
        results, calc = scenarios(combo, cart, pal, box, rates)
        for idx, (s, lines, bins) in enumerate(results):
            lines = sorted(lines, key=lambda a: a["SKU"])
            sig = tuple(
                (
                    x["Supplier"] if l["Quantity"] else "",
                    x["ReadyWeek"] if l["Quantity"] else 0,
                    l["发运周"],
                    l["Quantity"],
                )
                for x, l in zip(combo, lines)
            ) + tuple(tuple(b["位置"]) for b in bins)
            if sig in seen:
                continue
            seen.add(sig)
            count += 1
            original = all(
                x["Supplier"] == v or not l["Quantity"]
                for x, v, l in zip(combo, preferred, lines)
            )
            early = all(l["到货周"] in (None, 2) for l in lines)
            kinds = (
                ["best"]
                + (["early"] if early else [])
                + (["preferred"] if original else [])
                + (["separate"] if idx == 0 and original and early else [])
            )
            if not s["服务通过"]:
                kinds = ["risk"]
            for kind in kinds:
                cost = s["总相关成本"]
                if kind in groups and groups[kind]["cost"] <= cost:
                    continue
                items = []
                for (x, r, a), l in zip(calc, lines):
                    q = l["Quantity"]
                    arrival = l["到货周"]
                    raw = [int(v["期末"]) for v in r["明细"][:horizon]]
                    stock = [
                        n + (q if arrival and w >= arrival else 0)
                        for w, n in enumerate(raw, 1)
                    ]
                    late = [
                        n + (q if arrival and w > arrival else 0)
                        for w, n in enumerate(raw, 1)
                    ]
                    items.append(
                        dict(
                            sku=x["SKU"],
                            supplier=x["Supplier"],
                            origin=x["COO"],
                            price=x["UnitPrice"],
                            start=x["Stock"],
                            demand=x["Forecast"],
                            inbound=x["PO"] + x["GIT"],
                            net=int(r["净需求"]),
                            order=x["ReadyWeek"] if q else None,
                            ship=l["发运周"],
                            arrival=arrival,
                            qty=q,
                            pack=x["CasePack"],
                            cases=q // x["CasePack"],
                            pallets=len(a),
                            stock=stock,
                            late=late,
                            raw=raw,
                        )
                    )
                groups[kind] = dict(
                    kind=kind,
                    cost=cost,
                    fees=[s[k] for k in costkeys],
                    items=items,
                    late=sum(max(0, -min(x["late"])) for x in items),
                    safe=s["服务通过"],
                    bins=[
                        dict(
                            origin=b["产地"],
                            week=b["发运周"],
                            weight=b["毛重"],
                            volume=b["CBM"],
                            slots=b["位置"],
                        )
                        for b in bins
                    ],
                )
    selected = []
    for k in ["best", "early", "preferred", "separate", "risk"]:
        g = groups.get(k)
        if g and not any(
            (g["items"], g["bins"]) == (o["items"], o["bins"]) for o in selected
        ):
            selected.append(g)
    return dict(plans=selected, count=count, weeks=horizon)


@app.get("/")
def home():
    return send_file(web / "採購決策工作台.html")


@app.post("/plan")
def run():
    if not request.is_json:
        return "", 400
    try:
        return jsonify(plans(request.json))
    except (KeyError, ValueError, TypeError, AttributeError):
        return "", 400


@app.get("/check")
def check():
    actual = outcomes(data)
    modes = []
    for auto in [False, True]:
        pred, _ = decide(build(data, report, auto)[0], auto)
        stats = evaluate(pred, actual)[0]
        modes.append(
            dict(
                metrics={
                    m["字段"]: m.get("MAE", m.get("一致率"))
                    for m in stats
                    if m["维度"] == "All"
                },
                orders=[
                    dict(sku=r["SKU"], qty=r["Quantity"], supplier=r["Supplier"])
                    for r in pred
                    if r["Batch"] == "D0"
                ],
            )
        )
    return jsonify(
        links=report["links"],
        actual=[
            dict(sku=r["SKU"], qty=r["Quantity"], supplier=r["Supplier"])
            for r in actual
            if r["Batch"] == "D0"
        ],
        modes=modes,
        issues=[len(report[k]) for k in ["duplicates", "orphans", "errors"]],
        files=len(report["files"]),
    )


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8533, debug=False)
