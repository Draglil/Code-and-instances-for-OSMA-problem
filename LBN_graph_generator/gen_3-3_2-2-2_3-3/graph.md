# OPDAG fission result

```mermaid
flowchart
    N_n1["n1 MatMulRHS<br/>режим 3"]
    N_n2["n2 MatMulRHS<br/>режим 3"]
    N_n3["n3 MatMulRHS<br/>режим 3"]
    N_n4["n4 LayerNorm<br/>режим 0"]
    N_n5["n5 LayerNorm<br/>режим 0"]
    N_n6["n6 MatMulRHS<br/>режим 0"]
    N_n7["n7 LayerNorm<br/>режим 1"]
    N_n8["n8 MatMulRHS<br/>режим 3"]
    N_n9["n9 LayerNorm<br/>режим 0"]
    N_n10["n10 Add<br/>режим 6"]
    N_n11["n11 Add<br/>режим 0"]
    N_n12["n12 MatMulRHS<br/>режим 3"]
    N_n13["n13 MatMulRHS<br/>режим 0"]
    N_n14["n14 LayerNorm<br/>режим 1"]
    N_n15["n15 LayerNorm<br/>режим 1"]
    N_n16["n16 Add<br/>режим 39"]
    N_n17["n17 LayerNorm<br/>режим 1"]
    N_n18["n18 MatMulRHS<br/>режим 0"]
    N_n19["n19 LayerNorm<br/>режим 0"]
    N_n20["n20 MatMulRHS<br/>режим 3"]
    N_n21["n21 MatMulRHS<br/>режим 0"]
    N_n22["n22 Add<br/>режим 36"]
    N_n23["n23 LayerNorm<br/>режим 1"]
    N_n24["n24 LayerNorm<br/>режим 1"]
    N_n25["n25 LayerNorm<br/>режим 1"]
    N_n26["n26 MatMulRHS<br/>режим 3"]
    N_n27["n27 MatMulRHS<br/>режим 0"]
    N_n28["n28 Add<br/>режим 108"]
    N_n29["n29 LayerNorm<br/>режим 1"]
    N_n30["n30 LayerNorm<br/>режим 1"]
    N_n31["n31 LayerNorm<br/>режим 1"]
    N_n32["n32 MatMulRHS<br/>режим 3"]
    N_n33["n33 MatMulRHS<br/>режим 3"]
    N_n34["n34 LayerNorm<br/>режим 1"]
    N_n35["n35 LayerNorm<br/>режим 0"]
    N_n36["n36 MatMulRHS<br/>режим 0"]
    N_n37["n37 MatMulRHS<br/>режим 3"]
    N_n38["n38 Add<br/>режим 23"]
    N_n39["n39 Add<br/>режим 191"]
    N_i0["i0<br/>ff5"]
    N_i0 -->|"f5->f2 (MTE2)"| N_n1
    N_i0 -->|"f5->f2 (MTE2)"| N_n2
    N_i0 -->|"f5->f2 (MTE2)"| N_n3
    N_n1 -->|f1| N_n4
    N_n2 -->|f1| N_n5
    N_n3 -->|"f1->f3 (MTE3)"| N_n6
    N_n4 -->|f0| N_n7
    N_n5 -->|"f0->f2 (MTE3)"| N_n8
    N_n6 -->|f1| N_n9
    N_n7 -->|f0| N_n10
    N_n8 -->|f1| N_n10
    N_n9 -->|f0| N_n11
    N_n10 -->|f0| N_n11
    N_n11 -->|"f0->f2 (MTE3)"| N_n12
    N_n12 -->|"f1->f3 (MTE3)"| N_n13
    N_n11 -->|f0| N_n14
    N_n14 -->|f0| N_n15
    N_n13 -->|f1| N_n16
    N_n15 -->|f0| N_n16
    N_n15 -->|f0| N_n17
    N_n16 -->|f3| N_n18
    N_n18 -->|f1| N_n19
    N_n17 -->|"f0->f2 (MTE3)"| N_n20
    N_n20 -->|"f1->f3 (MTE3)"| N_n21
    N_n21 -->|f1| N_n22
    N_n19 -->|f0| N_n22
    N_n19 -->|f0| N_n23
    N_n23 -->|f0| N_n24
    N_n24 -->|f0| N_n25
    N_n22 -->|"f0->f2 (MTE3)"| N_n26
    N_n26 -->|"f1->f3 (MTE3)"| N_n27
    N_n27 -->|"f1->f3 (MTE3)"| N_n28
    N_n25 -->|f0| N_n28
    N_n28 -->|f0| N_n29
    N_n28 -->|f0| N_n30
    N_n28 -->|f0| N_n31
    N_n29 -->|"f0->f2 (MTE3)"| N_n32
    N_n30 -->|"f0->f2 (MTE3)"| N_n33
    N_n31 -->|f0| N_n34
    N_n32 -->|f1| N_n35
    N_n33 -->|"f1->f3 (MTE3)"| N_n36
    N_n34 -->|"f0->f2 (MTE3)"| N_n37
    N_n35 -->|f0| N_n38
    N_n36 -->|"f1->f3 (MTE3)"| N_n38
    N_n38 -->|f5| N_n39
    N_n37 -->|f1| N_n39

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
    class N_n25 op;
    class N_n26 op;
    class N_n27 op;
    class N_n28 op;
    class N_n29 op;
    class N_n30 op;
    class N_n31 op;
    class N_n32 op;
    class N_n33 op;
    class N_n34 op;
    class N_n35 op;
    class N_n36 op;
    class N_n37 op;
    class N_n38 op;
    class N_n39 op;
```
