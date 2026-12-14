# OPDAG fission result

```mermaid
flowchart
    N_n1["n1 MatMulRHS<br/>режим 3"]
    N_n2["n2 MatMulRHS<br/>режим 3"]
    N_n3["n3 MatMulRHS<br/>режим 3"]
    N_n4["n4 LayerNorm<br/>режим 0"]
    N_n5["n5 LayerNorm<br/>режим 0"]
    N_n6["n6 MatMulRHS<br/>режим 0"]
    N_n7["n7 Add<br/>режим 5"]
    N_n8["n8 Add<br/>режим 141"]
    N_n9["n9 MatMulRHS<br/>режим 0"]
    N_n10["n10 MatMulRHS<br/>режим 0"]
    N_n11["n11 MatMulRHS<br/>режим 0"]
    N_n12["n12 MatMulRHS<br/>режим 0"]
    N_n13["n13 MatMulRHS<br/>режим 0"]
    N_n14["n14 LayerNorm<br/>режим 0"]
    N_n15["n15 Add<br/>режим 54"]
    N_n16["n16 Add<br/>режим 15"]
    N_n17["n17 MatMulRHS<br/>режим 0"]
    N_n18["n18 MatMulRHS<br/>режим 0"]
    N_n19["n19 MatMulRHS<br/>режим 0"]
    N_n20["n20 MatMulRHS<br/>режим 0"]
    N_n21["n21 MatMulRHS<br/>режим 0"]
    N_n22["n22 MatMulRHS<br/>режим 0"]
    N_n23["n23 Add<br/>режим 127"]
    N_n24["n24 Add<br/>режим 42"]
    N_i0["i0<br/>ff5"]
    N_i0 -->|"f5->f2 (MTE2)"| N_n1
    N_i0 -->|"f5->f2 (MTE2)"| N_n2
    N_i0 -->|"f5->f2 (MTE2)"| N_n3
    N_n1 -->|f1| N_n4
    N_n2 -->|f1| N_n5
    N_n3 -->|"f1->f3 (MTE3)"| N_n6
    N_n4 -->|f0| N_n7
    N_n5 -->|f0| N_n7
    N_n6 -->|"f1->f3 (MTE3)"| N_n8
    N_n7 -->|f5| N_n8
    N_n8 -->|f3| N_n9
    N_n8 -->|f3| N_n10
    N_n8 -->|f3| N_n11
    N_n9 -->|"f1->f3 (MTE3)"| N_n12
    N_n10 -->|"f1->f3 (MTE3)"| N_n13
    N_n11 -->|f1| N_n14
    N_n13 -->|f1| N_n15
    N_n12 -->|"f1->f3 (MTE3)"| N_n15
    N_n14 -->|f0| N_n16
    N_n15 -->|"f0->f2 (MTE3)"| N_n16
    N_n16 -->|f3| N_n17
    N_n16 -->|f3| N_n18
    N_n16 -->|f3| N_n19
    N_n17 -->|"f1->f3 (MTE3)"| N_n20
    N_n18 -->|"f1->f3 (MTE3)"| N_n21
    N_n19 -->|"f1->f3 (MTE3)"| N_n22
    N_n20 -->|"f1->f3 (MTE3)"| N_n23
    N_n21 -->|"f1->f3 (MTE3)"| N_n23
    N_n22 -->|f1| N_n24
    N_n23 -->|f1| N_n24

    classDef inp fill:#cfe8ff,stroke:#1f77b4,color:#000;
    classDef op  fill:#ffe6cc,stroke:#ff7f0e,color:#000;
    class N_i0 inp;
    class N_n1 op;
    class N_n2 op;
    class N_n3 op;
    class N_n4 op;
    class N_n5 op;
    class N_n6 op;
    class N_n7 op;
    class N_n8 op;
    class N_n9 op;
    class N_n10 op;
    class N_n11 op;
    class N_n12 op;
    class N_n13 op;
    class N_n14 op;
    class N_n15 op;
    class N_n16 op;
    class N_n17 op;
    class N_n18 op;
    class N_n19 op;
    class N_n20 op;
    class N_n21 op;
    class N_n22 op;
    class N_n23 op;
    class N_n24 op;
```
