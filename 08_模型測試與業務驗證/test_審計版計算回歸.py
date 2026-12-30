"""TEST ONLY. Independent synthetic fixtures, not company data."""

from pathlib import Path
import pandas as pd
import pytest
from 補貨計算審計版 import plan
from 採購裝櫃與運輸計算審計版 import procure, palletize, load, scenarios
from 歷史訂單回放審計版 import replay, read_book, compare

P = dict(
    Pallet="TEST ONLY",
    Length=1200,
    Width=800,
    Height=100,
    Tare=10,
    MaxWeight=90,
    MaxHeight=500,
)
C = dict(Length=600, Width=400, Height=200, GrossWeight=10, MaxLayers=2, Rotate=0)
B = dict(
    Container="test",
    InternalLength=2400,
    InternalWidth=1600,
    InternalHeight=1500,
    DoorWidth=900,
    DoorHeight=1400,
    MaxPayload=300,
    MaxCBM=5,
    Positions=4,
)
X = dict(
    Batch="TEST ONLY",
    DecisionDate="2025-01-06",
    KnownAt="2025-01-05",
    SKU="a",
    Supplier="s1",
    COO="A",
    CasePack=5,
    LeadDays=7,
    Review=2,
    Safety=0,
    Stock=20,
    Reserved=0,
    PO=0,
    POWeek=1,
    GIT=0,
    GITWeek=1,
    Forecast=10,
    MOQ=1,
    MOV=20,
    UnitPrice=2,
    ReadyWeek=1,
    Window=1,
    MixGroup="test",
    ShelfWeeks=6,
)
Y = X | dict(SKU="b", Supplier="s2", ReadyWeek=2)
R = dict(
    COO="A",
    Container="test",
    Freight=100,
    Handling=3,
    Storage=4,
    Other=2,
    Holding=1,
    Shortage=10,
    Waste=5,
)


def book():
    d = read_book(next(Path("outputs/v02").glob("*.xlsx")))
    for t, rows in [
        ("Snapshot", [X, Y]),
        ("Pallet Specification", [P]),
        ("Container Specification", [B]),
        ("Carton Specification", [C | dict(SKU=k) for k in "ab"]),
        ("Cost Master", [R]),
    ]:
        d[t] = pd.DataFrame(rows).astype(str)
    return d


def run(x=X, y=Y, r=R):
    return scenarios([x, y], dict(a=C, b=C), P, B, {"A": r, "B": r})[0]


def test_flow():
    res, data, best, actual, m = replay(book(), "TEST ONLY")
    assert not m and not actual
    assert [s[0]["总相关成本"] for s in res] == [290, 290, 182]
    assert best == res[2] and best[0]["服务通过"]
    assert [v["Quantity"] for v in best[1]] == [10, 10]
    assert best[2][0]["位置"] == [("a", 0, 0, 2), ("b", 0, 800, 2)]
    assert best[2][0]["毛重"] == 60 and best[2][0]["CBM"] == pytest.approx(0.576)
    assert all(i["ShipmentDate"] == pd.Timestamp("2025-01-13") for i in best[1])


def test_receipts():
    r = plan(
        10,
        25,
        5,
        8,
        1,
        1,
        0,
        4,
        [
            ("a", "PO", "预计", 2, 5),
            ("b", "PO", "预计", 4, 7),
            ("c", "GIT", "预计", 5, 100),
        ],
    )
    assert [r[k] for k in ("计划周", "可用", "及时到货", "原始件")] == [4, 20, 12, 8]
    assert [i["期末"] for i in r["明细"][:5]] == [10, 5, -5, -8, 82]
    assert procure(X | dict(Stock=40))["采购箱"] == 0


def test_late():
    r = procure(X | dict(Stock=10, PO=100, POWeek=3, MOQ=3))
    assert (r["原始件"], r["净需求"], r["采购箱"]) == (-80, 10, 3)
    assert r["明细"][1]["含新单"] == 5 and r["最终件"] == 15


def test_float_demand():
    assert procure(X | dict(Stock=3, Forecast=0.1, Review=29))["采购箱"] == 0


def test_mov():
    with pytest.raises(ValueError):
        run(X | dict(MOV=21))
    assert run(X | dict(UnitPrice=0.29, MOV=2.9))[0][0]["服务通过"]


def test_rotation():
    c = C | dict(Length=700, Width=400)
    assert [palletize(1, 5, c | dict(Rotate=i), P)[0]["每层箱"] for i in [0, 1]] == [
        2,
        3,
    ]
    assert len(palletize(5, 5, C | dict(MaxLayers=1), P)) == 2
    assert len(palletize(8, 5, C | dict(GrossWeight=11), P)) == 2


@pytest.mark.parametrize(
    "delta", [dict(Width=801), dict(Height=401), dict(GrossWeight=81)]
)
def test_reject(delta):
    with pytest.raises(ValueError):
        palletize(1, 5, C | delta, P)


def test_mixed():
    s = run(y=Y | dict(ReadyWeek=1))[1]
    assert s[0]["柜数"] == 1 and s[2][0]["托数"] == 2
    assert s[2][0]["托位率"] == 0.5 and s[2][0]["载重率"] == 0.2
    assert s[2][0]["体积率"] == pytest.approx(0.576 / 5)


