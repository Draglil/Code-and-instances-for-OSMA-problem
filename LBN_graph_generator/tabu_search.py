from collections import deque
import copy
import sys
import os
import csv
import json
import random
import time
import numpy as np
import matplotlib.pyplot as plt
from dataclasses import dataclass, field
from typing import Dict, List, Tuple
from bisect import bisect_left, insort
from collections import defaultdict

from ortools.sat.python import cp_model

N = 16
INPUT_HL_FORMAT = 'f5'
SWAP_NEIGHBOURHOOD_SIZE = 10
MOVE_NEIGHBOURHOOD_SIZE = 10
CHANGE_NEIGHBOURHOOD_SIZE = 10
NEIGHBOURHOOD_SIZE = SWAP_NEIGHBOURHOOD_SIZE + MOVE_NEIGHBOURHOOD_SIZE + CHANGE_NEIGHBOURHOOD_SIZE
TOP_SIZE = 15

TABU_DURATION = 50

MEM_CAPACITIES = {
    'UB': 256 * 1024,
    'L0A': 64 * 1024,
    'L0B': 64 * 1024,
    'L0C': 256 * 1024,
    'L1': 1024 * 1024,
}

# Константы для EU (должны совпадать с теми, что в CSV)
EU_LIST = ['CUBE', 'VECTOR', 'MTE1', 'MTE2', 'MTE3']

# ==========================================
# СТРУКТУРЫ ДАННЫХ
# ==========================================

@dataclass
class Instruction:
    id: str
    label: str
    EU: str
    latency: int

@dataclass
class Implementation:
    optype: str
    shape: Tuple[int, ...]
    inputs: List[dict] = field(default_factory=list)
    parameters: List[dict] = field(default_factory=list)
    output: dict = None
    nodes: List[Instruction] = field(default_factory=list)
    edges: List[Tuple[str, str]] = field(default_factory=list)
    temp_buffers: Dict[str, int] = field(default_factory=dict)

@dataclass
class HLEdge:
    prod: str
    cons: str
    k: int

@dataclass
class Solution:
    permutation: list
    position: dict
    modes: dict
    conversions: dict
    value: int          # Верхняя оценка (сумма длительностей и конверсий)
    makespan: int = None # Реальный makespan, полученный из жадного декодера
    different: tuple = None # Отличие от прошлого решения, элементарная операция, с помощью конторой получено из прошлого решения

# ==========================================
# ПАРСИНГ
# ==========================================

def normalize_eu(eu: str) -> str:
    eu = eu.strip()
    return 'VECTOR' if eu == 'VEC' else eu

def parse_shape(shape_str: str) -> List[int]:
    s = shape_str.strip().strip('[]')
    if not s:
        return []
    return [int(eval(tok.replace('N', str(N)), {"__builtins__": {}}, {})) for tok in s.split()]

def parse_csv_sections(path: str) -> Dict[str, List[dict]]:
    with open(path, 'r', encoding='utf-8') as f:
        lines = [line.strip() for line in f if line.strip() and not line.startswith('#')]
    sections, current = {}, None
    for line in lines:
        if line in ('inputs', 'parameters', 'output', 'nodes', 'edges', 'temp_buffers'):
            current = line
            sections[current] = []
        elif current is not None:
            sections[current].append(line.split(','))
    result = {}
    for sec, rows in sections.items():
        if not rows:
            continue
        header = [c.strip() for c in rows[0]]
        if sec == 'output' and len(header) == 3 and any(len(r) == 4 for r in rows[1:]):
            header.append('format')
        data = []
        for r in rows[1:]:
            data.append({h: v.strip().strip('"') for h, v in zip(header, r)})
        result[sec] = data
    if 'temp_buffers' in sections and len(sections['temp_buffers']) >= 2:
        header = [c.strip() for c in sections['temp_buffers'][0]]
        values = [v.strip() for v in sections['temp_buffers'][1]]
        result['temp_buffers'] = {h: int(v) for h, v in zip(header, values)}
    return result

def load_implementations(lib_dir: str, optypes: set) -> Dict[Tuple[str, Tuple[int, ...]], List[Implementation]]:
    library = {}
    for folder in os.listdir(lib_dir):
        folder_path = os.path.join(lib_dir, folder)
        if not os.path.isdir(folder_path):
            continue
        matched_optype, shape_part = None, None
        
        # Если optypes пуст, значит мы хотим загрузить ВСЁ (для пресолвера)
        if not optypes:
            parts = folder.split('_')
            if len(parts) >= 2:
                matched_optype = parts[0]
                shape_part = '_'.join(parts[1:])
        else:
            for op in optypes:
                if folder.startswith(op):
                    matched_optype = op
                    shape_part = folder[len(op):].lstrip('_')
                    break
                    
        if matched_optype is None:
            continue
            
        shape = tuple(int(x) for x in shape_part.split('_')) if shape_part else ()
        key = (matched_optype, shape)
        for fname in os.listdir(folder_path):
            if not fname.endswith('.csv'):
                continue
            file_path = os.path.join(folder_path, fname)
            sections = parse_csv_sections(file_path)

            impl = Implementation(optype=matched_optype, shape=shape)

            for row in sections.get('inputs', []):
                impl.inputs.append({
                    'id': row['id'], 'label': row['label'],
                    'shape': parse_shape(row['shape']),
                    'format': row['format']
                })
            for row in sections.get('parameters', []):
                impl.parameters.append({
                    'id': row['id'], 'label': row['label'],
                    'shape': parse_shape(row['shape'])
                })

            out_rows = sections.get('output', [])
            if out_rows:
                out = out_rows[0]
                impl.output = {
                    'id': out['id'], 'label': out['label'],
                    'shape': parse_shape(out['shape']),
                    'format': out['format']
                }

            for row in sections.get('nodes', []):
                impl.nodes.append(Instruction(
                    id=row['id'], label=row['label'],
                    EU=normalize_eu(row['EU']),
                    latency=int(row['latency'])
                ))

            for row in sections.get('edges', []):
                impl.edges.append((row['src'], row['dst']))

            impl.temp_buffers = sections.get('temp_buffers', {})
            library.setdefault(key, []).append(impl)
    return library

