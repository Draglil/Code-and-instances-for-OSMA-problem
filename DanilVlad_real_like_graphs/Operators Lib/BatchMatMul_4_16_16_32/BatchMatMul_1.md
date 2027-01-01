```mermaid
flowchart TD
style i0 fill:#896
    i0(["W </br> f2 </br> [16,128]"])
style i1 fill:#896
    i1(["X </br> f3 </br> [64,16]"])
style out fill:#896
    out(["Output </br> f1 </br> [16,128]"])
    n0["DataCopy_8 </br> MTE1 </br> 47"]
    n1["DataCopy_1 </br> MTE1 </br> 23"]
    n2["mmad_x4 </br> CUBE </br> 72"]
    n3["DataCopy_5 </br> VEC </br> 16"]
    i0 --> n0
    i1 --> n1
    n0 --> n2
    n1 --> n2
    n2 --> n3
    n3 --> out
```
