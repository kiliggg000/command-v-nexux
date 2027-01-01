"""Portal for the existing Flask application. No changes to the simulation engine."""

import csv, io, json, sqlite3, uuid
from flask import redirect, send_from_directory
from 工作 import HERE, read, now, profile, np

ASSETS = {
    "assets/介面.js": "介面",
    "buyer/ui": "採購",
    "buyer/supply": "供應商",
    "buyer/dock": "物流連接",
    "buyer/perf": "績效",
}


def page(html):
    for path, name in ASSETS.items():
        html = html.replace(f'src="/{path}"', f'src="/portal/{name}.js"')
    return html.replace(
        "</head>",
        '<script defer src="/portal/網站.js"></script><link rel="stylesheet" href="/portal/網站.css"></head>',
    )


def attach(app, db):
    app.config["PORTAL"] = True
    app.view_functions["home"] = lambda: redirect("/#performance/risk/abc")

    @app.get("/portal/<name>")
    def portal_asset(name):
        return send_from_directory(HERE / "介面", name, max_age=0)

    with sqlite3.connect(db) as con:
        con.execute(
            "CREATE TABLE IF NOT EXISTS profiles(id TEXT PRIMARY KEY,label TEXT,created TEXT,params TEXT,build TEXT,source TEXT,arm TEXT)"
        )


def save(db, jobs, body):
    name = str(body["name"]).strip()
    p = profile(body["profile"])
    arm = body.get("arm", "D")
    if not name or len(name) > 64 or arm not in ["C", "D"]:
        raise ValueError("name")
    k = uuid.uuid4().hex
    with sqlite3.connect(db) as con:
        con.execute(
            "INSERT INTO profiles VALUES(?,?,?,?,?,?,?)",
            (k, name, now(), json.dumps(p), jobs.build, jobs.f.hash, arm),
        )
    return dict(id=k)


def inventory(jobs, db):
    from 補貨引擎 import config

    f = jobs.f
    history = []
    for file in sorted(
        jobs.root.glob("*/result.json"), key=lambda v: -v.stat().st_mtime
    ):
        try:
            x = read(file)
            if file.parent != jobs.folder(x["id"]) or len(x["plans"]) < 4:
                continue
            history.append(
                dict(
                    id=x["id"],
                    profile=x["profile"],
                    scope=x["scope"],
                    created=x["created"],
                    version=x["version"],
                    current=x.get("code") == jobs.build and x.get("source") == f.hash,
                    known=sum(
                        bool(i.get("casePack") and i.get("capacity")) for i in x["meta"]
                    ),
                )
            )
        except (OSError, KeyError, ValueError, TypeError):
            continue
    with sqlite3.connect(db) as con:
        con.row_factory = sqlite3.Row
        saved = [
            dict(**dict(r), profile=json.loads(r["params"]))
            for r in con.execute("SELECT * FROM profiles ORDER BY rowid DESC")
        ]
        counts = {
            k: con.execute("SELECT count(*) FROM " + k).fetchone()[0]
            for k in ["supplier", "item_master", "po", "delivery", "source"]
        }
    return dict(
        buy=config({}),
        history=history,
        saved=saved,
        build=jobs.build,
        company=int(np.isfinite(f.co).sum()),
        counts=counts,
    )


TEMPLATES = {
    "stock": ["sku", "as_of", "available_units"],
    "inbound": ["sku", "po_line", "shipment", "eta", "remaining_units", "status"],
    "quote": ["sku", "supplier", "valid_from", "valid_to", "currency", "unit_price"],
    "packing": ["sku", "length_mm", "width_mm", "height_mm", "kg", "upright"],
}


def preview(f, body):
    from datetime import date
    from math import isfinite

    columns = TEMPLATES[body["kind"]]
    reader = csv.DictReader(io.StringIO(body["text"].lstrip("\ufeff")))
    if reader.fieldnames != columns:
        raise ValueError("header")
    seen = set()
    issues = []
    count = 0
    for n, row in enumerate(reader, 2):
        count += 1
        try:
            if None in row or not all(v and v.strip() for v in row.values()):
                raise ValueError()
            if row["sku"] not in f.idx:
                raise KeyError()
            for k, v in row.items():
                if k in [
                    "available_units",
                    "remaining_units",
                    "unit_price",
                    "length_mm",
                    "width_mm",
                    "height_mm",
                    "kg",
                ]:
                    if (
                        not isfinite(float(v))
                        or float(v) < 0
                        or (not k.endswith("units") and not float(v))
                    ):
                        raise ValueError()
                    if k.endswith("units"):
                        int(v)
                if k in ["as_of", "valid_to", "valid_from", "eta"]:
                    date.fromisoformat(v)
                if k == "upright" and v not in ["0", "1"]:
                    raise ValueError()
                if k == "status" and v not in ["PO", "GIT"]:
                    raise ValueError()
            if "valid_to" in row and row["valid_from"] > row["valid_to"]:
                raise ValueError()
            key = tuple(
                row.get(k)
                for k in [
                    "sku",
                    "po_line",
                    "shipment",
                    "as_of",
                    "supplier",
                    "valid_from",
                ]
            )
            if key in seen:
                issues.append([n, "duplicate"])
            seen.add(key)
        except KeyError:
            issues.append([n, "SKU"])
        except (ValueError, OverflowError):
            issues.append([n, "field"])
    if not count:
        raise ValueError("empty")
    return dict(count=count, issues=issues)
