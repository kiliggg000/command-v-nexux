# 字段顺序与输入模板一致
tables = {
    "SKU Master": "SKU 商品名称 COO Supplier CasePack",
    "Supplier Master": "Supplier COO LeadDays MOQ MOV",
    "Purchase History": "Batch SKU PODate Supplier COO Quantity UnitPrice",
    "Shipment History": "Batch SKU ShipmentDate COO Supplier Container",
    "Pallet Specification": "Pallet Length Width Height Tare MaxWeight MaxHeight",
    "Carton Specification": "SKU Length Width Height GrossWeight MaxLayers Rotate",
    "Container Specification": "Container InternalLength InternalWidth InternalHeight DoorWidth DoorHeight MaxPayload MaxCBM Positions",
    "Inventory History": "Date SKU OpeningStock ClosingStock",
    "Cost Master": "COO Container Freight Handling Storage Other Holding Shortage Waste",
    "Actual Loading Records": "Batch SKU ContainerAssignment PalletCount CBM LoadingHeight",
    "Snapshot": "Batch DecisionDate KnownAt SKU Supplier COO CasePack LeadDays Review Safety Stock Reserved PO POWeek GIT GITWeek Forecast MOQ MOV UnitPrice ReadyWeek Window MixGroup ShelfWeeks",
}
labels = dict(
    zip(
        "SKU 商品名称 COO Supplier CasePack LeadDays MOQ MOV Batch PODate Quantity UnitPrice ShipmentDate Container Pallet Length Width Height Tare MaxWeight MaxHeight GrossWeight MaxLayers Rotate InternalLength InternalWidth InternalHeight DoorWidth DoorHeight MaxPayload MaxCBM Positions Date OpeningStock ClosingStock Freight Handling Storage Other Holding Shortage Waste ContainerAssignment PalletCount CBM LoadingHeight DecisionDate KnownAt Review Safety Stock Reserved PO POWeek GIT GITWeek Forecast ReadyWeek Window MixGroup ShelfWeeks".split(),
        "商品编码 商品名称 原产地 供应商 每箱件数 总交期 每款最低箱数 供应商最低金额 决策批次 下单日 实购件数 每件采购价 发货日 柜型 托盘型号 长 宽 高 自重 最大含托毛重 最大含托高度 每箱毛重 允许最高层数 允许水平旋转 柜内长 柜内宽 柜内高 门宽 门高 最大载重 体积上限 可用托位 库存日期 期初件数 期末件数 每柜运费 每托操作费 每托每周等货费 每柜其他费 每件周持有含资金 每件周缺口损失 每件到期处置净损失 实际柜号 实际托盘数 含托体积 实装高度 决策日 最晚输入可见日 复核周期 安全周数 实物库存 承诺库存 未发运件数 采购到货周 在途件数 在途到货周 当时预测件数每周 备妥周 最长等候周 已许可混装组 到货剩余寿命".split(),
    )
)
purposes = [
    "商品与包装映射",
    "供应条款核对",
    "采购误差",
    "发运误差",
    "托盘承载",
    "分层排箱",
    "柜位及门限",
    "库存对账",
    "方案计价",
    "装载偏差",
    "冻结决策输入",
]


def schema():
    rows = []
    for (t, fields), use in zip(tables.items(), purposes):
        for k in fields.split():
            typ = "文本"
            unit = "—"
            if k.endswith("Date") or k == "KnownAt":
                typ = "日期"
            elif (
                k
                in "Freight Handling Storage Other Holding Shortage Waste MOV UnitPrice".split()
            ):
                typ, unit = "小数", "HKD"
            elif k.endswith(("Length", "Width", "Height")):
                typ, unit = "整数", "mm"
            elif k in ["GrossWeight", "Tare", "MaxWeight", "MaxPayload"]:
                typ, unit = "小数", "kg"
            elif "CBM" in k:
                typ, unit = "小数", "m³"
            elif (
                k
                in "Stock Reserved PO GIT Quantity OpeningStock ClosingStock Forecast CasePack".split()
            ):
                typ, unit = ("小数" if k == "Forecast" else "整数"), "件"
            elif k in "LeadDays MOQ MaxLayers Rotate Positions PalletCount".split():
                typ, unit = "整数", dict(
                    LeadDays="天", MOQ="箱", MaxLayers="层", Rotate="0/1"
                ).get(k, "托")
            elif k.endswith(("Week", "Weeks")) or k in ["Review", "Safety", "Window"]:
                typ, unit = "整数", "周"
            available = "待提供"
            if t in ["SKU Master", "Supplier Master"]:
                if k in ["SKU", "Supplier", "COO", "LeadDays"]:
                    available = "A 主档，交期按商品核实"
                if k == "CasePack":
                    available = "7 项样例"
            rows.append(
                [
                    t,
                    k,
                    labels[k],
                    typ,
                    unit,
                    (
                        "选填"
                        if k in ["商品名称", "MixGroup", "ShelfWeeks"]
                        or "History" in t
                        or t.startswith("Actual")
                        else "必填"
                    ),
                    "Item Master / MOQ Sample" if available != "待提供" else t,
                    use,
                    (
                        "结果对照"
                        if "History" in t or t.startswith("Actual")
                        else "决策输入或核验"
                    ),
                    available,
                    (
                        "YYYY-MM-DD"
                        if typ == "日期"
                        else (
                            "非空，保留前导零"
                            if typ == "文本"
                            else (
                                "正数"
                                if unit in ["mm", "kg", "m³"]
                                else "0 或 1" if k == "Rotate" else "非负，见单位"
                            )
                        )
                    ),
                    "核实生效日与粒度" if available != "待提供" else "核实单位及授权",
                ]
            )
    return [tables, rows]


if __name__ == "__main__":
    import json

    print(json.dumps(schema()))
