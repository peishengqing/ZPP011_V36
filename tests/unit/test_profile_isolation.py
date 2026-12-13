# -*- coding: utf-8 -*-
"""v44.41 回归：pytest 永不触碰真实用户目录。

背景（2026-12-12 实证）：在仓库根目录直接跑过一个只在 fixture 里 patch 了
core.read_status.DB_PATH 的测试，它照样连上了真实的 ~/.zpp011_audit/audit.db——
core/quarantine_manager.py、core/audit_evidence.py 是 `from core.read_status import
DB_PATH` 按值抄的路径，patch 不到；这类「import 期定死用户目录路径」的全仓库有十几处，
逐个 patch 不可能可靠。唯一可靠的做法是 tests/conftest.py 在 import 期把
HOME/USERPROFILE/APPDATA/LOCALAPPDATA 整体指到一次性沙箱（v44.41 已实现），
本文件锁住这个契约，防止以后重定向被去掉或改坏。

本文件锁两件事：
1. 所有由用户目录推导出的路径（import 期常量 + 调用时解析），都落在系统临时目录内，
   不在真实用户目录；覆盖「自己算路径」与「按值抄送」两种写法，间接经函数推导的
   也手工登记（自动扫描自动覆盖新增的直接定义）。
2. 调用方把用户目录指到哪儿都不算数：conftest 无条件覆盖，诱饵目录必须原样不动
   （子进程里跑同样的检查并解析路径清单，验证路径不在诱饵目录内）。
"""
import ast
import importlib
import os
import pathlib
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]

# 与 pytest.ini 的 --cov 包一致（另加 domain / config），tests / tools 不扫
_SCAN_DIRS = ("core", "analysis", "modules", "gui_pyside6", "utils", "domain", "config")

_MARKS = ("expanduser", "home", "APPDATA", "USERPROFILE")

# 语法树直接扫不到、但同样由用户目录推导的路径，手工登记：
#   core.snapshot 经 _appdata() 函数推导；view_manager / board_layouts 引用同模块的
#   目录常量再拼出文件路径；其余（quarantine_manager / audit_evidence 等）是
#   `from core.read_status import DB_PATH` 按值抄送（2026-12-12 出事的两处）。
_INDIRECT = (
    "core.snapshot.SNAPSHOT_ROOT", "core.snapshot.HISTORY_DB",
    "core.view_manager.VIEWS_FILE",
    "gui_pyside6.utils.board_layouts.BOARD_CONFIG_PATH",
    "core.quarantine_manager.DB_PATH", "core.audit_evidence.DB_PATH",
    "core.change_summary.HISTORY_DB", "core.attribution.DB_PATH",
    "core.closing.DB_PATH", "core.scorecard.DB_PATH",
    "gui_pyside6.models.workers.DB_PATH",
)

# 调用时（不是 import 期）才读用户目录的函数：必须在调用点仍落在临时目录内。
#   alt_manager._get_config_path() 读的是用户在线维护的替代料配对表（red-line 文件）
_RESOLVERS = (
    ("domain.alt_material.alt_manager", "_get_config_path"),
    ("core.analysis_run_history", "history_path"),
)


def _is_inside_temp(path):
    """路径是否位于系统临时目录下（不含真实用户目录）。"""
    try:
        root = os.path.normcase(os.path.abspath(tempfile.gettempdir()))
        full = os.path.normcase(os.path.abspath(os.fspath(path)))
        return os.path.commonpath([root, full]) == root
    except (ValueError, TypeError):
        return False


def _mentions_home(value):
    for node in ast.walk(value):
        if isinstance(node, ast.Attribute) and node.attr in _MARKS:
            return True
        if isinstance(node, ast.Constant) and node.value in _MARKS:
            return True
    return False


def _home_bound_constants():
    """语法树扫描：模块顶层（含顶层 if 分支）由用户目录推导出的路径常量。

    返回形如 "模块.常量" 的列表；自动覆盖以后新增的直接定义，不需要手登记。
    """
    found = []
    for pkg in _SCAN_DIRS:
        for py in sorted((ROOT / pkg).rglob("*.py")):
            if "__pycache__" in py.parts:
                continue
            tree = ast.parse(py.read_text(encoding="utf-8"))
            stmts = list(tree.body)
            for node in tree.body:
                if isinstance(node, ast.If):
                    stmts += node.body + node.orelse
            module = ".".join(py.relative_to(ROOT).with_suffix("").parts)
            for node in stmts:
                if isinstance(node, ast.Assign):
                    targets, value = node.targets, node.value
                elif isinstance(node, ast.AnnAssign) and node.value is not None:
                    targets, value = [node.target], node.value
                else:
                    continue
                if not _mentions_home(value):
                    continue
                found += ["%s.%s" % (module, t.id) for t in targets
                          if isinstance(t, ast.Name)]
    return sorted(set(found))