def load_conversion_table(path: str) -> dict:
    conv = {}
    with open(path, 'r', encoding='utf-8') as f:
        for row in csv.DictReader(f, skipinitialspace=True):
            key = (row['in_fmt'].strip(), row['out_fmt'].strip(),
                   tuple(parse_shape(row['shape'])))
            conv[key] = (int(row['latency']), normalize_eu(row['EU'].strip()))
    return conv

def load_formats(path: str) -> dict:
    fmt_map = {}
    with open(path, 'r', encoding='utf-8') as f:
        for row in csv.DictReader(f, skipinitialspace=True):
            fmt_map[row['id'].strip()] = row['storage'].strip()
    return fmt_map

def prepare_data(high_level_csv, lib_dir, formats_csv, conversion_csv):
    # 1. Парсинг OPDAG
    hl = parse_csv_sections(high_level_csv)
    
    nodes_hl = hl.get('nodes', [])
    edges_hl_raw = [(r['src'], r['dst']) for r in hl.get('edges', [])]
    
    operator_nodes = []
    node_by_id = {}
    for nd in nodes_hl:
        info = {
            'id': nd['id'],
            'optype': nd['optype'],
            'shape': parse_shape(nd['shape']),
            'shape_out': parse_shape(nd['shape_out']),
        }
        operator_nodes.append(info)
        node_by_id[nd['id']] = info

    optypes = {nd['optype'] for nd in operator_nodes}
    
    # 2. Загрузка библиотеки и таблиц
    library = load_implementations(lib_dir, optypes)
    conversion_table = load_conversion_table(conversion_csv)
    fmt_to_storage = load_formats(formats_csv)
    
    inputs_hl = {row['id']: {'shape': parse_shape(row['shape']),
                             'format': INPUT_HL_FORMAT}
                 for row in hl.get('inputs', [])}

    # 3. Формирование графа зависимостей
    known_ids = set(node_by_id) | set(inputs_hl)
    incoming_data_edges = {nd['id']: [] for nd in operator_nodes}
    
    for src, dst in edges_hl_raw:
        if dst not in incoming_data_edges:
            continue
        if src.startswith('p'):
            continue
        if src not in known_ids:
            continue  # или можно кинуть ошибку, но для подготовки данных просто пропускаем
        incoming_data_edges[dst].append(src)

    edges = []
    for v, prod_list in incoming_data_edges.items():
        for k, u in enumerate(prod_list):
            edges.append(HLEdge(prod=u, cons=v, k=k))
            
    # ==========================================
    # 4. Предвычисление маппинга форматов (для CP-SAT)
    # ==========================================
    all_formats = set()
    for nd in operator_nodes:
        v = nd['id']
        optype = nd['optype']
        shape = tuple(nd['shape'])
        impls = library.get((optype, shape), [])
        for impl in impls:
            if impl.output:
                all_formats.add(impl.output['format'])
            for inp in impl.inputs:
                all_formats.add(inp['format'])
    for inp_id in inputs_hl:
        all_formats.add(inputs_hl[inp_id]['format'])
        
    for (in_f, out_f, shp) in conversion_table:
        all_formats.add(in_f)
        all_formats.add(out_f)
        
    fmt_to_int = {f: i for i, f in enumerate(sorted(all_formats))}
    int_to_fmt = {i: f for f, i in fmt_to_int.items()}
    
    # Словарь конверсий: (src_int, dst_int) -> latency
    conv_latency_map = {}
    for (in_f, out_f, shp), (lat, eu) in conversion_table.items():
        src_i = fmt_to_int[in_f]
        dst_i = fmt_to_int[out_f]
        if (src_i, dst_i) not in conv_latency_map:
            conv_latency_map[(src_i, dst_i)] = lat
        else:
            conv_latency_map[(src_i, dst_i)] = min(conv_latency_map[(src_i, dst_i)], lat)

    # Возвращаем всё, что нужно для дальнейшей работы
    return {
        'operator_nodes': operator_nodes,
        'node_by_id': node_by_id,
        'edges': edges,
        'inputs_hl': inputs_hl,
        'library': library,
        'conversion_table': conversion_table,
        'fmt_to_storage': fmt_to_storage,
        # ДОБАВЛЕНО:
        'fmt_to_int': fmt_to_int,
        'int_to_fmt': int_to_fmt,
        'conv_latency_map': conv_latency_map
    }

# ==========================================
# ПРЕСОЛВЕР
# ==========================================

def solve_idag(impl: Implementation) -> int:
    """
    Изолированно решает CP-SAT для одной реализации.
    Возвращает оптимальный makespan (длительность выполнения).
    """
    model = cp_model.CpModel()
    horizon = sum(ins.latency for ins in impl.nodes)
    
    instr_vars = {}
    instr_intervals = {}
    for ins in impl.nodes:
        start = model.NewIntVar(0, horizon, f'start_{ins.id}')
        end = model.NewIntVar(0, horizon, f'end_{ins.id}')
        interval = model.NewIntervalVar(start, ins.latency, end, f'interval_{ins.id}')
        instr_vars[ins.id] = (start, end)
        instr_intervals[ins.id] = (interval, ins.EU)

    for src, dst in impl.edges:
        if src in instr_vars and dst in instr_vars:
            model.Add(instr_vars[src][1] <= instr_vars[dst][0])

    eu_intervals = {}
    for ins in impl.nodes:
        eu_intervals.setdefault(ins.EU, []).append(instr_intervals[ins.id][0])
    
    for eu, intervals in eu_intervals.items():
        if intervals:
            model.AddNoOverlap(intervals)

    start_op = model.NewIntVar(0, horizon, 'start_op')
    end_op = model.NewIntVar(0, horizon, 'end_op')
    
    for ins in impl.nodes:
        model.Add(start_op <= instr_vars[ins.id][0])
        model.Add(end_op >= instr_vars[ins.id][1])

    op_duration = model.NewIntVar(0, horizon, 'op_duration')
    model.Add(op_duration == end_op - start_op)

    # Проверка лимитов памяти (грубо)
    for buf_name, req_size in impl.temp_buffers.items():
        if buf_name in MEM_CAPACITIES and req_size > MEM_CAPACITIES[buf_name]:
            return 999999 

    model.Minimize(op_duration)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 10.0
    solver.parameters.log_search_progress = False
    status = solver.Solve(model)

    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return int(solver.Value(op_duration))
    else:
        return 999999

