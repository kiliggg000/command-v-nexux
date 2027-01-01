"""Read-only projections for the planning desk and purchase-order register."""
from collections import defaultdict
from 補貨引擎 import trace, monday, evaluate, H
from 供應方案 import policy
from 追蹤 import received, pending, inroad


def desk(rows, stats, details, c, records):
    # Never annotate a cached row. A supplier quote has its own currency and minima.
    items, orders = {}, {}
    goods = hold = review = 0
    for sku, original in rows.items():
        r = items[sku] = original.copy()
        if sku not in details:
            continue
        d, arr, lines = details[sku]
        timeline = trace(r["dc"], d, arr, r["ss"])[0]
        r["gap2"] = sum(t[-1] for t in timeline[:2])
        r["latest"] = monday(r["trigger"]-r["lead"]) if r.get("trigger") is not None else None
        q = policy(c, r["quote"]) if r.get("quote") else c
        if r.get("boxes"):
            r["shortfalls"] = {k:round(target-n,2) for k,target,n in (
                ("itemQ", max(q["itemQ"],900 if sku=="BAEFAA" else 0),r["boxes"]),
                ("itemV", q["itemV"],r["value"]),("supQ",q["supQ"],r["groupQ"]),
                ("supV",q["supV"],r["groupV"])) if target>n}
            if r["status"]=="now":
                goods += r["value"]
                hold += evaluate(r,details[sku],q,0,r["boxes"])[1]["hold"]
            elif r["order"]==0:
                review += r["value"]
        for l in lines:
            n=l["ordered"]-l["received"]
            issues=["overdue"] if n and l["due"]<0 else []
            orders[l["id"]] = dict(po=l["id"],supplier=r["supplier"],skus=[sku],
                state="moving" if l["shipped"]>l["received"] else "waiting" if n else "received",
                ordered=l["ordered"],left=n,issues=issues,promise=monday(l["due"]),
                eta=monday(l["openETA"] if l["ordered"]>l["shipped"] else l["gitETA"]),delay=max(0,-l["due"]),impact=r["gap2"],
                origin=True,lines=[dict(l,sku=sku,road=l["shipped"]-l["received"],open=l["ordered"]-l["shipped"])])
    for rec in records:
        if not rec["created"]:
            continue
        grouped=defaultdict(list)
        for l in rec["lines"]:
            grouped[l["po"]].append(l)
        for po,lines in grouped.items():
            flags=set()
            etas=[]
            delay=0
            for l in lines:
                arrivals=[a["eta"] for a in l["lots"] if a["left"]]+([l["eta"]] if pending(l) else [])
                if l["expect"]<l["ordered"]: flags.add("short")
                if any(t!=l["promise"] for t in arrivals): flags.add("changed")
                if any(a["week"]>l["promise"] for a in l["received"]):
                    flags.add("lateReceipt")
                if len(l["lots"])>1 and any(a["eta"]>l["promise"] and a["left"] for a in l["lots"]):
                    flags.add("split")
                delay=max([delay]+[t-l["promise"] for t in arrivals+[a["week"] for a in l["received"]]])
                etas.extend(arrivals)
            left=sum(l["ordered"]-received(l) for l in lines)
            state=("received" if not left else "confirm" if not all(l["confirmed"] for l in lines)
                   else "moving" if any(inroad(l) for l in lines) else "waiting")
            orders[po]=dict(po=po,rec=rec["id"],supplier=lines[0]["supplier"],
                skus=[l["sku"] for l in lines],state=state,ordered=sum(l["ordered"] for l in lines),
                left=left,issues=sorted(flags),promise=monday(max(l["promise"] for l in lines)),
                eta=monday(max(etas)) if etas else None,delay=delay,
                impact=sum(items[l["sku"]]["gap2"] for l in lines),
                refs=[v for l in lines for v in [l["shipment"],*[a["container"] for a in l["allocation"]]]])
    ready=stats["eligible"]
    return items,dict(stats,weeks=H,goods=round(goods,2) if ready else None,
        review=round(review,2) if stats["covered"] else None,hold=round(hold,2) if ready else None,
        freight=round(stats["cost"]-goods-hold,2) if ready else None,
        alerts=sum(bool(a["issues"]) for a in orders.values()) if stats["covered"] else None),list(orders.values())

def export_orders(register,body,stamp):
    from io import BytesIO
    from openpyxl import Workbook
    ids=body["ids"]
    lookup={r["po"]:r for r in register}
    if not ids or len(set(ids))!=len(ids) or not set(ids)<=set(lookup):raise ValueError("ids")
    lang=body.get("language",0)
    if lang not in range(3): raise ValueError("lang")
    wb=Workbook()
    ws=wb.active
    ws.title="Simulation"
    ws.append([
        ["採購單","供應商","商品","狀態","原到貨週","最新到貨週","延誤週數","訂購件數","未收件數","兩週缺口件數","異常","情境版本"],
        ["采购单","供应商","商品","状态","原到货周","最新到货周","延误周数","订购件数","未收件数","两周缺口件数","异常","情境版本"],
        ["PO","Supplier","SKU","Status","Promised","ETA","Delay weeks","Units","Open units","2-week gap","Exceptions","Scenario"]
    ][lang])
    for po in ids:
        r=lookup[po]
        ws.append([po,r["supplier"],", ".join(r["skus"]),r["state"],r["promise"],r["eta"],r["delay"],
                   r["ordered"],r["left"],r["impact"],", ".join(r["issues"]),stamp])
    ws.freeze_panes="B2"
    ws.auto_filter.ref=ws.dimensions
    for column in ws.columns:
        ws.column_dimensions[column[0].column_letter].width=24
        for cell in column:
            if cell.data_type=="f":cell.data_type="s"
    buf=BytesIO()
    wb.save(buf)
    return buf.getvalue()
