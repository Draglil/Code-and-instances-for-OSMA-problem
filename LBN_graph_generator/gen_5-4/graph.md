# OPDAG fission result

```mermaid
flowchart
    N_n1["n1 MatMulRHS<br/>режим 3"]
    N_n2["n2 MatMulRHS<br/>режим 3"]
    N_n3["n3 MatMulRHS<br/>режим 3"]
    N_n4["n4 MatMulRHS<br/>режим 3"]
    N_n5["n5 LayerNorm<br/>режим 0"]
    N_n6["n6 MatMulRHS<br/>режим 0"]
    N_n7["n7 LayerNorm<br/>режим 0"]
    N_n8["n8 LayerNorm<br/>режим 0"]
    N_n9["n9 LayerNorm<br/>режим 1"]
    N_n10["n10 MatMulRHS<br/>режим 0"]
    N_n11["n11 MatMulRHS<br/>режим 3"]
    N_n12["n12 MatMulRHS<br/>режим 3"]
    N_n13["n13 LayerNorm<br/>режим 1"]
    N_n14["n14 MatMulRHS<br/>режим 0"]
    N_n15["n15 LayerNorm<br/>режим 0"]
    N_n16["n16 LayerNorm<br/>режим 0"]
    N_n17["n17 MatMulRHS<br/>режим 3"]
    N_n18["n18 MatMulRHS<br/>режим 0"]
    N_n19["n19 MatMulRHS<br/>режим 3"]
    N_n20["n20 MatMulRHS<br/>режим 3"]
    N_n21["n21 Add<br/>режим 47"]
    N_n22["n22 Add<br/>режим 47"]
    N_n23["n23 Add<br/>режим 212"]
    N_i0["i0<br/>ff5"]
    N_i0 -->|"f5->f2 (MTE2)"| N_n1
    N_i0 -->|"f5->f2 (MTE2)"| N_n2
    N_i0 -->|"f5->f2 (MTE2)"| N_n3
    N_i0 -->|"f5->f2 (MTE2)"| N_n4
    N_n1 -->|f1| N_n5
    N_n2 -->|"f1->f3 (MTE3)"| N_n6
    N_n3 -->|f1| N_n7
    N_n4 -->|f1| N_n8
    N_n5 -->|f0| N_n9
    N_n6 -->|"f1->f3 (MTE3)"| N_n10
    N_n7 -->|"f0->f2 (MTE3)"| N_n11
    N_n8 -->|"f0->f2 (MTE3)"| N_n12
    N_n9 -->|f0| N_n13
    N_n10 -->|"f1->f3 (MTE3)"| N_n14
    N_n11 -->|f1| N_n15
    N_n12 -->|f1| N_n16
    N_n13 -->|"f0->f2 (MTE3)"| N_n17
    N_n14 -->|"f1->f3 (MTE3)"| N_n18
    N_n15 -->|"f0->f2 (MTE3)"| N_n19
    N_n16 -->|"f0->f2 (MTE3)"| N_n20
    N_n17 -->|f1| N_n21
    N_n18 -->|f1| N_n21
    N_n19 -->|f1| N_n22
    N_n20 -->|f1| N_n22
    N_n22 -->|f5| N_n23
    N_n21 -->|f5| N_n23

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
```