def presolve(lib_dir: str, cache_file: str = "presolve_cache.json") -> Dict[str, Dict[str, int]]:
    if os.path.exists(cache_file):
        print(f"Загрузка кэша пресолвера из {cache_file}...")
        with open(cache_file, 'r', encoding='utf-8') as f:
            return json.load(f)

    print(f"Кэш не найден. Запуск пресолвера для реализаций из {lib_dir}...")
    library = load_implementations(lib_dir, set())
    
    results = {}
    
    for (optype, shape), impls in library.items():
        shape_key = f"{optype}_{'_'.join(map(str, shape))}"
        results[shape_key] = {}
        
        for idx, impl in enumerate(impls):
            print(f"  Решаем {shape_key} (реализация {idx})...", end="", flush=True)
            optimal_time = solve_idag(impl)
            results[shape_key][str(idx)] = optimal_time
            print(f" -> {optimal_time} тактов")

    with open(cache_file, 'w', encoding='utf-8') as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
        
    print(f"Пресолвер завершен. Результаты сохранены в {cache_file}")
    return results

# ==========================================
# ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ
# ==========================================

def topological_sort(all_nodes, edges):
    """
    :param all_nodes: список всех ID узлов (операторы + входы)
    :param edges: список объектов HLEdge (c полями prod, cons)
    :return: список узлов в топологическом порядке
    :raises ValueError: если в графе есть цикл
    """
    # 1. Инициализируем входящие степени (in-degree) для каждого узла
    in_degree = {v: 0 for v in all_nodes}
    
    # 2. Строим списки смежности (потомков) и считаем входящие степени
    adjacency = {v: [] for v in all_nodes}
    for edge in edges:
        u = edge.prod  # от кого
        v = edge.cons  # к кому
        adjacency[u].append(v)
        in_degree[v] += 1

    # 3. Находим все узлы с нулевой входящей степенью (истоки)
    queue = deque([v for v in all_nodes if in_degree[v] == 0])
    
    result = []
    
    # 4. Пока очередь не пуста, извлекаем узел, добавляем в результат
    # и уменьшаем входящую степень его потомков
    while queue:
        u = queue.popleft()
        result.append(u)
        
        for v in adjacency[u]:
            in_degree[v] -= 1
            if in_degree[v] == 0:
                queue.append(v)

    # 5. Проверка на цикл: если обработали не все узлы, значит есть цикл
    if len(result) != len(all_nodes):
        raise ValueError("Граф содержит цикл! Топологическая сортировка невозможна.")

    return result

def get_incompatible_nodes(all_nodes, edges):
    n = len(all_nodes)
    id_to_idx = {v: i for i, v in enumerate(all_nodes)}
    
    reachable = [[False] * n for _ in range(n)]
    for edge in edges:
        u = id_to_idx[edge.prod]
        v = id_to_idx[edge.cons]
        reachable[u][v] = True

    # Флойд-Уоршелл
    for k in range(n):
        for i in range(n):
            if reachable[i][k]:
                row_i = reachable[i]
                row_k = reachable[k]
                for j in range(n):
                    if row_k[j]:
                        row_i[j] = True

    # Собираем недопустимые пары
    incompatible = {node: set() for node in all_nodes}
    for i, u in enumerate(all_nodes):
        for j, v in enumerate(all_nodes):
            if i != j and (reachable[i][j] or reachable[j][i]):
                incompatible[u].add(v)
                
    # Возвращаем также матрицу для дальнейших проверок
    return incompatible, reachable, id_to_idx

