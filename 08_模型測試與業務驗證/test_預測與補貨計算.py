import pandas as pd
import pytest
from 補貨與合併計算 import plan, consolidate
from 每週銷量預測 import rolling, scores
from 讀取授權銷量工作簿 import weekly, read_b


def calc(**kw):
    return plan(
        **(
            dict(
                rate=10,
                stock=17,
                reserved=2,
                days=8,
                review=1,
                buffer=1,
                units=0,
                pack=6,
                receipts=[("a", "PO", "预计", 4, 5), ("b", "GIT", "实际", 5, 20)],
            )
            | kw
        )
    )


def test_balance():
    p = calc()
    assert [
        p[k]
        for k in (
            "交期周",
            "计划周",
            "及时到货",
            "原始件",
            "建议件",
            "缺货周",
            "最迟下单周",
        )
    ] == [2, 4, 5, 20, 24, 2, 0]
    assert p["明细"][2]["含新单"] == 9
    assert calc(override=0)["明细"][2]["含新单"] == -15
    assert calc(days=7, stock=99)["建议件"] == 0
    assert calc(buffer=0, units=10)["原始件"] == 25


@pytest.mark.parametrize(
    "args",
    [
        dict(pack=0),
        dict(stock=1),
        dict(rate=None),
        dict(units=1),
        dict(override=1.2),
        dict(receipts=[("x", "PO", "模拟", 2, 3)] * 2),
    ],
)
def test_invalid(args):
    with pytest.raises(ValueError):
        calc(**args)


def test_groups():
    line = ("a", "b", 5, 12, 2, 6, 10)
    g = consolidate([line, line, ("a", "c", 1, 12, 2, 1, 1)], 200)
    assert (
        len(g) == 2
        and g[0]["单柜可行"]
        and not g[0]["MOQ"]
        and g[0]["MOV"]
        and not g[1]["MOV"]
    )
    assert not consolidate([line] * 3, 0)[0]["单柜可行"]


def test_time():
    d = pd.DataFrame(
        dict(
            sku="x",
            kind="N",
            week=[1, 2, 3, 4, 5, 7],
            sales=[0, 0, 0, 0, 99, 3],
            company=1,
        )
    )
    x = rolling(weekly(d))
    assert x.ma4[4] == 0 and pd.isna(x.ma4[5])
    assert scores(x)["MAE"][0] == 99
    with pytest.raises(ValueError):
        weekly(pd.concat([d, d]))
    with pytest.raises(ValueError):
        read_b()
