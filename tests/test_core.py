"""Unit test aturan transformasi, standardisasi, metrik, dan drift (tanpa database)."""
from __future__ import annotations

import os
import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("MARCAPADA_HOME", str(ROOT))

from marcapada.standardize import product_size, to_idr  # noqa: E402
from marcapada.ml.drift import psi, status  # noqa: E402
from marcapada.ml.metrics import regression_metrics  # noqa: E402
from marcapada.transform import apply_rules  # noqa: E402


def _raw(**over):
    row = {"transaction_id": "1", "transaction_date": "2023-01-09", "transaction_time": "7:06:11", "transaction_qty": "2",
           "store_id": "1", "store_location": "Banjarmasin", "product_id": "32", "unit_price": "30000",
           "product_category": "Coffee", "product_type": "Gourmet brewed coffee", "product_detail": "Ethiopia Rg",
           "file_id": 1, "file_business_date": date(2023, 1, 9), "_row_in_file": 2}
    row.update(over)
    return row


def run(rows, known_tx=frozenset()):
    return apply_rules(pd.DataFrame(rows), set(known_tx), {1, 2, 3}, pd.DataFrame())


def test_valid_row_standardized_to_idr():
    clean, q, st = run([_raw()])
    assert len(clean) == 1 and q.empty
    r = clean.iloc[0]
    assert r.unit_price_idr == 30000 and r.revenue_idr == 60000
    assert r.product_group == "Minuman" and r.product_size == "Rg" and r.hour_of_day == 7


@pytest.mark.parametrize("over,rule", [
    ({"transaction_qty": ""}, "TR-05"),
    ({"transaction_qty": "dua"}, "TR-03"),
    ({"transaction_date": "1/9/23"}, "TR-01"),
    ({"transaction_date": "2023-01-10"}, "TR-01"),
    ({"transaction_time": "25:99"}, "TR-02"),
    ({"transaction_qty": "0"}, "TR-06"),
    ({"unit_price": "-1"}, "TR-06"),
    ({"transaction_time": "23:10:00"}, "TR-06"),
    ({"store_id": "99"}, "TR-08"),
])
def test_invalid_rows_quarantined(over, rule):
    clean, q, st = run([_raw(**over)])
    assert clean.empty and q.iloc[0]["rule_code"] == rule


def test_duplicates_in_batch_and_against_dwh():
    clean, q, st = run([_raw(), _raw(), _raw(transaction_id="2")], known_tx={2})
    assert len(clean) == 1
    assert sorted(q.rule_code) == ["TR-07", "TR-07"]


def test_category_standardization():
    clean, _, _ = run([_raw(product_category="  coffee ")])
    assert clean.iloc[0].product_category == "Coffee"


def test_to_idr_rounding():
    assert to_idr(pd.Series([30000, 40640, 8049])).tolist() == [30000, 40600, 8000]


def test_product_size():
    assert product_size(pd.Series(["Latte Rg", "Croissant", "Chai Lg"])).tolist() == ["Rg", None, "Lg"]


def test_metrics_perfect_and_bias():
    m = regression_metrics([10, 20, 30], [10, 20, 30])
    assert m["MAE"] == 0 and m["WAPE"] == 0 and m["R2"] == 1
    assert regression_metrics([10, 10], [12, 12])["Bias"] == 2


def test_psi_stable_vs_shifted():
    rng = np.random.default_rng(0)
    a, b = rng.normal(0, 1, 5000), rng.normal(0, 1, 5000)
    assert status(psi(a, b)) == "STABIL"
    assert status(psi(a, b + 1.5)) == "DRIFT"