def calculate_upper_bound(permutation, data, cache_data, fixed_modes=None, time_limit=2.0):
    """
    Строит верхнюю оценку makespan для заданной перестановки.
    Использует CP-SAT для подбора реализаций (если не зафиксированы) и конверсий.
    
    :param permutation: список ID узлов в топологическом порядке
    :param data: словарь из prepare_data
    :param cache_data: словарь из presolve (optype_shape -> {mode_idx: duration})
    :param fixed_modes: dict {node_id: mode_idx} для фиксации реализаций (опционально)
    :param time_limit: ограничение времени на работу солвера (сек)
    :return: (upper_bound_time, chosen_modes, chosen_conversions)
    """
    operator_nodes = data['operator_nodes']
    node_by_id = data['node_by_id']
    edges = data['edges']
    inputs_hl = data['inputs_hl']
    library = data['library']
    conversion_table = data['conversion_table']
    
    # БЕРЕМ ИЗ DATA (вместо создания здесь)
    fmt_to_int = data['fmt_to_int']
    int_to_fmt = data['int_to_fmt']
    conv_latency_map = data['conv_latency_map']
    
    model = cp_model.CpModel()
    
    # 1. Подготовка данных реализаций
    node_data = {}
    for nd in operator_nodes:
        v = nd['id']
        optype = nd['optype']
        shape = tuple(nd['shape'])
        shape_key = f"{optype}_{'_'.join(map(str, shape))}"
        
        impls = library.get((optype, shape), [])
        node_data[v] = []
        for idx, impl in enumerate(impls):
            duration = cache_data.get(shape_key, {}).get(str(idx), None)
            if duration is None or duration >= 999999:
                duration = sum(ins.latency for ins in impl.nodes)
            
            out_fmt = fmt_to_int[impl.output['format']] if impl.output else -1
            in_fmts = tuple(fmt_to_int[inp['format']] for inp in impl.inputs)
            
            node_data[v].append({
                'idx': idx,
                'duration': duration,
                'in_fmts': in_fmts,
                'out_fmt': out_fmt
            })
            
    for inp_id in inputs_hl:
        node_data[inp_id] = [{
            'idx': -1,
            'duration': 0,
            'in_fmts': (),
            'out_fmt': fmt_to_int[inputs_hl[inp_id]['format']]
        }]

    # 2. Переменные выбора реализации
    x = {}
    for v in permutation:
        n_modes = len(node_data[v])
        x[v] = model.NewIntVar(0, n_modes - 1, f'x_{v}')
        
        # ФИКСАЦИЯ РЕАЛИЗАЦИЙ, ЕСЛИ ПЕРЕДАНЫ
        if fixed_modes is not None and v in fixed_modes:
            model.Add(x[v] == fixed_modes[v])

    # 3. Переменные выходных форматов
    out_fmt_vars = {}
    for v in permutation:
        possible_out_fmts = set(md['out_fmt'] for md in node_data[v] if md['out_fmt'] is not None)
        if len(possible_out_fmts) == 1:
            out_fmt_vars[v] = model.NewConstant(possible_out_fmts.pop())
        else:
            out_fmt_vars[v] = model.NewIntVarFromDomain(
                cp_model.Domain.from_values(sorted(possible_out_fmts)), f'out_fmt_{v}'
            )

    for v in permutation:
        # Для операторов всегда есть выход, для входов - фиксированный формат
        if v in inputs_hl:
            tuples = [(-1, fmt_to_int[inputs_hl[v]['format']])]
        else:
            tuples = [(md['idx'], md['out_fmt']) for md in node_data[v] if md['out_fmt'] is not None]
        
        if len(tuples) > 1 or (len(tuples) == 1 and tuples[0][0] != -1):
            model.AddAllowedAssignments([x[v], out_fmt_vars[v]], tuples)

    # 4. Длительности и конверсии
    total_duration_vars = []
    
    for v in permutation:
        durations = [md['duration'] for md in node_data[v]]
        if len(durations) == 1:
            total_duration_vars.append(model.NewConstant(durations[0]))
        else:
            dur_var = model.NewIntVar(min(durations), max(durations), f'dur_{v}')
            model.AddElement(x[v], durations, dur_var)
            total_duration_vars.append(dur_var)

    conv_vars = {}

    for eid, edge in enumerate(edges):
        u, v, k = edge.prod, edge.cons, edge.k
        if u not in permutation or v not in permutation:
            continue
            
        actual_out_fmt = out_fmt_vars[u]
        
        expected_in_fmts = sorted(set(md['in_fmts'][k] for md in node_data[v] if k < len(md['in_fmts'])))
        if not expected_in_fmts:
            continue
            
        if len(expected_in_fmts) == 1:
            expected_in_fmt = model.NewConstant(expected_in_fmts[0])
        else:
            expected_in_fmt = model.NewIntVarFromDomain(
                cp_model.Domain.from_values(expected_in_fmts), f'in_fmt_{v}_{k}'
            )
            tuples_in = [(md['idx'], md['in_fmts'][k]) for md in node_data[v] if k < len(md['in_fmts'])]
            model.AddAllowedAssignments([x[v], expected_in_fmt], tuples_in)

        # Собираем возможные пары (src_fmt, dst_fmt) и их стоимость
        # ИСПОЛЬЗУЕМ ГОТОВЫЙ СЛОВАРЬ
        possible_pairs = []
        for f_src in int_to_fmt.keys():
            for f_dst in int_to_fmt.keys():
                if f_src == f_dst:
                    cost = 0
                else:
                    cost = conv_latency_map.get((f_src, f_dst), 999999)
                possible_pairs.append((f_src, f_dst, cost))
                
        conv_var = model.NewIntVar(0, 999999, f'conv_{eid}')
        model.AddAllowedAssignments([actual_out_fmt, expected_in_fmt, conv_var], possible_pairs)
        
        total_duration_vars.append(conv_var)
        conv_vars[eid] = (conv_var, actual_out_fmt, expected_in_fmt)

    # 5. Целевая функция
    model.Minimize(sum(total_duration_vars))

    # 6. Решаем
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.log_search_progress = False
    status = solver.Solve(model)

    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        upper_bound = int(solver.ObjectiveValue())
        
        chosen_modes = {}
        for v in permutation:
            if v in inputs_hl: continue
            chosen_modes[v] = solver.Value(x[v])
                
        chosen_conversions = {}
        for eid, (conv_var, src_fmt_var, dst_fmt_var) in conv_vars.items():
            cost = solver.Value(conv_var)
            if cost > 0:
                # Преобразуем обратно в строки
                src_f = int_to_fmt[solver.Value(src_fmt_var)]
                dst_f = int_to_fmt[solver.Value(dst_fmt_var)]
                chosen_conversions[eid] = (src_f, dst_f, cost)
            else:
                chosen_conversions[eid] = None
                
        return upper_bound, chosen_modes, chosen_conversions
    else:
        return float('inf'), {}, {}

# ==========================================
# ПРОВЕРКИ
# ==========================================

def is_swap_valid(u_id, v_id, position, reachable, id_to_idx):
    """
    Проверяет, можно ли поменять местами вершины u_id и v_id.
    
    :param u_id: строковый ID первой вершины (например, 'n5')
    :param v_id: строковый ID второй вершины (например, 'n8')
    :param position: dict {node_id: current_index}
    :param reachable: матрица достижимости (list of lists of bool)
    :param id_to_idx: dict {node_id: matrix_index}
    """
    # 1. Получаем текущие позиции
    i = position[u_id]
    j = position[v_id]
    
    # Если они на одной позиции (не должно быть, но на всякий случай)
    if i == j:
        return False
        
    # Для удобства пусть u всегда левее v (i < j)
    if i > j:
        u_id, v_id = v_id, u_id
        i, j = j, i
        
    u_idx = id_to_idx[u_id]
    v_idx = id_to_idx[v_id]
    
    # 2. Проверяем, что они не связаны напрямую (транзитивно)
    if reachable[u_idx][v_idx] or reachable[v_idx][u_idx]:
        return False
        
    # 3. u двигается вправо (с позиции i на j).
    # u не может перепрыгнуть своих потомков.
    for w_id, w_idx in id_to_idx.items():
        if w_id == u_id or w_id == v_id:
            continue
        # Если w - потомок u
        if reachable[u_idx][w_idx]:
            w_pos = position[w_id]
            # Если потомок оказался в интервале (i, j], то u прыгнет через него
            if i < w_pos <= j:
                return False
                
    # 4. v двигается влево (с позиции j на i).
    # v не может перепрыгнуть своих предков.
    for w_id, w_idx in id_to_idx.items():
        if w_id == u_id or w_id == v_id:
            continue
        # Если w - предок v
        if reachable[w_idx][v_idx]:
            w_pos = position[w_id]
            # Если предок оказался в интервале [i, j), то v прыгнет через него
            if i <= w_pos < j:
                return False
                
    return True

