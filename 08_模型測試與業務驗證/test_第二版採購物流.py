# 人工单元测试夹具，无公司业务含义
import pytest
import pandas as pd
from 採購裝櫃與運輸計算 import *
from 歷史訂單回放 import replay, read_book
from pathlib import Path

p = dict(
    Length=1000,
    Width=800,
    Height=100,
    Tare=10,
    MaxWeight=100,
    MaxHeight=600,
    Pallet="p",
)
c = dict(Length=500, Width=400, Height=250, GrossWeight=10, MaxLayers=2, Rotate=0)
b = dict(
    InternalLength=2000,
    InternalWidth=1600,
    InternalHeight=2000,
    DoorWidth=900,
    DoorHeight=1500,
    MaxPayload=200,
    MaxCBM=6,
    Positions=4,
    Container="t",
)
x = dict(
    SKU="a",
    Supplier="s",
    COO="o",
    Forecast=10,
    Stock=20,
    Reserved=0,
    LeadDays=7,
    Review=2,
    Safety=0,
    CasePack=5,
    PO=0,
    POWeek=3,
    GIT=0,
    GITWeek=1,
    MOQ=1,
    MOV=0,
    UnitPrice=2,
    ReadyWeek=1,
    Window=1,
    MixGroup="yes",
)
cost = dict(
    COO="o",
    Container="t",
    Freight=100,
    Handling=1,
    Storage=1,
    Other=0,
    Holding=1,
    Shortage=100,
    Waste=1,
)


def test_capacity():
    a = palletize(9, 5, c, p)
    assert [t["箱"] for t in a] == [8, 1] and a[1]["高度"] == 350
    assert len(palletize(9, 5, c, p | dict(MaxWeight=40))) == 3
    assert len(palletize(9, 5, c | dict(MaxLayers=1), p)) == 3


@pytest.mark.parametrize(
    "change",
    [
        dict(DoorWidth=700),
        dict(DoorHeight=500),
        dict(InternalLength=999),
        dict(MaxPayload=80),
    ],
)
def test_volume_insufficient(change):
    with pytest.raises(ValueError):
        load([dict(palletize(8, 1, c, p)[0], SKU="a")], p, b | change)


def test_prefix():
    assert procure(x | dict(Stock=10, PO=100, MOQ=3))["采购箱"] == 3


def test_consolidation():
    y = x | dict(SKU="b", Supplier="z", ReadyWeek=2)

    def run(first, second=y):
        return scenarios(
            [first, second], {"a": c, "b": c}, p, b, {"o": cost, "q": cost}
        )[0]

    assert [r[0]["柜数"] for r in run(x)] == [2, 2, 1]
    assert not run(x | dict(Stock=10))[2][0]["服务通过"]
    assert run(x, y | dict(COO="q"))[2][0]["柜数"] == 2
    assert run(x | dict(Window=0))[2][0]["柜数"] == 2


def test_replay():
    book = read_book(next(Path("outputs/v02").glob("*.xlsx")))
    row = x | dict(
        Batch="1", DecisionDate="2025-01-01", KnownAt="2025-01-01", ShelfWeeks=10
    )
    for k, v in [
        ("Snapshot", row),
        ("Pallet Specification", p),
        ("Carton Specification", c | dict(SKU="a")),
        ("Container Specification", b),
        ("Cost Master", cost),
    ]:
        book[k] = pd.DataFrame([v])
    r = replay(book, "1")
    assert not r[-1] and r[2][1][0]["Quantity"] == 10
    book["Purchase History"] = pd.DataFrame(
        [
            dict(
                Batch="1",
                SKU="a",
                Quantity=12,
                PODate="",
                Supplier="",
                COO="",
                UnitPrice="",
            )
        ]
    )
    assert replay(book, "1")[-1][0][-1] == 2
    book["Snapshot"].loc[0, "KnownAt"] = "2025-01-02"
    with pytest.raises(ValueError):
        replay(book, "1")


def test_ui():
    from streamlit.testing.v1 import AppTest

    app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "07_互動決策工作台" / "採購物流試算介面.py")).run()
    assert not app.exception and len(app.subheader) == 3
    app.number_input[0].set_value(13)
    app.number_input[1].set_value(12).run()
    assert not app.exception and any("整箱采购" in s.value for s in app.markdown)
