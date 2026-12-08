"""Генетический поиск расписания операторов."""

import argparse
from bisect import bisect_left, insort
from collections import Counter, defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from graphlib import TopologicalSorter
from heapq import heapify, heappop, heappush
import json
import math
from pathlib import Path
from random import Random
import time

from ortools.sat.python import cp_model

import cp_sat_solver as exact


POPULATION = 64
ELITES = 8
MUTANTS = 3
ELITE_BIAS = 0.7
REPAIR_REGION = 12
REPAIR_SECONDS = 0.05


@dataclass(frozen=True)
class Mode:
    implementation: exact.Implementation
    instructions: tuple[exact.Instruction, ...]
    predecessors: dict[str, tuple[str, ...]]
    readers: tuple[tuple[str, ...], ...]
    formats: tuple[int, ...]
    duration: int


@dataclass(frozen=True)
class Edge:
    prod: str
    cons: str
    port: int
    conversions: dict[tuple[int, int], tuple[int, str] | None]


class MemoryPool:
    def __init__(self):
        self.free = {bank: [(0, size)] for bank, size in exact.MEM_CAPACITIES.items()}

    def reserve(self, bank, size):
        ready = 0
        if bank != "GM":
            slots = self.free[bank]
            while size > 0:
                if not slots:
                    return None
                ready, available = heappop(slots)
                size -= available
                if size < 0:
                    heappush(slots, (ready, -size))
        return ready

    def release(self, bank, tick, size):
        if bank != "GM" and size > 0:
            heappush(self.free[bank], (tick, size))


