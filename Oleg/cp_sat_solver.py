import argparse
from pathlib import Path
import csv
import math
import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
from ortools.sat.python import cp_model


N = 16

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
    source: str = ""


@dataclass
class HLEdge:
    prod: str
    cons: str
    k: int


@dataclass
class Problem:
    nodes: Dict[str, dict]
    inputs: Dict[str, dict]
    implementations: Dict[str, List[Implementation]]
    edges: List[HLEdge]
    conversions: Dict[Tuple[str, str, Tuple[int, ...]], Tuple[int, str]]
    storage: Dict[str, str]

    def output_shape(self, vertex: str) -> Tuple[int, ...]:
        if vertex in self.nodes:
            return tuple(self.nodes[vertex]['shape_out'])
        return tuple(self.inputs[vertex]['shape'])


def scheduling_horizon(problem: Problem) -> int:
    largest = {}
    ports = {}
    horizon = 0
    for v, modes in problem.implementations.items():
        key = id(modes)
        if key not in largest:
            largest[key] = max(sum(i.latency for i in m.nodes) for m in modes)
            ports[key] = ([{m.output["format"] for m in modes}] +
                          [{m.inputs[k]["format"] for m in modes} for k in range(len(modes[0].inputs))])
        horizon += largest[key]
    costs = {}
    for edge in problem.edges:
        src = edge.prod
        out_key = id(problem.implementations[src]) if src in problem.nodes else problem.inputs[src]["format"]
        in_key = id(problem.implementations[edge.cons])
        shape = problem.output_shape(src)
        key = out_key, in_key, edge.k, shape
        if key not in costs:
            outputs = ports[out_key][0] if src in problem.nodes else {out_key}
            inputs = ports[in_key][1 + edge.k]
            costs[key] = max((problem.conversions.get((a, b, shape), (0, None))[0]
                              for a in outputs for b in inputs if a != b), default=0)
        horizon += costs[key]
    return horizon


Span = Tuple[int, int]


@dataclass
class Schedule:
    implementations: Dict[str, int]
    operators: Dict[str, Span]
    instructions: Dict[Tuple[str, str], Span]
    edges: Dict[int, Span]

    @property
    def makespan(self) -> int:
        return max(end for _, end in self.operators.values())


def normalize_eu(eu: str) -> str:
    eu = eu.strip()
    return 'VECTOR' if eu == 'VEC' else eu


def parse_shape(value):
    shape = []
    for dimension in value.strip('[]').split():
        factors = dimension.replace('N', str(N)).split('*')
        shape.append(math.prod(int(factor) for factor in factors))
    return shape


def parse_csv_sections(path):
    sections = {}
    with open(path, newline='', encoding='utf-8-sig') as file:
        for row in csv.reader(file, skipinitialspace=True):
            if not row or row[0].startswith('#'):
                continue
            if len(row) == 1 and row[0] in ('inputs', 'parameters', 'output', 'nodes', 'edges', 'temp_buffers'):
                name = row[0]
                sections[name] = []
                header = None
            elif header is None:
                header = [column.strip() for column in row]
                if name == 'output' and 'format' not in header:
                    header.append('format')
            else:
                sections[name].append(dict(zip(header, (value.strip() for value in row))))
    return sections


def read_implementation(path, op, shape):
    rows = parse_csv_sections(path)
    inputs = [row | {'shape': parse_shape(row['shape'])} for row in rows['inputs']]
    parameters = [row | {'shape': parse_shape(row['shape'])} for row in rows.get('parameters', [])]
    out = rows['output'][0]
    instructions = [Instruction(row['id'], row['label'], normalize_eu(row['EU']), int(row['latency']))
                    for row in rows['nodes']]
    edges = [(row['src'], row['dst']) for row in rows['edges']]
    buffers = {key: int(value) for row in rows.get('temp_buffers', []) for key, value in row.items()}
    return Implementation(op, shape, inputs, parameters, out | {'shape': parse_shape(out['shape'])},
                          instructions, edges, buffers, f'{path.parent.name}/{path.name}')


