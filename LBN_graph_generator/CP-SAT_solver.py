import os
import csv
import sys
import time
from dataclasses import dataclass, field
from typing import Dict, List, Tuple
from ortools.sat.python import cp_model

import matplotlib.pyplot as plt
import matplotlib.patches as mpatches

def render_mermaid(operator_nodes, inputs_hl, edges, impl_list, x,
                   y, conversion_table, solver, filename='graph.mmd'):
    """
    Строит mermaid-flowchart OPDAG с пометками:
      - у оператора: выбранный режим (индекс реализации)
      - на ребре: формат передачи (исходный или результат конверсии)
    """

    # --- метки вершин ---
    node_label = {}
    for nd in operator_nodes:
        v = nd['id']
        chosen_i = next(i for i, _ in enumerate(impl_list[v])
                        if solver.Value(x[(v, i)]))
        node_label[v] = f"{v} {nd['optype']}<br/>режим {chosen_i}"
    for inp_id, inp in inputs_hl.items():
        node_label[inp_id] = f"{inp_id}<br/>f{inp['format']}"

    # --- метки рёбер ---
    edge_label = {}
    for eid, e in enumerate(edges):
        u, v = e.prod, e.cons
        # какой формат в итоге попадает в потребителя
        # ищем активную конверсию
        chosen_c = None
        for c in conversion_table:
            key = (eid, c)
            if key in y and solver.Value(y[key]):
                chosen_c = c
                break

        if chosen_c is not None:
            f_in, f_out = chosen_c[0], chosen_c[1]
            _, eu = conversion_table[chosen_c]
            edge_label[(u, v)] = f'"{f_in}->{f_out} ({eu})"'
        else:
            # конверсии нет: формат = формат выхода продюсера
            if u in inputs_hl:
                fmt = inputs_hl[u]['format']
            else:
                # выбранная реализация продюсера
                prod_impls = impl_list[u]
                r_u = next(r for r in range(len(prod_impls))
                           if solver.Value(x[(u, r)]))
                fmt = prod_impls[r_u].output['format']
            edge_label[(u, v)] = fmt

    # --- сборка mermaid ---
    lines = ["flowchart"]

    # чтобы mermaid не путался с именами — используем префиксы
    def nid(v):
        return f"N_{v}"

    # сначала все узлы
    for v, label in node_label.items():
        lines.append(f'    {nid(v)}["{label}"]')

    # стили: входы — круглые скобки, операторы — прямоугольники
    for inp_id in inputs_hl:
        lines[-len(inputs_hl) + list(inputs_hl).index(inp_id)]  # ничего, просто оставим

    # рёбра
    for (u, v), lbl in edge_label.items():
        lines.append(f'    {nid(u)} -->|{lbl}| {nid(v)}')

    # стили по типам вершин
    lines.append("")
    lines.append("    classDef inp fill:#cfe8ff,stroke:#1f77b4,color:#000;")
    lines.append("    classDef op  fill:#ffe6cc,stroke:#ff7f0e,color:#000;")
    for inp_id in inputs_hl:
        lines.append(f"    class {nid(inp_id)} inp;")
    for nd in operator_nodes:
        lines.append(f"    class {nid(nd['id'])} op;")

    text = "\n".join(lines)

    md = (
        "# OPDAG fission result\n\n"
        "```mermaid\n"
        f"{text}\n"
        "```\n"
    )

    with open(filename, 'w', encoding='utf-8') as f:
        f.write(md)

    print(f"Mermaid-граф записан в {filename}")
    return md


N = 16
HORIZON = 1000000

MEM_CAPACITIES = {
    'UB': 256 * 1024,
    'L0A': 64 * 1024,
    'L0B': 64 * 1024,
    'L0C': 256 * 1024,
    'L1': 1024 * 1024,
}
ELEMENT_SIZE = 4
EU_LIST = ['CUBE', 'VECTOR', 'MTE1', 'MTE2', 'MTE3']
INPUT_HL_FORMAT = 'f5'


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


def normalize_eu(eu: str) -> str:
    eu = eu.strip()
    return 'VECTOR' if eu == 'VEC' else eu


def parse_shape(shape_str: str) -> List[int]:
    s = shape_str.strip().strip('[]')
    if not s:
        return []
    return [int(eval(tok.replace('N', str(N)),
                     {"__builtins__": {}}, {})) for tok in s.split()]


def prod_of_shape(shape) -> int:
    r = 1
    for s in shape:
        r *= s
    return r


