import os as _os, sys as _sys
_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _n in sorted(_os.listdir(_ROOT)):
    _p = _os.path.join(_ROOT, _n)
    if _os.path.isdir(_p) and _n[:2].isdigit() and _p not in _sys.path:
        _sys.path.insert(0, _p)

"""Localhost launcher for the planning workbench.

- `/`      : 規劃工作台 (plan / evaluation / data & settings)
- `/api/*` : 規劃API (application service, CSV store, model & policy versions)
- `/demo`, `/plan`, `/check` : legacy TEST ONLY drill demo, kept for regression
  until the new contract is stable; the formal planning path never calls it.
"""

import os

from flask import jsonify, send_file

from 規劃API import create_app
import 訂購方案比較引擎 as legacy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.environ.get("NEXUX_DATA_DIR") or os.path.join(ROOT, "data")

app = create_app(DATA_DIR)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024 * 1024
app.add_url_rule("/plan", view_func=legacy.run, methods=["POST"])
web = legacy.web / "採購與追單工作台.html"


def local(t):
    return t.tz_convert("Asia/Hong_Kong").date().isoformat()


@app.get("/demo")
def demo():
    return send_file(web, max_age=0)


@app.get("/check")
def check():
    result = legacy.check().get_json()
    db = legacy.data
    for x in result["links"]:
        sl = x["SL"]
        head = db["PurchaseOrders"][x["PO"]]
        line = db["POLines"][x["Line"]]
        shipment = db["ShipmentRecords"][x["Shipment"]]
        loads = [
            a
            for a in db["ActualLoading"].values()
            if a["SL"] == sl and a["Container"] == x["Container"]
        ]
        tx = [
            a
            for a in db["InventoryTransactions"].values()
            if a["SL"] == sl and a["Kind"] == "receipt"
        ]
        x.update(
            batch=head["Batch"],
            ordered=local(head["PODate"]),
            orderedQty=line["Units"],
            depart=local(shipment["Depart"]),
            eta=local(shipment["ETA"]),
            receipts=[
                dict(id=r["ID"], date=local(r["EventDate"]), qty=r["Units"]) for r in tx
            ],
            pallets=sum(r["Pallets"] for r in loads),
            volume=sum(r["CBM"] for r in loads),
            pack=db["SKUMaster"][x["SKU"]]["Pack"],
        )
    result["actual"] = [
        dict(batch=r["Batch"], sku=r["SKU"], qty=r["Quantity"], supplier=r["Supplier"])
        for r in legacy.outcomes(db)
    ]
    for i, mode in enumerate(result["modes"]):
        pred, _ = legacy.decide(legacy.build(db, legacy.report, bool(i))[0], bool(i))
        mode["orders"] = [
            dict(
                batch=r["Batch"],
                sku=r["SKU"],
                qty=r["Quantity"],
                supplier=r["Supplier"],
            )
            for r in pred
        ]
    return jsonify(result)


if __name__ == "__main__":
    import socket
    import sys

    port = int(os.environ.get("NEXUX_PORT", "8535"))
    # Windows lets a second process bind the same port with SO_REUSEADDR; refuse instead of
    # silently running a second (possibly stale) copy next to an existing one.
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.settimeout(0.6)
        if probe.connect_ex(("127.0.0.1", port)) == 0:
            print(f"Port {port} is already in use: another workbench server is running.")
            print("Stop that process first (Ctrl+C in its terminal), or start this one on another port:")
            print(f"  NEXUX_PORT={port + 1} python 07_互動決策工作台/啟動採購與追單工作台.py")
            sys.exit(1)
    print(f"Command+V planning workbench: http://127.0.0.1:{port}  (data: {DATA_DIR})")
    app.run(host="127.0.0.1", port=port, use_reloader=False)
