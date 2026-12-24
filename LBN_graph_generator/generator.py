import os
import csv
import random
import re
import shutil

N = 16
INPUT_HL_FORMAT = 'f5'

# ==========================================
# 1. ПАРСИНГ
# ==========================================

def parse_shape(s):
    s = s.strip().strip('[]')
    if not s:
        return tuple()
    return tuple(int(tok.replace('N', str(N))) for tok in s.split())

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
        if sec == 'output' and len(header) == 3 and any(len(r) == 4 for r in rows[1:]):
            header.append('format')
        data = []
        for r in rows[1:]:
            data.append({h: v.strip().strip('"') for h, v in zip(header, r)})
        result[sec] = data
    return result

def load_library(lib_dir):
    raw_folders = [f for f in os.listdir(lib_dir) if os.path.isdir(os.path.join(lib_dir, f))]
    optypes = set()
    for folder in raw_folders:
        match = re.match(r'^([A-Za-z]+)', folder)
        if match: optypes.add(match.group(1))
            
    lib = []
    for folder in raw_folders:
        folder_path = os.path.join(lib_dir, folder)
        csv_files = [f for f in os.listdir(folder_path) if f.endswith('.csv')]
        if not csv_files: continue
        
        matched_optype = None
        shape_part = None
        for op in sorted(optypes, key=len, reverse=True):
            if folder.startswith(op):
                matched_optype = op
                shape_part = folder[len(op):].lstrip('_')
                break
                
        if not matched_optype: continue
        
        try:
            shape = tuple(int(x) for x in shape_part.split('_') if x.isdigit())
        except ValueError:
            continue
            
        for csv_file in csv_files:
            sections = parse_csv_sections(os.path.join(folder_path, csv_file))
            inputs = sections.get('inputs', [])
            n_inputs = len(inputs)
            in_fmts = [inp['format'] for inp in inputs]
            
            out_rows = sections.get('output', [])
            if not out_rows: continue
            out_fmt = out_rows[0]['format']
            out_shape = parse_shape(out_rows[0]['shape'])
            
            lib.append({
                'folder_name': folder,
                'optype': matched_optype,
                'shape': shape,
                'n_inputs': n_inputs,
                'in_fmts': in_fmts,
                'out_fmt': out_fmt,
                'out_shape': out_shape
            })
    return lib

def load_conversions(path):
    conv = set()
    if not os.path.exists(path): return conv
    with open(path, 'r', encoding='utf-8') as f:
        for row in csv.DictReader(f, skipinitialspace=True):
            key = (row['in_fmt'].strip(), row['out_fmt'].strip(), parse_shape(row['shape']))
            conv.add(key)
    return conv

# ==========================================
# 2. ЛОГИКА ГЕНЕРАЦИИ
# ==========================================

