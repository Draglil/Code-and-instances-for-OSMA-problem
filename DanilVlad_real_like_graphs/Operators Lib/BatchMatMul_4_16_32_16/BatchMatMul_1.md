```mermaid
flowchart TD
style i0 fill:#896
    i0(["W </br> f2 </br> [128,16]"])
style i1 fill:#896
    i1(["X </br> f3 </br> [16,128]"])
style out fill:#896
    out(["Output </br> f1 </br> [64,16]"])
    n0["DataCopy_8 </br> MTE1 </br> 45"]
    n1["DataCopy_1 </br> MTE1 </br> 24"]
    n2["mmad_x4 </br> CUBE </br> 68"]
    n3["DataCopy_5 </br> VEC </br> 14"]
    i0 --> n0
    i1 --> n1
    n0 --> n2
    n1 --> n2
    n2 --> n3
    n3 --> out
```
