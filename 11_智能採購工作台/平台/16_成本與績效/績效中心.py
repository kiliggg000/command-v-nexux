from datetime import date
from copy import deepcopy
from 評估 import Evaluation, decisions, matches
from 成本 import evaluate_cost, opt
from 補貨引擎 import monday, trace
from 供應方案 import assemble
import 集運 as freight
import 追蹤 as track


class Center:
    def __init__(self, f):
        self.f = f
        self.eval = Evaluation(f)

    def report(self, body, c, rows, data, records, caps, stamp, original, edits):
        q = body["filter"]
        a = body.get("assume", {})
        if not isinstance(a, dict) or not isinstance(a.get("wac", {}), dict):
            raise ValueError("parameters")
        if date.fromisoformat(q["start"]) > date.fromisoformat(q["end"]):
            raise ValueError("dates")

        def scope(source, version):
            return q["source"] in ("all", source) and q["version"] in ("all", version)

        result = dict(
            stamp=stamp,
            workbook=self.f.hash[:12],
            version="0.9.0",
            records=[
                dict(id=r["id"], plan=r["plan"]["id"], created=r["created"])
                for r in records
            ],
            suppliers=sorted({r["supplier"] for r in rows.values()} | {"S1", "S2"}),
            countries=sorted({r["coo"] for r in rows.values()} | {"X", "Y"}),
        )
        if scope("real", "0.4.1") or scope("backtest", "0.4.1"):
            ids = [
                i
                for i, r in enumerate(self.f.rows)
                if matches(q, r["sku"], r["supplier"], r["coo"])
                and (not q.get("kind") or self.eval.types[i][2] == q["kind"])
            ]
            import numpy as np

            weeks = (self.eval.weeks >= q["start"]) & (self.eval.weeks <= q["end"])
            obs = self.f.y[ids][:, weeks]
            result["real"] = dict(
                count=int(np.isfinite(obs).sum()),
                sku=int(np.isfinite(obs).any(axis=1).sum()),
                units=float(np.nansum(obs)) if np.isfinite(obs).any() else None,
            )
        if scope("backtest", "0.4.1"):
            result["forecast"] = self.eval.forecast(q)
            result["regression"] = self.f.base
        if scope("test", "D0") and not q.get("kind"):
            result["drill"] = decisions(q)
        if not scope("hybrid", "0.8.0") or not c["sim"]:
            return result
        basket = body.get("basket", "live")
        shipment = None
        if basket == "live":
            ids = [
                k
                for k in caps
                if rows[k]["status"] in ("now", "later")
                and rows[k].get("quote", {}).get("kind", "master") == "master"
            ]
            result["scope"] = "live"
            if not ids:
                return result
            raw = freight.seed(rows, ids, c, caps)
            if c.get("_dual"): raw["rule"]="both"
            if body.get("_portal"):
                raw["fleet"][0]["fee"] = c["freight"]
        elif basket == "loaded":
            if body.get("stamp") != stamp:
                result["stale"] = True
                return result
            raw = deepcopy(body["params"])
            if c.get("_dual") and raw["rule"]!="both": raise ValueError("rule")
            shipment = body.get("id")
            if body.get("_portal") and "-" in stamp:
                result["trace"] = dict(
                    scenarioID=stamp.split("-")[1],
                    decisionID=freight.fingerprint([stamp, raw, self.f.hash])[:20],
                    modelVersion=body["_model"],
                    assumptionVersion=stamp,
                    workbook=self.f.hash,
                )
            if body.get("token") and body["token"] != freight.fingerprint(raw):
                result["stale"] = True
                return result
            result["scope"] = "loaded"
        else:
            idx = next(
                (i for i, r in enumerate(records) if str(r["id"]) == str(basket)), None
            )
            if idx is None:
                result["stale"] = True
                return result
            rec = records[idx]
            raw = deepcopy(rec["params"])
            shipment = rec["plan"]["id"]
            result["trace"] = rec["plan"].get("trace")
            # Re-evaluate one frozen order group without counting its own or later POs as inbound.
            data = track.apply_orders(original, c, records[:idx])
            rows = assemble(data, c, {})[0]
            # Only the execution delta should change after receiving new information.
            # Replay each approved basket with its original inventory, forecast and ETAs.
            result["frozenInputs"] = "evaluationInputs" in rec
            for sku, (row, details) in rec.get("evaluationInputs", {}).items():
                rows[sku] = deepcopy(row)
                data[1][sku] = deepcopy(details)
            result["scope"] = "snapshot"
        raw["lines"] = [
            l
            for l in raw["lines"]
            if matches(q, l["sku"], l["supplier"], l["coo"], monday(l["order"]))
            and (
                not q.get("kind")
                or self.eval.types[self.f.idx[l["sku"]]][2] == q["kind"]
            )
        ]
        if not raw["lines"]:
            return result
        if result["scope"] == "snapshot":
            result["execution"] = []
            for line in rec["lines"]:
                k = line["sku"]
                if not any(x["sku"] == k for x in raw["lines"]):
                    continue
                d, arr, _ = data[1][k]

                def effect(receipts):
                    weeks=a.get("weeks",len(d))
                    _, hold, loss = trace(
                        rows[k]["dc"],
                        d[:weeks],
                        [u + b for u, b in zip(arr, receipts)][:weeks],
                        rows[k]["ss"],
                    )
                    return loss, hold

                prior = [0] * len(arr)
                prior[line["promise"]] = line["ordered"]
                before, h0 = effect(prior)
                after, h1 = effect(track.schedule(line))
                result["execution"].append(
                    dict(
                        sku=k,
                        ordered=line["ordered"],
                        expected=line["expect"],
                        received=track.received(line),
                        before=before,
                        after=after,
                        change=round(
                            (h1 - h0) * c["carry"] + (after - before) * raw["loss"], 2
                        ),
                    )
                )
        result["simulationInputs"] = dict(
            shipping=deepcopy(raw), config=c, assumptions=a
        )
        result["basketLines"] = [
            {
                k: v
                for k, v in l.items()
                if k
                in (
                    "sku",
                    "supplier",
                    "coo",
                    "order",
                    "price",
                    "pack",
                    "boxes",
                    "moq",
                    "mov",
                )
            }
            for l in raw["lines"]
        ]
        for k in ("freightFactor", "holdFactor", "lossFactor"):
            if opt(a.get(k, 1), 5) is None:
                raise ValueError("parameter")
        for b in raw["fleet"]:
            b["fee"] *= a.get("freightFactor", 1)
        raw["lcl"] *= a.get("freightFactor", 1)
        raw["loss"] *= a.get("lossFactor", 1)
        c = dict(c, carry=c["carry"] * a.get("holdFactor", 1))
        report = evaluate_cost(
            raw, rows, data, c, caps, a, q["plan"], stamp, q.get("basis") == "rules", shipment=shipment
        )
        result["comparison"] = report
        if report and report["selected"]:
            sens = []
            for k in ("freight", "hold", "loss"):
                for scale in (0.8, 1.2):

                    def amount(r):
                        values = {e["key"]: e["amount"] for e in r["items"]}
                        return round(r["known"] + (scale - 1) * values[k], 2)

                    base = amount(report["baseline"])
                    chosen = amount(report["selected"])
                    sens.append(
                        dict(
                            field=k,
                            factor=scale,
                            baseline=base,
                            current=chosen,
                            delta=round(base - chosen, 2),
                        )
                    )
            result["sensitivity"] = sens
        return result
