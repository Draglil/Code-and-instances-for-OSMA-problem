```mermaid
flowchart TD
style i0 fill:#896
    i0(["X </br> f1 </br> [32,128]"])
style out fill:#896
    out(["Out </br> f0 </br> [32,128]"])
    i1(["Averaging \</br> matrix  </br> [128,128]"])
    i2(["Gamma  </br> [1,128]"])
    i3(["Beta  </br> [1,128]"])
    n0["DataCopy_7 </br> MTE3 </br> 48"]
    n1["DataCopy_3 </br> MTE1 </br> 38"]
    n2["mmad </br> CUBE </br> 143"]
    n3["DataCopy_2 </br> MTE1 </br> 86"]
    n4["DataCopy_5 </br> VEC </br> '? = DataCopy_L0C_UB[32, 128]'"]
    n5["Adds_Nz_nD </br> VEC </br> 283"]
    n6["Mul_flat </br> VEC </br> 76"]
    n7["WholeReduceSum_flat </br> VEC </br> 184"]
    n8["Add_flat </br> VEC </br> '? = Add_flat[32]'"]
    n9["Sqrt_flat </br> VEC </br> 135"]
    n10["Div_flat </br> VEC </br> 21"]
    n11["Duplicate </br> VEC </br> 11"]
    n12["Adds_x2 </br> VEC </br> 28"]
    n13["Transpose </br> VEC </br> 20"]
    n14["Mul_flat_small </br> VEC </br> 71"]
    n15["FusedMulAdd_flat </br> VEC </br> 235"]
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
    n9 --> n10
    n11 --> n10
    n10 --> n12
    n12 --> n13
    n13 --> n14
    n5 --> n14
    n14 --> n15
    i2 -.-> n15
    i3 -.-> n15
    n15 --> out
```