class GraphGenerator:
    def __init__(self, lib, conversions, seed=42):
        self.lib = lib
        self.conversions = conversions
        self.rng = random.Random(seed)
        self.reset()

    def reset(self):
        self.nodes = []
        self.edges = []
        self.node_counter = 0
        self.used_folders = set() # Какие папки из библиотеки мы использовали

    def is_compatible(self, my_fmt, op_fmt, shape):
        return my_fmt == op_fmt or (my_fmt, op_fmt, shape) in self.conversions

    def is_shape_compatible(self, curr_shape, op_shape):
        if len(curr_shape) <= len(op_shape):
            return op_shape[:len(curr_shape)] == curr_shape
        else:
            return curr_shape[:len(op_shape)] == op_shape

    def get_candidates(self, in_fmts, curr_shape, n_inputs=None):
        candidates = []
        for op in self.lib:
            if not self.is_shape_compatible(curr_shape, op['shape']):
                continue
            if n_inputs is not None and op['n_inputs'] != n_inputs: continue
            
            if len(in_fmts) == 0: continue
            can_connect = True
            for op_fmt in op['in_fmts']:
                matched = False
                for my_fmt in in_fmts:
                    if self.is_compatible(my_fmt, op_fmt, curr_shape):
                        matched = True; break
                if not matched:
                    can_connect = False; break
            if can_connect:
                candidates.append(op)
        return candidates

    def add_node(self, op, in_edges):
        self.node_counter += 1
        node_id = f"n{self.node_counter}"
        for src_id, k in in_edges:
            self.edges.append({'src': src_id, 'dst': node_id, 'k': k})
        self.nodes.append({
            'id': node_id,
            'optype': op['optype'],
            'label': f"op_{node_id}",
            'shape': op['shape'],
            'shape_out': op['out_shape'],
            'out_fmt': op['out_fmt'],
            'in_fmts': op['in_fmts']
        })
        self.used_folders.add(op['folder_name'])
        return node_id

    # --- СТРУКТУРЫ ---

    def _build_tree(self, frontier, curr_shape):
        while len(frontier) > 1:
            next_frontier = []
            for i in range(0, len(frontier), 2):
                if i + 1 < len(frontier):
                    n1, f1 = frontier[i]
                    n2, f2 = frontier[i+1]
                    
                    candidates = self.get_candidates([f1, f2], curr_shape, n_inputs=2)
                    if not candidates: return None
                    
                    op = self.rng.choice(candidates)
                    if self.is_compatible(f1, op['in_fmts'][0], curr_shape):
                        in_edges = [(n1, 0), (n2, 1)]
                    else:
                        in_edges = [(n2, 0), (n1, 1)]
                        
                    new_id = self.add_node(op, in_edges)
                    next_frontier.append((new_id, op['out_fmt']))
                    curr_shape = op['out_shape']
                else:
                    next_frontier.append(frontier[i])
            frontier = next_frontier
        
        # Возвращаем три значения: id узла, формат выхода, shape выхода
        final_id, final_fmt = frontier[0]
        return final_id, final_fmt, curr_shape

    def structure_line(self, n, curr_node, curr_fmt, curr_shape):
        for _ in range(n):
            candidates = self.get_candidates([curr_fmt], curr_shape, n_inputs=1)
            if not candidates: return None
            op = self.rng.choice(candidates)
            new_id = self.add_node(op, [(curr_node, 0)])
            curr_node, curr_fmt = new_id, op['out_fmt']
            curr_shape = op['out_shape']
        return curr_node, curr_fmt, curr_shape

    def structure_barrel(self, n, k, curr_node, curr_fmt, curr_shape):
        frontier = []
        for _ in range(k):
            candidates = self.get_candidates([curr_fmt], curr_shape, n_inputs=1)
            if not candidates: return None
            op = self.rng.choice(candidates)
            new_id = self.add_node(op, [(curr_node, 0)])
            frontier.append((new_id, op['out_fmt']))
            
        for _ in range(n - 1):
            new_frontier = []
            for node_id, fmt in frontier:
                candidates = self.get_candidates([fmt], curr_shape, n_inputs=1)
                if not candidates: return None
                op = self.rng.choice(candidates)
                new_id = self.add_node(op, [(node_id, 0)])
                new_frontier.append((new_id, op['out_fmt']))
                curr_shape = op['out_shape']
            frontier = new_frontier
            
        return self._build_tree(frontier, curr_shape)

    def structure_net(self, k, m, p, curr_node, curr_fmt, curr_shape):
        lines = []
        # 1. Ветвление + первый блок из p последовательных операторов в каждой линии
        for _ in range(k):
            curr_n, curr_f = curr_node, curr_fmt
            for _ in range(p):
                candidates = self.get_candidates([curr_f], curr_shape, n_inputs=1)
                if not candidates: return None
                op = self.rng.choice(candidates)
                new_id = self.add_node(op, [(curr_n, 0)])
                curr_n, curr_f = new_id, op['out_fmt']
                curr_shape = op['out_shape']
            lines.append({'head': curr_n, 'fmt': curr_f})

        # 2. Тело сети: m итераций запутанности
        for t in range(m):
            pairs = []
            for i in range(0, k, 2):
                a = (i + t) % k
                b = (i + 1 + t) % k
                pairs.append((a, b))
                
            for (a, b) in pairs:
                node_a, fmt_a = lines[a]['head'], lines[a]['fmt']
                node_b, fmt_b = lines[b]['head'], lines[b]['fmt']
                
                # Создаем бинарный оператор (Add)
                candidates = self.get_candidates([fmt_a, fmt_b], curr_shape, n_inputs=2)
                if not candidates: return None
                op = self.rng.choice(candidates)
                
                if self.is_compatible(fmt_a, op['in_fmts'][0], curr_shape):
                    in_edges = [(node_a, 0), (node_b, 1)]
                    host, guest = a, b
                else:
                    in_edges = [(node_b, 0), (node_a, 1)]
                    host, guest = b, a
                    
                new_id = self.add_node(op, in_edges)
                
                # Бинарный оператор становится новой головой для Хоста
                lines[host]['head'] = new_id
                lines[host]['fmt'] = op['out_fmt']
                curr_shape = op['out_shape']

                # Для Гостя добавляем унарный оператор (для равновесия)
                g_node, g_fmt = lines[guest]['head'], lines[guest]['fmt']
                g_candidates = self.get_candidates([g_fmt], curr_shape, n_inputs=1)
                if not g_candidates: return None
                g_op = self.rng.choice(g_candidates)
                g_new_id = self.add_node(g_op, [(g_node, 0)])
                lines[guest]['head'] = g_new_id
                lines[guest]['fmt'] = g_op['out_fmt']
                curr_shape = g_op['out_shape']

            # 3. Снова p последовательных операторов в каждой линии (между запутанностями)
            # НО: если это последняя итерация, мы не добавляем их здесь, 
            # а сделаем это в финальном блоке ниже.
            if t < m - 1:
                for i in range(k):
                    curr_n, curr_f = lines[i]['head'], lines[i]['fmt']
                    for _ in range(p):
                        candidates = self.get_candidates([curr_f], curr_shape, n_inputs=1)
                        if not candidates: return None
                        op = self.rng.choice(candidates)
                        new_id = self.add_node(op, [(curr_n, 0)])
                        curr_n, curr_f = new_id, op['out_fmt']
                        curr_shape = op['out_shape']
                    lines[i]['head'] = curr_n
                    lines[i]['fmt'] = curr_f

        # 4. Финальный отрезок (по условию p унарных операторов в каждой линии)
        for i in range(k):
            curr_n, curr_f = lines[i]['head'], lines[i]['fmt']
            for _ in range(p):
                candidates = self.get_candidates([curr_f], curr_shape, n_inputs=1)
                if not candidates: return None
                op = self.rng.choice(candidates)
                new_id = self.add_node(op, [(curr_n, 0)])
                curr_n, curr_f = new_id, op['out_fmt']
                curr_shape = op['out_shape']
            lines[i]['head'] = curr_n
            lines[i]['fmt'] = curr_f
            
        # 5. Схождение деревом
        frontier = [(lines[i]['head'], lines[i]['fmt']) for i in range(k)]
        return self._build_tree(frontier, curr_shape)

    # --- СБОРКА ---

    def try_build(self, structures, attempt=0):
        self.reset()
        input_shape = (N, 128)
        self.nodes.append({
            'id': 'i0', 'optype': 'input', 'label': 'In X',
            'shape': input_shape, 'shape_out': input_shape, 'out_fmt': 'f5', 'in_fmts': []
        })
        
        curr_node, curr_fmt = 'i0', 'f5'
        curr_shape = input_shape
        
        for struct in structures:
            if struct['type'] == 'line':
                res = self.structure_line(struct['n'], curr_node, curr_fmt, curr_shape)
            elif struct['type'] == 'barrel':
                res = self.structure_barrel(struct['n'], struct['k'], curr_node, curr_fmt, curr_shape)
            elif struct['type'] == 'net':
                res = self.structure_net(struct['k'], struct['m'], struct['p'], curr_node, curr_fmt, curr_shape)
                
            if res is None: 
                return False
            curr_node, curr_fmt, curr_shape = res
        return True

    def generate(self, structures, max_attempts=200):
        for attempt in range(max_attempts):
            if self.try_build(structures, attempt):
                return True
        return False

    def write_csv(self, path):
        with open(path, 'w', newline='', encoding='utf-8') as f:
            f.write('inputs\nid,label,shape\n')
            has_incoming = {e['dst'] for e in self.edges}
            for n in self.nodes:
                if n['id'] not in has_incoming:
                    f.write(f"{n['id']},{n['label']},[{ ' '.join(map(str, n['shape'])) }]\n")
            
            f.write('\nnodes\nid,optype,label,shape,shape_out\n')
            for n in self.nodes:
                if n['id'] == 'i0': continue
                f.write(f"{n['id']},{n['optype']},{n['label']},[{ ' '.join(map(str, n['shape'])) }],[{ ' '.join(map(str, n['shape_out'])) }]\n")
                
            f.write('\nedges\nsrc,dst\n')
            self.edges.sort(key=lambda x: (x['dst'], x['k']))
            for e in self.edges:
                f.write(f"{e['src']},{e['dst']}\n")

