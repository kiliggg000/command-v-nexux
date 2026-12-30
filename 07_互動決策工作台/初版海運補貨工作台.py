import os as _os, sys as _sys
_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _n in sorted(_os.listdir(_ROOT)):
    _p = _os.path.join(_ROOT, _n)
    if _os.path.isdir(_p) and _n[:2].isdigit() and _p not in _sys.path:
        _sys.path.insert(0, _p)

import streamlit as st
import pandas as pd
import plotly.express as px
from 讀取授權銷量工作簿 import read_a, prepare
from 每週銷量預測 import rolling, future, scores
from 補貨與合併計算 import plan, consolidate

st.set_page_config(page_title="PARKnSHOP | Indent Lab", layout="wide")


@st.cache_resource
def load():
    d, m = prepare(*read_a())
    return rolling(d), m, future(d)


st.title("PARKnSHOP  /  海运补货工作台")
st.caption(
    "HKUST  ·  v0.1   /   2025 W52 期末情景回放   /   数量单位为件，订货单位为箱"
)
st.warning(
    "DEMO · 历史销量、公司预测、交期及样例包装来自 Dataset A。库存、到货、成本和门槛为模拟值。仅供本地试算。"
)
try:
    d, m, f = load()
except (ValueError, OSError) as e:
    st.error(str(e))
    st.stop()
eligible = m.dropna(subset=["Case", "cap"])
with st.sidebar:
    st.header("采购情景")
    chosen = st.multiselect(
        "已匹配箱规及容量的 SKU", eligible.index, default=list(eligible.index[:2])
    )
    review = st.number_input("复核周期 · 周", 1, 12, 2)
    buffer = st.number_input("安全库存 · 周", 0, 12, 1)
    units = 0 if buffer else st.number_input("安全库存 · 件", 0)
    mov = st.number_input("每供应商及产地 MOV · HKD", 0, value=5000)
    mix = st.checkbox("已核实本情景允许同组混柜", key="mix")
    st.caption("W1 为快照后第一周。最迟下单周 ≤ 0 表示已逾期。")
overview, analysis, quality = st.tabs(["采购与库存", "预测回测", "数据质量"])
with quality:
    st.write(
        f"周表 {len(d):,} 行 · 主档 {len(m)} 项 · 负销量隔离 {d.sales.isna().sum()} 条 · 可预测 {len(f)} 项 · 可试算 {len(eligible)} 项"
    )
    st.dataframe(d.head(30))
    st.dataframe(eligible)
    st.caption(
        "仅采纳 MOQ Sample 明示 Cases 且供应商一致的记录。托盘、层数及文字备注不自动换算。"
    )
with analysis:
    st.dataframe(scores(d).round(2), hide_index=True)
    st.caption(
        "单周滚动验证，仅比较前四周连续且本周销量有效的样本。Bias 为预测减实际之和除以实际总量。公司预测生成时间待核实。"
    )
    sku = st.selectbox("查看历史 SKU", m.index)
    hist = d[d.sku == sku]
    st.plotly_chart(
        px.line(hist, x="week", y=["sales", "ma4", "company"]), use_container_width=True
    )
    st.write("未来每周 MA4 · 件", f.get(sku, "最近四周数据不足"))
with overview:
    if not chosen:
        st.info("请在侧栏选择商品")
        st.stop()
    plans = {}
    lines = []
    records = []
    valid = True
    with st.expander("调整模拟输入与最终订单", expanded=True):
        for k in chosen:
            r = m.loc[k]
            pack, cap = int(r.Case), int(r.cap)
            st.markdown(
                f"**{k}**　{r.Supplier} / {r.COO}　·　交期 {r.days} 天　·　{pack} 件/箱　·　{cap} 箱/20ft　·　MA4 {f[k]:,.2f} 件/周"
            )

            def inputs(fields):
                return [
                    col.number_input(label, low, high, val, key=k + label)
                    for col, (label, low, high, val) in zip(
                        st.columns(len(fields)), fields
                    )
                ]

            rate, stock, res = inputs(
                [
                    ("每周预测", 0.0, None, float(f[k])),
                    ("DC 库存", 0, None, int(f[k] * 9)),
                    ("已承诺", 0, None, 0),
                ]
            )
            po, pw, git, gw = inputs(
                [
                    ("未转运 PO", 0, None, 100),
                    ("PO 到货周", 1, 52, 4),
                    ("在途 GIT", 0, None, 200),
                    ("GIT 到货周", 1, 52, 2),
                ]
            )
            cost, moq = inputs([("HKD / 件", 0.01, None, 5.0), ("MOQ 箱", 0, None, 10)])
            args = (
                rate,
                stock,
                res,
                int(r.days),
                review,
                buffer,
                units,
                pack,
                [("P", "PO", "模拟", pw, po), ("G", "GIT", "模拟", gw, git)],
            )
            try:
                p = plan(*args)
            except ValueError as e:
                st.error(str(e))
                st.stop()
            st.write(
                f"建议 {p['建议箱']} 箱 / {p['建议件']} 件　·　原始需求 = {p['计划周']} × {rate} + {units} − {p['可用']} − {p['及时到货']} = {p['原始件']} 件"
            )
            if st.checkbox("人工改量", key=k + "edit"):
                qty = st.number_input("最终箱数", 0, value=p["建议箱"], key=k + "qty")
                p = plan(*args, override=qty)
            reason = ""
            if rate != f[k] or p["建议箱"] != p["最终箱"]:
                reason = st.text_input("调整原因", key=k + "why").strip()
                valid &= bool(reason)
            plans[k] = p
            lines.append((r.Supplier, r.COO, p["最终箱"], pack, cost, moq, cap))
            records.append((k, args, cost, moq, p["最终箱"], reason))
    groups = consolidate(lines, mov)
    a, b, c = st.columns(3)
    a.metric(
        "预计缺货 SKU · 未补货", sum(p["缺货周"] is not None for p in plans.values())
    )
    b.metric("最终订购 · 箱", sum(p["最终箱"] for p in plans.values()))
    c.metric("模拟采购额 · HKD", f"{sum(g['金额'] for g in groups):,.2f}")
    st.dataframe(
        pd.DataFrame(plans).T.drop(columns="明细").infer_objects(),
        use_container_width=True,
    )
    st.subheader("供应商与 20ft 单柜检查")
    st.dataframe(groups, hide_index=True)
    st.caption(
        "柜占比 = 各 SKU 最终箱数 ÷ 各自满柜箱数后求和。1 表示满柜。超柜需人工拆单。"
    )
    focus = st.radio("库存轨迹", chosen, horizontal=True)
    frame = pd.DataFrame(plans[focus]["明细"])
    st.plotly_chart(
        px.line(frame, x="周", y=["期末", "含新单"], markers=True),
        use_container_width=True,
    )
    st.caption(
        "负值代表累计未满足需求。含新单假设第 1 周初下单，在交期周数结束后到货。"
    )
    st.dataframe(frame, hide_index=True)
    if not valid:
        st.warning("请填写调整原因。")
    ready = (
        valid
        and all(g["MOQ"] and g["MOV"] and g["单柜可行"] for g in groups)
        and (mix or sum(l[2] > 0 for l in lines) <= 1)
    )
    if not ready:
        st.warning("待复核调整原因、MOQ、MOV、容量或混柜许可。")
    state = (records, mov, mix)
    if st.session_state.get("approved") != state:
        st.session_state.approved = None
    if st.button("确认当前模拟方案", disabled=not ready):
        st.session_state.approved = state
    if st.session_state.approved:
        st.success("本次会话已确认模拟方案，未发送 ERP。")
