# -*- coding: utf-8 -*-
"""pytest 共享 fixtures"""
import glob
import os, sys, tempfile, shutil, time
import pytest
import pandas as pd
import numpy as np


# ---------------------------------------------------------------------------
# 用户目录隔离（v44.41）：pytest 一启动就把「用户目录」整体指到一次性沙箱
# ---------------------------------------------------------------------------
# core/read_status.py、core/audit_evidence.py、core/quarantine_manager.py、
# gui_pyside6/services/audit_service.py 等 11 处都在 **import 期** 把数据库/配置路径
# 定死成 ~/.zpp011_audit/audit.db、%APPDATA%\ZPP011\...（tests/unit/test_profile_isolation.py
# 的语法树扫描兜底）；其中多个模块是 `from core.read_status import DB_PATH` 按值抄的，
# 单个测试 patch 单个 DB_PATH 挡不住。唯一可靠的做法是先把「用户目录」本身挪走，
# 所以必须在任何 app 模块导入之前完成——conftest 是 pytest 导入的第一个项目内文件。
# 2026-12-12 已实证：在仓库根目录直接跑过一个只 patch 了 DB_PATH 的测试，它照样连上了
# 真实审核库（未写入数据，但连接与日志污染发生）。
# 无条件覆盖而非 setdefault：调用方传来的 HOME/APPDATA 一律不信任，避免漏掉重定向。
PROFILE_SANDBOX = tempfile.mkdtemp(prefix="zpp011_pytest_home_")
_ROAMING = os.path.join(PROFILE_SANDBOX, "AppData", "Roaming")
_LOCAL = os.path.join(PROFILE_SANDBOX, "AppData", "Local")
_LOGS = os.path.join(PROFILE_SANDBOX, "logs")
for _d in (_ROAMING, _LOCAL, _LOGS):
    os.makedirs(_d, exist_ok=True)
os.environ["HOME"] = PROFILE_SANDBOX
os.environ["USERPROFILE"] = PROFILE_SANDBOX
os.environ["APPDATA"] = _ROAMING
os.environ["LOCALAPPDATA"] = _LOCAL
# 应用日志目录默认是相对路径 "logs"（跟 CWD 走），在仓库根目录跑测试会混进真实的
# logs/<日期>.log（v44.41 起支持显式指定 ZPP011_LOG_DIR）。
os.environ.setdefault("ZPP011_LOG_DIR", _LOGS)


# ---- Qt 无头测试基础设施（全 tests/ 共用，零新依赖）----
# 不设这个变量时，无头机器上构造 QApplication 会真的开窗口；统一在此下沉，
# 避免各测试文件自己写一遍（历史上只有个别文件设了）。
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")


def _sweep_stale_sandboxes(max_age_seconds=86400):
    """清掉上次没删干净的沙箱：Windows 下进程退出前文件还被句柄占着，rmtree 删不完。"""
    cutoff = time.time() - max_age_seconds
    current = os.path.normcase(os.path.abspath(PROFILE_SANDBOX))
    for path in glob.glob(os.path.join(tempfile.gettempdir(), "zpp011_pytest_home_*")):
        if os.path.normcase(os.path.abspath(path)) == current:
            continue
        try:
            if os.path.getmtime(path) < cutoff:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass


def _release_sandbox_handles():
    """关掉落在沙箱里的文件句柄（日志 handler、审核库单例连接），好让沙箱能删掉。"""
    import logging
    prefix = os.path.normcase(os.path.abspath(PROFILE_SANDBOX)) + os.sep
    loggers = [logging.getLogger()] + [
        lg for lg in logging.Logger.manager.loggerDict.values()
        if isinstance(lg, logging.Logger)
    ]
    for lg in loggers:
        for handler in list(lg.handlers):
            base = getattr(handler, "baseFilename", None)
            if base and os.path.normcase(os.path.abspath(base)).startswith(prefix):
                lg.removeHandler(handler)
                handler.close()
    read_status = sys.modules.get("core.read_status")
    if read_status is not None:
        try:
            read_status.close_db()
        except Exception:
            pass


def pytest_sessionfinish(session, exitstatus):
    _release_sandbox_handles()
    shutil.rmtree(PROFILE_SANDBOX, ignore_errors=True)
    _sweep_stale_sandboxes()


@pytest.fixture(scope="session")
def qapp():
    """会话级 QApplication：需要 Qt 控件的测试直接声明 qapp 即可。"""
    try:
        from PySide6.QtWidgets import QApplication
    except ImportError:  # pragma: no cover - 未安装 PySide6 时跳过
        pytest.skip("PySide6 不可用")
    app = QApplication.instance() or QApplication([])
    yield app

