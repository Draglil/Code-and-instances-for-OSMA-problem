```mermaid
flowchart TD
style i0 fill:#896
    i0(["X </br> f1 </br> [32,128]"])
style out fill:#896
    out(["Out </br> f1 </br> [32,128]"])
    i1(["Averaging \</br> matrix  </br> [128,128]"])
    i2(["Gamma  </br> [1,128]"])
    i3(["Beta  </br> [1,128]"])
    n0["DataCopy_7 </br> MTE3 </br> 48"]
    n1["DataCopy_3 </br> MTE1 </br> 38"]
    n2["mmad </br> CUBE </br> 143"]
    n3["DataCopy_2 </br> MTE1 </br> 86"]
    n4["DataCopy_5 </br> VEC </br> '? = DataCopy_L0C_UB[32, 128]'"]
    n5["Mul_flat </br> VEC </br> 76"]
    n6["WholeReduceSum_Nz </br> VEC </br> 287"]
    n7["Adds_flat </br> VEC </br> '? = Adds_flat[32]'"]
    n8["Sqrt_flat </br> VEC </br> 135"]
    n9["Div_flat </br> VEC </br> 21"]
    n10["Duplicate </br> VEC </br> 11"]
    n11["Adds_x2 </br> VEC </br> 28"]
    n12["Transpose </br> VEC </br> 20"]
    n13["Mul_Nz </br> VEC </br> 307"]
    n14["FusedMulAdd_Nz </br> VEC </br> 295"]
    i0 --> n0
    n0 --> n1
    n1 --> n2
    i1 -.-> n3
    n3 --> n2
    n2 --> n4
    n4 --> n5
    n5 --> n6
    n6 --> n7
    n7 --> n8
    n8 --> n9
    n10 --> n9
    n9 --> n11
    n11 --> n12
    n12 --> n13
    n4 --> n13
    n13 --> n14
    i2 -.-> n14
    i3 -.-> n14
    n14 --> out
```