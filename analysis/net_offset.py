# -*- coding: utf-8 -*-
"""
替代料净偏差自动抵消 v2 — 支持一对多/多对多物料组
基于并查集（Union-Find）构建物料连通分量，
在同一「订单日期 + 流程订单」内对组内所有物料偏差求和作为净偏差。
裴哥 | 2026-06-06
"""

import pandas as pd
import numpy as np


def apply_net_offset(df: pd.DataFrame, alt_pairs: list, enable: bool = True, group_key: list = None) -> pd.DataFrame:
    """
    支持替代料组净偏差计算（一对多、多对多）
    基于替代料配对构建物料组（并查集），在同一订单内对组内所有物料偏差求和作为净偏差。

    参数:
        df: 必须包含列: 订单日期, 流程订单, 物料编码, 偏差数量, 偏差金额(含税)
        alt_pairs: 替代料配对列表
        enable: 是否启用净偏差抵消
        group_key: 分组键列表 [日期列名, 订单列名]，默认 ['订单日期', '流程订单']
    返回:
        添加了 '净偏差数量' 和 '净偏差金额' 列的 DataFrame
    """
    # 内部函数：计算净偏差率 = 净偏差数量 / 定额 * 100
    # 替代料组使用组内总定额计算统一净偏差率
    def _calc_net_rate(df):
        quota_col = None
        for c in ['数量-定额', '定额']:
            if c in df.columns:
                quota_col = c
                break
        if not quota_col:
            df['净偏差率(%)'] = 0.0
            return df

        # 先按每行自己的定额计算（非替代料行用此值）
        df['净偏差率(%)'] = (pd.to_numeric(df['净偏差数量'], errors='coerce').fillna(0) /
                           pd.to_numeric(df[quota_col], errors='coerce').replace(0, np.nan) * 100).fillna(0).round(2)

        # 替代料组：按 (订单 + 组) 维度重新计算统一净偏差率
        # 与净偏差数量的"按订单"计算保持一致，避免跨订单聚合导致净偏差率被压成≈0%
        if '_替代料组' in df.columns:
            # 解析订单维度列名（与 apply_net_offset 主流程一致，兼容提前返回路径中尚未定义 date_col/order_col 的情况）
            _dcol = '订单日期' if '订单日期' in df.columns else ('订单开始日期' if '订单开始日期' in df.columns else None)
            _ocol = '流程订单' if '流程订单' in df.columns else None
            group_cols = [c for c in (_dcol, _ocol, '_替代料组') if c]
            # 组内总定额
            group_quota = df.groupby(group_cols)[quota_col].transform(lambda x: pd.to_numeric(x, errors='coerce').fillna(0).sum())
            # 组内净偏差数量（同一订单同组所有行相同，取首行即可）
            group_net_qty = df.groupby(group_cols)['净偏差数量'].transform('first')
            # 重新计算组净偏差率
            group_rate = (pd.to_numeric(group_net_qty, errors='coerce').fillna(0) /
                         group_quota.replace(0, np.nan) * 100).fillna(0).round(2)
            # 只更新替代料组内的行
            is_alt = df['_替代料组'].notna()
            df.loc[is_alt, '净偏差率(%)'] = group_rate[is_alt]
        return df

    # 不启用时直接返回原 df
    if not enable:
        if '净偏差数量' not in df.columns:
            df['净偏差数量'] = df.get('偏差数量', 0)
        if '净偏差金额' not in df.columns:
            if '偏差金额(含税)' in df.columns:
                df['净偏差金额'] = df['偏差金额(含税)']
            elif '偏差金额' in df.columns:
                df['净偏差金额'] = df['偏差金额']
            else:
                df['净偏差金额'] = 0
        _calc_net_rate(df)
        return df

    if df.empty or not alt_pairs:
        df['净偏差数量'] = df.get('偏差数量', 0)
        if '偏差金额(含税)' in df.columns:
            df['净偏差金额'] = df['偏差金额(含税)']
        elif '偏差金额' in df.columns:
            df['净偏差金额'] = df['偏差金额']
        else:
            df['净偏差金额'] = 0
        # 一条配对都没有了，上一轮的分组结果也必须一起清掉，否则「是否替代料」会留在「是」
        if '_替代料组' in df.columns:
            df['_替代料组'] = None
        if '是否替代料' in df.columns:
            df['是否替代料'] = '否'
        _calc_net_rate(df)
        return df

    df = df.copy()

    # 初始化净偏差列
    df['净偏差数量'] = df.get('偏差数量', 0)
    if '偏差金额(含税)' in df.columns:
        df['净偏差金额'] = df['偏差金额(含税)']
    elif '偏差金额' in df.columns:
        df['净偏差金额'] = df['偏差金额']
    else:
        df['净偏差金额'] = 0

    # 净偏差每轮都从「偏差数量」重算（上面几行），替代料标记过去却只加不减：删掉或改过
    # 一对配对后，旧行仍挂着上一轮的 _替代料组，「是否替代料」就停在「是」，替代料预警、
    # 行色、统计卡全退不回去——看起来就是「改了替代料列表，数据不更新」。所以先记下上一轮
    # 在这里成过组的行，清空分组，末尾只把那些行退回「否」。
    _was_alt = (df['_替代料组'].notna() if '_替代料组' in df.columns
                else pd.Series(False, index=df.index))
    # object 而非 NaN：NaN 会把这一列定成 float64，后面往里面写组名就直接 TypeError
    df['_替代料组'] = pd.Series([None] * len(df), index=df.index, dtype='object')

    def _sync_alt_flag():
        is_alt = df['_替代料组'].notna()
        df.loc[is_alt, '是否替代料'] = '是'
        df.loc[_was_alt & ~is_alt, '是否替代料'] = '否'

    # ---------- 并查集构建物料组 ----------
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        if parent[x] != x:
            parent[x] = find(parent[x])
        return parent[x]

    def union(x, y):
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[ry] = rx

    for p in alt_pairs:
        # 提取物料编码
        if isinstance(p, (list, tuple)) and len(p) >= 2:
            if isinstance(p[0], (list, tuple)):
                code_a = str(p[0][1]) if len(p[0]) > 1 else str(p[0][0])
                code_b = str(p[1][1]) if len(p[1]) > 1 else str(p[1][0])
            else:
                code_a = str(p[0])
                code_b = str(p[1])
            union(code_a, code_b)

    # 构建组映射（根节点 -> 成员列表）
    group_members = {}
    for code in parent.keys():
        root = find(code)
        group_members.setdefault(root, []).append(code)

    if not group_members:
        _sync_alt_flag()
        return df

    # ---------- 按订单分组计算组内净偏差 ----------
    if group_key is None:
        group_key = ['订单日期', '流程日期']
    date_col = group_key[0] if group_key[0] in df.columns else ('订单开始日期' if '订单开始日期' in df.columns else group_key[0])
    order_col = group_key[1] if len(group_key) > 1 and group_key[1] in df.columns else '流程订单'
    df['_key'] = df[date_col].astype(str) + '|' + df[order_col].astype(str)

    # 性能优化（2026-07-27）：code_to_indices 仅被替代料组成员编码查询（均在并查集 parent 中），
    # 故只需对替代料相关行建索引，避免对全表逐组 iterrows。
    _alt_codes = set(parent.keys())
    _code_s = df['物料编码'].astype(str)
    _alt_rows = df[_code_s.isin(_alt_codes)]

    for key, group in _alt_rows.groupby('_key'):
        # 收集该订单内替代料物料编码及对应的行索引
        code_to_indices = {}
        for idx, code in _code_s.loc[group.index].items():
            code_to_indices.setdefault(code, []).append(idx)

        # 为每个物料组计算净偏差
        group_net = {}
        for root, members in group_members.items():
            present = [m for m in members if m in code_to_indices]
            if not present:
                continue
            # 只有同一订单内同时存在2个及以上配对物料时，才算替代料
            if len(present) < 2:
                continue
            total_qty = 0.0
            raw_amt = 0.0
            weights = []  # (|偏差数量|, |单位偏差单价|) —— 用于组内加权平均单价
            for code in present:
                for idx in code_to_indices[code]:
                    dq = df.at[idx, '偏差数量']
                    dq = pd.to_numeric(dq, errors='coerce')
                    if pd.isna(dq):
                        dq = 0.0
                    total_qty += dq
                    # 原始偏差金额（仅作兜底）
                    damt = None
                    for col in ['偏差金额(含税)', '偏差金额']:
                        if col in df.columns:
                            try:
                                v = pd.to_numeric(df.at[idx, col], errors='coerce')
                                if pd.notna(v):
                                    damt = v
                                    break
                            except Exception:
                                pass
                    if damt is not None:
                        raw_amt += damt
                        # 以 |偏差数量| 为权重收集 |单位偏差单价|：
                        # 替代料部分抵消时，金额应随数量一起缩小，而不是把各行偏差金额直接相加
                        if abs(dq) > 1e-9:
                            weights.append((abs(dq), abs(damt / dq)))
            # 净偏差金额 = 净偏差数量 × 组内加权平均单价（金额跟着数量走）
            if total_qty == 0:
                total_amt = 0.0
            elif weights:
                wsum = sum(w for w, _ in weights)
                avg_price = sum(w * p for w, p in weights) / wsum
                total_amt = total_qty * avg_price
            else:
                # 无法计算加权平均单价时退回原始合计（保持符号与数量一致）
                total_amt = abs(raw_amt) * (1 if total_qty > 0 else -1) if raw_amt != 0 else 0.0
            group_net[root] = (total_qty, total_amt)

        # 将净偏差写回该组内的所有行（向量化批量写，替代逐行 df.at 热点）
        for root, (net_qty, net_amt) in group_net.items():
            # 组名后缀（v44.25）：改用「本订单内实际出现的物料码」，不再用并查集根。
            # 旧写法 root[:8] 会把没在本订单出现的料（如根 10000030）带进组名，
            # 造成「订单里没有这个料，组名却挂着它」的困惑；present 就是真正成组的料。
            # 组名只是列值（归组色/预警弹层/自洽检查展示），不参与任何计算，改名数字不变。
            present_sorted = sorted(
                m for m in group_members[root] if m in code_to_indices)
            name_suffix = '_'.join(present_sorted)
            for code in group_members[root]:
                if code in code_to_indices:
                    idxs = code_to_indices[code]
                    df.loc[idxs, '净偏差数量'] = net_qty
                    df.loc[idxs, '净偏差金额'] = net_amt
                    # _替代料组 依赖每行 order_col，逐行取值（仅一次读取）+ 向量化赋值
                    df.loc[idxs, '_替代料组'] = (
                        '组_' + df.loc[idxs, order_col].astype(str) + '_' + name_suffix
                    )

    df.drop(columns=['_key'], inplace=True)

    # 数值格式化：保留2位小数，避免浮点精度问题
    df['净偏差数量'] = df['净偏差数量'].round(2)
    df['净偏差金额'] = df['净偏差金额'].round(2)

    # 计算净偏差率 = 净偏差数量 / 定额 * 100
    _calc_net_rate(df)

    # 更新"是否替代料"：本轮成过组的标是，上一轮成组、本轮散掉的退回否
    _sync_alt_flag()

    return df