class Instance:
    def __init__(self, problem):
        self.horizon = exact.scheduling_horizon(problem)
        self.vertices = tuple(problem.nodes)

        self.formats = tuple(sorted(problem.storage))
        self.format_ids = {name: index for index, name in enumerate(self.formats)}
        self.storage = tuple(problem.storage[name] for name in self.formats)
        self.input_formats = {v: self.format_ids[row["format"]] for v, row in problem.inputs.items()}
        self.tensor_sizes = {
            v: math.prod(problem.output_shape(v)) * exact.ELEMENT_SIZE
            for v in (*problem.inputs, *problem.nodes)
        }

        prepared_modes = {}
        self.modes = {}
        for v, candidates in problem.implementations.items():
            key = id(candidates)
            if key not in prepared_modes:
                prepared_modes[key] = tuple(self.prepare_mode(impl) for impl in candidates)
            self.modes[v] = prepared_modes[key]

        pairs_by_shape = {}
        self.edges = []
        self.incoming = {v: [] for v in self.vertices}
        self.outgoing = {v: [] for v in self.vertices}
        parents = {v: [] for v in self.vertices}
        for eid, edge in enumerate(problem.edges):
            shape = problem.output_shape(edge.prod)
            if shape not in pairs_by_shape:
                pairs = {(f, f): None for f in range(len(self.formats))}
                for (src, dst, candidate_shape), (duration, unit) in problem.conversions.items():
                    if candidate_shape == shape and src != dst:
                        pairs[self.format_ids[src], self.format_ids[dst]] = duration, unit
                pairs_by_shape[shape] = pairs
            self.edges.append(Edge(edge.prod, edge.cons, edge.k, pairs_by_shape[shape]))
            self.incoming[edge.cons].append(eid)
            if edge.prod in self.modes:
                self.outgoing[edge.prod].append(eid)
                parents[edge.cons].append(edge.prod)

        self.parents = {v: tuple(dict.fromkeys(values)) for v, values in parents.items()}
        self.children = {v: [] for v in self.vertices}
        for v, sources in self.parents.items():
            for src in sources:
                self.children[src].append(v)
        self.topological = tuple(TopologicalSorter(self.parents).static_order())
        self.neighbors = {
            v: tuple(dict.fromkeys((*self.parents[v], *self.children[v]))) for v in self.vertices
        }

    def workload_bound(self):
        workloads = Counter()
        minimum = {}
        for modes in self.modes.values():
            key = id(modes)
            if key not in minimum:
                work = []
                for mode in modes:
                    by_unit = Counter()
                    for ins in mode.instructions:
                        by_unit[ins.EU] += ins.latency
                    work.append(by_unit)
                minimum[key] = {unit: min(row[unit] for row in work) for unit in exact.EU_LIST}
            workloads.update(minimum[key])
        return max(workloads.values(), default=0)

    def prepare_mode(self, impl):
        instructions = {ins.id: ins for ins in impl.nodes}
        predecessors = {key: [] for key in instructions}
        readers = {port["id"]: [] for port in impl.inputs}
        for src, dst in impl.edges:
            if dst in instructions:
                if src in instructions:
                    predecessors[dst].append(src)
                if src in readers:
                    readers[src].append(dst)
        return Mode(
            impl,
            tuple(instructions[key] for key in TopologicalSorter(predecessors).static_order()),
            {key: tuple(values) for key, values in predecessors.items()},
            tuple(tuple(readers[port["id"]]) for port in impl.inputs),
            tuple(self.format_ids[row["format"]] for row in (impl.output, *impl.inputs)),
            sum(ins.latency for ins in impl.nodes),
        )

    def output_format(self, vertex, choices):
        if vertex in self.input_formats:
            return self.input_formats[vertex]
        return self.modes[vertex][choices[vertex]].formats[0]

    def formats_on(self, edge, choices):
        producer = self.output_format(edge.prod, choices)
        consumer = self.modes[edge.cons][choices[edge.cons]].formats[edge.port + 1]
        return producer, consumer

    def compatible(self, choices):
        return all(self.formats_on(edge, choices) in edge.conversions for edge in self.edges)

    def select_modes(self, seconds, *, preferred=None, parent=None, region=None):
        if seconds <= 0:
            return None
        deadline = time.monotonic() + seconds
        movable = self.vertices if region is None else region
        model = cp_model.CpModel()
        selected = {}
        ports = {}
        penalties = []
        for v in movable:
            modes = self.modes[v]
            selected[v] = model.new_int_var(0, len(modes) - 1, f"impl_{v}")
            ports[v] = tuple(
                model.new_int_var_from_domain(
                    cp_model.Domain.from_values(sorted({mode.formats[k] for mode in modes})),
                    f"format_{v}_{k}",
                )
                for k in range(len(modes[0].formats))
            )
            model.add_allowed_assignments(
                [selected[v], *ports[v]],
                [(index, *mode.formats) for index, mode in enumerate(modes)],
            )
            if parent is not None:
                model.add_hint(selected[v], parent[v])
                for var, value in zip(ports[v], modes[parent[v]].formats):
                    model.add_hint(var, value)
            if preferred is not None:
                kept = model.new_bool_var(f"preferred_{v}")
                model.add(selected[v] == preferred[v]).only_enforce_if(kept)
                model.add(selected[v] != preferred[v]).only_enforce_if(~kept)
                penalties.append(~kept)
            elif len(modes) > 1:
                durations = [mode.duration for mode in modes]
                cost = model.new_int_var(min(durations), max(durations), f"duration_{v}")
                model.add_element(selected[v], durations, cost)
                penalties.append(cost)

        for edge in self.edges:
            if edge.prod not in ports and edge.cons not in ports:
                continue
            if edge.prod in ports:
                producer = ports[edge.prod][0]
            else:
                producer = self.output_format(edge.prod, parent)
            consumer = (ports[edge.cons][edge.port + 1] if edge.cons in ports
                        else self.modes[edge.cons][parent[edge.cons]].formats[edge.port + 1])
            if preferred is None and region is None:
                costs = sorted((src, dst, conversion[0] if conversion else 0)
                               for (src, dst), conversion in edge.conversions.items())
                bound = max(cost for _, _, cost in costs)
                cost = model.new_int_var(0, bound, f"conversion_{edge.cons}_{edge.port}")
                model.add_allowed_assignments([producer, consumer, cost], costs)
                penalties.append(cost)
            else:
                model.add_allowed_assignments([producer, consumer], sorted(edge.conversions))

        model.minimize(sum(penalties))
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None
        solver = cp_model.CpSolver()
        solver.parameters.num_workers = 1
        solver.parameters.max_time_in_seconds = remaining
        status = solver.solve(model)
        if status not in (cp_model.FEASIBLE, cp_model.OPTIMAL):
            return None
        result = {} if parent is None else parent.copy()
        result.update((v, solver.value(var)) for v, var in selected.items())
        return result

    def priority_order(self, priorities):
        ranks = dict(zip(self.vertices, priorities))
        remaining = {v: len(p) for v, p in self.parents.items()}
        queue = [(-ranks[v], v) for v in remaining if not remaining[v]]
        heapify(queue)
        ordered = []
        while queue:
            _, v = heappop(queue)
            ordered.append(v)
            for dst in self.children[v]:
                remaining[dst] -= 1
                if not remaining[dst]:
                    heappush(queue, (-ranks[dst], dst))
        return tuple(ordered)

    def critical_priorities(self, choices):
        ranks = {}
        for v in reversed(self.topological):
            tails = []
            for eid in self.outgoing[v]:
                edge = self.edges[eid]
                conversion = edge.conversions[self.formats_on(edge, choices)]
                tails.append(ranks[edge.cons] + (conversion[0] if conversion else 0))
            ranks[v] = self.modes[v][choices[v]].duration + max(tails, default=0)
        scale = max(1, max(ranks.values()))
        return tuple(ranks[v] / scale for v in self.vertices)

    def region(self, rng):
        first = rng.choice(self.vertices)
        visited = {first}
        queue = deque([first])
        result = []
        while queue and len(result) < REPAIR_REGION:
            v = queue.popleft()
            result.append(v)
            neighbors = list(self.neighbors[v])
            rng.shuffle(neighbors)
            for neighbor in neighbors:
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(neighbor)
        return tuple(result)

    def decode(self, choices, order, *, reserve_memory=False, prefetch=False):
        calendars = {unit: [] for unit in exact.EU_LIST}
        operators = {v: (0, 0) for v in self.input_formats}
        instructions = {}
        transfers = {}
        pool = MemoryPool() if reserve_memory else None
        if pool:
            users = Counter(edge.prod for edge in self.edges)
            last_use = defaultdict(int)
            for v, fmt in self.input_formats.items():
                if users[v] and pool.reserve(self.storage[fmt], self.tensor_sizes[v]) is None:
                    return None

        def place(unit, duration, release):
            return insert_interval(calendars[unit], max(release, floor), duration)

        for v in order:
            mode = self.modes[v][choices[v]]
            floor = 0
            if pool:
                demand = Counter(mode.implementation.temp_buffers)
                for eid in self.incoming[v]:
                    edge = self.edges[eid]
                    src, dst = self.formats_on(edge, choices)
                    if src != dst:
                        demand[self.storage[dst]] += self.tensor_sizes[edge.prod]
                output_bank = self.storage[mode.formats[0]]
                hold = self.tensor_sizes[v] if users[v] else 0
                demand[output_bank] = max(demand[output_bank], hold)
                for bank, size in demand.items():
                    ready = pool.reserve(bank, size)
                    if ready is None:
                        return None
                    floor = max(floor, ready)
            releases = defaultdict(int)
            unlinked_release = 0
            for eid in self.incoming[v]:
                edge = self.edges[eid]
                release = operators[edge.prod][1]
                conversion = edge.conversions[self.formats_on(edge, choices)]
                if eid not in transfers:
                    if conversion is None:
                        transfers[eid] = release, release
                    else:
                        duration, unit = conversion
                        transfers[eid] = place(unit, duration, release)
                for reader in mode.readers[edge.port]:
                    releases[reader] = max(releases[reader], transfers[eid][1])
                if not mode.readers[edge.port] and conversion is not None:
                    unlinked_release = max(unlinked_release, transfers[eid][1])

            spans = []
            for ins in mode.instructions:
                internal = max((instructions[v, p][1] for p in mode.predecessors[ins.id]), default=0)
                release = max(internal, releases[ins.id], unlinked_release)
                span = place(ins.EU, ins.latency, release)
                instructions[v, ins.id] = span
                spans.append(span)
            operators[v] = min(s for s, _ in spans), max(e for _, e in spans)
            if prefetch:
                for eid in self.outgoing[v]:
                    edge = self.edges[eid]
                    pair = self.formats_on(edge, choices)
                    conversion = edge.conversions[pair]
                    if conversion and self.storage[pair[1]] == "L1":
                        duration, unit = conversion
                        transfers[eid] = place(unit, duration, operators[v][1])
            if pool:
                end = operators[v][1]
                for bank, size in demand.items():
                    pool.release(bank, end, size - (hold if bank == output_bank else 0))
                for eid in self.incoming[v]:
                    edge = self.edges[eid]
                    src, dst = self.formats_on(edge, choices)
                    until = end if src == dst else transfers[eid][1]
                    last_use[edge.prod] = max(last_use[edge.prod], until)
                    users[edge.prod] -= 1
                    if not users[edge.prod]:
                        pool.release(self.storage[src], last_use[edge.prod], self.tensor_sizes[edge.prod])

        return exact.Schedule(choices, {v: operators[v] for v in self.vertices}, instructions, transfers)

    def validate(self, schedule):
        memory = {bank: defaultdict(int) for bank in exact.MEM_CAPACITIES}
        calendars = {unit: [] for unit in exact.EU_LIST}
        operators = {v: (0, 0) for v in self.input_formats} | schedule.operators
        lifetimes = {v: end for v, (_, end) in operators.items()}

        def reserve(bank, start, end, size):
            if bank != "GM" and start < end and size > 0:
                memory[bank][start] += size
                memory[bank][end] -= size

        for v, (start, end) in schedule.operators.items():
            if not 0 <= start <= end <= self.horizon:
                return False
            mode = self.modes[v][schedule.implementations[v]]
            for ins in mode.instructions:
                s, e = schedule.instructions[v, ins.id]
                if not start <= s <= e <= end or e - s != ins.latency:
                    return False
                if any(schedule.instructions[v, p][1] > s for p in mode.predecessors[ins.id]):
                    return False
                calendars[ins.EU].append((s, e))
            for bank, size in mode.implementation.temp_buffers.items():
                reserve(bank, start, end, size)

        for eid, edge in enumerate(self.edges):
            start, end = schedule.edges[eid]
            if not 0 <= start <= end <= self.horizon or operators[edge.prod][1] > start:
                return False
            consumer = self.modes[edge.cons][schedule.implementations[edge.cons]]
            if any(end > schedule.instructions[edge.cons, i][0] for i in consumer.readers[edge.port]):
                return False
            pair = self.formats_on(edge, schedule.implementations)
            if pair not in edge.conversions:
                return False
            conversion = edge.conversions[pair]
            consumer_end = operators[edge.cons][1]
            if conversion is None:
                last_use = consumer_end
            else:
                duration, unit = conversion
                if end - start != duration or start > consumer_end:
                    return False
                calendars[unit].append((start, end))
                reserve(self.storage[pair[1]], start, consumer_end, self.tensor_sizes[edge.prod])
                last_use = end
            lifetimes[edge.prod] = max(lifetimes[edge.prod], last_use)

        for v, end in lifetimes.items():
            fmt = self.output_format(v, schedule.implementations)
            reserve(self.storage[fmt], operators[v][1], end, self.tensor_sizes[v])

        for slots in calendars.values():
            slots.sort()
            if any(left[1] > right[0] for left, right in zip(slots, slots[1:])):
                return False
        for bank, events in memory.items():
            used = 0
            for tick in sorted(events):
                used += events[tick]
                if used > exact.MEM_CAPACITIES[bank]:
                    return False
        return True