def _resolved_paths():
    """import 期就定死的用户目录路径：语法树扫描 + 手工登记。

    只做读取、不做调用（避免调用函数时产生副作用，比如 alt_manager 会创建目录）。
    """
    refs = list(_home_bound_constants()) + list(_INDIRECT)
    out = []
    for ref in refs:
        module_name, _, attr = ref.rpartition(".")
        value = getattr(importlib.import_module(module_name), attr, None)
        assert value is not None, "登记项已失效: %s" % ref
        if isinstance(value, (str, os.PathLike)):
            out.append((ref, os.path.abspath(os.fspath(value))))
    return out


def _call_time_paths():
    """调用时才读用户目录的函数解析出的路径（只读，无副作用）。"""
    out = []
    for module_name, attr in _RESOLVERS:
        path = getattr(importlib.import_module(module_name), attr)()
        out.append(("%s()" % attr, os.path.abspath(path)))
    return out


def test_home_bound_paths_stay_in_temp_dir():
    """契约一：所有由用户目录推导出的路径都在系统临时目录下，不在真实用户目录。"""
    paths = _resolved_paths() + _call_time_paths()
    assert paths, "一个路径都解析不出来，扫描/登记逻辑失效"
    outside = []
    for ref, path in paths:
        if not _is_inside_temp(path):
            outside.append("%s = %s" % (ref, path))
    assert not outside, (
        "以下路径指向临时目录之外（很可能就是真实用户目录）——tests/conftest.py 的\n"
        "用户目录重定向没生效：\n  " + "\n  ".join(outside))


def test_dump_resolved_paths_for_subprocess():
    """只给子进程（test_caller_supplied_profile_is_ignored）用的路径清单，便于对失败输出定位。

    只打印 import 期路径（调用解析器会创建目录，干扰「诱饵目录干净」的验证）。
    """
    for ref, path in _resolved_paths():
        print("ZPP011_PATH\t%s\t%s" % (ref, path))


def test_caller_supplied_profile_is_ignored(tmp_path):
    """契约二：调用方把用户目录指到哪儿都不算数，诱饵目录必须原样不动。"""
    decoy = tmp_path / "caller_profile"
    for sub in ("Roaming", "Local"):
        (decoy / sub).mkdir(parents=True)
    env = dict(os.environ)
    env.update(HOME=str(decoy), USERPROFILE=str(decoy),
               APPDATA=str(decoy / "Roaming"), LOCALAPPDATA=str(decoy / "Local"))
    env.pop("ZPP011_LOG_DIR", None)
    r = subprocess.run(
        [sys.executable, "-m", "pytest",
         "%s::test_dump_resolved_paths_for_subprocess" % __file__,
         "-q", "-s", "-p", "no:cacheprovider", "-o", "addopts="],
        cwd=str(ROOT), env=env, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, encoding="utf-8", errors="replace", timeout=300)
    assert r.returncode == 0, (
        "子进程里的路径检查没通过（conftest 没有覆盖调用方的用户目录）：\n%s"
        % (r.stdout or "")[-3000:])
    paths = []
    for line in (r.stdout or "").splitlines():
        if line.startswith("ZPP011_PATH\t"):
            ref, _, path = line.split("\t")
            paths.append((ref, path))
    assert len(paths) >= len(_INDIRECT) + 8, (
        "子进程没打印出路径清单：%s" % (r.stdout or "")[-2000:])
    for ref, path in paths:
        assert os.path.normcase(os.path.abspath(path)) != os.path.normcase(
            os.path.abspath(str(decoy))), \
            "路径落在调用方的诱饵目录里：%s = %s" % (ref, path)
    left = sorted(p.relative_to(decoy).as_posix() for p in decoy.rglob("*"))
    assert left == ["Local", "Roaming"], \
        "诱饵目录被写入了（conftest 没有覆盖调用方的用户目录）：%s" % left
