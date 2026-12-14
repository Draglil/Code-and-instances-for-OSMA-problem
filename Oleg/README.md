# Расписание операций OSMA

Нужен Python 3.10 или новее. Команды выполняются из корня репозитория.

```bash
python3 -m pip install -r Oleg/requirements.txt
python3 Oleg/genetic_solver.py Oleg/graph_examples/rnn-t3.csv --verify --output rnn.json
```

Эвристика выбирает реализации операций и расставляет инструкции и конверсии по времени. Цель — уменьшить makespan, время окончания последней операции в тактах. В поколении из 64 особей 8 лучших переходят дальше, 53 получаются скрещиванием, 3 — мутацией.

По умолчанию поиск идёт до 300 секунд, `--seed` равен 0. Можно задать `--time-limit 30` в секундах или `--generations 100` в поколениях. Ключ `--verify` проверяет расписание в CP-SAT. В JSON записываются выбранные реализации, времена инструкций и конверсий, начальный и лучший makespan.

## Примеры

| Граф | Размер | CSV |
| --- | --- | --- |
| RNN | 3, 6, 36 шагов | [3](graph_examples/rnn-t3.csv), [6](graph_examples/rnn-t6.csv), [36](graph_examples/rnn-t36.csv) |
| Четыре ветви | 3, 4, 16 слоёв | [3](graph_examples/mix-w4-d3.csv), [4](graph_examples/mix-w4-d4.csv), [16](graph_examples/mix-w4-d16.csv) |

За 300 секунд поиска получены расписания для двух примеров — [RNN, 3 шага — 4357 тактов](results/rnn-t3.json), [четыре ветви, 3 слоя — 10820 тактов](results/mix-w4-d3.json).

Для этих CSV используются общие реализации и таблицы из `LBN_graph_generator` и реализация ReLU из `Oleg/operators`. Для графов Леонида программа читает `Operators Lib`, `formats.csv` и `conversion.csv` рядом с графом.

```bash
python3 Oleg/genetic_solver.py LBN_graph_generator/gen_5-4/high-level-gen.csv --verify
```

Свои пути можно передать после графа в том же порядке.

```bash
python3 Oleg/genetic_solver.py graph.csv "Operators Lib" formats.csv conversion.csv
```

## Генераторы

```bash
python3 Oleg/generate_rnn.py --rnn-steps 3 6 36
python3 Oleg/generate_encoder_decoder.py --depth 1 6 36
```

Без аргументов оба генератора используют размеры 1, 6 и 36. CSV и схемы PNG записываются в `Oleg/graph_examples/`. Другую папку задаёт `--output`.

## Схема графа из CSV

```bash
python3 Oleg/figures.py LBN_graph_generator/gen_5-4/high-level-gen.csv --output gen_5-4.png
```

Команда сохраняет схему в `gen_5-4.png`. Можно передать путь к любому CSV графа OSMA с разделами `inputs`, `nodes` и `edges`. Если опустить `--output`, PNG появится рядом с CSV под тем же именем. Для отрисовки нужен только Pillow (`python3 -m pip install "Pillow>=10.1"`).