def is_move_valid(u_id, v_id, permutation, position, reachable, id_to_idx):
    """
    Проверяет, можно ли переместить вершину u_id на позицию вершины v_id.
    """
    i = position[u_id]
    j = position[v_id]
    
    if i == j:
        return False
        
    u_idx = id_to_idx[u_id]
    v_idx = id_to_idx[v_id]
    
    # 1. Проверяем, что u и v не связаны напрямую
    if reachable[u_idx][v_idx] or reachable[v_idx][u_idx]:
        return False

    # 2. Определяем направление движения и интервал, через который "прыгает" u
    if i < j:
        # u двигается ВПРАВО (встает после v)
        for k in range(i + 1, j + 1):
            w_id = permutation[k]
            w_idx = id_to_idx[w_id]
            # Если u является предком w, u не может встать после w
            if reachable[u_idx][w_idx]:
                return False
                
        # v двигается ВЛЕВО (на одну позицию, так как u вырезается)
        for k in range(i, j):
            w_id = permutation[k]
            w_idx = id_to_idx[w_id]
            # Если w является предком v, v не может встать до w
            if reachable[w_idx][v_idx]:
                return False
                
    else:
        # u двигается ВЛЕВО (встает перед v)
        for k in range(j, i):
            w_id = permutation[k]
            w_idx = id_to_idx[w_id]
            # Если w является предком u, u не может встать до w
            if reachable[w_idx][u_idx]:
                return False
                
        # v двигается ВПРАВО (на одну позицию)
        for k in range(j + 1, i + 1):
            w_id = permutation[k]
            w_idx = id_to_idx[w_id]
            # Если v является предком w, v не может встать после w
            if reachable[v_idx][w_idx]:
                return False
                
    return True

def is_change_valid(u_id, new_mode_idx, data, cache_data, current_modes, current_conversions, current_upper_bound):
    """
    Проверяет, можно ли изменить реализацию оператора u_id.
    Если да — возвращает новую верхнюю оценку и обновленные конверсии.
    """
    node_by_id = data['node_by_id']
    edges = data['edges']
    library = data['library']
    conversion_table = data['conversion_table']
    
    # 1. Получаем данные новой реализации
    nd = node_by_id[u_id]
    optype = nd['optype']
    shape = tuple(nd['shape'])
    shape_key = f"{optype}_{'_'.join(map(str, shape))}"
    
    impls = library.get((optype, shape), [])
    if new_mode_idx >= len(impls):
        return False, current_upper_bound, current_conversions, 0
        
    new_impl = impls[new_mode_idx]
    
    # Новая длительность (из пресолвера)
    new_duration = cache_data.get(shape_key, {}).get(str(new_mode_idx), None)
    if new_duration is None or new_duration >= 999999:
        new_duration = sum(ins.latency for ins in new_impl.nodes)
        
    new_out_fmt = new_impl.output['format'] if new_impl.output else None
    new_in_fmts = tuple(inp['format'] for inp in new_impl.inputs)
    
    # Старая длительность
    old_mode_idx = current_modes[u_id]
    old_impl = impls[old_mode_idx]
    old_duration = cache_data.get(shape_key, {}).get(str(old_mode_idx), None)
    if old_duration is None or old_duration >= 999999:
        old_duration = sum(ins.latency for ins in old_impl.nodes)

    # 2. Ищем входящие и исходящие рёбра
    incoming_edges = [eid for eid, e in enumerate(edges) if e.cons == u_id]
    outgoing_edges = [eid for eid, e in enumerate(edges) if e.prod == u_id]
    
    # 3. Проверяем входящие рёбра (форматы на входе)
    new_conv_in = {}
    conv_cost_delta = 0
    
    for eid in incoming_edges:
        edge = edges[eid]
        prod_id = edge.prod
        k = edge.k
        
        if prod_id in data['inputs_hl']:
            src_fmt = data['inputs_hl'][prod_id]['format']
        else:
            prod_mode_idx = current_modes[prod_id]
            prod_impl = library.get((node_by_id[prod_id]['optype'], tuple(node_by_id[prod_id]['shape'])))[prod_mode_idx]
            src_fmt = prod_impl.output['format']
            
        if k >= len(new_in_fmts):
            return False, current_upper_bound, current_conversions, 0
        dst_fmt = new_in_fmts[k]
        
        if src_fmt == dst_fmt:
            new_conv_in[eid] = None
        else:
            found = False
            for (in_f, out_f, shp), (lat, eu) in conversion_table.items():
                if in_f == src_fmt and out_f == dst_fmt:
                    new_conv_in[eid] = (src_fmt, dst_fmt, lat)
                    old_conv = current_conversions.get(eid)
                    old_cost = old_conv[2] if old_conv else 0
                    conv_cost_delta += (lat - old_cost)
                    found = True
                    break
            if not found:
                return False, current_upper_bound, current_conversions, 0

    # 4. Проверяем исходящие рёбра (форматы на выходе)
    new_conv_out = {}
    
    for eid in outgoing_edges:
        edge = edges[eid]
        cons_id = edge.cons
        k = edge.k
        
        cons_mode_idx = current_modes[cons_id]
        cons_impl = library.get((node_by_id[cons_id]['optype'], tuple(node_by_id[cons_id]['shape'])))[cons_mode_idx]
        dst_fmt = cons_impl.inputs[k]['format']
        
        src_fmt = new_out_fmt
        
        if src_fmt == dst_fmt:
            new_conv_out[eid] = None
        else:
            found = False
            for (in_f, out_f, shp), (lat, eu) in conversion_table.items():
                if in_f == src_fmt and out_f == dst_fmt:
                    new_conv_out[eid] = (src_fmt, dst_fmt, lat)
                    old_conv = current_conversions.get(eid)
                    old_cost = old_conv[2] if old_conv else 0
                    conv_cost_delta += (lat - old_cost)
                    found = True
                    break
            if not found:
                return False, current_upper_bound, current_conversions, 0

    # 5. Если всё совместимо — обновляем решение
    new_upper_bound = current_upper_bound + (new_duration - old_duration) + conv_cost_delta
    delta_time = new_upper_bound - current_upper_bound
    
    # Обновляем словарь конверсий (меняем только затронутые рёбра)
    new_conversions = current_conversions.copy()
    new_conversions.update(new_conv_in)
    new_conversions.update(new_conv_out)
    
    return True, new_upper_bound, new_conversions, delta_time

