"""Bilingual planning desk. The v0.3 TEST ONLY ledger is read-only."""
# MAIN.py - web interface flask server !!
from flask import Flask, jsonify, send_file
import 訂購方案比較引擎 as model

app = Flask(__name__, static_folder=None)
app.config["MAX_CONTENT_LENGTH"] = 32768
app.add_url_rule("/plan", view_func=model.run, methods=["POST"])
web = model.web / "採購與追單工作台.html"


@app.get("/")
def home():
    return send_file(web, max_age=0)


def local(t):
    return t.tz_convert("Asia/Hong_Kong").date().isoformat()


@app.get("/check")
def check():
    result = model.check().get_json()
    db = model.data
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
        for r in model.outcomes(db)
    ]
    for i, mode in enumerate(result["modes"]):
        pred, _ = model.decide(model.build(db, model.report, bool(i))[0], bool(i))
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
    app.run(host="127.0.0.1", port=8534)
