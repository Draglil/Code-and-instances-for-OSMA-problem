```mermaid
flowchart TD
style i0 fill:#896
    i0(["X </br> f0 </br> [16,128]"])
style out fill:#896
    out(["Out </br> f0 </br> [16,128]"])
    i1(["Gamma  </br> [1,128]"])
    i2(["Beta  </br> [1,128]"])
    n0["WholeReduceSum_flat </br> VEC </br> 104"]
    n1["Adds_x2 </br> VEC </br> 28"]
    n2["Transpose </br> VEC </br> 20"]
    n3["Axpy_flat </br> VEC </br> 62"]
    n4["Muls_flat </br> VEC </br> 20"]
    n5["Mul_flat </br> VEC </br> 44"]
    n6["WholeReduceSum_flat </br> VEC </br> 104"]
    n7["Add_flat </br> VEC </br> 16"]
    n8["Sqrt_flat </br> VEC </br> 135"]
    n9["Div_flat </br> VEC </br> 21"]
    n10["Duplicate </br> VEC </br> 11"]
    n11["Adds_x2 </br> VEC </br> 28"]
    n12["Transpose </br> VEC </br> 20"]
    n13["Mul_flat_small </br> VEC </br> 41"]
    n14["FusedMulAdd_flat </br> VEC </br> 123"]
    i0 --> n0
    n0 --> n1
    n1 --> n2
    n2 --> n3
    n3 --> n4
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
    i1 -.-> n14
    i2 -.-> n14
    n14 --> out
```