# ==========================================
# ГЕНЕРАЦИЯ ОКРЕСТНОСТЕЙ
# ==========================================

def make_change_neighbourhood(solution, data, cache_data, tabu, rng=None, max_attempts_mult=10):
    """
    Генерирует K соседей текущего решения, изменяя реализацию (mode) одного оператора.
    """
    if rng is None:
        rng = random.Random()

    neighbors = []
    seen = set()
    
    # 1. Находим всех кандидатов на изменение
    candidates = []
    for v_id in solution.permutation:
        if v_id in data['inputs_hl']:
            continue
            
        node_info = data['node_by_id'][v_id]
        optype = node_info['optype']
        shape = tuple(node_info['shape'])
        
        impls = data['library'].get((optype, shape), [])
        n_modes = len(impls)
        
        if n_modes > 1:
            candidates.append((v_id, n_modes))
            
    if not candidates:
        return neighbors

    # 2. Генерируем соседей
    attempts = 0
    max_attempts = CHANGE_NEIGHBOURHOOD_SIZE * max_attempts_mult
    
    while len(neighbors) < CHANGE_NEIGHBOURHOOD_SIZE and attempts < max_attempts:
        attempts += 1
        
        u_id, n_modes = rng.choice(candidates)
        old_mode = solution.modes[u_id]
        
        new_mode = rng.randint(0, n_modes - 1)
        if new_mode == old_mode:
            continue
            
        key = (u_id, new_mode)
        if key in seen:
            continue
        seen.add(key)

        # проверка запретов
        if ('change', u_id, new_mode) in tabu:
            continue
        
        # 3. Проверяем валидность изменения
        is_valid, new_val, new_convs, delta = is_change_valid(
            u_id=u_id, 
            new_mode_idx=new_mode, 
            data=data, 
            cache_data=cache_data, 
            current_modes=solution.modes, 
            current_conversions=solution.conversions, 
            current_upper_bound=solution.value
        )
        
        # 4. Если валидно — создаем нового соседа
        if is_valid:
            new_modes = solution.modes.copy()
            new_modes[u_id] = new_mode
            
            neighbor = Solution(
                permutation=solution.permutation, 
                position=solution.position,
                modes=new_modes,
                conversions=new_convs,
                value=new_val,
                different=('change', u_id, new_mode)
            )
            neighbors.append(neighbor)
            
    return neighbors

def make_swap_neighbourhood(solution, data, cache_data, reachable, id_to_idx, tabu = {}, window_size=5, rng=None, max_attempts_mult=10):
    """
    Генерирует SWAP_NEIGHBOURHOOD_SIZE соседей текущего решения, 
    меняя местами две вершины в перестановке.
    """
    if rng is None:
        rng = random.Random()

    neighbors = []
    seen = set()
    
    n = len(solution.permutation)
    if n < 2:
        return neighbors

    attempts = 0
    max_attempts = SWAP_NEIGHBOURHOOD_SIZE * max_attempts_mult
    
    while len(neighbors) < SWAP_NEIGHBOURHOOD_SIZE and attempts < max_attempts:
        attempts += 1
        
        # 1. Выбираем случайный индекс i
        i = rng.randint(0, n - 1)
        u_id = solution.permutation[i]
        
        # 2. Определяем окно с использованием window_size
        low = max(0, i - window_size)
        high = min(n - 1, i + window_size)
        
        # 3. Выбираем случайный индекс j в окне (j != i)
        valid_js = [j for j in range(low, high + 1) if j != i]
        if not valid_js:
            continue
            
        j = rng.choice(valid_js)
        v_id = solution.permutation[j]

        # проверка запретов
        if ('swap', u_id, v_id) in tabu or ('swap', v_id, u_id) in tabu:
            continue
        
        # Проверка на дубликаты
        key = tuple(sorted((u_id, v_id)))
        if key in seen: 
            continue
        seen.add(key)
        
        # 4. Проверяем топологическую допустимость
        if not is_swap_valid(u_id, v_id, solution.position, reachable, id_to_idx):
            continue
            
        # 5. Создаем новую перестановку
        new_perm = solution.permutation.copy()
        new_perm[i], new_perm[j] = new_perm[j], new_perm[i]
        
        # Обновляем позиции
        new_position = solution.position.copy()
        new_position[u_id] = j
        new_position[v_id] = i
        
        # 6. Оцениваем новую перестановку с фиксированными реализациями
        new_val, new_modes, new_convs = calculate_upper_bound(
            permutation=new_perm,
            data=data,
            cache_data=cache_data,
            fixed_modes=solution.modes, 
            time_limit=0.05
        )
        
        if new_val == float('inf'):
            continue
            
        # 7. Добавляем соседа
        neighbor = Solution(
            permutation=new_perm,
            position=new_position,
            modes=new_modes,
            conversions=new_convs,
            value=new_val,
            different=('swap', u_id, v_id)
        )
        neighbors.append(neighbor)
        
    return neighbors