def load_problem(high_level_csv, lib_dir=None, formats_csv=None, conversion_csv=None, *, ignore_unused_types=True):
    folder = Path(high_level_csv).parent
    if lib_dir is None and (folder / 'Operators Lib').is_dir():
        lib_dir = folder / 'Operators Lib'
    if lib_dir is None:
        folder = Path(__file__).resolve().parents[1] / 'LBN_graph_generator'
        directories = [folder / 'Operators Lib', Path(__file__).with_name('operators')]
    else:
        folder = Path(lib_dir).parent
        directories = [Path(lib_dir)]

    graph = parse_csv_sections(high_level_csv)
    nodes = {row['id']: row | {'shape': parse_shape(row['shape']), 'shape_out': parse_shape(row['shape_out'])}
             for row in graph['nodes']}
    inputs = {row['id']: {'shape': parse_shape(row['shape']), 'format': INPUT_HL_FORMAT}
              for row in graph['inputs']}
    catalogs = {}
    implementations = {}
    for v, node in nodes.items():
        op = node['optype']
        shape = tuple(node['shape'])
        key = op, shape
        if key not in catalogs:
            suffix = '_'.join(map(str, shape))
            names = [op + suffix, op + '_' + suffix] if suffix else [op]
            catalogs[key] = [read_implementation(path, op, shape)
                             for root in directories for name in names
                             for path in sorted((root / name).glob('*.csv'))]
        implementations[v] = catalogs[key]

    incoming = {v: [] for v in nodes}
    for row in graph['edges']:
        src, dst = row['src'], row['dst']
        if dst in nodes and not src.startswith('p'):
            incoming[dst].append(src)
    edges = [HLEdge(src, dst, k) for dst, sources in incoming.items() for k, src in enumerate(sources)]

    with open(formats_csv or folder / 'formats.csv', newline='', encoding='utf-8-sig') as file:
        storage = {row['id'].strip(): row['storage'].strip() for row in csv.DictReader(file, skipinitialspace=True)}
    with open(conversion_csv or folder / 'conversion.csv', newline='', encoding='utf-8-sig') as file:
        conversions = {}
        for row in csv.DictReader(file, skipinitialspace=True):
            key = row['in_fmt'].strip(), row['out_fmt'].strip(), tuple(parse_shape(row['shape'].strip()))
            conversions[key] = int(row['latency']), normalize_eu(row['EU'])
    return Problem(nodes, inputs, implementations, edges, conversions, storage)


def solve(high_level_csv: str, lib_dir: str,
          formats_csv: str, conversion_csv: str):
    return solve_problem(load_problem(high_level_csv, lib_dir, formats_csv, conversion_csv))


