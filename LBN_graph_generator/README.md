*Created by Leonid Ivanchenko*  

## Description
Here you can find a LBN graph generator that builds instance tasks based on data about possible formats, conversions and operator implementations. Also presented here are some instances built using the LBN generator.

## Content
1. `Operators Lib/` — a library of operator implementations (IDAGs) stored as CSV files.
2. `README.md` — project documentation describing structures and usage instructions.
3. `conversion.csv` — a table of allowed format conversions between operators.
4. `formats.csv` — a reference of data formats (mapping to NPU memory types).
5. `generator.py` — a script for automatically assembling an OPDAG based on specified structures.
6. `generator_settings.txt` — a configuration file (seed, output directory, list of structures).
7. `high-level.csv` — a reference example of a high-level graph (Transformer graph).
8. `visualize_graph.py` — a script for visualizing the generated graph (builds a DAG and prints statistics).

## Structures
Let's define several basic structures from which the generator will assemble the final graph.

### 1. n-line
n-line is a chain of n consecutive vertices. You can see an example of such a graph in the *gen-line* folder.
### 2. n-k-barrel
n-k-barrel is a structure built according to the following algorithm:  
a) Set the initial vertex, create k pieces of n-lines  
b) Draw arcs from the initial vertex to the first vertices of the constructed lines  
c) Reduce the ends of the lines using a binary tree to one vertex with a binary input  

### 3. k-m-p-net is a structure built according to the following algorithm:  
a) Set the initial vertex, create k pieces of p-lines  
b) Draw arcs from the initial vertex to the first vertices of the constructed lines  
c) Repeat m times:  
   - Split the lines into pairs with a shift  
   - In each pair, add a binary operator that takes the current ends of both lines. This operator becomes the new end of only one line (the host)  
   - For the other line (the guest), add a unary operator to its current end to maintain balance  
   - If it is not the last iteration, add p consecutive vertices to each line  
   
d) Add p consecutive vertices to each line  
e) Reduce the ends of the lines using a binary tree to one vertex with a binary input  

> For implementation details (such as format compatibility and backtracking), please refer to the structure_net method in generator.py.

## Settings file (`generator_settings.txt`)

The generator is controlled by a simple text file named `generator_settings.txt`. It defines the seed for the random number generator, the output directory, and the list of structures to be assembled sequentially.

### Global settings
The first lines of the file contain global parameters:
```text
seed: 42
output: gen
```
- `seed` — an integer seed for the random generator. Changing it produces different graph topologies and operator choices.
- `output` — the name of the folder where the generated graph and the required library implementations will be saved.

### Structures
After the global settings, list the structures you want to connect sequentially, one per line. The output of each structure becomes the input for the next one.

### Example file
```text
seed: 42
output: gen

5-line
3-2-barrel
2-2-1-net
```

## Generator (`generator.py`)

The generator is a script that automatically assembles a high-level operator graph (OPDAG) based on a given sequence of structures. It uses the available operator implementations (IDAGs) and format conversion rules to ensure that all connections in the graph are valid.

### Inputs
The generator requires the following files and folders in the working directory:
- `Operators Lib/` — a folder with subfolders for each operator type and shape. Each subfolder contains one or more CSV files representing different implementations (IDAGs).
- `conversion.csv` — a table of allowed format conversions (input format, output format, shape, latency, EU).
- `formats.csv` — a mapping of format IDs to memory storage types (e.g., `f0` → `UB`).
- `generator_settings.txt` — the settings file described above.

### Outputs
After a successful run, the generator creates an output folder (specified in the settings, by default `gen/`) containing:
- `high-level-gen.csv` — the generated OPDAG in the same format as the input `high-level.csv`.
- `formats.csv` and `conversion.csv` — copies of the original files.
- `Operators Lib/` — a subset of the original library, containing **only** the operator folders that are actually used in the generated graph.

This isolated folder can be passed directly to the CP-SAT solver, avoiding errors from unused operators.

### Key Features
- **Sequential assembly:** Structures are connected one after another. The output of the previous structure becomes the input for the next one.
- **Format and shape compatibility:** Before adding an operator, the generator checks whether its input format can be connected to the current output format (either directly or via a conversion from `conversion.csv`). It also ensures that the shape of the operator is compatible with the current tensor shape.
- **Backtracking:** If a structure cannot be built with the current random choices (e.g., no compatible operator exists or a binary tree cannot be formed), the generator aborts the attempt and restarts from scratch with new random choices. This is repeated up to a maximum number of attempts (default: 200).
- **Randomized selection:** Among all valid operator candidates, the generator picks one at random. This allows generating diverse graphs even with the same structure settings (controlled by the `seed`).
