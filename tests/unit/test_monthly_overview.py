# -*- coding: utf-8 -*-
"""v44.59：月度总览（monthly_overview）+ 归档增量回填回归。"""
import os

import pandas as pd
import pytest

from core import monthly_archive as ma
from core import monthly_archive_store as store
from core import monthly_archive_builder as builder


def _row(fac, code, month, peak, period=None, name="物料", corrected=0):
    return {"factory": fac, "material_code": code, "material_name": name,
            "biz_month": month, "peak_dev": peak,
            "period_dev": peak if period is None else period,
            "corrected": corrected, "file_count": 1, "last_file": "x.xlsx"}


def test_overview_months_sorted_unique():
    rows = [_row("A", "1", "2026-10", 1), _row("A", "1", "2026-09", 2),
            _row("A", "2", "2026-10", 3)]
    assert ma.overview_months(rows) == ["2026-09", "2026-10"]


def test_monthly_overview_trends_and_summary():
    rows = [
        _row("A", "100", "2026-09", 100), _row("A", "100", "2026-10", 150),  # 扩大
        _row("A", "200", "2026-09", 200), _row("A", "200", "2026-10", 120),  # 收敛
        _row("A", "300", "2026-10", 80),                                    # 新增
        _row("A", "400", "2026-09", 50),                                    # 消失
        _row("A", "500", "2026-09", 60), _row("A", "500", "2026-10", 60),   # 持平
    ]
    out = ma.monthly_overview(rows, "2026-10")
    assert out["prev_month"] == "2026-09"
    by = {it["material_code"]: it for it in out["items"]}
    assert by["100"]["trend"] == "扩大" and by["100"]["delta_peak"] == 50
    assert by["200"]["trend"] == "收敛"
    assert by["300"]["trend"] == "新增" and by["300"]["delta_peak"] is None
    assert by["400"]["trend"] == "消失" and by["400"]["peak_dev"] == 0
    assert by["500"]["trend"] == "持平"
    s = out["summary"]
    assert (s["count"], s["expanded"], s["converged"], s["new"], s["flat"], s["gone"]) \
        == (5, 1, 1, 1, 1, 1)
    assert out["items"][0]["material_code"] == "100"   # abs(peak) 降序


def test_monthly_overview_factory_split_and_filter():
    rows = [_row("A", "1", "2026-10", 10), _row("B", "1", "2026-10", 100)]
    out_all = ma.monthly_overview(rows, "2026-10")
    assert len(out_all["items"]) == 2
    out_a = ma.monthly_overview(rows, "2026-10", factory="A")
    assert len(out_a["items"]) == 1 and out_a["items"][0]["factory"] == "A"


def test_monthly_overview_unknown_month_empty():
    out = ma.monthly_overview([_row("A", "1", "2026-10", 10)], "2026-01")
    assert out["items"] == [] and out["summary"]["count"] == 0


# ---- 增量回填 ----
@pytest.fixture
def arch_env(tmp_path, monkeypatch):
    dbpath = str(tmp_path / "monthly_archive.db")
    monkeypatch.setattr(store, "DB_PATH", dbpath)
    monkeypatch.setattr(store, "_CONN", None, raising=False)
    monkeypatch.setattr(store, "_DDL_DONE", False, raising=False)
    return tmp_path


def _write_src(path, code="20000001", dev=12.5):
    df = pd.DataFrame([{
        "工厂": "1101", "订单开始日期": "2026-10-05", "流程订单": "PO1",
        "组件物料号": code, "组件物料描述": "测试物料", "材料偏差": dev,
    }])
    df.to_excel(path, index=False)


def test_backfill_incremental_skips_when_unchanged(arch_env):
    src = arch_env / "ZPP011_20261001-20261031.xlsx"
    _write_src(src)
    stat1 = builder.backfill(str(arch_env))
    assert stat1["unchanged"] is False and stat1["rows"] >= 1
    stat2 = builder.backfill(str(arch_env))
    assert stat2["unchanged"] is True and stat2["rows"] == 0 and stat2["parsed"] == 0
    # 文件变化（mtime/size 变）后不再跳过
    _write_src(src, code="20000002", dev=3.0)
    st = os.stat(src)
    os.utime(src, ns=(st.st_atime_ns, st.st_mtime_ns + 10_000_000))
    stat3 = builder.backfill(str(arch_env))
    assert stat3["unchanged"] is False and stat3["rows"] >= 1
    # force=True 强制全量
    stat4 = builder.backfill(str(arch_env), force=True)
    assert stat4["unchanged"] is False
