import argparse
import csv
from collections import defaultdict
from graphlib import TopologicalSorter
from itertools import combinations, pairwise, permutations
from math import ceil, hypot
from pathlib import Path

from PIL import Image, ImageDraw

from graph_tools import diagram_font


SHORT_NAMES = {'MatMulRHS': 'M', 'LayerNorm': 'L', 'Add': 'A', 'ReLU': 'R'}


def read_graph(path):
    inputs = []
    labels = {}
    edges = []
    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.reader(stream, skipinitialspace=True)
        for row in reader:
            if not row or row[0].startswith('#'):
                continue
            if len(row) == 1:
                section = row[0].strip()
                header = next(reader)
                continue
            values = dict(zip(header, row))
            if section == 'inputs':
                inputs.append(values['id'])
            elif section == 'nodes':
                node = values['id']
                kind = SHORT_NAMES.get(values['optype'], values['optype'])
                labels[node] = kind + node[1:] if node.startswith('n') and node[1:].isdigit() else f'{kind} {node}'
            elif section == 'edges':
                edges.append((values['src'], values['dst']))

    labels = {node: 'Вход' if len(inputs) == 1 else node for node in inputs} | labels
    return labels, list(dict.fromkeys((a, b) for a, b in edges if a in labels and b in labels))


def positions(layer):
    middle = (len(layer) - 1) / 2
    return {node: i - middle for i, node in enumerate(layer)}


def order_layers(layers, links):
    if max(map(len, layers)) > 4:
        ordered = [layers[0]]
        for layer, edges in zip(layers[1:], links):
            x = positions(ordered[-1])
            neighbors = defaultdict(list)
            for a, b in edges:
                neighbors[b].append(x[a])
            ordered.append(sorted(layer, key=lambda v: sum(neighbors[v]) / len(neighbors[v])))
        return ordered

    costs = {tuple(layers[0]): 0}
    history = []
    for layer, edges in zip(layers[1:], links):
        next_costs = {}
        parents = {}
        for order in permutations(layer):
            y = positions(order)
            for previous, total in costs.items():
                x = positions(previous)
                lines = [(x[a], y[b]) for a, b in edges]
                crosses = sum((a - c) * (b - d) < 0 for (a, b), (c, d) in combinations(lines, 2))
                cost = total + 1000 * crosses + sum((a - b) ** 2 for a, b in lines)
                if order not in next_costs or cost < next_costs[order]:
                    next_costs[order] = cost
                    parents[order] = previous
        costs = next_costs
        history.append(parents)
    order = min(costs, key=costs.get)
    result = [order]
    for parents in reversed(history):
        order = parents[order]
        result.append(order)
    return result[::-1]


def layout(nodes, edges):
    parents = {v: [] for v in nodes}
    for a, b in edges:
        parents[b].append(a)
    depth = {}
    for v in TopologicalSorter(parents).static_order():
        depth[v] = 1 + max((depth[a] for a in parents[v]), default=-1)
    layers = [[] for _ in range(max(depth.values()) + 1)]
    for v in nodes:
        layers[depth[v]].append(v)

    links = [[] for _ in layers[1:]]
    paths = []
    for i, (a, b) in enumerate(edges):
        path = [a]
        for level in range(depth[a] + 1, depth[b]):
            bend = (i, level)
            layers[level].append(bend)
            path.append(bend)
        path.append(b)
        for level, segment in enumerate(pairwise(path), start=depth[a]):
            links[level].append(segment)
        paths.append(path)
    return order_layers(layers, links), paths


def arrow(draw, points, rx, ry):
    x, y = points[-1]
    dx, dy = x - points[-2][0], y - points[-2][1]
    scale = hypot(dx / rx, dy / ry)
    tip = (x - dx / scale, y - dy / scale)
    length = hypot(dx, dy)
    ux, uy = dx / length, dy / length
    bx, by = tip[0] - 11 * ux, tip[1] - 11 * uy
    draw.line([*points[:-1], tip], fill=30, width=2)
    draw.polygon([tip, (bx - 4 * uy, by + 4 * ux), (bx + 4 * uy, by - 4 * ux)], fill=30)


def draw_graph(csv_path, output):
    labels, edges = read_graph(csv_path)
    layers, paths = layout(labels, edges)
    font, title_font = diagram_font(6), diagram_font(8)
    title = csv_path.resolve().parent.name if csv_path.stem == 'high-level-gen' else csv_path.stem
    rx = max(36, ceil(max(font.getlength(s) for s in labels.values()) / 2) + 10)
    ry = 21
    step = 2 * rx + 30
    width = max(max(map(len, layers)) * step, ceil(title_font.getlength(title))) + 48
    height = 94 + 78 * (len(layers) - 1) + ry + 24
    image = Image.new('L', (width, height), 'white')
    draw = ImageDraw.Draw(image)
    draw.text((width / 2, 30), title, font=title_font, fill=0, anchor='mm')
    points = {}
    for level, layer in enumerate(layers):
        for v, x in positions(layer).items():
            points[v] = (width / 2 + step * x, 94 + 78 * level)
    for path in paths:
        arrow(draw, [points[v] for v in path], rx, ry)
    for v, label in labels.items():
        x, y = points[v]
        draw.ellipse((x - rx, y - ry, x + rx, y + ry), fill=255, outline=30, width=2)
        draw.text((x, y), label, font=font, fill=0, anchor='mm')
    output.parent.mkdir(parents=True, exist_ok=True)
    image.save(output, format='PNG')


def main():
    parser = argparse.ArgumentParser(description='Построить схему графа OSMA по CSV.')
    parser.add_argument('csv', type=Path, help='CSV графа с разделами inputs, nodes и edges')
    parser.add_argument('-o', '--output', type=Path, help='выходной PNG (по умолчанию рядом с CSV)')
    args = parser.parse_args()
    output = args.output or args.csv.with_suffix('.png')
    draw_graph(args.csv, output)
    print(output)


if __name__ == '__main__':
    main()