def storage_of_format(fmt: str, fmt_to_storage: Dict[str, str]) -> str:
    if fmt not in fmt_to_storage:
        raise ValueError(
            f"Формат '{fmt}' отсутствует в formats.csv. "
            f"Все форматы, встречающиеся в IDAG и OPDAG, должны быть описаны."
        )
    return fmt_to_storage[fmt]


def check_mem_type(mem_type: str):
    if mem_type not in MEM_CAPACITIES:
        raise ValueError(
            f"Тип памяти '{mem_type}' из temp_buffers не описан в MEM_CAPACITIES. "
            f"Известные: {sorted(MEM_CAPACITIES)}"
        )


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
        for op in optypes:
            if folder.startswith(op):
                matched_optype = op
                shape_part = folder[len(op):].lstrip('_')
                break
        if matched_optype is None:
            csvs = [f for f in os.listdir(folder_path) if f.endswith('.csv')]
            if csvs:
                raise ValueError(
                    f"Папка '{folder}' содержит CSV, но не соответствует ни одному "
                    f"optype из OPDAG: {sorted(optypes)}. Проверьте имя папки."
                )
            continue
        shape = tuple(int(x) for x in shape_part.split('_')) if shape_part else ()
        key = (matched_optype, shape)
        for fname in os.listdir(folder_path):
            if not fname.endswith('.csv'):
                continue
            file_path = os.path.join(folder_path, fname)
            sections = parse_csv_sections(file_path)

            required = {'inputs', 'output', 'nodes', 'edges'}
            missing = required - sections.keys()
            if missing:
                raise ValueError(f"{file_path}: отсутствуют секции {sorted(missing)}")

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
            if not out_rows:
                raise ValueError(f"{file_path}: секция 'output' пуста")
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
            if not impl.nodes:
                raise ValueError(f"{file_path}: секция 'nodes' пуста")

            node_ids = [i.id for i in impl.nodes]
            if len(node_ids) != len(set(node_ids)):
                dups = sorted({x for x in node_ids if node_ids.count(x) > 1})
                raise ValueError(f"{file_path}: дублирующиеся id инструкций: {dups}")

            for row in sections.get('edges', []):
                impl.edges.append((row['src'], row['dst']))

            impl.temp_buffers = sections.get('temp_buffers', {})
            library.setdefault(key, []).append(impl)
    return library


def load_conversion_table(path: str):
    conv = {}
    with open(path, 'r', encoding='utf-8') as f:
        for row in csv.DictReader(f, skipinitialspace=True):
            key = (row['in_fmt'].strip(), row['out_fmt'].strip(),
                   tuple(parse_shape(row['shape'])))
            conv[key] = (int(row['latency']), normalize_eu(row['EU'].strip()))
    return conv


def load_formats(path: str):
    fmt_map = {}
    with open(path, 'r', encoding='utf-8') as f:
        for row in csv.DictReader(f, skipinitialspace=True):
            fmt_map[row['id'].strip()] = row['storage'].strip()
    return fmt_map


