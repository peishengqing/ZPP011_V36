#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
sheet2_alt.py — Sheet2 替代料明细（v36 抽取，兼容三元组配对）
返回: (alt_df, alt_order_mat_set)

性能（v44.27，2026-12-11）：匹配主循环由「逐订单 × 逐物料组在订单切片上跑
3 遍 pandas 过滤」改为「描述/编码反查表 + 逐订单一次线性扫描挂桶」。
实测 6,716 行 / 1,164 订单 / 74 组配对：19.5s → 0.08s（约 230 倍），
全量日志 31 次分析该步占总耗时 96%~99%，即单次分析 25~70s → 1s 量级。
语义不变：三级匹配（精确→描述包含→编码包含）仍取组内第一行（df 行序），
自配对守卫、1对多、净偏差口径、组号顺序（_target_orders 集合迭代序）全部保持；
等价性用真实数据新旧实现逐格对比验证，另有 test_sheet2_matching_semantics_unchanged
钉死三级匹配语义。
"""
import pandas as pd
from analysis.debug_util import dprint


def build_sheet2(df, alt_pairs, report_progress, progress_idx=2):
    """
    构建 Sheet2 替代料明细 DataFrame 及替代料订单-物料集合
    参数:
        df: 主数据 DataFrame
        alt_pairs: 替代料配对列表，每个元素为 (物料A, 物料B)
                  物料可以是字符串、二元组 (code, name) 或三元组 (factory, code, name)
        report_progress: 进度回调函数
        progress_idx: 进度索引（默认2）
    返回:
        (alt_df, alt_order_mat_set):
            alt_df: 替代料明细 DataFrame
            alt_order_mat_set: set of (订单号, 物料描述) 用于标记替代料
    """
    report_progress(progress_idx, "Sheet2-替代料明细", 0)
    dprint("[DEBUG do_analysis_v2] 开始生成Sheet2")

    # ---------- 兼容性转换：将配对中的物料提取为描述字符串 ----------
    converted_pairs = []
    for a, b in alt_pairs:
        def get_desc(item):
            if isinstance(item, (list, tuple)):
                if len(item) == 3:
                    return str(item[2]) if item[2] else ''
                elif len(item) == 2:
                    return str(item[1]) if item[1] else ''
                else:
                    return str(item[0]) if item[0] else ''
            else:
                return str(item)
        desc_a = get_desc(a)
        desc_b = get_desc(b)
        if desc_a and desc_b:
            converted_pairs.append((desc_a, desc_b))
        else:
            print(f"[警告] 跳过无效替代料配对: {a} ↔ {b}")

    col_p = '偏差率(%)'
    code_col = next((c for c in df.columns if c in ('组件物料编码', '组件物料号')), None)
    alt_rows = []

    # 量纲统一（v43.233 优化）：主表「偏差率(%)」列是百分数值（-100 表 -100%、13.429 表
    # 13.4%），替代料明细原样直读，与「完整偏差明细/无备注预警」的比率小数口径不一致，
    # 读者无法分辨 100 是 100% 还是 100 倍。导出前统一折算为**比率小数**
    # （-1.0 / 0.13429 / -0.00027），由 post_process 的 0.00% 数字格式显示。
    # NaN/非数值保持空（折算后写 ''，避免把缺失值伪装成 0）。
    def _to_ratio(x):
        try:
            if x is None or (isinstance(x, float) and pd.isna(x)):
                return ''
            if x == '':
                return ''
            return round(float(x) / 100.0, 6)
        except (TypeError, ValueError):
            return x

    # 性能（2026-09-30）：无有效配对时直接返回。旧代码无论有无配对都要跑一遍
    # df.groupby('流程订单') 全量切片 + 逐行建索引（5 万订单 ≈ 35s 空转）。
    if not converted_pairs:
        report_progress(progress_idx, "Sheet2-替代料明细", 100)
        return pd.DataFrame(), set()

    group_seq = 0  # 替代料组序号

    # 按物料A分组，处理1对多的情况
    a_to_bs = {}
    for mat_a_desc, mat_b_desc in converted_pairs:
        a_to_bs.setdefault(mat_a_desc, []).append(mat_b_desc)

    # ---- 性能（v44.27）：反查表替代「逐订单 × 逐物料组 × 3 遍 pandas 过滤」 ----
    # 原 v43.233/v43.225 两轮优化只缩小了订单集合（_target_orders），循环体仍是
    # 「每个订单 × 每个物料组 × 3 次 pandas 布尔过滤」——替代料物料多为常见料，
    # 目标订单几乎等于全量订单（实测 6,716 行下 291 订单 × 64 组 = 18,624 次组合、
    # 5.6 万次 pandas 调用 ≈ 24s）。改为三张反查表，把「包含判定」从循环体挪到
    # 建表阶段，循环体只剩 dict 查找：
    #   _exact_desc[d] / _sub_desc[d] : 该描述【精确等于/包含】的配对物料（第三级留编码）
    #   _sub_code[c]                  : 该编码串包含的配对物料
    # 每订单一次线性扫描，把行号挂到 {物料: (精确行, 包含行, 编码行)} 桶上，
    # 取行时按 精确→包含→编码 取第一个非空桶的首行——与原 _match_rows 的
    # 「三级匹配、组内 iloc[0]」逐条语义一致。
    _sides = set(a_to_bs)
    for _bs in a_to_bs.values():
        _sides.update(_bs)

    _exact_desc = {}
    _sub_desc = {}
    for _d in set(x for x in df['组件物料描述'].tolist() if isinstance(x, str)):
        _e = [s for s in _sides if s == _d]
        if _e:
            _exact_desc[_d] = _e
        _q = [s for s in _sides if s != _d and s in _d]
        if _q:
            _sub_desc[_d] = _q
    _sub_code = {}
    _code_str = None
    if code_col:
        # 整列一次 astype(str)，与原逐订单 grp[code_col].astype(str) 逐元素等价。
        # 注意 pandas 3 起 astype(str) 对 NaN/None 保留缺失值（不再转 'nan' 串），
        # 反查表只对 str 实例建键；非字符串值查找落空，与原 .str.contains(na=False)
        # 对缺失值判 False 的行为一致。
        _code_str = df[code_col].astype(str).tolist()
        for _c in set(x for x in _code_str if isinstance(x, str)):
            _q = [s for s in _sides if s in _c]
            if _q:
                _sub_code[_c] = _q

    # 轻量索引：描述/编码 → 出现过的订单集合（单次向量化扫列，不切 5 万个小 DataFrame）
    # 用途与 v43.225 相同：只定位「至少有一个配对物料出现」的订单，缩小外层循环。
    desc_to_orders = {}
    _valid = df[['流程订单', '组件物料描述']].dropna()
    for _order, _d in zip(_valid['流程订单'], _valid['组件物料描述'].astype(str)):
        desc_to_orders.setdefault(_d, set()).add(_order)
    code_to_orders = {}
    if code_col:
        _vc = df[['流程订单', code_col]].dropna()
        for _order, _c in zip(_vc['流程订单'], _vc[code_col].astype(str)):
            code_to_orders.setdefault(_c, set()).add(_order)

    def _related_orders(sub):
        """收集所有「描述或编码包含 sub（子串）」的订单，保留与原 _match_rows 一致的三级匹配语义"""
        if not sub:
            return set()
        res = set()
        for _d, _ords in desc_to_orders.items():
            if sub in _d:
                res |= _ords
        if code_col:
            for _c, _ords in code_to_orders.items():
                if sub in _c:
                    res |= _ords
        return res

    # 仅遍历「至少有一个配对物料出现」的订单
    _target_orders = set()
    for _a_desc, _b_descs in a_to_bs.items():
        _target_orders |= _related_orders(_a_desc)
        for _b in _b_descs:
            _target_orders |= _related_orders(_b)

    # 逐订单行号表（df 行序 = 原 groupby 切片内的行序，iloc[0] 语义不变）
    _by_order = {}
    for _i, _o in enumerate(df['流程订单'].tolist()):
        _by_order.setdefault(_o, []).append(_i)
    _desc_arr = df['组件物料描述'].tolist()

    for order in _target_orders:
        # 一次线性扫描：把该订单内命中配对物料的行挂到 桶[物料] = (精确, 包含, 编码)
        per = {}
        for i in _by_order.get(order, ()):
            d = _desc_arr[i]
            if isinstance(d, str):  # 与原 == / .str.contains(na=False) 一致：非 str 行永不匹配
                for s in _exact_desc.get(d, ()):
                    per.setdefault(s, ([], [], []))[0].append(i)
                for s in _sub_desc.get(d, ()):
                    per.setdefault(s, ([], [], []))[1].append(i)
            if _code_str is not None:
                for s in _sub_code.get(_code_str[i], ()):
                    per.setdefault(s, ([], [], []))[2].append(i)
        for mat_a_desc, mat_b_descs in a_to_bs.items():
            _ea, _sa, _ca = per.get(mat_a_desc, ([], [], []))
            pos_a = _ea or _sa or _ca  # 三级匹配：精确 → 包含 → 编码
            if not pos_a:
                continue
            a = df.iloc[pos_a[0]]

            # 找到所有匹配的物料B
            b_list = []
            for mat_b_desc in mat_b_descs:
                _eb, _sb, _cb = per.get(mat_b_desc, ([], [], []))
                pos_b = _eb or _sb or _cb
                if not pos_b:
                    continue
                b = df.iloc[pos_b[0]]
                # 🔴 自配对守卫（v43.168）：A=B 不成立为替代料，必须丢弃。
                # 成因链（实测2026-10-09 数据）：三级匹配中第二级是「子串包含」，
                # 本为容错（配对表写简称也能匹配上），但当
                #   ① 配对表 A/B 名称互为前缀（如「特香包预拌粉」/「特香包预拌粉2号」），
                #   ② 且本期数据里A 方物料完全没出现（没投料），
                # 则 A 方的「包含匹配」会降级命中到B 方所在行，B 方精确命中的也是同一行，
                # 于是产出「物料A== 物料B」的废配对，并被下游 alt_order_mat /
                # _is_alt / 备注来源=替代料 全部污染 —— 表现为「负损看板标了替代料，
                # 替代料看板却查不到这个物料」。
                # 判据用「同一个源行」而非仅比编码：同一行必然既是被包含误命中的 A 方
                # 也是 B 方自己。真正的 1 对多（B 方多个不同物料）不受影响。
                _a_key = (str(a.get('组件物料编码', a.get('组件物料号', ''))),
                          str(a['组件物料描述']))
                _b_key = (str(b.get('组件物料编码', b.get('组件物料号', ''))),
                          str(b['组件物料描述']))
                if _a_key == _b_key:
                    dprint(
                        f"[DEBUG Sheet2] 跳过自配对: 订单 {order} "
                        f"A={_a_key[1]}({_a_key[0]}) B={_b_key[1]}({_b_key[0]})"
                    )
                    continue
                b_list.append(b)

            if not b_list:
                continue

            # 提取A的数值
            qty_a = a.get('材料偏差', a.get('偏差数量', 0))
            amt_a = a.get('偏差金额(含税)', a.get('偏差金额', 0))

            # 计算整个替代料组的净偏差（A只算一次 + 所有B）
            total_qty_b = sum(float(b.get('材料偏差', b.get('偏差数量', 0))) for b in b_list)
            total_amt_b = sum(float(b.get('偏差金额(含税)', b.get('偏差金额', 0))) for b in b_list)
            net_qty = round(float(qty_a) + total_qty_b, 2)
            net_amt = round(float(amt_a) + total_amt_b, 2)

            # 替代料组标识
            group_seq += 1
            group_id = f"ALT_{order}_{group_seq}"

            # 每个B一行，共享同一净偏差值（A只算一次）
            for b in b_list:
                alt_rows.append({
                    '订单日期': pd.Timestamp(a['订单开始日期']).strftime('%Y-%m-%d'),
                    '车间': a['车间'],
                    '订单号': order,
                    '替代料组': group_id,
                    '物料A编码': a.get('组件物料编码', a.get('组件物料号', '')),
                    '物料A': a['组件物料描述'],
                    '单位': a['组件单位'] if pd.notna(a['组件单位']) else '',
                    '偏差A': a['材料偏差'],
                    '偏差率A': _to_ratio(a[col_p]),
                    '物料B编码': b.get('组件物料编码', b.get('组件物料号', '')),
                    '物料B': b['组件物料描述'],
                    '偏差B': b['材料偏差'],
                    '偏差率B': _to_ratio(b[col_p]),
                    '净偏差': net_qty,
                    '净偏差数量': net_qty,
                    '净偏差金额': net_amt,
                    # 净偏差率：比率小数 + round 6 位（修浮点长尾 -0.009000000000000001）
                    '净偏差率': round(net_qty / a['数量-定额'], 6) if a.get('数量-定额', 0) != 0 else '',
                    '备注': '替代料' if len(b_list) == 1 else '替代料(1对多)',
                    '标准原因': a.get('标准原因', ''),
                })

    alt_df = pd.DataFrame(alt_rows)
    dprint(f"[DEBUG do_analysis_v2] Sheet2完成，{len(alt_df)} 行")
    if len(alt_df) == 0 and len(converted_pairs) > 0:
        dprint(f"[DEBUG] 配对数: {len(converted_pairs)}, 前3个: {converted_pairs[:3]}")
        sample_descs = list(set(df['组件物料描述'].dropna()))[:5]
        dprint(f"[DEBUG] df物料描述样本: {sample_descs}")
    report_progress(progress_idx, "Sheet2-替代料明细", 100)

    # 构建替代料订单-物料集合（用于后续标记）
    alt_order_mat = set()
    for _, r in alt_df.iterrows():
        alt_order_mat.add((str(r['订单号']), str(r['物料A'])))
        # 1对多时物料B可能含 " + "，需要拆开
        for b_name in str(r['物料B']).split(' + '):
            b_name = b_name.strip()
            if b_name:
                alt_order_mat.add((str(r['订单号']), b_name))

    return alt_df, alt_order_mat