def make_move_neighbourhood(solution, data, cache_data, reachable, id_to_idx, tabu = {}, window_size=5, rng=None, max_attempts_mult=10):
    """
    Генерирует MOVE_NEIGHBOURHOOD_SIZE соседей текущего решения, 
    перемещая одну вершину в перестановке на место другой.
    """
    if rng is None:
        rng = random.Random()

    neighbors = []
    seen = set()
    
    n = len(solution.permutation)
    if n < 2:
        return neighbors

    attempts = 0
    max_attempts = MOVE_NEIGHBOURHOOD_SIZE * max_attempts_mult
    
    while len(neighbors) < MOVE_NEIGHBOURHOOD_SIZE and attempts < max_attempts:
        attempts += 1
        
        # 1. Выбираем случайный индекс i (откуда перемещаем)
        i = rng.randint(0, n - 1)
        u_id = solution.permutation[i]
        
        # 2. Определяем окно с использованием window_size
        low = max(0, i - window_size)
        high = min(n - 1, i + window_size)
        
        # 3. Выбираем случайный индекс j в окне (j != i)
        valid_js = [j for j in range(low, high + 1) if j != i]
        if not valid_js:
            continue
            
        j = rng.choice(valid_js)
        v_id = solution.permutation[j]
        
        # Проверка на дубликаты
        key = (u_id, j)
        if key in seen: 
            continue
        seen.add(key)

        # проверка запретов
        if ('move', j, i) in tabu:
            continue
        
        # 4. Проверяем топологическую допустимость перемещения
        if not is_move_valid(u_id, v_id, solution.permutation, solution.position, reachable, id_to_idx):
            continue
            
        # 5. Создаем новую перестановку (move)
        new_perm = solution.permutation.copy()
        val = new_perm.pop(i)
        new_perm.insert(j, val)
        
        # 6. Обновляем позиции для всех затронутых элементов
        new_position = solution.position.copy()
        start_idx = min(i, j)
        end_idx = max(i, j)
        for idx in range(start_idx, end_idx + 1):
            new_position[new_perm[idx]] = idx
            
        # 7. Оцениваем новую перестановку с фиксированными реализациями
        new_val, new_modes, new_convs = calculate_upper_bound(
            permutation=new_perm,
            data=data,
            cache_data=cache_data,
            fixed_modes=solution.modes, 
            time_limit=0.05
        )
        
        if new_val == float('inf'):
            continue
            
        # 8. Добавляем соседа
        neighbor = Solution(
            permutation=new_perm,
            position=new_position,
            modes=new_modes,
            conversions=new_convs,
            value=new_val,
            different=('move', u_id, v_id)
        )
        neighbors.append(neighbor)
        
    return neighbors

# ==========================================
# ЖАДНЫЙ ДЕКОДЕР
# ==========================================

def insert_interval(slots, release, duration):
    """
    Ищет первое свободное окно на устройстве (жадно).
    slots: список занятых интервалов [(start, end), ...] (отсортирован)
    release: время, раньше которого нельзя начать
    duration: длительность инструкции
    Возвращает (start, end) и добавляет в slots.
    """
    start = release
    # Находим индекс, с которого начинать поиск
    index = max(0, bisect_left(slots, (release, -1)) - 1)
    
    while index < len(slots):
        occupied_start, occupied_end = slots[index]
        if start + duration <= occupied_start:
            break
        start = max(start, occupied_end)
        index += 1
        
    span = (start, start + duration)
    insort(slots, span)
    return span


def greedy_decode(solution, data, cache_data):
    """
    Строит точное расписание для заданного решения (перестановка + реализации).
    Возвращает makespan (время завершения последнего оператора) и само расписание.
    
    :param solution: объект Solution (permutation, modes, conversions)
    :param data: словарь из prepare_data
    :param cache_data: словарь из presolve
    :return: (makespan, schedule_dict)
    """
    permutation = solution.permutation
    modes = solution.modes
    conversions = solution.conversions
    
    edges = data['edges']
    inputs_hl = data['inputs_hl']
    library = data['library']
    node_by_id = data['node_by_id']
    conversion_table = data['conversion_table']
    
    # 1. Инициализация календарей для EU
    calendars = {eu: [] for eu in EU_LIST}
    
    # Время завершения каждого оператора (и входов)
    op_finish = {v: 0 for v in inputs_hl}
    
    # Время завершения каждой инструкции (для внутренних зависимостей)
    # instr_finish[(node_id, instr_id)] = time
    instr_finish = {}
    
    # Предварительно строим словарь для быстрого поиска EU конверсии
    conv_eu_map = {}
    for (in_f, out_f, shp), (lat, eu) in conversion_table.items():
        conv_eu_map[(in_f, out_f)] = eu

    # 2. Проходим по перестановке
    for v in permutation:
        if v in inputs_hl:
            continue
            
        # Получаем реализацию
        node_info = node_by_id[v]
        optype = node_info['optype']
        shape = tuple(node_info['shape'])
        
        impls = library.get((optype, shape), [])
        mode_idx = modes[v]
        impl = impls[mode_idx]
        
        # 3. Ожидание входов и конверсий
        incoming_edges = [eid for eid, e in enumerate(edges) if e.cons == v]
        incoming_edges.sort(key=lambda eid: edges[eid].k) # сортировка по k
        
        # Для каждой инструкции находим время, когда она может начаться
        # (зависит от того, какие входы она читает)
        # Нам нужно знать, какая инструкция читает какой вход.
        # Для этого построим маппинг: input_id -> [instr_ids]
        input_to_instr = defaultdict(list)
        instr_ids = {ins.id for ins in impl.nodes}
        inp_ids = {inp['id'] for inp in impl.inputs}
        for src, dst in impl.edges:
            if src in inp_ids and dst in instr_ids:
                input_to_instr[src].append(dst)
                
        # Время готовности данных для каждого входа оператора
        input_ready = {}
        for eid in incoming_edges:
            edge = edges[eid]
            prod_id = edge.prod
            
            # Когда данные готовы у продюсера?
            if prod_id in inputs_hl:
                prod_finish = 0
            else:
                prod_finish = op_finish[prod_id]
                
            # Проверяем конверсию
            conv = conversions.get(eid)
            if conv is not None:
                src_fmt, dst_fmt, lat = conv
                eu = conv_eu_map.get((src_fmt, dst_fmt), 'MTE2')
                start, end = insert_interval(calendars[eu], prod_finish, lat)
                data_ready = end
            else:
                data_ready = prod_finish
                
            input_ready[eid] = data_ready
            
        # 4. Расстановка инструкций внутри IDAG
        # Нам нужно обработать инструкции в топологическом порядке
        # (уже отсортированы в impl.nodes)
        
        for ins in impl.nodes:
            # 4.1. Ждем внутренние зависимости
            internal_release = 0
            for src, dst in impl.edges:
                if dst == ins.id and (v, src) in instr_finish:
                    internal_release = max(internal_release, instr_finish[(v, src)])
                    
            # 4.2. Ждем данные на входах, которые читает эта инструкция
            ext_release = 0
            for k, inp in enumerate(impl.inputs):
                if ins.id in input_to_instr.get(inp['id'], []):
                    if k < len(incoming_edges):
                        eid = incoming_edges[k]
                        ext_release = max(ext_release, input_ready[eid])
                            
            # 4.3. Ставим на EU
            release = max(internal_release, ext_release)
            start, end = insert_interval(calendars[ins.EU], release, ins.latency)
            instr_finish[(v, ins.id)] = end
            
        # 5. Фиксируем время завершения оператора
        op_finish[v] = max(instr_finish[(v, ins.id)] for ins in impl.nodes)
        
    # 6. Makespan — максимальное время завершения среди всех операторов
    makespan = max(op_finish.values()) if op_finish else 0
    return makespan, op_finish