def solve(high_level_csv: str, lib_dir: str,
          formats_csv: str, conversion_csv: str, time_limit):

    t_start = time.time()  # <--- СТАРТ ОБЩЕГО ВРЕМЕНИ

    hl = parse_csv_sections(high_level_csv)

    required_hl = {'inputs', 'nodes', 'edges'}
    missing_hl = required_hl - hl.keys()
    if missing_hl:
        raise ValueError(f"{high_level_csv}: отсутствуют секции {sorted(missing_hl)}")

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
    library = load_implementations(lib_dir, optypes)
    conversion_table = load_conversion_table(conversion_csv)
    fmt_to_storage = load_formats(formats_csv)

    if INPUT_HL_FORMAT not in fmt_to_storage:
        raise ValueError(
            f"Формат входов OPDAG '{INPUT_HL_FORMAT}' отсутствует в formats.csv"
        )

    inputs_hl = {row['id']: {'shape': parse_shape(row['shape']),
                             'format': INPUT_HL_FORMAT}
                 for row in hl.get('inputs', [])}

    known_ids = set(node_by_id) | set(inputs_hl)
    incoming_data_edges: Dict[str, List[str]] = {nd['id']: [] for nd in operator_nodes}
    for src, dst in edges_hl_raw:
        if dst not in incoming_data_edges:
            continue
        if src.startswith('p'):
            continue
        if src not in known_ids:
            raise ValueError(
                f"Ребро {src}->{dst}: продюсер '{src}' не найден "
                f"ни среди operator_nodes, ни среди inputs."
            )
        incoming_data_edges[dst].append(src)

    for nd in operator_nodes:
        v = nd['id']
        n_edges = len(incoming_data_edges[v])
        for r, impl in enumerate(library[(nd['optype'], tuple(nd['shape']))]):
            if len(impl.inputs) != n_edges:
                raise ValueError(
                    f"Несоответствие входов у {v} (optype={nd['optype']}): "
                    f"в OPDAG {n_edges} data-рёбер, "
                    f"в IDAG #{r} {len(impl.inputs)} входов."
                )

    edges: List[HLEdge] = []
    for v, prod_list in incoming_data_edges.items():
        for k, u in enumerate(prod_list):
            edges.append(HLEdge(prod=u, cons=v, k=k))

    model = cp_model.CpModel()
    H = HORIZON

    x: Dict[Tuple[str, int], cp_model.IntVar] = {}
    impl_list: Dict[str, List[Implementation]] = {}
    for nd in operator_nodes:
        v = nd['id']
        impls = library[(nd['optype'], tuple(nd['shape']))]
        impl_list[v] = impls
        for r in range(len(impls)):
            x[(v, r)] = model.NewBoolVar(f'x_{v}_{r}')

    C_set = list(conversion_table.keys())
    y: Dict[Tuple[int, Tuple], cp_model.IntVar] = {}
    z: Dict[int, cp_model.IntVar] = {}
    for eid, e in enumerate(edges):
        z[eid] = model.NewBoolVar(f'z_{eid}')
        prod_shape = tuple(node_by_id[e.prod]['shape_out']) if e.prod in node_by_id \
            else tuple(inputs_hl[e.prod]['shape'])
        for c in C_set:
            if c[2] == prod_shape:
                y[(eid, c)] = model.NewBoolVar(f'y_{eid}_{c[0]}_{c[1]}')

    all_vertices = [nd['id'] for nd in operator_nodes] + list(inputs_hl.keys())
    s_v: Dict[str, cp_model.IntVar] = {}
    f_v: Dict[str, cp_model.IntVar] = {}
    s_t_v: Dict[str, cp_model.IntVar] = {}
    f_t_v: Dict[str, cp_model.IntVar] = {}
    for v in all_vertices:
        s_v[v] = model.NewIntVar(0, H, f's_{v}')
        f_v[v] = model.NewIntVar(0, H, f'f_{v}')
        s_t_v[v] = model.NewIntVar(0, H, f'st_{v}')
        f_t_v[v] = model.NewIntVar(0, H, f'ft_{v}')

    s_vr: Dict[Tuple[str, int], cp_model.IntVar] = {}
    f_vr: Dict[Tuple[str, int], cp_model.IntVar] = {}
    s_t_vr: Dict[Tuple[str, int], cp_model.IntVar] = {}
    f_t_vr: Dict[Tuple[str, int], cp_model.IntVar] = {}
    for nd in operator_nodes:
        v = nd['id']
        for r in range(len(impl_list[v])):
            s_vr[(v, r)] = model.NewIntVar(0, H, f's_{v}_{r}')
            f_vr[(v, r)] = model.NewIntVar(0, H, f'f_{v}_{r}')
            s_t_vr[(v, r)] = model.NewIntVar(0, H, f'st_{v}_{r}')
            f_t_vr[(v, r)] = model.NewIntVar(0, H, f'ft_{v}_{r}')

    s_vri: Dict[Tuple[str, int, str], cp_model.IntVar] = {}
    f_vri: Dict[Tuple[str, int, str], cp_model.IntVar] = {}
    for nd in operator_nodes:
        v = nd['id']
        for r, impl in enumerate(impl_list[v]):
            for instr in impl.nodes:
                s_vri[(v, r, instr.id)] = model.NewIntVar(0, H, f's_{v}_{r}_{instr.id}')
                f_vri[(v, r, instr.id)] = model.NewIntVar(0, H, f'f_{v}_{r}_{instr.id}')

    s_e: Dict[int, cp_model.IntVar] = {}
    f_e: Dict[int, cp_model.IntVar] = {}
    s_ec: Dict[Tuple[int, Tuple], cp_model.IntVar] = {}
    f_ec: Dict[Tuple[int, Tuple], cp_model.IntVar] = {}
    s_t_ec: Dict[Tuple[int, Tuple], cp_model.IntVar] = {}
    f_t_ec: Dict[Tuple[int, Tuple], cp_model.IntVar] = {}
    for eid in range(len(edges)):
        s_e[eid] = model.NewIntVar(0, H, f'se_{eid}')
        f_e[eid] = model.NewIntVar(0, H, f'fe_{eid}')
    for (eid, c), yv in y.items():
        s_ec[(eid, c)] = model.NewIntVar(0, H, f'sec_{eid}')
        f_ec[(eid, c)] = model.NewIntVar(0, H, f'fec_{eid}')
        s_t_ec[(eid, c)] = model.NewIntVar(0, H, f'stec_{eid}')
        f_t_ec[(eid, c)] = model.NewIntVar(0, H, f'ftec_{eid}')

    Int_vr: Dict[Tuple[str, int], cp_model.IntervalVar] = {}
    Int_t_vr: Dict[Tuple[str, int], cp_model.IntervalVar] = {}
    Int_t_v: Dict[str, cp_model.IntervalVar] = {}
    Int_vri: Dict[Tuple[str, int, str], cp_model.IntervalVar] = {}
    Int_ec: Dict[Tuple[int, Tuple], cp_model.IntervalVar] = {}
    Int_t_ec: Dict[Tuple[int, Tuple], cp_model.IntervalVar] = {}

    for nd in operator_nodes:
        v = nd['id']
        for r, impl in enumerate(impl_list[v]):
            xi = x[(v, r)]
            dur = model.NewIntVar(0, H, f'dur_{v}_{r}')
            model.Add(dur == f_vr[(v, r)] - s_vr[(v, r)]).OnlyEnforceIf(xi)
            Int_vr[(v, r)] = model.NewOptionalIntervalVar(
                s_vr[(v, r)], dur, f_vr[(v, r)], xi, f'Int_{v}_{r}')
            dur_t = model.NewIntVar(0, H, f'durt_{v}_{r}')
            model.Add(dur_t == f_t_vr[(v, r)] - s_t_vr[(v, r)]).OnlyEnforceIf(xi)
            Int_t_vr[(v, r)] = model.NewOptionalIntervalVar(
                s_t_vr[(v, r)], dur_t, f_t_vr[(v, r)], xi, f'Intt_{v}_{r}')
            for instr in impl.nodes:
                sid = instr.id
                Int_vri[(v, r, sid)] = model.NewOptionalIntervalVar(
                    s_vri[(v, r, sid)], instr.latency,
                    f_vri[(v, r, sid)], xi, f'Int_{v}_{r}_{sid}')

    for v in inputs_hl:
        Int_t_v[v] = model.NewIntervalVar(
            s_t_v[v],
            model.NewIntVar(0, H, f'durt_in_{v}'),
            f_t_v[v], f'Intt_in_{v}')

    for (eid, c), yv in y.items():
        lat, _ = conversion_table[c]
        Int_ec[(eid, c)] = model.NewOptionalIntervalVar(
            s_ec[(eid, c)], lat, f_ec[(eid, c)], yv, f'Int_ec_{eid}')
        dur_t = model.NewIntVar(0, H, f'durt_ec_{eid}')
        model.Add(dur_t == f_t_ec[(eid, c)] - s_t_ec[(eid, c)]).OnlyEnforceIf(yv)
        Int_t_ec[(eid, c)] = model.NewOptionalIntervalVar(
            s_t_ec[(eid, c)], dur_t, f_t_ec[(eid, c)], yv, f'Intt_ec_{eid}')

    for v in inputs_hl:
        model.Add(s_v[v] == 0)
        model.Add(f_v[v] == 0)

    for nd in operator_nodes:
        v = nd['id']
        model.Add(sum(x[(v, r)] for r in range(len(impl_list[v]))) == 1)

    for nd in operator_nodes:
        v = nd['id']
        for r, impl in enumerate(impl_list[v]):
            xi = x[(v, r)]
            instr_ids = {i.id for i in impl.nodes}
            for src, dst in impl.edges:
                if src in instr_ids and dst in instr_ids:
                    model.Add(f_vri[(v, r, src)] <= s_vri[(v, r, dst)]).OnlyEnforceIf(xi)

    for nd in operator_nodes:
        v = nd['id']
        for r, impl in enumerate(impl_list[v]):
            xi = x[(v, r)]
            for instr in impl.nodes:
                sid = instr.id
                model.Add(f_vri[(v, r, sid)] ==
                          s_vri[(v, r, sid)] + instr.latency).OnlyEnforceIf(xi)

    for nd in operator_nodes:
        v = nd['id']
        for r, impl in enumerate(impl_list[v]):
            xi = x[(v, r)]
            for instr in impl.nodes:
                sid = instr.id
                model.Add(s_vr[(v, r)] <= s_vri[(v, r, sid)]).OnlyEnforceIf(xi)
                model.Add(f_vr[(v, r)] >= f_vri[(v, r, sid)]).OnlyEnforceIf(xi)

    for nd in operator_nodes:
        v = nd['id']
        for r in range(len(impl_list[v])):
            xi = x[(v, r)]
            model.Add(s_v[v] == s_vr[(v, r)]).OnlyEnforceIf(xi)
            model.Add(f_v[v] == f_vr[(v, r)]).OnlyEnforceIf(xi)

    for eid, e in enumerate(edges):
        model.Add(f_v[e.prod] <= s_e[eid])
        v_cons = e.cons
        for r, impl in enumerate(impl_list[v_cons]):
            xi = x[(v_cons, r)]
            consuming = set()
            inp_id = impl.inputs[e.k]['id']
            instr_ids = {i.id for i in impl.nodes}
            for src, dst in impl.edges:
                if src == inp_id and dst in instr_ids:
                    consuming.add(dst)
            for sid in consuming:
                model.Add(f_e[eid] <= s_vri[(v_cons, r, sid)]).OnlyEnforceIf(xi)

    for (eid, c), yv in y.items():
        lat, _ = conversion_table[c]
        model.Add(f_ec[(eid, c)] == s_ec[(eid, c)] + lat).OnlyEnforceIf(yv)

    for eid in range(len(edges)):
        terms = [y[(eid, c)] for c in C_set if (eid, c) in y]
        if terms:
            model.Add(sum(terms) == z[eid])
        else:
            model.Add(z[eid] == 0)

    for eid in range(len(edges)):
        for c in C_set:
            if (eid, c) not in y:
                continue
            yv = y[(eid, c)]
            model.Add(s_e[eid] == s_ec[(eid, c)]).OnlyEnforceIf(yv)
            model.Add(f_e[eid] == f_ec[(eid, c)]).OnlyEnforceIf(yv)
        model.Add(s_e[eid] <= f_e[eid])

    for eid, e in enumerate(edges):
        if e.prod in node_by_id:
            u, v, k = e.prod, e.cons, e.k
            prod_shape = tuple(node_by_id[u]['shape_out'])
            has_compatible = False
            for impl_u in impl_list[u]:
                fmt_prod = impl_u.output['format']
                for impl_v in impl_list[v]:
                    fmt_cons = impl_v.inputs[k]['format']
                    if fmt_prod == fmt_cons:
                        has_compatible = True
                        break
                    key = (fmt_prod, fmt_cons, prod_shape)
                    if (eid, key) in y:
                        has_compatible = True
                        break
                if has_compatible:
                    break
            if not has_compatible:
                raise ValueError(
                    f"Ребро {u}->{v} (k={k}): ни одна пара реализаций "
                    f"несовместима по форматам."
                )
        elif e.prod in inputs_hl:
            u, v, k = e.prod, e.cons, e.k
            fmt_prod = inputs_hl[u]['format']
            prod_shape = tuple(inputs_hl[u]['shape'])
            has_compatible = False
            for impl_v in impl_list[v]:
                fmt_cons = impl_v.inputs[k]['format']
                if fmt_prod == fmt_cons:
                    has_compatible = True
                    break
                if (eid, (fmt_prod, fmt_cons, prod_shape)) in y:
                    has_compatible = True
                    break
            if not has_compatible:
                raise ValueError(
                    f"Ребро {u}(input)->{v} (k={k}): ни одна реализация {v} "
                    f"несовместима с форматом {fmt_prod}."
                )

    for eid, e in enumerate(edges):
        if e.prod not in node_by_id:
            continue
        u, v, k = e.prod, e.cons, e.k
        prod_shape = tuple(node_by_id[u]['shape_out'])
        for r1, impl_u in enumerate(impl_list[u]):
            fmt_prod = impl_u.output['format']
            for r2, impl_v in enumerate(impl_list[v]):
                fmt_cons = impl_v.inputs[k]['format']
                if fmt_prod == fmt_cons:
                    model.Add(x[(u, r1)] + x[(v, r2)] + z[eid] <= 2)
                else:
                    key = (fmt_prod, fmt_cons, prod_shape)
                    if (eid, key) in y:
                        model.Add(x[(u, r1)] + x[(v, r2)] - y[(eid, key)] <= 1)
                    else:
                        model.Add(x[(u, r1)] + x[(v, r2)] <= 1)

    for eid, e in enumerate(edges):
        if e.prod not in inputs_hl:
            continue
        u, v, k = e.prod, e.cons, e.k
        fmt_prod = inputs_hl[u]['format']
        prod_shape = tuple(inputs_hl[u]['shape'])
        for r2, impl_v in enumerate(impl_list[v]):
            fmt_cons = impl_v.inputs[k]['format']
            if fmt_prod == fmt_cons:
                model.Add(x[(v, r2)] + z[eid] <= 1)
            else:
                key = (fmt_prod, fmt_cons, prod_shape)
                if (eid, key) in y:
                    model.Add(x[(v, r2)] - y[(eid, key)] <= 0)
                else:
                    model.Add(x[(v, r2)] == 0)

    eu_intervals: Dict[str, List] = {eu: [] for eu in EU_LIST}
    for nd in operator_nodes:
        v = nd['id']
        for r, impl in enumerate(impl_list[v]):
            for instr in impl.nodes:
                eu_intervals[instr.EU].append(Int_vri[(v, r, instr.id)])
    for (eid, c), iv in Int_ec.items():
        _, eu = conversion_table[c]
        eu_intervals[eu].append(iv)
    for eu, ivs in eu_intervals.items():
        if ivs:
            model.AddNoOverlap(ivs)

    for (eid, c), yv in y.items():
        e = edges[eid]
        model.Add(s_t_ec[(eid, c)] == s_ec[(eid, c)]).OnlyEnforceIf(yv)
        model.Add(f_t_ec[(eid, c)] == f_v[e.cons]).OnlyEnforceIf(yv)

    for v in all_vertices:
        model.Add(s_t_v[v] == f_v[v])
    for eid, e in enumerate(edges):
        model.Add(f_t_v[e.prod] >= f_v[e.cons]).OnlyEnforceIf(z[eid].Not())
        model.Add(f_t_v[e.prod] >= f_e[eid]).OnlyEnforceIf(z[eid])

    for nd in operator_nodes:
        v = nd['id']
        for r in range(len(impl_list[v])):
            xi = x[(v, r)]
            model.Add(s_t_vr[(v, r)] == s_t_v[v]).OnlyEnforceIf(xi)
            model.Add(f_t_vr[(v, r)] == f_t_v[v]).OnlyEnforceIf(xi)

    mem_demands: Dict[str, List] = {m: [] for m in MEM_CAPACITIES}
    mem_info: List[dict] = []

    for nd in operator_nodes:
        v = nd['id']
        for r, impl in enumerate(impl_list[v]):
            xi = x[(v, r)]
            for mem_type, temp in impl.temp_buffers.items():
                check_mem_type(mem_type)
                if temp <= 0:
                    continue
                mem_demands[mem_type].append((Int_vr[(v, r)], temp))
                mem_info.append({
                    'mem_type': mem_type,
                    'start_var': s_vr[(v, r)],
                    'end_var': f_vr[(v, r)],
                    'demand': temp,
                    'presence': xi,
                    'label': f'{v}_{r}_temp'
                })

    for v in all_vertices:
        if v not in inputs_hl:
            continue
        fmt = inputs_hl[v]['format']
        size = prod_of_shape(inputs_hl[v]['shape']) * ELEMENT_SIZE
        storage = storage_of_format(fmt, fmt_to_storage)
        if storage == 'GM' or size <= 0:
            continue
        mem_demands[storage].append((Int_t_v[v], size))
        mem_info.append({
            'mem_type': storage,
            'start_var': s_t_v[v],
            'end_var': f_t_v[v],
            'demand': size,
            'presence': True,
            'label': f'{v}_in'
        })

    for nd in operator_nodes:
        v = nd['id']
        shape_out = tuple(nd['shape_out'])
        size_out = prod_of_shape(shape_out) * ELEMENT_SIZE
        for r, impl in enumerate(impl_list[v]):
            fmt = impl.output['format']
            storage = storage_of_format(fmt, fmt_to_storage)
            if storage == 'GM' or size_out <= 0:
                continue
            mem_demands[storage].append((Int_t_vr[(v, r)], size_out))
            mem_info.append({
                'mem_type': storage,
                'start_var': s_t_vr[(v, r)],
                'end_var': f_t_vr[(v, r)],
                'demand': size_out,
                'presence': x[(v, r)],
                'label': f'{v}_{r}_out'
            })

    for (eid, c), yv in y.items():
        e = edges[eid]
        prod_shape = tuple(node_by_id[e.prod]['shape_out']) \
            if e.prod in node_by_id else tuple(inputs_hl[e.prod]['shape'])
        size = prod_of_shape(prod_shape) * ELEMENT_SIZE
        _, to_fmt, _ = c
        storage = storage_of_format(to_fmt, fmt_to_storage)
        if storage == 'GM' or size <= 0:
            continue
        mem_demands[storage].append((Int_t_ec[(eid, c)], size))
        mem_info.append({
            'mem_type': storage,
            'start_var': s_t_ec[(eid, c)],
            'end_var': f_t_ec[(eid, c)],
            'demand': size,
            'presence': yv,
            'label': f'conv_{eid}'
        })

    for mem_type, pairs in mem_demands.items():
        if pairs:
            ivs = [p[0] for p in pairs]
            dmds = [p[1] for p in pairs]
            model.AddCumulative(ivs, dmds, MEM_CAPACITIES[mem_type])

    makespan = model.NewIntVar(0, H, 'makespan')
    model.AddMaxEquality(makespan, [f_v[nd['id']] for nd in operator_nodes])
    model.Minimize(makespan)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    #solver.parameters.log_search_progress = True

    t_solve_start = time.time()  # <--- СТАРТ ВРЕМЕНИ СОЛВЕРА
    status = solver.Solve(model)
    t_solve_end = time.time()    # <--- КОНЕЦ ВРЕМЕНИ СОЛВЕРА

    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        render_mermaid(operator_nodes, inputs_hl, edges, impl_list, x,
                       y, conversion_table, solver,
                       filename='graph.md')
        print(f'Статус: {"OPTIMAL" if status == cp_model.OPTIMAL else "FEASIBLE"}')
        print(f'Makespan: {solver.Value(makespan)}')
        
        # <--- ВЫВОД ВРЕМЕНИ
        print(f'Время подготовки модели (парсинг): {t_solve_start - t_start:.3f} сек.')
        print(f'Время работы солвера: {t_solve_end - t_solve_start:.3f} сек.')
        print(f'Общее время: {t_solve_end - t_start:.3f} сек.')
        
        print()
        for nd in operator_nodes:
            v = nd['id']
            impls = impl_list[v]
            chosen_i = None
            for i in range(len(impls)):
                if solver.Value(x[(v, i)]):
                    chosen_i = i
                    break
            if chosen_i is None:
                continue
            impl = impls[chosen_i]
            print(f'Оператор {v} ({nd["optype"]}) -> реализация {chosen_i}')
            for instr in impl.nodes:
                sid = instr.id
                s = solver.Value(s_vri[(v, chosen_i, sid)])
                f = solver.Value(f_vri[(v, chosen_i, sid)])
                print(f'   {sid}: start={s}, end={f}, dur={f - s}')
        for (eid, c), yv in y.items():
            if solver.Value(yv):
                _, eu = conversion_table[c]
                s = solver.Value(s_ec[(eid, c)])
                f = solver.Value(f_ec[(eid, c)])
                print(f'Конверсия на ребре {eid}: {c[0]}->{c[1]} ({eu}), start={s}, end={f}')
    else:
        print('Решение не найдено')
        print(f'Время работы солвера: {t_solve_end - t_solve_start:.3f} сек.')

    schedule_intervals = []
    for nd in operator_nodes:
        v = nd['id']
        for r, impl in enumerate(impl_list[v]):
            if not solver.Value(x[(v, r)]):
                continue
            for instr in impl.nodes:
                sid = instr.id
                schedule_intervals.append({
                    'label': f'{v}/{sid}',
                    'start': solver.Value(s_vri[(v, r, sid)]),
                    'end': solver.Value(f_vri[(v, r, sid)]),
                    'eu': instr.EU,
                })
    for (eid, c), yv in y.items():
        if solver.Value(yv):
            _, eu = conversion_table[c]
            schedule_intervals.append({
                'label': f'conv{eid}_{c[0]}->{c[1]}',
                'start': solver.Value(s_ec[(eid, c)]),
                'end': solver.Value(f_ec[(eid, c)]),
                'eu': eu,
            })

    mem_actual = []
    for m in mem_info:
        p = m['presence']
        if p is True or solver.Value(p):
            st = solver.Value(m['start_var']) if hasattr(m['start_var'], 'Index') else m['start_var']
            en = solver.Value(m['end_var'])
            mem_actual.append({
                'mem_type': m['mem_type'],
                'start': st, 'end': en,
                'demand': m['demand'],
                'label': m['label'],
            })
    visualize_by_eu(schedule_intervals)
    visualize_memory(mem_actual)


