"""
visualize_graph.py — visualizer of OPDAG (based only on high-level-gen.csv).

Usage:
    python visualize_graph.py [gen_dir]

By default, searches for the file:
    gen/high-level-gen.csv

Builds:
  1. Dependency graph (DAG) colored by operation type
  2. Text summary to the console
  3. Saves the graph as gen/graph.png
"""

import os
import csv
import sys
from collections import defaultdict

import matplotlib.pyplot as plt
import matplotlib.patches as mpatches

ELEMENT_SIZE = 4  # bytes per element

# ============================================================
# CSV Parsing
# ============================================================

def parse_csv_sections(path):
    with open(path, 'r', encoding='utf-8') as f:
        lines = [l.strip() for l in f if l.strip() and not l.startswith('#')]
    sections, current = {}, None
    for line in lines:
        if line in ('inputs', 'parameters', 'output', 'nodes', 'edges', 'temp_buffers'):
            current = line
            sections[current] = []
        elif current is not None:
            sections[current].append(line.split(','))
    result = {}
    for sec, rows in sections.items():
        if not rows: continue
        header = [c.strip() for c in rows[0]]
        data = []
        for r in rows[1:]:
            data.append({h: v.strip().strip('"') for h, v in zip(header, r)})
        result[sec] = data
    return result


def parse_shape_str(shape_str):
    s = shape_str.strip().strip('[]')
    if not s:
        return []
    return [int(tok) for tok in s.split() if tok.isdigit()]


def prod_of_shape(shape):
    r = 1
    for s in shape:
        r *= s
    return r


# ============================================================
# Model Building
# ============================================================

def build_model(csv_path):
    hl = parse_csv_sections(csv_path)
    nodes_hl = hl.get('nodes', [])
    edges_hl = [(r['src'], r['dst']) for r in hl.get('edges', [])]
    inputs_hl = hl.get('inputs', [])

    all_ids = [inp['id'] for inp in inputs_hl] + [nd['id'] for nd in nodes_hl]
    id_to_idx = {nid: i for i, nid in enumerate(all_ids)}

    num_opers = len(nodes_hl)
    num_inputs = len(inputs_hl)
    total_nodes = num_opers + num_inputs

    node_info = []
    for inp in inputs_hl:
        node_info.append({
            'id': inp['id'],
            'kind': 'input',
            'optype': 'input',
            'memory': 0,
        })
    for nd in nodes_hl:
        shape_out = parse_shape_str(nd.get('shape_out', ''))
        mem = prod_of_shape(shape_out) * ELEMENT_SIZE
        node_info.append({
            'id': nd['id'],
            'kind': 'operator',
            'optype': nd['optype'],
            'memory': mem,
        })

    outs = [[] for _ in range(total_nodes)]
    incoming = [[] for _ in range(total_nodes)]
    for src, dst in edges_hl:
        if src in id_to_idx and dst in id_to_idx:
            u, v = id_to_idx[src], id_to_idx[dst]
            if v not in outs[u]:
                outs[u].append(v)
                incoming[v].append(u)

    op_types = [n['optype'] for n in node_info]
    unique_op_types = sorted(set(t for t in op_types if t != 'input'))

    return {
        'node_info': node_info,
        'num_opers': num_opers,
        'num_inputs': num_inputs,
        'total_nodes': total_nodes,
        'id_to_idx': id_to_idx,
        'outs': outs,
        'incoming': incoming,
        'op_types': op_types,
        'unique_op_types': unique_op_types,
        'id_to_id': all_ids,
    }


# ============================================================
# DAG Layout
# ============================================================

def layered_layout(num_nodes, outs, incoming):
    layer = [0] * num_nodes
    indeg = [len(incoming[v]) for v in range(num_nodes)]
    queue = [v for v in range(num_nodes) if indeg[v] == 0]
    order = []
    while queue:
        v = queue.pop(0)
        order.append(v)
        for u in outs[v]:
            indeg[u] -= 1
            if indeg[u] == 0:
                queue.append(u)
    if len(order) < num_nodes:
        order += [v for v in range(num_nodes) if v not in order]

    for v in order:
        for u in outs[v]:
            layer[u] = max(layer[u], layer[v] + 1)

    layers = defaultdict(list)
    for v in range(num_nodes):
        layers[layer[v]].append(v)

    pos = {}
    for k, vs in layers.items():
        n = len(vs)
        for i, v in enumerate(vs):
            y = (i - (n - 1) / 2) * 1.0
            pos[v] = (k * 1.0, y)
    return pos, dict(layers)


def fmt_num(x):
    if x >= 1_000_000:
        return f"{x / 1e6:.1f}M"
    if x >= 1_000:
        return f"{x / 1e3:.1f}K"
    return str(x)


# ============================================================
# Graph
# ============================================================