def insert_interval(slots, release, duration):
    start = release
    index = max(0, bisect_left(slots, (release, -1)) - 1)
    while index < len(slots):
        occupied_start, occupied_end = slots[index]
        if start + duration <= occupied_start:
            break
        start = max(start, occupied_end)
        index += 1
    span = start, start + duration
    insort(slots, span)
    return span


@dataclass
class Individual:
    priorities: tuple[float, ...]
    schedule: exact.Schedule


@dataclass
class SearchResult:
    schedule: exact.Schedule | None
    initial_makespan: int | None
    time_to_first_solution: float | None
    elapsed_seconds: float
    evaluations: int
    generations: int
    horizon: int
    workload_bound: int
    lower_bound: int
    bound_status: str
    bound_seconds: float


def search_bound(problem, deadline):
    started = time.monotonic()
    status, bound = exact.solve_problem(problem, bound_deadline=deadline)
    return status, bound, time.monotonic() - started


def offspring(instance, elite, other, rng, deadline):
    parent = elite.schedule.implementations
    region = instance.region(rng)
    proposed = parent.copy()
    if other is None:
        priorities = tuple(rng.random() for _ in instance.vertices)
        for v in region:
            proposed[v] = rng.randrange(len(instance.modes[v]))
    else:
        priorities = tuple(a if rng.random() < ELITE_BIAS else b
                           for a, b in zip(elite.priorities, other.priorities))
        for v in region:
            if rng.random() >= ELITE_BIAS:
                proposed[v] = other.schedule.implementations[v]

    if not instance.compatible(proposed):
        seconds = min(REPAIR_SECONDS, deadline - time.monotonic())
        proposed = instance.select_modes(seconds, preferred=proposed, parent=parent, region=region) or parent
    return proposed, priorities


