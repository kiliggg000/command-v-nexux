"""TEST ONLY · no company records."""

from test_審計版計算回歸 import X, Y, P, B, C, R
import pandas as pd
import pytest
from openpyxl import load_workbook
from io import BytesIO
from pathlib import Path
from 企業資料匯入與驗證 import ingest, fields
from 歷史訂購決策模型 import decide
from 歷史決策誤差評估 import evaluate, walk_forward


def sample(rows=None):
    w = load_workbook(next(Path("outputs/v03").glob("*.xlsx")))
    assert len(w.sheetnames) == 13
    sources = []
    for t, records in [
        ("Snapshot", rows or [X, Y]),
        ("Pallet Specification", [P]),
        ("Container Specification", [B]),
        ("Carton Specification", [C | dict(SKU=k) for k in "ab"]),
        ("Cost Master", [R]),
    ]:
        name = "Historical Decision Snapshot" if t == "Snapshot" else t
        s = w[name]
        assert [c.value for c in s[1]] == fields[t]
        for r in records:
            item = dict(Batch="TEST ONLY", KnownAt="2025-01-01") | r
            s.append([item.get(k) for k in fields[t]])
        sources.append(dict(file="test.xlsx", sheet=name, table=t))
    f = BytesIO()
    w.save(f)
    sources.append(
        dict(
            file="test.csv",
            table="Outcomes",
            map={
                "批": "Batch",
                "货": "SKU",
                "数": "Quantity",
                "供": "Supplier",
                "柜": "ContainerAssignment",
            },
            scale={"Quantity": 2},
        )
    )
    cfg = dict(
        owner="TEST ONLY",
        zone="Asia/Hong_Kong",
        version="test",
        period="test",
        sources=sources,
        codes={"SKU": {"a": "a", "b": "b", "A": "a", "B": "b"}},
    )
    return ingest(
        {
            "test.xlsx": f.getvalue(),
            "test.csv": "批,货,数,供,柜\nTEST ONLY,A,4,s1,K\nTEST ONLY,B,6,s2,K".encode(),
        },
        cfg,
    )


def test_import():
    d, l, e = sample()
    assert not e and len(l) == 6
    assert l[-1]["mapping"]["数"] == "Quantity" and d["Outcomes"][0]["Quantity"] == 8
    p, s = decide(d)
    assert s[0]["完成"] and s[0]["柜数"] == 2
    st, err, diag, c = evaluate(p, d["Outcomes"])
    assert not any(x["字段"] == "Supplier" for x in st)
    assert any(x.get("WAPE") == 0.2 for x in st)
    assert any(x["metric"] == "ContainerAssignment" and x["error"] == 1 for x in err)
    assert c["配对"] == 2
    p2, s2 = decide(d, True)
    assert s2[0]["柜数"] == 1 and not p2[0]["预测字段"]
    d["Outcomes"][0]["Quantity"] = 500
    assert decide(d, True)[0] == p2


def test_choices():
    d, l, e = sample([X, X | dict(Supplier="cheap", UnitPrice=1, MOV=5), Y])
    assert not decide(d)[0]
    p, s = decide(d, True)
    assert p[0]["Supplier"] == "cheap" and p[0]["预测字段"] == ["Supplier"]
    stats = evaluate(p, d["Outcomes"])[0]
    assert any(
        x["字段"] == "Supplier" and x["一致率"] == 0 and x["N"] == 1 for x in stats
    )


def test_asof():
    d, l, e = sample([X, X | dict(KnownAt="2025-01-08", Stock=999), Y])
    assert decide(d)[0][0]["Quantity"] == 10
    d["Snapshot"] = d["Snapshot"][1:]
    assert not decide(d)[0]


def test_invalid():
    d, l, e = sample([X, X, Y | dict(Stock=None)])
    assert e and l[0]["missing"]["Stock"] == 1 and not d["Snapshot"]
    assert any("无对应" in i["issue"] for i in e)


def test_coverage():
    p = decide(sample()[0])[0]
    a = [
        dict(Batch="TEST ONLY", SKU="a", Quantity=0),
        dict(Batch="other", SKU="a", Quantity=5),
    ]
    stats, _, _, cov = evaluate(p, a)
    assert not any("WAPE" in r for r in stats)
    assert list(cov.values()) == [1, 1, 1]
    q = p[0] | dict(
        Batch="later", DecisionDate=p[0]["DecisionDate"] + pd.Timedelta(days=7)
    )
    assert walk_forward(p + [q], a)[-1]["历史样本"] == 0
    a[0]["OutcomeKnownAt"] = q["DecisionDate"] - pd.Timedelta(days=1)
    assert walk_forward(p + [q], a)[-1]["历史样本"] == 1


def test_app_v3():
    from streamlit.testing.v1 import AppTest

    a = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "07_互動決策工作台" / "第三版補貨工作台.py")).run()
    assert not a.exception and a.info
    a.sidebar.radio[0].set_value("采购与发运").run()
    assert not a.exception and len(a.subheader) == 3


def test_later_order():
    d, _, _ = sample([X | dict(Stock=30, OrderWeek=1), X | dict(Stock=30, OrderWeek=2)])
    p, s = decide(d, True)
    assert p[0]["预测字段"] == ["OrderWeek"] and p[0]["PODate"] == p[0][
        "DecisionDate"
    ] + pd.Timedelta(days=7)
    assert p[0]["Quantity"] == 10


def test_fold():
    p = decide(sample()[0])[0][0]
    later = p | dict(
        Batch="second", DecisionDate=p["DecisionDate"] + pd.Timedelta(days=14)
    )
    actual = [
        dict(
            SKU="a",
            Batch=r["Batch"],
            OutcomeKnownAt=r["DecisionDate"] + pd.Timedelta(days=1),
            Quantity=qty,
        )
        for r, qty in [(p, 20), (later, 15)]
    ]
    folds = walk_forward([p, later], actual)
    assert (
        folds[0]["比例校准MAE"] is None
        and folds[1]["历史实购预测比"] == 2
        and folds[1]["比例校准MAE"] == 5
    )


def test_partial():
    d, _, _ = sample()
    d["Cost Master"] = []
    p, s = decide(d)
    assert p[0]["PalletCount"] is None and p[0]["Quantity"] == 10
    assert not decide(d, True)[0]