def solve_problem(problem: Problem, *, fixed_schedule: Optional[Schedule] = None,
                  time_limit: float = 300, bound_deadline: Optional[float] = None) -> Tuple[str, Optional[int]]:
    if bound_deadline is not None and time.monotonic() >= bound_deadline:
        return 'BUILD_TIMEOUT', None
    node_by_id = problem.nodes
    operator_nodes = list(node_by_id.values())
    inputs_hl = problem.inputs
    impl_list = problem.implementations
    edges = problem.edges
    conversion_table = problem.conversions
    fmt_to_storage = problem.storage

    model = cp_model.CpModel()
    H = scheduling_horizon(problem)
    if fixed_schedule is not None:
        H = max(fixed_schedule.makespan, max((t for _, t in fixed_schedule.edges.values()), default=0))

    x = {}
    for v, impls in impl_list.items():
        for r in range(len(impls)):
            x[(v, r)] = model.NewBoolVar(f'x_{v}_{r}')

    C_set = list(conversion_table.keys())
    y = {}
    z = {}
    for eid, e in enumerate(edges):
        z[eid] = model.NewBoolVar(f'z_{eid}')
        prod_shape = tuple(node_by_id[e.prod]['shape_out']) if e.prod in node_by_id \
            else tuple(inputs_hl[e.prod]['shape'])
        for c in C_set:
            if c[2] == prod_shape:
                y[(eid, c)] = model.NewBoolVar(f'y_{eid}_{c[0]}_{c[1]}')

    all_vertices = [nd['id'] for nd in operator_nodes] + list(inputs_hl.keys())
    s_v = {}
    f_v = {}
    s_t_v = {}
    f_t_v = {}
    for v in all_vertices:
        s_v[v] = model.NewIntVar(0, H, f's_{v}')
        f_v[v] = model.NewIntVar(0, H, f'f_{v}')
        s_t_v[v] = model.NewIntVar(0, H, f'st_{v}')
        f_t_v[v] = model.NewIntVar(0, H, f'ft_{v}')

    s_vr = {}
    f_vr = {}
    s_t_vr = {}
    f_t_vr = {}
    for nd in operator_nodes:
        v = nd['id']
        for r in range(len(impl_list[v])):
            s_vr[(v, r)] = model.NewIntVar(0, H, f's_{v}_{r}')
            f_vr[(v, r)] = model.NewIntVar(0, H, f'f_{v}_{r}')
            s_t_vr[(v, r)] = model.NewIntVar(0, H, f'st_{v}_{r}')
            f_t_vr[(v, r)] = model.NewIntVar(0, H, f'ft_{v}_{r}')

    s_vri = {}
    f_vri = {}
    for nd in operator_nodes:
        v = nd['id']
        for r, impl in enumerate(impl_list[v]):
            for instr in impl.nodes:
                s_vri[(v, r, instr.id)] = model.NewIntVar(0, H, f's_{v}_{r}_{instr.id}')
                f_vri[(v, r, instr.id)] = model.NewIntVar(0, H, f'f_{v}_{r}_{instr.id}')

    s_e = {}
    f_e = {}
    s_ec = {}
    f_ec = {}
    s_t_ec = {}
    f_t_ec = {}
    for eid in range(len(edges)):
        s_e[eid] = model.NewIntVar(0, H, f'se_{eid}')
        f_e[eid] = model.NewIntVar(0, H, f'fe_{eid}')
    for (eid, c), yv in y.items():
        s_ec[(eid, c)] = model.NewIntVar(0, H, f'sec_{eid}')
        f_ec[(eid, c)] = model.NewIntVar(0, H, f'fec_{eid}')
        s_t_ec[(eid, c)] = model.NewIntVar(0, H, f'stec_{eid}')
        f_t_ec[(eid, c)] = model.NewIntVar(0, H, f'ftec_{eid}')

    if bound_deadline is not None and time.monotonic() >= bound_deadline:
        return 'BUILD_TIMEOUT', None

    Int_vr = {}
    Int_t_vr = {}
    Int_t_v = {}
    Int_vri = {}
    Int_ec = {}
    Int_t_ec = {}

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

    if bound_deadline is not None and time.monotonic() >= bound_deadline:
        return 'BUILD_TIMEOUT', None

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

    eu_intervals = {eu: [] for eu in EU_LIST}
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

    mem_demands = {m: [] for m in MEM_CAPACITIES}

    for nd in operator_nodes:
        v = nd['id']
        for r, impl in enumerate(impl_list[v]):
            xi = x[(v, r)]
            for mem_type, temp in impl.temp_buffers.items():
                if temp <= 0:
                    continue
                mem_demands[mem_type].append((Int_vr[(v, r)], temp))

    for v in all_vertices:
        if v not in inputs_hl:
            continue
        fmt = inputs_hl[v]['format']
        size = math.prod(inputs_hl[v]['shape']) * ELEMENT_SIZE
        storage = fmt_to_storage[fmt]
        if storage == 'GM' or size <= 0:
            continue
        mem_demands[storage].append((Int_t_v[v], size))

    for nd in operator_nodes:
        v = nd['id']
        shape_out = tuple(nd['shape_out'])
        size_out = math.prod(shape_out) * ELEMENT_SIZE
        for r, impl in enumerate(impl_list[v]):
            fmt = impl.output['format']
            storage = fmt_to_storage[fmt]
            if storage == 'GM' or size_out <= 0:
                continue
            mem_demands[storage].append((Int_t_vr[(v, r)], size_out))

    for (eid, c), yv in y.items():
        e = edges[eid]
        prod_shape = tuple(node_by_id[e.prod]['shape_out']) \
            if e.prod in node_by_id else tuple(inputs_hl[e.prod]['shape'])
        size = math.prod(prod_shape) * ELEMENT_SIZE
        _, to_fmt, _ = c
        storage = fmt_to_storage[to_fmt]
        if storage == 'GM' or size <= 0:
            continue
        mem_demands[storage].append((Int_t_ec[(eid, c)], size))

    for mem_type, pairs in mem_demands.items():
        if pairs:
            ivs = [p[0] for p in pairs]
            dmds = [p[1] for p in pairs]
            model.AddCumulative(ivs, dmds, MEM_CAPACITIES[mem_type])

    makespan = model.NewIntVar(0, H, 'makespan')
    model.AddMaxEquality(makespan, [f_v[nd['id']] for nd in operator_nodes])
    model.Minimize(makespan)

    if fixed_schedule is not None:
        for v in impl_list:
            r = fixed_schedule.implementations[v]
            model.Add(x[v, r] == 1)
            start, end = fixed_schedule.operators[v]
            model.Add(s_v[v] == start)
            model.Add(f_v[v] == end)
            for instr in impl_list[v][r].nodes:
                start, end = fixed_schedule.instructions[v, instr.id]
                model.Add(s_vri[v, r, instr.id] == start)
                model.Add(f_vri[v, r, instr.id] == end)
        for eid in range(len(edges)):
            start, end = fixed_schedule.edges[eid]
            model.Add(s_e[eid] == start)
            model.Add(f_e[eid] == end)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit
    solver.parameters.log_search_progress = fixed_schedule is None and bound_deadline is None
    if fixed_schedule is not None or bound_deadline is not None:
        solver.parameters.num_workers = 1
    if bound_deadline is not None:
        remaining = bound_deadline - time.monotonic()
        if remaining <= 0:
            return 'BUILD_TIMEOUT', None
        solver.parameters.max_time_in_seconds = remaining
    status = solver.Solve(model)
    if bound_deadline is not None:
        if status == cp_model.OPTIMAL:
            return 'OPTIMAL', solver.Value(makespan)
        if status in (cp_model.FEASIBLE, cp_model.UNKNOWN):
            bound = solver.BestObjectiveBound()
            if bound >= 2**53:
                bound = math.nextafter(bound, -math.inf)
            return solver.StatusName(status), math.floor(bound)
        return solver.StatusName(status), None

    if fixed_schedule is not None:
        feasible = status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
        return solver.StatusName(status), solver.Value(makespan) if feasible else None

    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        print(f'Статус: {"OPTIMAL" if status == cp_model.OPTIMAL else "FEASIBLE"}')
        print(f'Makespan: {solver.Value(makespan)}')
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

    feasible = status in (cp_model.OPTIMAL, cp_model.FEASIBLE)
    return solver.StatusName(status), solver.Value(makespan) if feasible else None


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Расписание OSMA в CP-SAT')
    parser.add_argument('graph', type=Path)
    parser.add_argument('lib_dir', type=Path, nargs='?')
    parser.add_argument('formats_csv', type=Path, nargs='?')
    parser.add_argument('conversion_csv', type=Path, nargs='?')
    parser.add_argument('--time-limit', type=float, default=300)
    args = parser.parse_args()
    problem = load_problem(args.graph, args.lib_dir, args.formats_csv, args.conversion_csv)
    solve_problem(problem, time_limit=args.time_limit)
