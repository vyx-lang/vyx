# std:numerics · 统计、拟合与线性代数

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_numerics.vyx)

在目标中加入 `std:math` 和 `std:numerics`，导入 `std.math` 和 `std.numerics`。按照[完整项目示例](../math/README.md#数值计算项目示例)配置目标库。需要 LP64 OpenBLAS、GSL 和 SLEEF，运行程序时也要能加载对应的动态库。

- [统计](statistics.vyx)接受 `Vector<f64,N>` 的共享借用。`variance`、`stddev`、`covariance` 使用样本分母 `N - 1`，样本不足时返回 `None`。
- [拟合](fit.vyx)中的 `linear_fit(&x,&y)` 返回可选的直线参数。`solve_quadratic` 区分实根数量和恒等式。
- [BLAS](blas.vyx)通过 `gemv` 和 `gemm` 计算矩阵向量积与矩阵积。行列数来自类型，尺寸不一致会在编译期报错。
- [SIMD](simd.vyx)提供逐元素运算。`sin(&v)` 返回与输入形状相同的值。只需标量函数和定形状容器时，可单独使用 [std:math](../math/README.md)。
