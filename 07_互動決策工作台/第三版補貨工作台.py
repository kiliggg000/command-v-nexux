import os as _os, sys as _sys
_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _n in sorted(_os.listdir(_ROOT)):
    _p = _os.path.join(_ROOT, _n)
    if _os.path.isdir(_p) and _n[:2].isdigit() and _p not in _sys.path:
        _sys.path.insert(0, _p)

import streamlit as st
import pandas as pd
from pathlib import Path
from 歷史訂單回放審計版 import read_book, replay
from 採購裝櫃與運輸計算審計版 import palletize, load
from 第二版資料表結構 import tables

st.set_page_config(page_title="采购与发运 | v0.3", layout="wide")
from 歷史決策比較介面 import history

if (
    st.sidebar.radio("模块", ["Historical Data & Model Validation", "采购与发运"])
    == "Historical Data & Model Validation"
):
    try:
        history()
    except Exception as exc:
        st.error(str(exc))
    st.stop()
st.title("采购与发运　/　v0.3")
st.caption("固定需求量 · 同产地可选合并 · 整托单层排位估算 · 非装柜批准")
file = next(Path(__file__).parent.parent.glob("outputs/v02/*.xlsx"))
st.download_button("下载空白数据表与字段字典", file.read_bytes(), file.name)
st.write(
    "填写 Snapshot、纸箱、托盘、柜型及成本表。每个工作簿共用一个经核实的规格和费率版本。实际记录可留空。"
)
from 快速採購試算審計版 import quick

quick()
f = st.file_uploader("本地读取授权工作簿", type="xlsx")
cols = st.columns(3)


def show(i, rows):
    with cols[i]:
        if rows:
            st.dataframe(
                pd.DataFrame(rows).set_index("SKU").T, use_container_width=True
            )
        else:
            st.info(
                ["缺实际决策记录", "等待决策快照与规格", "等待可行方案与完整费用"][i]
            )


for col, title in zip(
    cols,
    [
        "Historical Actual Decision",
        "Model Replicated Decision",
        "Cost-Optimized Recommendation",
    ],
):
    col.subheader(title)
if not f:
    for i in range(3):
        show(i, [])
    st.stop()
try:
    book = read_book(f)
    with st.expander("查看十张表与快照"):
        st.dataframe(book[st.selectbox("数据表", list(tables))])
    if not st.checkbox(
        "已核实输入及共用规格、费率在各决策日可见，等货已获许可，成本单位为港元"
    ):
        st.stop()
    batches = book["Snapshot"].Batch.unique()
    if not len(batches):
        st.warning("缺少 Snapshot")
        st.stop()
    selected = st.selectbox("决策批次", batches)
    results, data, best, actual, metrics = replay(book, selected)
    show(0, actual)
    show(1, results[0][1])
    show(2, best[1] if best else [])
    st.caption(
        "复现基线按当期下单、备妥即发。供应商和产地沿用快照。成本方案仅在三种候选中选择，未计期外损失。"
    )
    st.dataframe([r[0] for r in results])
    if best:
        st.success("通过期内服务检查的最低成本候选　" + best[0]["方案"])
    else:
        st.warning("所有候选均有缺口、过期或到货过晚，请复核")
    if any(not x.get("ShelfWeeks") for x, _, _ in data):
        st.warning("部分寿命未知，相关过期风险未估算")
    if metrics:
        st.dataframe(
            pd.DataFrame(metrics, columns=["字段", "指标", "配对数", "误差或比率"])
        )
    else:
        st.info("无配对实际值，无法计算拟合误差")
    for summary, pred, bins in results:
        with st.expander(summary["方案"]):
            st.dataframe(pred)
            st.json(bins)
    with st.expander("逐托排箱与未下单库存"):
        for x, r, a in data:
            st.write(x["SKU"])
            st.dataframe(a)
            st.dataframe(
                r["明细"][: r["计划周"]],
                column_order=["周", "期初", "到货", "需求", "期末"],
            )
except (ValueError, KeyError, TypeError, OverflowError) as e:
    st.error("请核对字段或约束　" + str(e))