def plot_dependency_graph(ax, model):
    total = model['total_nodes']
    outs = model['outs']
    incoming = model['incoming']
    node_info = model['node_info']
    op_types = model['op_types']
    unique_op_types = model['unique_op_types']

    pos, layers = layered_layout(total, outs, incoming)

    cmap = plt.cm.tab20
    color_of_type = {}
    color_idx = 0
    for t in op_types:
        if t in color_of_type: continue
        if t == 'input':
            color_of_type[t] = '#cfe8ff'
        else:
            color_of_type[t] = cmap(color_idx / max(1, len(unique_op_types) - 1))
            color_idx += 1

    for v in range(total):
        x1, y1 = pos[v]
        for u in outs[v]:
            x2, y2 = pos[u]
            ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                        arrowprops=dict(arrowstyle="-|>", color="gray",
                                        lw=0.8, alpha=0.6,
                                        shrinkA=18, shrinkB=22))

    for v in range(total):
        x, y = pos[v]
        info = node_info[v]
        color = color_of_type.get(info['optype'], '#cccccc')
        size = 1400 if info['kind'] == 'input' else 2000
        ax.scatter(x, y, s=size, c=[color], edgecolors="black",
                   linewidths=1.0, zorder=3)

        ax.text(x, y, info['id'], ha="center", va="center",
                fontsize=7, fontweight="bold", zorder=4)

        if info['kind'] == 'input':
            sub = "input"
        else:
            sub = f"{info['optype']}"

        ax.annotate(sub, xy=(x, y), xytext=(0, -16),
                    textcoords="offset points",
                    ha="center", va="top", fontsize=6,
                    zorder=4,
                    bbox=dict(boxstyle="round,pad=0.15",
                              facecolor="white", edgecolor="lightgray",
                              alpha=0.85, linewidth=0.4))

    handles = []
    for t in ['input'] + unique_op_types:
        handles.append(mpatches.Patch(color=color_of_type[t], label=t))
    ax.legend(handles=handles, loc="upper left",
              bbox_to_anchor=(1.01, 1.0), fontsize=8,
              title="Operator Type", title_fontsize=9)

    ax.set_title("OPDAG", fontsize=13)
    ax.set_xlabel("Layer (topological level)", fontsize=10)
    ax.set_ylabel("Position within layer", fontsize=10)
    ax.grid(True, alpha=0.2)
    ax.set_xticks(sorted(layers.keys()))
    ax.set_xticklabels([f"L{k}" for k in sorted(layers.keys())])
    ax.set_yticks([])

    y_vals = [p[1] for p in pos.values()] if pos else [0]
    ax.set_ylim(min(y_vals) - 0.6, max(y_vals) + 0.6)


# ============================================================
# Summary
# ============================================================

def print_summary(model):
    ops = [n for n in model['node_info'] if n['kind'] == 'operator']
    total_mem = sum(n['memory'] for n in ops)

    print("=" * 70)
    print("OPDAG SUMMARY")
    print("=" * 70)
    print(f"Total nodes:          {model['total_nodes']}")
    print(f"  Inputs:             {model['num_inputs']}")
    print(f"  Operators:          {model['num_opers']}")
    print(f"Unique types:         {len(model['unique_op_types'])}")
    print()

    print("--- Operators ---")
    by_type = defaultdict(int)
    for n in ops:
        by_type[n['optype']] += 1
    for t in model['unique_op_types']:
        print(f"  {t:<20s}: {by_type[t]:4d} ops")

    print()
    print("--- Total Memory (output size) ---")
    print(f"  {fmt_num(total_mem)} bytes")
    print()


# ============================================================
# MAIN
# ============================================================

def maximize_figure(fig):
    try:
        mng = fig.canvas.manager
        win = getattr(mng, "window", None)
        if win is None: return
        if hasattr(win, "state"):
            try: win.state("zoomed")
            except Exception:
                try: win.attributes("-zoomed", True)
                except Exception: pass
        elif hasattr(win, "showMaximized"):
            win.showMaximized()
    except Exception:
        pass


def main(gen_dir='gen'):
    csv_path = os.path.join(gen_dir, 'high-level-gen.csv')
    out_png_path = os.path.join(gen_dir, 'graph.png')

    if not os.path.exists(csv_path):
        print(f"Error: {csv_path} not found")
        sys.exit(1)

    print(f"Loading: {csv_path}")
    model = build_model(csv_path)
    print_summary(model)

    fig, ax = plt.subplots(figsize=(16, 9), constrained_layout=True)
    plot_dependency_graph(ax, model)
    maximize_figure(fig)

    # Сохраняем график в PNG перед показом
    plt.savefig(out_png_path, dpi=150, bbox_inches='tight')
    print(f"Graph saved to {out_png_path}")

    plt.show()


if __name__ == '__main__':
    gen_dir = sys.argv[1] if len(sys.argv) > 1 else 'gen'
    main(gen_dir)