def visualize_by_eu(intervals):
    def owner(it):
        if it['label'].startswith('conv'):
            return it['label'].split('_')[0]
        return it['label'].split('/')[0]

    all_intervals = []
    for it in intervals:
        all_intervals.append({
            'eu': it['eu'],
            'start': it['start'],
            'end': it['end'],
            'node': owner(it),
            'label': it['label'],
        })

    unique_nodes = sorted(set(it['node'] for it in all_intervals))
    phi = 0.6180339887498949
    cmap = plt.get_cmap('nipy_spectral')
    node_colors = {node: cmap((i * phi) % 1.0)
                   for i, node in enumerate(unique_nodes)}

    fig, ax = plt.subplots(figsize=(14, 6))

    for idx, eu in enumerate(EU_LIST):
        for it in [x for x in all_intervals if x['eu'] == eu]:
            duration = it['end'] - it['start']
            if duration <= 0:
                continue
            ax.barh(idx, duration, left=it['start'], height=0.8,
                    color=node_colors[it['node']],
                    edgecolor='black', linewidth=0.5)

    handles = [mpatches.Patch(color=node_colors[n], label=n) for n in unique_nodes]
    ax.legend(handles=handles, loc='upper right', fontsize='small',
              ncol=2 if len(unique_nodes) > 10 else 1)

    ax.set_yticks(range(len(EU_LIST)))
    ax.set_yticklabels(EU_LIST)
    ax.set_xlabel('Время (такты)')
    ax.set_title('Загрузка исполнительных устройств (EU)')
    ax.grid(axis='x', linestyle='--', alpha=0.5)
    ax.set_xlim(left=0)

    plt.tight_layout()
    plt.show()


