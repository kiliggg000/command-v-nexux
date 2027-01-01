import sys
from pathlib import Path

LOCAL = Path(__file__).resolve().parent
HOME = LOCAL.parent / "15_入境物流與訂單"
sys.path.insert(0, str(HOME))
sys.path.insert(0, str(HOME.parent / "14_供應商分析"))
import io, sqlite3, threading
from functools import lru_cache
from flask import request, jsonify, Response, send_from_directory, abort
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from 供應方案 import terms, comparison
from 補貨引擎 import *
from 供應方案 import assemble, explain
from 績效 import database, connect, approved, performance, HERE14

import 追蹤 as track
import 集運 as freight

VERSION = "0.8.0"
from 預測服務 import create_app, Forecasts
from 需求預測 import now
from 績效中心 import Center


def server(f, db=LOCAL / "績效情境.sqlite"):
    if (
        db == LOCAL / "績效情境.sqlite"
        and not db.exists()
        and (HOME / "整合情境.sqlite").is_file()
    ):
        with sqlite3.connect(
            (HOME / "整合情境.sqlite").as_uri() + "?mode=ro", uri=True
        ) as origin, sqlite3.connect(db) as target:
            origin.backup(target)
    center = Center(f)
    book = Book(f)
    database(db, f)
    caps = {
        k: int(f.m.loc[k, "cap"]) for k in f.ids if str(f.m.loc[k, "cap"]).isdigit()
    }
    directory = defaultdict(list)
    for r in f.rows:
        directory[r["supplier"]].append({k: r[k] for k in ("sku", "days", "coo")})
    app = create_app(f)
    app.add_url_rule("/favicon.ico", "empty_icon", lambda: Response(status=204))
    app.config["MAX_CONTENT_LENGTH"] = 250000
    lock = threading.Lock()
    with sqlite3.connect(db) as con:
        track.init(con)
        con.execute(
            "CREATE TABLE IF NOT EXISTS journal(id INTEGER PRIMARY KEY,scenario TEXT,sku TEXT,stamp TEXT,event TEXT)"
        )

    def ui():
        html = (
            (FOLDER / "預測工作台.html")
            .read_text()
            .replace("Demand Forecasting", "Procurement")
            .replace(
                "</head>",
                '<link rel="stylesheet" href="/buyer/style"><script defer src="/buyer/ui"></script><link rel="stylesheet" href="/buyer/supplycss"><script defer src="/buyer/supply"></script><link rel="stylesheet" href="/buyer/dockcss"><script defer src="/buyer/scene"></script><script defer src="/buyer/dock"></script><link rel="stylesheet" href="/buyer/perfcss"><script defer src="/buyer/perf"></script></head>',
            )
        )
        return Response(html, mimetype="text/html")

    app.view_functions["ui"] = ui

    @app.get("/buyer/<name>")
    def asset2(name):
        if name in ("perf", "perfcss", "dock"):
            return send_from_directory(
                LOCAL,
                {"perf": "績效.js", "perfcss": "績效.css", "dock": "物流連接.js"}[name],
            )
        files = {
            "style": "採購.css",
            "ui": "採購.js",
            "dock": "物流.js",
            "scene": "三維.js",
            "dockcss": "物流.css",
            "supply": "供應商.js",
            "supplycss": "供應商.css",
        }
        if name not in files:
            abort(404)
        return send_from_directory(
            (
                HERE
                if name == "style"
                else (
                    HOME
                    if name in ("ui", "dock", "scene", "dockcss", "supply")
                    else HERE14
                )
            ),
            files[name],
        )

    @lru_cache(2)
    def dataset(key):
        cfg=json.loads(key)
        return book.build(cfg, cfg.get("_policies"))

    @lru_cache(2)
    def batch(key, events):
        return assemble(dataset(key), json.loads(key), json.loads(events))

    @lru_cache(1)
    def drill_history_stats():
        from 演練樣本 import fixture
        from 追單演練 import run

        a = run(fixture())["auto"]
        snap = a["snapshots"]
        metrics = {m["字段"]: m for m in a["metrics"]}
        return dict(
            available=sum(x["complete"] for x in snap),
            n=len(snap),
            scored=metrics["Quantity"]["N"],
            wape=metrics["Quantity"]["WAPE"],
            container=metrics["ContainerAssignment"]["一致率"],
        )

    @app.post("/buyer")
    def buyer():
        if request.headers.get("Origin") and request.headers[
            "Origin"
        ] != request.host_url.rstrip("/"):
            abort(403)
        body = request.get_json()
        try:
            with lock, connect(db) as conn:
                if not isinstance(body, dict):
                    raise ValueError
                c = config(body.get("config", {}))
                op = body.get("op", "list")
                k = body.get("sku")
                if op == "directory":
                    details = {
                        k: dict(items=v, name=None) for k, v in directory.items()
                    }
                    for sid, name in conn.execute("select supplier,name from supplier"):
                        details.setdefault(sid, dict(items=[]))["name"] = name
                    return jsonify(items=details, settings={j: c[j] for j in SPEC})
                if op == "performance":
                    return jsonify(
                        performance(
                            conn,
                            body["supplier"],
                            body["start"],
                            body["end"],
                            body["asof"],
                        )
                    )
                source = body.get("source")
                if source is not None and not isinstance(source, dict):
                    raise ValueError
                if c["sim"] and source is not None:
                    orig = dataset(json.dumps(c))
                    if source["sku"] not in orig[1]:
                        raise ValueError
                    c["source"] = terms(conn, orig[0][source["sku"]], source, c)
                key = json.dumps(c)
                scenario = hashlib.sha256((VERSION + key + f.hash).encode()).hexdigest()
                generation, records = track.ledger(conn, scenario)
                policies = {}
                versions = []
                for vid, sk, ts, payload in conn.execute(
                    "SELECT id,sku,stamp,event FROM journal WHERE scenario=? ORDER BY id",
                    (scenario+"-policy",)):
                    policy = dict(json.loads(payload),id=vid,stamp=ts)
                    policies[sk]=policy
                    if sk==k:
                        versions.append(policy)
                if policies:
                    key=json.dumps(dict(c,_policies=policies))
                if op=="policy":
                    if not c["sim"] or k not in book.inputs or any(not r["created"] for r in records):
                        abort(409)
                    latest=conn.execute("SELECT COALESCE(MAX(id),0) FROM journal WHERE scenario IN (?,?)",(scenario,scenario+"-policy")).fetchone()[0]
                    if body.get("rev",latest)!=latest:abort(409)
                    if body["version"]!=policies.get(k,{}).get("id",0):
                        abort(409)
                    v=body["policy"]
                    if set(v)!={"stock","forecast","method","weeks","band","reason"} or v["method"] not in ("default","manual","band","stat"):
                        raise ValueError("policy")
                    for field,limit in (("stock",10000000),("forecast",10000000),("weeks",20),("band",99)):
                        n=v[field]
                        if n is None and field in ("stock","forecast"):continue
                        if type(n)!=int or not 0<=n<=limit:raise ValueError(field)
                    if type(v["reason"])!=str or not 1<=len(v["reason"].strip())<=250:raise ValueError("reason")
                    trial=book.build(c,{k:v|{"id":0}})
                    if k not in trial[1]:raise ValueError("missing")
                    conn.execute("INSERT INTO journal(scenario,sku,stamp,event) VALUES(?,?,?,?)",
                                 (scenario+"-policy",k,now(),json.dumps(v)))
                    return jsonify(ok=True)
                live = bool(app.config.get("PORTAL") and body.get("business") is True)
                if live:
                    c=dict(c,_dual=True)
                    key=json.dumps(dict(json.loads(key),_dual=True))
                data = track.apply_orders(dataset(key), c, records)
                if live:
                    for sk, cap in caps.items():
                        if sk in data[0]:
                            data[0][sk] = dict(data[0][sk],caseCapacity=cap)
                if live and "BAEFAA" in data[0]:
                    row=data[0]["BAEFAA"]
                    if row.get("initial"):
                        minimum=max(900,row["initial"])
                        data[0]["BAEFAA"]=dict(row,boxes=minimum,initial=minimum)
                if op == "quotes":
                    item = data[0][k]
                    return jsonify(
                        item=item,
                        approved=approved(conn, k),
                        settings={j: c[j] for j in SPEC},
                    )
                if op == "compare":

                    if k not in data[1] or not 1 <= len(body["quotes"]) <= 20:
                        raise ValueError
                    comparisons = []
                    for raw in body["quotes"]:
                        q = terms(conn, data[0][k], raw, c)
                        item = comparison(data, c, q)
                        period = body.get("period")
                        if q["kind"] != "test" and period:
                            item["performance"] = performance(
                                conn,
                                q["supplier"],
                                period["start"],
                                period["end"],
                                period["asof"],
                            )
                        comparisons.append(item)
                    comparisons.sort(
                        key=lambda a: (
                            not a["eligible"],
                            bool(a["selected"]["issues"]),
                            a["selected"]["total"],
                        )
                    )
                    return jsonify(results=comparisons)
                edits = {}
                history = []
                rev = 0
                for rev, sku, stamp, event in conn.execute(
                    "select id,sku,stamp,event from journal where scenario=? order by id",
                    (scenario,),
                ):
                    record = json.loads(event)
                    edits[sku] = record["edit"]
                    if sku == k:
                        history.append(dict(stamp=stamp, **record))
                for sku,policy in policies.items():
                    rev=max(rev,policy["id"])
                    if not conn.execute("SELECT 1 FROM journal WHERE scenario=? AND sku=? AND id>?",(scenario,sku,policy["id"])).fetchone():
                        edits.pop(sku,None)
                for rec in records:
                    if rec["created"]:
                        for line in rec["lines"]:
                            sku = line["sku"]
                            if not conn.execute(
                                "SELECT 1 FROM journal WHERE scenario=? AND sku=? AND id>?",
                                (scenario, sku, rec["consumed"]),
                            ).fetchone():
                                edits.pop(sku, None)
                if op == "save" and generation != body.get("generation", 0):
                    abort(409)
                if op in ("save", "preview"):
                    edit = body["edit"]
                    valid_edit(edit)
                    if data[0][k].get("initial") is None:
                        raise ValueError
                    edits[k] = edit
                res = (
                    assemble(data, c, edits)
                    if records or live
                    else batch(key, json.dumps(edits, sort_keys=True))
                )
                rows, stats, *_ = res
                stamp = f"SC1-{scenario[:12]}-{rev}-{generation}"
                register=[]
                if live:
                    stamp += "-dual"
                    if op in ("ledger","list","poExport"):
                        from 營運 import desk
                        rows,stats,register=desk(rows,stats,data[1],c,records)
                if op == "centre":
                    body["_portal"] = app.config.get("PORTAL", False)
                    body["_model"] = VERSION
                    return jsonify(
                        center.report(
                            body,
                            c,
                            rows,
                            data,
                            records,
                            caps,
                            stamp,
                            dataset(key),
                            edits,
                        )
                    )
                if op == "prepare":
                    raw = freight.seed(rows, body["ids"], c, caps)
                    if live: raw["rule"]="both"
                    if app.config.get("PORTAL"):
                        raw["fleet"][0]["fee"] = c["freight"]
                    return jsonify(params=raw, stamp=stamp, start=str(START))
                if op in ("shipping", "approve", "action") and body["stamp"] != stamp:
                    abort(409)
                if op in ("shipping", "approve"):
                    raw = body["params"]
                    if live and raw["rule"]!="both": raise ValueError("rule")
                    x = freight.compare(raw, rows, data[1], c, caps)
                    if app.config.get("PORTAL"):
                        x["trace"] = dict(
                            scenarioID=scenario[:12],
                            decisionID=freight.fingerprint([stamp, raw, f.hash])[:20],
                            modelVersion=VERSION,
                            assumptionVersion=stamp,
                            workbook=f.hash,
                            planningDate=str(START),
                        )
                    if op == "shipping":
                        return jsonify(**x, token=freight.fingerprint(raw))
                    if body["token"] != freight.fingerprint(raw):
                        abort(409)
                    rec = track.activate(body["id"], len(records) + 1, x, raw, rev)
                    if any(not a["created"] for a in records):
                        abort(409)
                    if app.config.get("PORTAL"):
                        rec["plan"]["trace"] = x["trace"]
                        rec["evaluationInputs"] = {
                            l["sku"]: [rows[l["sku"]], data[1][l["sku"]]]
                            for l in rec["lines"]
                        }
                        by_sku = {l["sku"]: l for l in x["lines"]}
                        for line in rec["lines"]:
                            key = line["sku"]
                            line["coo"] = by_sku[key]["coo"]
                            line["recommendationID"] = x["trace"]["decisionID"]+"-"+key
                    rec["dual"]=live
                    rec["policySnapshot"] = policies
                    rec["groupRule"]="Supplier+COO"
                    records.append(rec)
                    track.commit(conn, scenario, generation, records)
                    return jsonify(ok=True)
                if op == "action":
                    rec = next((a for a in records if a["id"] == body["id"]), None)
                    if not rec:
                        abort(404)
                    if live and body["event"]["action"]=="create" and not rec.get("dual") and any(l["sku"]=="BAEFAA" and l["boxes"]<900 for l in rec["lines"]): abort(409)
                    if body["event"]["action"] == "create" and (rec["consumed"] != rev or rec.get("groupRule") != "Supplier+COO"):
                        abort(409)
                    if body["event"]["action"] == "discard" and not rec["created"]:
                        records.remove(rec)
                    else:
                        track.action(rec, body["event"])
                    track.commit(conn, scenario, generation, records)
                    return jsonify(ok=True)
                if live and op=="poExport":
                    if body["stamp"]!=stamp: abort(409)
                    from 營運 import export_orders
                    return Response(export_orders(register,body,stamp),
                        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
                if op == "ledger":
                    return jsonify(
                        register=register, records=track.display(records, res, data, c, conn),
                        drill=drill_history_stats(),
                        summary=track.summary(records),
                        stamp=stamp,
                        start=str(START),
                    )
                if op == "save":
                    if body["rev"] != rev:
                        abort(409)
                    if not edit["reason"].strip():
                        raise ValueError
                    orig = rows[k]
                    record = dict(
                        edit=edit, boxes=orig["initial"], date=orig["original"]
                    )
                    conn.execute(
                        "insert into journal(scenario,sku,stamp,event) values(?,?,?,?)",
                        (scenario, k, now(), json.dumps(record, ensure_ascii=False)),
                    )
                    return jsonify(ok=True)
                if op == "export":
                    ids = body["ids"]
                    if (
                        not isinstance(ids, list)
                        or not ids
                        or len(ids) > len(rows)
                        or len(ids) != len(set(ids))
                    ):
                        raise ValueError
                    wb = Workbook(write_only=True)
                    ws = wb.create_sheet("採購草稿 Draft")
                    cols = "sku supplier coo model next4 dc pending git late out ss original initial date boxes pack verified raw trigger value cost level status reason".split()
                    ws.append(
                        "SKU 供應商 COO 模型 四週需求件 DC件 未發件 在途件 逾期單 缺貨週 安全件 原日期 原箱數 草稿日 草稿箱 每箱件 核實箱規 淨需求件 觸發週偏移 貨值HKD 估算成本HKD 風險 狀態 原因".split()
                    )

                    def safe(sheet, v):
                        if not isinstance(v, str):
                            return v
                        cell = WriteOnlyCell(sheet, value=v)
                        cell.data_type = "s"
                        return cell

                    for sku in ids:
                        ws.append([safe(ws, rows[sku].get(col)) for col in cols])
                    meta = wb.create_sheet("情境 Scenario")
                    for a, b in dict(
                        version=VERSION,
                        workbook_sha256=f.hash,
                        scenario=scenario,
                        revision=rev,
                        order_revision=generation,
                        origin=str(START),
                        basis="2025 sales → forecasts. Inventory, orders, terms & HKD costs simulated. Blank = unknown or N/A. No ERP.",
                        **c,
                    ).items():
                        meta.append(
                            [
                                a,
                                (
                                    json.dumps(b, ensure_ascii=False)
                                    if isinstance(b, dict)
                                    else b
                                ),
                            ]
                        )
                    buf = io.BytesIO()
                    wb.save(buf)
                    return Response(
                        buf.getvalue(),
                        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={
                            "Content-Disposition": "attachment; filename=Draft.xlsx"
                        },
                    )
                if op in ("preview", "detail"):
                    return jsonify(
                        **explain(res, data, c, k),
                        stats=stats,
                        versions=versions, history=history,
                        generation=generation,
                        rev=rev,
                    )
                if op != "list":
                    raise ValueError
                return jsonify(
                    rows=list(rows.values()),registerCount=len(register),
                    stats=stats,
                    config={k: c[k] for k in SPEC},
                    source=c.get("source"),
                    spec=SPEC,
                    scenario=scenario[:10], stamp=stamp,
                    generation=generation,
                    simOrders=track.summary(records),
                    rev=rev,
                    start=str(START),
                    version=VERSION,
                )
        except (
            TypeError,
            KeyError,
            ValueError,
            OverflowError,
            AttributeError,
            IndexError,
        ) as e:
            return jsonify(error=str(e) if isinstance(e, ValueError) else "input"), 400

    return app


if __name__ == "__main__":
    server(Forecasts()).run("127.0.0.1", 8548)