# 添加项目根目录到路径
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


@pytest.fixture
def temp_dir():
    """临时目录 fixture"""
    dir_path = tempfile.mkdtemp()
    yield dir_path
    shutil.rmtree(dir_path, ignore_errors=True)


@pytest.fixture
def sample_dataframe():
    """样本数据 DataFrame（100 行）"""
    np.random.seed(42)
    df = pd.DataFrame({
        '工厂': np.random.choice(['工厂A', '工厂B', '工厂C'], 100),
        '车间': np.random.choice(['车间1', '车间2', '车间3', '车间4'], 100),
        '订单日期': pd.date_range('2024-01-01', periods=100).strftime('%Y-%m-%d'),
        '流程订单': [f'PO{i:05d}' for i in range(100)],
        '物料编码': [f'MAT{i:05d}' for i in range(100)],
        '物料描述': [f'物料描述{i}' for i in range(100)],
        '物料大类': np.random.choice(['包材', '原料', '辅料', '成品'], 100),
        '定额': np.random.uniform(100, 1000, 100),
        '实际': np.random.uniform(90, 1100, 100),
        '偏差率%': np.random.uniform(-20, 50, 100),
        '替代料': np.random.choice(['是', '否'], 100),
        '备注': [''] * 100,
        '审核结果': np.random.choice(['通过', '不通过', ''], 100),
        'AI建议': [''] * 100,
        '审核状态': np.random.choice(['已审核', '待审核'], 100),
        '审核来源': np.random.choice(['系统', '手动', 'AI'], 100),
        '偏差金额': np.random.uniform(100, 5000, 100),
    })
    return df


@pytest.fixture
def large_dataframe():
    """大数据 DataFrame（10000 行，用于性能测试）"""
    np.random.seed(42)
    df = pd.DataFrame({
        '工厂': np.random.choice(['工厂A', '工厂B', '工厂C'], 10000),
        '车间': np.random.choice(['车间1', '车间2', '车间3', '车间4'], 10000),
        '订单日期': pd.date_range('2024-01-01', periods=10000).strftime('%Y-%m-%d'),
        '流程订单': [f'PO{i:05d}' for i in range(10000)],
        '物料编码': [f'MAT{i:05d}' for i in range(10000)],
        '物料描述': [f'物料描述{i}' for i in range(10000)],
        '物料大类': np.random.choice(['包材', '原料', '辅料', '成品'], 10000),
        '定额': np.random.uniform(100, 1000, 10000),
        '实际': np.random.uniform(90, 1100, 10000),
        '偏差率%': np.random.uniform(-20, 50, 10000),
        '替代料': np.random.choice(['是', '否'], 10000),
        '备注': [''] * 10000,
        '审核结果': np.random.choice(['通过', '不通过', ''], 10000),
        'AI建议': [''] * 10000,
        '审核状态': np.random.choice(['已审核', '待审核'], 10000),
        '审核来源': np.random.choice(['系统', '手动', 'AI'], 10000),
        '偏差金额': np.random.uniform(100, 5000, 10000),
    })
    return df


@pytest.fixture
def temp_db():
    """临时数据库 fixture"""
    db_path = tempfile.mktemp(suffix='.db')
    yield db_path
    if os.path.exists(db_path):
        os.remove(db_path)


@pytest.fixture(autouse=True)
def _disable_real_folder_monitor(request, monkeypatch):
    """v44.59：测试里禁掉「文件夹监控自动加载」的真实目录副作用。

    MainWindow.__init__ 会 _seed_monitor_baseline() + _toggle_folder_monitor(True)，
    启动 FileMonitorController 的 2s QTimer 并指向真实数据目录
    (E:\\ZPP011导出文件原数据)。很多测试只 patch 了 MainWindow 的薄壳方法，挡不住
    控制器里的定时器与延迟 singleShot —— 定时器在测试结束后仍可能扫目录、5 秒后
    _auto_load_from_monitor → _start_analysis() 拉起 AnalysisWorker 泄漏 QThread，
    最终全量 pytest 在随后的任意测试里原生崩溃（EXIT=3221225477/139）。
    真正测试监控行为的 test_file_monitor_controller.py 自己把目录指向 tmp，放行。
    """
    if "test_file_monitor_controller" in str(getattr(request.node, "fspath", "")):
        return
    try:
        from gui_pyside6.controllers.file_monitor_controller import FileMonitorController
    except Exception:  # noqa: BLE001
        return
    monkeypatch.setattr(FileMonitorController, "_toggle_folder_monitor",
                        lambda self, checked: None)
    monkeypatch.setattr(FileMonitorController, "_auto_load_from_monitor",
                        lambda self, fp: None)

