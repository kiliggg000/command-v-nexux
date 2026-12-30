"""Checks for the five-year mock history generator (03_資料處理與品質檢查/生成五年模擬歷史.py)."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

import 生成五年模擬歷史 as gen

SOURCE = gen.DEFAULT_SOURCE


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    h.update(path.read_bytes())
    return h.hexdigest()


@pytest.mark.skipif(not Path(SOURCE).exists(), reason="competition workbook not available")
def test_mock_history_generation_reconciles_and_is_deterministic(tmp_path):
    out1 = tmp_path / "run1"
    s1 = gen.generate(str(SOURCE), str(out1), limit=15, seed=11)
    for name in ("demand_history.csv", "past_orders.csv", "purchase_orders.csv", "unit_costs.csv",
                 "cost_rates.csv", "freight_rates.csv", "cost_summary_sku_year.csv",
                 "cost_summary_year.csv", "opening_state_2021.csv", "sku_master.csv", "README.md",
                 "summary.json"):
        assert (out1 / name).exists(), name
    checks = s1["checks"]
    assert checks["demand_2025_matches_source"] is True
    assert checks["demand_split_ok"] is True
    assert checks["cost_sum_ok"] is True
    assert checks["orders_are_case_multiples"] is True
    assert checks["po_reconciles"] is True
    assert checks["demand_years"] == [2021, 2022, 2023, 2024, 2025]
    assert s1["skus"] == 15
    assert len(json.loads((out1 / "summary.json").read_text(encoding="utf-8"))["checks"]) > 0

    # every year has rows for the 2025-active SKUs and demand is non-negative
    import pandas as pd
    dem = pd.read_csv(out1 / "demand_history.csv")
    assert set(dem["year"]) == {2021, 2022, 2023, 2024, 2025}
    assert (dem["sales_qty"].fillna(0) >= 0).all()
    assert dem.loc[dem["year"] == 2025, "t"].min() == 209
    assert dem.loc[dem["year"] == 2025, "t"].max() == 260
    orders = pd.read_csv(out1 / "past_orders.csv")
    assert (orders["units"] == orders["cases"] * orders["case_pack"]).all()
    assert set(orders.loc[orders["order_year"] == 2025, "arrival_year"]) <= {2025, 2026}
    costs = pd.read_csv(out1 / "cost_summary_year.csv")
    assert (costs["fill_rate"].between(0.5, 1.0)).all()
    assert (costs["total_cost"] > 0).all()

    # same seed -> identical files; different seed -> different demand
    out2 = tmp_path / "run2"
    gen.generate(str(SOURCE), str(out2), limit=15, seed=11)
    assert _sha(out1 / "demand_history.csv") == _sha(out2 / "demand_history.csv")
    assert _sha(out1 / "past_orders.csv") == _sha(out2 / "past_orders.csv")
    out3 = tmp_path / "run3"
    gen.generate(str(SOURCE), str(out3), limit=15, seed=12)
    assert _sha(out1 / "demand_history.csv") != _sha(out3 / "demand_history.csv")
