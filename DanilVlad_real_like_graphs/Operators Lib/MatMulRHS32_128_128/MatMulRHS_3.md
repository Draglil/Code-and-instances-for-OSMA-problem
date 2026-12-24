```mermaid
flowchart TD
style i0 fill:#896
    i0(["X </br> f2 </br> [32,128]"])
style out fill:#896
    out(["Output </br> f1 </br> [32,128]"])
    i1(["W  </br> [128,128]"])
    i2(["b  </br> [1,128]"])
    n0["DataCopy_2 </br> MTE1 </br> 38"]
    n1["DataCopy_0 </br> MTE1 </br> 165"]
    n2["mmad </br> CUBE </br> 143"]
    n3["DataCopy_5 </br> VEC </br> '? = DataCopy_L0C_UB[32, 128]'"]
    n4["BroadCastVecToMM </br> VEC </br> 16"]
    i1 -.-> n0
    i0 --> n1
    n0 --> n2
    n1 --> n2
    n2 --> n3
    i2 -.-> n4
    n4 --> n2
    n3 --> out
```