def bound_model_size(problem):
    size = len(problem.conversions)
    for modes in problem.implementations.values():
        size += sum(1 + len(mode.nodes) + len(mode.edges) for mode in modes)
    for edge in problem.edges:
        producers = len(problem.implementations[edge.prod]) if edge.prod in problem.nodes else 1
        size += producers * len(problem.implementations[edge.cons]) + len(problem.conversions)
    return size


def solve_genetic(problem, *, time_limit=None, generations_limit=None, seed=0, on_sample=None):
    if generations_limit is not None:
        time_limit = math.inf
    elif time_limit is None:
        time_limit = 300
    started = time.monotonic()
    deadline = started + time_limit
    instance = Instance(problem)
    rng = Random(seed)
    evaluations = 0
    generations = 0
    first_time = None
    best = None

    def sample(stage, generation, filled):
        if on_sample is not None:
            on_sample(stage, generation, filled, evaluations, time.monotonic() - started,
                      best.schedule.makespan)

    def evaluate(choices, priorities):
        nonlocal evaluations, best, first_time
        if time.monotonic() >= deadline:
            return None
        order = instance.priority_order(priorities)
        evaluations += 1
        for reserve, prefetch in ((False, False), (True, False), (False, True)):
            schedule = instance.decode(choices, order, reserve_memory=reserve, prefetch=prefetch)
            if schedule is not None and instance.validate(schedule):
                candidate = Individual(priorities, schedule)
                if best is None:
                    first_time = time.monotonic() - started
                if best is None or schedule.makespan < best.schedule.makespan:
                    best = candidate
                return candidate
            if time.monotonic() >= deadline:
                break
        return None

    def breed(elite, other=None):
        parent = elite.schedule.implementations
        proposed, priorities = offspring(instance, elite, other, rng, deadline)
        candidate = evaluate(proposed, priorities)
        if candidate is None and proposed != parent:
            candidate = evaluate(parent, priorities)
        return candidate

    initial = None
    workload = instance.workload_bound()
    lower_bound = workload
    bound_status, bound_seconds = "SIZE_LIMIT", 0.0
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = None
        if bound_model_size(problem) <= 2000:
            bound_deadline = min(deadline, time.monotonic() + min(0.5, time_limit / 10))
            if bound_deadline > time.monotonic():
                future = pool.submit(search_bound, problem, bound_deadline)
            else:
                bound_status = "NO_TIME"

        def update_bound():
            nonlocal future, bound_status, bound_seconds, lower_bound
            bound_status, certified, bound_seconds = future.result()
            if certified is not None:
                lower_bound = max(lower_bound, certified)
            future = None

        def search_open():
            if future is not None and future.done():
                update_bound()
            if generations_limit is not None:
                return generations < generations_limit
            if best is not None and best.schedule.makespan == lower_bound:
                return False
            return time.monotonic() < deadline

        for attempt in range(8):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            preferred = None if attempt == 0 else {
                v: rng.randrange(len(instance.modes[v])) for v in instance.vertices
            }
            choices = instance.select_modes(min(5, remaining), preferred=preferred)
            if choices is not None:
                initial = evaluate(choices, instance.critical_priorities(choices))
                if initial is not None:
                    break

        if initial is not None:
            sample("greedy", None, 1)
            population = [initial]
            while len(population) < POPULATION and search_open():
                population.append(breed(initial) or initial)
            sample("population" if len(population) == POPULATION else "partial_population", 0, len(population))
            while len(population) == POPULATION and search_open():
                population.sort(key=lambda individual: individual.schedule.makespan)
                elite_group, other_group = population[:ELITES], population[ELITES:]
                next_generation = elite_group.copy()
                for child in range(POPULATION - ELITES):
                    if not search_open():
                        break
                    elite = rng.choice(elite_group)
                    other = None if child < MUTANTS else rng.choice(other_group)
                    next_generation.append(breed(elite, other) or elite)
                population = next_generation
                if len(population) == POPULATION:
                    generations += 1
                    sample("generation", generations, POPULATION)
                elif len(population) > ELITES:
                    sample("partial_generation", generations + 1, len(population))

        if future is not None:
            update_bound()

    return SearchResult(
        best.schedule if best is not None else None,
        initial.schedule.makespan if initial is not None else None,
        first_time, time.monotonic() - started, evaluations, generations,
        instance.horizon, workload, lower_bound, bound_status, bound_seconds,
    )


