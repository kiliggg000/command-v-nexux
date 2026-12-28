import streamlit as st
from shipment_audit import load, palletize
from math import ceil


def quick():
    with st.expander("单独试算采购件数、箱数和托位 · 参数由用户填写"):
        sku, supplier, coo = [
            col.text_input(k) for col, k in zip(st.columns(3), ["SKU", "供应商", "COO"])
        ]
        units = st.number_input("采购件数", 1, value=None)
        pack = st.number_input("每箱件数", 1, value=None)
        if units and pack:
            st.write("整箱采购", ceil(units / pack), "箱")
        with st.form("calc"):

            def fields(title, names):
                st.write(title)
                return {
                    k: col.number_input(
                        k,
                        min_value=(
                            0.0
                            if k
                            in [
                                "GrossWeight",
                                "Tare",
                                "MaxWeight",
                                "MaxPayload",
                                "MaxCBM",
                            ]
                            else 1
                        ),
                        value=None,
                        key=title + k,
                    )
                    for i, k in enumerate(names.split())
                    for col in [st.columns(1)[0]]
                }

            c = fields("纸箱 mm / kg", "Length Width Height GrossWeight MaxLayers")
            c["Rotate"] = int(st.checkbox("允许水平旋转"))
            p = fields("托盘 mm / kg", "Length Width Height Tare MaxWeight MaxHeight")
            b = fields(
                "柜内 mm / kg / m³",
                "InternalLength InternalWidth InternalHeight DoorWidth DoorHeight MaxPayload MaxCBM Positions",
            )
            if st.form_submit_button("计算托盘与分柜"):
                if (
                    not all([sku, supplier, coo, units, pack, *p.values(), *b.values()])
                    or None in c.values()
                ):
                    st.warning("请补齐规格")
                    return
                try:
                    a = [
                        dict(t, SKU=sku)
                        for t in palletize(ceil(units / pack), pack, c, p)
                    ]
                    st.write(
                        supplier,
                        coo,
                        len(a),
                        "托",
                        sum(t["CBM"] for t in a),
                        "m³",
                        sum(t["毛重"] for t in a),
                        "kg",
                    )
                    st.dataframe(a)
                    st.json(load(a, p, b))
                except ValueError as e:
                    st.error(str(e))