def visualize_memory(mem_actual):
    mem_types = list(MEM_CAPACITIES.keys())
    fig, axes = plt.subplots(len(mem_types), 1, figsize=(12, 10), sharex=True)
    for ax, mt in zip(axes, mem_types):
        items = [it for it in mem_actual if it['mem_type'] == mt]
        if not items:
            ax.set_title(f'{mt} (нет)')
            continue

        events = {}
        for it in items:
            events[it['start']] = events.get(it['start'], 0) + it['demand']
            events[it['end']]   = events.get(it['end'],   0) - it['demand']

        sorted_times = sorted(events.keys())
        last_t = max(it['end'] for it in items)

        times = [0]
        loads = [0]
        cur = 0
        for t in sorted_times:
            cur += events[t]
            times.append(t)
            loads.append(cur)
        if times[-1] < last_t:
            times.append(last_t)
            loads.append(cur)

        ax.step(times, loads, where='post')
        ax.set_title(f'Загрузка {mt} (макс = {max(loads)})')
        ax.set_ylabel('Байты')
        ax.grid(True, linestyle='--', alpha=0.5)
        ax.set_ylim(bottom=0)
    axes[-1].set_xlabel('Время')
    plt.tight_layout()
    plt.show()

if __name__ == '__main__':
    lib_dir = 'Operators Lib'
    high_level_csv = 'high-level.csv'
    formats_csv = 'formats.csv'
    conversion_csv = 'conversion.csv'

    gen_dir = sys.argv[1] if len(sys.argv) > 1 else ''

    if gen_dir != '':
        high_level_csv = 'high-level-gen.csv'
        lib_dir = os.path.join(gen_dir, lib_dir)
        high_level_csv = os.path.join(gen_dir, high_level_csv)
        formats_csv = os.path.join(gen_dir, formats_csv)
        conversion_csv = os.path.join(gen_dir, conversion_csv)

    solve(
        high_level_csv=high_level_csv,
        lib_dir=lib_dir,
        formats_csv=formats_csv,
        conversion_csv=conversion_csv,
        time_limit = 300
    )