# ==========================================
# ОСНОВНОЙ ЦИКЛ
# ==========================================

def solve(cache_data, data, time_limit=5, max_attempts_mult = 25):
    # распаковка данных
    operator_nodes = data['operator_nodes']
    node_by_id = data['node_by_id']
    edges = data['edges']
    inputs_hl = data['inputs_hl']
    library = data['library']
    conversion_table = data['conversion_table']
    fmt_to_storage = data['fmt_to_storage']
    start_nodes = list(data['inputs_hl'].keys())
    nodes = start_nodes + list(node_by_id.keys())

    # построение начального жадного решения
    adjacency_list_next = {}
    adjacency_list_previous = {}

    # Инициализируем для ВСЕХ узлов (включая входы)
    for node_id in nodes:
        adjacency_list_next[node_id] = set()
        adjacency_list_previous[node_id] = set()

    for edge in edges:
        adjacency_list_next[edge.prod].add(edge.cons)
        adjacency_list_previous[edge.cons].add(edge.prod)

    permutation = topological_sort(nodes, edges)
    position = {node_id: idx for idx, node_id in enumerate(permutation)} # нужно поддерживать при изменении перестановки элементарными операциями
    incompatible_nodes, reachable, id_to_idx = get_incompatible_nodes(nodes, edges)

    value, modes, conversions = calculate_upper_bound(permutation, data, cache_data)

    solution = Solution(
        permutation=permutation,
        position=position,
        modes=modes,
        conversions=conversions,
        value=value,
        makespan=None
    )
    
    # Считаем реальный makespan для начального решения
    real_makespan, _ = greedy_decode(solution, data, cache_data)
    solution.makespan = real_makespan

    best_solution = copy.deepcopy(solution)
    best_value = best_solution.makespan

    # траекторный метод
    start_time = time.perf_counter()
    iter = 0
    neighbourhood = []
    track = [best_value]

    tabu = {}

    while time.perf_counter() < start_time + time_limit :
        # генерация окрестности размера NEIGHBOURHOOD_SIZE
        change_heighbourhood = make_change_neighbourhood(
            solution, data, cache_data, tabu=tabu, max_attempts_mult=max_attempts_mult
        )
        if len(change_heighbourhood) == 0:
            print(f"on iteration {iter} change_heighbourhood is empty")

        swap_neighbourhood = make_swap_neighbourhood(
            solution, data, cache_data, reachable, id_to_idx, tabu=tabu, max_attempts_mult=max_attempts_mult, window_size=15
        )
        if len(swap_neighbourhood) == 0:
            print(f"on iteration {iter} swap_heighbourhood is empty")

        move_neighbourhood = make_move_neighbourhood(
            solution, data, cache_data, reachable, id_to_idx, tabu=tabu, max_attempts_mult=max_attempts_mult, window_size=15
        )
        if len(move_neighbourhood) == 0:
            print(f"on iteration {iter} move_neighbourhood is empty")
        
        neighbourhood = change_heighbourhood + swap_neighbourhood + move_neighbourhood
        if not neighbourhood:
            print(f"on iteration {iter} neighbourhood is empty")
            break
            
        neighbourhood.sort(key = lambda sol: sol.value)

        top = neighbourhood[:TOP_SIZE]
        if not top:
            print(f"on iteration {iter} top is empty")
            break

        best_neighbour = None
        best_makespan = float('inf')

        for nei in top:
            makespan, _ = greedy_decode(nei, data, cache_data)

            if makespan < best_makespan:
                best_makespan = makespan
                best_neighbour = nei

        if best_neighbour is None:
            print(f"on iteration {iter} best_neighbour is None")
            break
            
        best_neighbour.makespan = best_makespan

        # Обновляем лучшее решение
        if best_makespan < best_value:
            best_value = best_makespan
            best_solution = copy.deepcopy(best_neighbour)

        # Переходим к лучшему соседу
        solution = best_neighbour
        tabu = {k: v for k, v in tabu.items() if v > iter}

        tabu[solution.different] = iter + TABU_DURATION
        
        track.append(best_neighbour.makespan)
        iter += 1
        print(f"Iter {iter}, best makespan: {best_value}, upper bound: {solution.value}, current: {best_neighbour.makespan}")
        #print(best_neighbour.different)

    print("Best value (greedy decode):", best_value)
    return (track, iter + 1)

if __name__ == '__main__':
    lib_dir='Operators Lib'
    cache_file='presolve_cache.json'
    high_level_csv='high-level-gen.csv'
    formats_csv='formats.csv'
    conversion_csv='conversion.csv'
    
    gen_dir = sys.argv[1] if len(sys.argv) > 1 else ''
    
    if gen_dir != '':
        lib_dir = os.path.join(gen_dir, lib_dir)
        cache_file = os.path.join(gen_dir, cache_file)
        high_level_csv = os.path.join(gen_dir, high_level_csv)
        formats_csv = os.path.join(gen_dir, formats_csv)
        conversion_csv = os.path.join(gen_dir, conversion_csv)
    
    cache_data = presolve(
        lib_dir=lib_dir,
        cache_file=cache_file,
    )
    
    data = prepare_data(
        high_level_csv=high_level_csv,
        lib_dir=lib_dir,
        formats_csv=formats_csv,
        conversion_csv=conversion_csv
    )
    track, iter = solve(cache_data, data, time_limit=300)

    x = np.linspace(1, iter, iter)
    plt.plot(x, track)
    plt.grid(True)
    plt.title("default_solution_trajectoty_plot" if gen_dir == '' else gen_dir + "_trajectory_plot")

    if gen_dir != '':
        out_path = os.path.join(gen_dir, "TS_trajectory.png")
    else:
        out_path = "TS_trajectory.png"
    plt.savefig(out_path, dpi=150, bbox_inches='tight')
    print(f"Plot saved in {out_path}")

    
    plt.show()