def test_split():
    items = [dict(a, SKU="a") for a in palletize(40, 5, C, P)]
    for change, count in [
        (dict(MaxCBM=0.97), 3),
        (dict(MaxPayload=179), 5),
        (dict(Positions=2), 3),
        ({}, 2),
    ]:
        bins = load(items, P, B | change)
        assert len(bins) == count and sum(g["托数"] for g in bins) == 5
        for g in bins:
            coords = {(x, y) for _, x, y, _ in g["位置"]}
            assert len(coords) == g["托数"] and coords <= {
                (0, 0),
                (0, 800),
                (1200, 0),
                (1200, 800),
            }
    for change in [dict(DoorHeight=499), dict(InternalHeight=499), dict(DoorWidth=799)]:
        with pytest.raises(ValueError):
            load(items, P, B | change)


def test_decimal_capacity():
    assert (
        len(
            palletize(
                3, 1, C | dict(GrossWeight=0.1), P | dict(Tare=0.1, MaxWeight=0.4)
            )
        )
        == 1
    )
    assert (
        len(palletize(3, 1, C | dict(GrossWeight=0.1), P | dict(Tare=1, MaxWeight=1.3)))
        == 1
    )
    assert (
        len(palletize(3, 1, C | dict(GrossWeight=0.1), P | dict(Tare=2, MaxWeight=2.3)))
        == 1
    )


def test_wait():
    for d in [dict(MixGroup=""), dict(COO="B")]:
        assert run(y=Y | d)[2][0]["柜数"] == 2
    assert run(X | dict(Window=0))[2][0]["柜数"] == 2
    assert not run(X | dict(Stock=10))[2][0]["服务通过"]
    assert run(X | dict(Stock=10))[2][0]["缺货"] == 100
    assert run(r=R | dict(Storage=200))[2][0]["总相关成本"] == 378


def test_fifo():
    # New 10 consumed in W2. W3 PO must not be counted as expired new units in W4.
    z = X | dict(Stock=10, Review=3, POWeek=3, PO=20, ShelfWeeks=2)
    assert run(z)[0][1][0]["过期件"] == 0


def test_expiry():
    z = X | dict(Stock=10, MOQ=4, ShelfWeeks=1)
    assert run(z)[0][0]["过期"] == 50


def test_leak():
    d = book()
    d["Snapshot"].loc[0, "KnownAt"] = "2025-01-07"
    with pytest.raises(ValueError):
        replay(d, "TEST ONLY")
    d = book()
    d["Cost Master"].loc[0, "Handling"] = ""
    with pytest.raises(ValueError):
        replay(d, "TEST ONLY")


def test_alignment():
    d = book()
    expected = replay(d, "TEST ONLY")[0]
    d["Purchase History"] = pd.DataFrame(
        [
            ["TEST ONLY", "a", "2025-01-08", "s1", "A", "8", ""],
            ["TEST ONLY", "b", "2025-01-06", "s2", "A", "22", ""],
            ["other", "a", "2025-02-06", "s1", "A", "900", ""],
        ],
        columns=d["Purchase History"].columns,
    )
    d["Shipment History"] = pd.DataFrame(
        [["TEST ONLY", "b", "2025-01-16", "A", "s2", "test"]],
        columns=d["Shipment History"].columns,
    )
    results, _, _, _, m = replay(d, "TEST ONLY")
    assert results == expected
    assert ["Quantity", "MAE", 2, 7] in m and ["Quantity", "WAPE", 2, 14 / 30] in m
    assert ["PODate", "MAE 天", 2, 1] in m and ["ShipmentDate", "MAE 天", 1, 3] in m
    assert compare({"a": dict(Quantity=0)}, [dict(SKU="a", Quantity=10)], None) == [
        ["Quantity", "MAE", 1, 10]
    ]


def test_dates():
    p = dict(SKU="a", PODate=pd.Timestamp("2025-01-06"))
    assert (
        compare({"a": dict(PODate=pd.Timestamp("2025-01-07 12:00"))}, [p], None)[0][-1]
        == 1.5
    )


def test_selection():
    assert not compare(
        {"a": dict(Supplier="s1")}, [dict(SKU="a", Quantity=0, Supplier="s1")], None
    )


def test_dashboards():
    from streamlit.testing.v1 import AppTest

    for name in ["初版海運補貨工作台.py", "採購物流試算介面.py", "採購物流試算介面審計版.py"]:
        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "07_互動決策工作台" / name), default_timeout=45).run()
        assert not app.exception
        if name.endswith("_銷量預測回測.py"):
            app.number_input[0].set_value(13)
            app.number_input[1].set_value(12).run()
            assert not app.exception and any(
                "整箱采购" in s.value for s in app.markdown
            )


def test_late_cost_and_limits():
    d = book()
    d["Cost Master"].loc[0, "Storage"] = "200"
    assert replay(d, "TEST ONLY")[2][0]["方案"] == "各自发运"
    d["Snapshot"].loc[0, "Stock"] = "0"
    assert replay(d, "TEST ONLY")[2] is None
    with pytest.raises(ValueError):
        run(r={})
    with pytest.raises(ValueError):
        run(X | dict(Reserved=21))


def test_decimal_bin():
    items = [dict(SKU="a", 箱=1, 高度=100, 毛重=q, CBM=q) for q in [0.1, 0.2]]
    assert len(load(items, P, B | dict(MaxPayload=0.3, MaxCBM=0.3))) == 1