def result_json(problem, result):
    schedule = result.schedule
    payload = {
        "status": "FEASIBLE" if schedule is not None else "NO_FEASIBLE_FOUND",
        "makespan": schedule.makespan if schedule is not None else None,
        "initial_makespan": result.initial_makespan,
        "time_to_first_solution": result.time_to_first_solution,
        "elapsed_seconds": result.elapsed_seconds,
        "evaluations": result.evaluations,
        "generations": result.generations,
        "horizon": result.horizon,
        "workload_lower_bound": result.workload_bound,
        "lower_bound": result.lower_bound,
        "bound_search_status": result.bound_status,
        "bound_search_seconds": result.bound_seconds,
        "optimality_proven": schedule is not None and schedule.makespan == result.lower_bound,
        "gap_ticks": None if schedule is None else schedule.makespan - result.lower_bound,
        "gap_percent": (None if schedule is None else 0.0 if schedule.makespan == 0 else
                        100 * (schedule.makespan - result.lower_bound) / schedule.makespan),
    }
    if schedule is None:
        return payload
    selected = {v: problem.implementations[v][index] for v, index in schedule.implementations.items()}
    payload["operators"] = {
        v: {
            "implementation": impl.source,
            "implementation_index": schedule.implementations[v],
            "start": schedule.operators[v][0],
            "end": schedule.operators[v][1],
            "instructions": [
                {"id": ins.id, "unit": ins.EU, "start": schedule.instructions[v, ins.id][0],
                 "end": schedule.instructions[v, ins.id][1]}
                for ins in impl.nodes
            ],
        }
        for v, impl in selected.items()
    }
    payload["conversions"] = []
    for eid, edge in enumerate(problem.edges):
        src = (selected[edge.prod].output["format"] if edge.prod in selected
               else problem.inputs[edge.prod]["format"])
        dst = selected[edge.cons].inputs[edge.k]["format"]
        if src != dst:
            start, end = schedule.edges[eid]
            _, unit = problem.conversions[src, dst, problem.output_shape(edge.prod)]
            payload["conversions"].append(
                {"edge": eid, "producer": edge.prod, "consumer": edge.cons, "port": edge.k,
                 "from_format": src, "to_format": dst, "unit": unit, "start": start, "end": end}
            )
    return payload


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("high_level_csv", type=Path)
    parser.add_argument("lib_dir", type=Path, nargs="?")
    parser.add_argument("formats_csv", type=Path, nargs="?")
    parser.add_argument("conversion_csv", type=Path, nargs="?")
    limit = parser.add_mutually_exclusive_group()
    limit.add_argument("--time-limit", type=float, help="время поиска в секундах (по умолчанию 300)")
    limit.add_argument("--generations", type=int, help="число полных поколений без ограничения времени")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--output", type=Path, help="файл для результата в JSON")
    parser.add_argument("--verify", action="store_true", help="проверить расписание в модели CP-SAT")
    args = parser.parse_args()

    problem = exact.load_problem(args.high_level_csv, args.lib_dir, args.formats_csv, args.conversion_csv)
    result = solve_genetic(problem, time_limit=args.time_limit, generations_limit=args.generations, seed=args.seed)
    payload = result_json(problem, result)
    ok = result.schedule is not None
    if args.verify and ok:
        status, makespan = exact.solve_problem(problem, fixed_schedule=result.schedule, time_limit=30)
        ok = makespan == result.schedule.makespan
        payload["verification"] = {"status": status, "makespan": makespan, "matches": ok}
    output = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if args.output is None:
        print(output, end="")
    else:
        args.output.write_text(output, encoding="utf-8")
        summary = {k: v for k, v in payload.items() if k not in {"operators", "conversions"}}
        print(json.dumps(summary, ensure_ascii=False))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
