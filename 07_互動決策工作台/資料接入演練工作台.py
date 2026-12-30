import os as _os, sys as _sys
_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _n in sorted(_os.listdir(_ROOT)):
    _p = _os.path.join(_ROOT, _n)
    if _os.path.isdir(_p) and _n[:2].isdigit() and _p not in _sys.path:
        _sys.path.insert(0, _p)

import streamlit as st
import json
from 執行接入演練與存檔 import execute, verify
from 歷史決策演練介面 import history

st.set_page_config(page_title="PARKnSHOP 接入检查", layout="wide")


def display():
    if (
        st.sidebar.radio("数据环境", ["企业数据接入", "TEST ONLY 演练"])
        == "企业数据接入"
    ):
        history()
        return
    st.title("TEST ONLY　企业数据关联演练")
    st.warning("合成数据，仅用于检查系统行为。没有企业绩效含义。")
    if st.button("新建演练版本"):
        st.session_state.folder = execute()
    path = st.session_state.get("folder")
    if not path:
        st.info("等待本机演练")
        return
    if not verify(path):
        st.error("校验失败")
        return

    def read(k):
        return json.loads((path / (k + ".json")).read_bytes())

    st.caption("输出版本 " + path.name)
    v = read("validation")
    st.dataframe(v["files"])
    for name, key in [
        ("导入异常", "errors"),
        ("孤立记录", "orphans"),
        ("重复记录", "duplicates"),
        ("已核对的订单至柜号关系", "links"),
    ]:
        with st.expander(name + " · " + str(len(v[key]))):
            st.dataframe(v[key])
    for col, k, title in zip(
        st.columns(2), ["known", "auto"], ["已知约束", "自主候选"]
    ):
        with col:
            r = read(k)
            st.subheader(title)
            st.caption("下单周为给定条件。已知模式的供应商及产地不评分。")
            st.write(
                "可重建商品事件",
                sum(x["complete"] for x in r["snapshots"]),
                "/",
                len(r["snapshots"]),
            )
            st.write(r["coverage"])
            st.dataframe(r["metrics"])
            st.json(r["split"])
            with st.expander("快照、来源及逐项结果"):
                st.json(r, expanded=False)


try:
    display()
except Exception as exc:
    st.error(str(exc))
