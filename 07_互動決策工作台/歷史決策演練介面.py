import os as _os, sys as _sys
_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
for _n in sorted(_os.listdir(_ROOT)):
    _p = _os.path.join(_ROOT, _n)
    if _os.path.isdir(_p) and _n[:2].isdigit() and _p not in _sys.path:
        _sys.path.insert(0, _p)

from pathlib import Path
import json
import streamlit as st
import pandas as pd
from 執行接入演練與存檔 import save, verify, chronological
from 企業資料匯入與驗證 import ingest, fields
from 歷史訂購決策模型 import decide
from 歷史決策誤差評估 import evaluate, walk_forward


def history():
    st.title("Historical Data & Model Validation")
    st.caption("v0.3　建议结构 · 本机处理 · 结果仅供历史验证")
    f = next(Path(__file__).parent.parent.glob("outputs/v03/*.xlsx"))
    st.download_button("下载 DemoTest 接入模板", f.read_bytes(), f.name)
    uploads = st.file_uploader(
        "授权文件 · Excel / CSV", type=["xlsx", "csv"], accept_multiple_files=True
    )
    if not uploads:
        st.info("等待企业决策快照与实际订单。尚无可报告的历史拟合结果。")
        return
    files = {f.name: f.getvalue() for f in uploads}
    if len(files) != len(uploads):
        st.error("请区分同名文件")
        return
    rules = []
    for f in uploads:
        if f.name.lower().endswith(".csv"):
            rules.append(dict(file=f.name, table="Snapshot"))
        else:
            for sheet in pd.ExcelFile(f).sheet_names:
                t = "Snapshot" if sheet == "Historical Decision Snapshot" else sheet
                if t in fields:
                    rules.append(dict(file=f.name, sheet=sheet, table=t))
    st.write(
        "仅保留已填写的来源。自定义列用 map 指定原列到内部字段，scale 填单位乘数。"
    )
    config = st.text_area(
        "来源登记与映射 JSON",
        json.dumps(
            dict(owner="", period="", version="", zone="", sources=rules),
            ensure_ascii=False,
            indent=2,
        ),
        height=230,
    )
    mode = st.radio("评估方式", ["已知约束复现", "自主候选比较"])
    st.caption(
        "已知模式沿用供应商、产地和下单周。自主模式只对存在备选的字段评估选择。空下单周按首周基线处理。柜分配按同批商品对是否同柜评分。"
    )
    if not st.checkbox("已核实授权、角色、时点及单位，同意在本机留存只读版本"):
        return
    cfg = json.loads(config)
    d, logs, issues = ingest(files, cfg)
    validation = dict(
        logs=logs,
        issues=issues,
        duplicates=[i for i in issues if "重复" in i["issue"]],
        orphans=[i for i in issues if "无对应" in i["issue"]],
    )
    st.write(
        "重复记录",
        len(validation["duplicates"]),
        "未匹配引用",
        len(validation["orphans"]),
    )

    def archive(extra):
        path = save(
            files,
            dict(config=cfg, mode=mode),
            dict(validation=validation, **extra),
            cfg.get("owner"),
        )
        if not verify(path):
            raise ValueError("归档校验失败")
        st.caption("本次本机归档 " + path.name)

    st.subheader("导入状态与数据质量")
    st.json(logs, expanded=False)
    st.download_button(
        "保存本地导入记录",
        json.dumps(dict(logs=logs, issues=issues), ensure_ascii=False),
        "比赛第二阶段_历史数据导入记录.json",
    )
    if issues:
        st.dataframe(issues)
    if not logs or any(
        log["status"] == "异常" and log["table"] not in ("Outcomes", "Future")
        for log in logs
    ):
        archive({})
        st.warning("输入不完整，暂停该批复现，避免漏算商品或备选。请先处理异常。")
        return
    pred, status = decide(
        {k: v for k, v in d.items() if k not in ["Outcomes", "Future"]},
        mode.startswith("自主"),
    )
    st.subheader("快照覆盖")
    st.write("可复现批次", sum(r["完成"] for r in status), "/", len(status))
    st.dataframe(status)
    for col, title, rows in zip(
        st.columns(2), ["历史实际决策", "模型复现决策"], [d["Outcomes"], pred]
    ):
        with col:
            st.subheader(title)
            if rows:
                st.dataframe(rows)
            else:
                st.info("暂无有效记录")
    stats, err, diag, cov = evaluate(pred, d["Outcomes"], d["Future"])
    split = chronological(pred, d["Outcomes"])
    archive(
        dict(
            status=status,
            pred=pred,
            actual=d["Outcomes"],
            metrics=stats,
            coverage=cov,
            split=split,
        )
    )
    st.write(cov)
    st.json(split, expanded=False)
    if not stats:
        st.info("没有可配对的实际字段，等待数据。")
        return
    st.subheader("历史误差与覆盖")
    st.caption(
        "差值为模型减实际，时间单位为天。比率按小数展示。样本量 N 按有效配对计算，仅描述当前样本。"
    )
    df = pd.DataFrame(stats)
    st.dataframe(df[df.维度 == st.selectbox("分组", df.维度.unique())])
    st.dataframe(err)
    st.subheader("待核实的偏差原因")
    if diag:
        st.dataframe(diag)
    else:
        st.write("已配对字段无差异")
    st.write(
        "滚动校准检查 · 仅使用此前已可见的结果，比例校准仅作误差诊断，不作为可执行订单"
    )
    st.dataframe(walk_forward(pred, d["Outcomes"]))