# ==========================================
# 3. MAIN И СБОРКА ПАПКИ
# ==========================================

def parse_settings(path):
    seed, output, structures = 42, 'gen', []
    with open(path, 'r', encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if not line: continue
            if line.startswith('seed:'): seed = int(line.split(':')[1].strip())
            elif line.startswith('output:'): output = line.split(':')[1].strip()
            else:
                parts = line.split('-')
                if parts[-1] == 'line': structures.append({'type': 'line', 'n': int(parts[0])})
                elif parts[-1] == 'barrel': structures.append({'type': 'barrel', 'n': int(parts[0]), 'k': int(parts[1])})
                elif parts[-1] == 'net': structures.append({'type': 'net', 'k': int(parts[0]), 'm': int(parts[1]), 'p': int(parts[2])})
    return seed, output, structures

def main():
    if not os.path.exists('generator_settings.txt'):
        print("Ошибка: нет generator_settings.txt")
        return
        
    seed, output_dir, structures = parse_settings('generator_settings.txt')
    print(f"Настройки: seed={seed}, output_dir={output_dir}, структуры={structures}")
    
    lib_dir = 'Operators Lib'
    if not os.path.exists(lib_dir): lib_dir = 'OperatorsLib'
    if not os.path.exists(lib_dir):
        print("Ошибка: не найдена папка с реализациями")
        return
        
    lib = load_library(lib_dir)
    conv = load_conversions('conversion.csv')
    
    print(f"Загружено {len(lib)} независимых реализаций.")
    
    gen = GraphGenerator(lib, conv, seed)
    if gen.generate(structures, max_attempts=200):
        # Создаем папку для результата
        if os.path.exists(output_dir):
            shutil.rmtree(output_dir)
        os.makedirs(output_dir)
        
        # 1. Записываем граф
        csv_path = os.path.join(output_dir, 'high-level-gen.csv')
        gen.write_csv(csv_path)
        print(f"Граф записан в {csv_path}")
        
        # 2. Копируем formats.csv и conversion.csv
        shutil.copy('formats.csv', os.path.join(output_dir, 'formats.csv'))
        shutil.copy('conversion.csv', os.path.join(output_dir, 'conversion.csv'))
        print("Скопированы formats.csv и conversion.csv")
        
        # 3. Копируем только нужные папки из Operators Lib
        new_lib_dir = os.path.join(output_dir, 'Operators Lib')
        os.makedirs(new_lib_dir)
        
        for folder in gen.used_folders:
            src_folder = os.path.join(lib_dir, folder)
            dst_folder = os.path.join(new_lib_dir, folder)
            shutil.copytree(src_folder, dst_folder)
            
        print(f"Скопировано {len(gen.used_folders)} папок с реализациями: {', '.join(gen.used_folders)}")
        print(f"\nГотово! Для запуска солвера передайте ему путь к папке '{output_dir}'.")
        
    else:
        print("Не удалось собрать граф за 200 попыток.")

if __name__ == '__main__':
    main()
