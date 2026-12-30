"""TEST ONLY integration regression tests."""

from pathlib import Path
import json
import pytest
from 生成模擬資料 import fixture, ROOT, LABEL
from 核對資料表關聯 import validate
from 重建決策時點庫存 import build, outcomes
from 執行接入演練與存檔 import run, chronological, save, verify, ARCHIVE
from streamlit.testing.v1 import AppTest


def test_file_stability():
    assert fixture() == {p.stem.rsplit("_", 1)[-1]: p.read_bytes() for p in ROOT.glob("*.csv")}
    assert all(
        all(row.startswith("TEST ONLY,") for row in x.decode().splitlines()[1:])
        for x in fixture().values()
    )


def test_graph():
    d, v = validate(fixture())
    assert [len(v[k]) for k in ["orphans", "duplicates", "errors", "links"]] == [
        3,
        1,
        3,
        16,
    ]
    assert len({r["Shipment"] for r in v["links"] if r["Line"] == "D0A"}) == 2
    assert len({r["PO"] for r in v["links"] if r["Shipment"] == "D0H1"}) == 2
    assert d["InventoryTransactions"]["openB"]["SKU"] == "B"
    assert d["POLines"]["D0A"]["Units"] == 10
    a = outcomes(d)[0]
    assert (
        a["Quantity"] == 10
        and a["PalletCount"] == 2
        and a["ContainerAssignment"] == "D0K1,D0K2"
    )


def test_overallocation():
    f = fixture()
    f["ActualLoading"] = f["ActualLoading"].replace(b"D0K1,5,EA", b"D0K1,6,EA")
    with pytest.raises(ValueError, match="超额"):
        validate(f)


def test_conflict():
    f = fixture()
    f["InventoryTransactions"] = f["InventoryTransactions"].replace(
        b",20,EA,opening", b",21,EA,opening", 1
    )
    with pytest.raises(ValueError, match="冲突"):
        validate(f)


def test_asof_drill():
    d, v = validate(fixture())
    inputs, trace = build(d, v, False)
    assert sum(x["complete"] for x in trace) == 9
    assert all(x["Stock"] == 20 for x in trace)
    assert [(x["PO"], x["GIT"]) for x in trace[:3]] == [(2, 2), (0, 0), (0, 0)]
    assert all(x["Forecast"] == 10 for x in inputs["Snapshot"])
    assert trace[-1]["Forecast"] is None
    d["HistoricalForecasts"]["D0Apost"]["Forecast"] = 100000
    d["POLines"]["D0A"]["Units"] = 500
    assert inputs["Snapshot"][:3] == build(d, v, False)[0]["Snapshot"][:3]


def test_missing_open():
    d, v = validate(fixture())
    d["InventoryTransactions"].pop("openA")
    assert not build(d, v, False)[0]["Snapshot"]


def test_scores():
    z = run(fixture())

    def metrics(name):
        return {m["字段"]: m for m in z[name]["metrics"]}

    a, b = metrics("known"), metrics("auto")
    assert "Supplier" not in a and "COO" not in a
    assert b["Supplier"]["一致率"] == pytest.approx(1 / 3)
    assert a["Quantity"]["WAPE"] == 0.25 and b["Quantity"]["Bias"] == -0.25
    assert a["ContainerAssignment"]["一致率"] == pytest.approx(1 / 3)
    assert b["ContainerAssignment"]["一致率"] == pytest.approx(2 / 3)
    assert all(row["N"] == 9 for row in b.values())


def test_no_holdout_leak():
    r = run(fixture())["auto"]
    a = r["actual"]
    for x in a:
        if x["Batch"] == "D2":
            x["Quantity"] = 9999
    assert chronological(r["pred"], a)["selected"] == r["split"]["selected"]
    for x in a:
        x["OutcomeKnownAt"] = None
    assert "status" in chronological(r["pred"], a)


def test_non_overwrite():
    paths = [
        save({"test": b"TEST ONLY"}, dict(test=True), dict(test=LABEL), LABEL)
        for _ in range(2)
    ]
    assert paths[0] != paths[1] and all(verify(p) for p in paths)
    assert (
        len({json.loads((p / "manifest.json").read_bytes())["dataset"] for p in paths})
        == 1
    )


def test_screen():
    a = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "07_互動決策工作台" / "資料接入演練工作台.py"), default_timeout=15).run()
    assert a.info and not a.exception
    a.sidebar.radio[0].set_value("TEST ONLY 演练").run()
    a.button[0].click().run()
    assert not a.exception and not a.error and len(a.dataframe) >= 7
