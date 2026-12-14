# std:math · 标量与定形状数值运算

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_math.vyx)

只依赖 `std:math` 即可使用标量数学函数和定形状运算。标量函数通过 Vyx C FFI 调用系统数学库，Linux 使用 libm，Windows 使用 CRT。额外的数值计算库按 SDK 包选择，链接项由包的 `Vyx.toml` 传递给最终目标。

| SDK 包 | 模块 | 链接库 | 主要接口 |
| --- | --- | --- | --- |
| `std:math` | `std.math` | 系统数学库 | 标量数学函数、`Vector`、`Matrix`、`Tensor` |
| [`std:numerics`](../numerics/README.md) | `std.numerics` | OpenBLAS、GSL、SLEEF | 统计、直线拟合、方程求根、特殊函数、BLAS 和 SIMD 逐元素函数 |
| [`std:fft`](../fft/README.md) | `std.fft` | FFTW 双精度 | 一维复数 `fft` 和 `ifft` |
| [`std:ode`](../ode/README.md) | `std.ode` | SUNDIALS 6 的 ARKODE 和串行 N_Vector | 非刚性常微分方程初值问题 `solve_ivp` |

## 基础标量数学

在项目中声明 `math = "std:math"` 并给目标添加 `deps = ["math"]` 后即可使用。

```vyx
module angles;
use std.math;

fn main() -> i32 {
    let angle = radians(30.0);
    let s = sin(angle);
    let c: f32 = cos(0.0f32);
    let t = tan(pi() / 4.0);
    let a = acos(0.5);
    let x = log(exp(2.0));
    if (!is_close(s, 0.5) || c != 1.0f32 || !is_close(t, 1.0)) { return 1; }
    if (!is_close(a, pi() / 3.0) || !is_close(x, 2.0)) { return 2; }
    0
}
```

下表中的函数都提供 `f32` 和 `f64` 重载。三角函数以弧度为单位，`atan2(y, x)` 保留象限信息。`log` 为自然对数。对接近零的值，可用 `expm1(x)` 和 `log1p(x)` 减少精度损失。

| 运算 | 函数 |
| --- | --- |
| 三角与反三角 | `sin`、`cos`、`tan`、`asin`、`acos`、`atan`、`atan2` |
| 双曲与反双曲 | `sinh`、`cosh`、`tanh`、`asinh`、`acosh`、`atanh` |
| 指数与对数 | `exp`、`exp2`、`expm1`、`log`、`log2`、`log10`、`log1p` |
| 幂与根 | `pow`、`cbrt`，另有内建 `sqrt` |
| 取整、余数与符号 | `floor`、`ceil`、`trunc`、`round`、`fmod`、`copysign` |

还有 `min`、`max`、`clamp`、`abs`、`lerp`、`pi()`、`radians`、`degrees`、`is_close`、`is_nan` 和 `is_finite`。浮点域错误沿用系统库行为，例如 `acos(2.0)` 和 `log(-1.0)` 得到 NaN，`log(0.0)` 得到负无穷。

## 数值计算项目示例

```toml
[project]
name = "calculation"
default = "app"

[dependencies]
math = "std:math"
numerics = "std:numerics"

[targets.app]
kind = "exe"
sources = ["main.vyx"]
deps = ["math", "numerics"]
```

```vyx
module calculation;
use std.math;
use std.numerics;

fn main() -> i32 {
    let a = Matrix<f64,2,3>::from([[1,2,3],[4,5,6]]);
    let x = Vector<f64,3>::from([1,0,1]);
    let y = gemv(&a, &x);
    let z = sin(&y);
    if (mean(&y) != 7.0 || !is_close(z.data[0], sin(4.0))) { return 1; }
    0
}
```

在项目目录执行 `vyxc run`。构建时要能找到对应的链接库，运行时要能加载其共享库及依赖。Linux 可用 `LIBRARY_PATH` 与 `LD_LIBRARY_PATH` 指定额外路径。Windows 可在开发者终端中将导入库目录和 DLL 目录分别加入 `LIB` 和 `PATH`。数值包不分发第三方二进制文件。

## 接口与约定

- `mean`、`variance`、`stddev`、`covariance` 和 `correlation` 接受 `Vector<f64,N>` 的共享借用。样本方差、标准差和协方差使用分母 `N - 1`，样本不足时返回 `None`。常量序列的相关系数也返回 `None`。两个输入必须等长。
- `linear_fit(&x, &y)` 拟合 `y = intercept + slope * x`，至少需要三个观测点及两个不同的横坐标。结果包含残差平方和、系数协方差矩阵和 `predict(x)`。对有限系数，`solve_quadratic(a,b,c)` 区分无实根、一个或两个不同实根，以及恒等式。另有 `hypot`、`erf`、`normal_cdf`、`bessel_j0`。
- `blas_dot`、`blas_norm`、`axpy(&mut y, alpha, &x)`、`gemv`、`gemm` 和 `gemm_into` 支持 `f32` 与 `f64`。使用 LP64 OpenBLAS 的 32 位尺寸参数和行主序，不要链接 ILP64 版本。`gemm_into(&mut c, &a, &b, alpha, beta)` 计算 `c = alpha * a * b + beta * c`，尺寸不匹配在编译期报错。`a.matmul(&b)` 保留编译器原有的 MLIR 路径。
- 加入 `std:numerics` 并导入 `std.numerics` 后，`sin`、`cos`、`tan`、`acos`、`exp`、`log`、`tanh` 还可接受借用的向量、矩阵和张量。聚合结果保留形状。SLEEF 使用 128 位向量入口，一批处理 2 个 `f64` 或 4 个 `f32`，余数走标量入口。两个模块共用同一组重载，传入单个浮点值仍调用系统数学库。
- `ComplexVector<N>::from_real(&x)` 补零虚部，`data[i]` 依次存放实部和虚部。`fft(&x)` 正变换不缩放，`ifft(&spectrum)` 逆变换除以 `N`。两者保留输入，计划创建失败返回 `None`。每次调用单独创建和释放计划，库内串行化计划管理。
- `solve_ivp(initial, start, end, rhs)` 使用 SUNDIALS 6 双精度、64 位索引的 ERKStep。回调接收时间和当前 `Vector<f64,N>`，返回同形状导数，可捕获环境。调用同步完成，结束前释放求解器、串行向量和上下文。默认相对容差为 `1e-9`，绝对容差为 `1e-12`。输入错误和求解失败返回 `Err(OdeError)`。

## 验收

`build.numeric_sdk` 默认在支持 128 位 C 向量的宿主上编译三个客户端，核对 LLVM 中的 SIMD 与标量调用并验证形状诊断。要实际链接和运行，在执行 CTest 前设置环境变量 `VYX_NUMERIC_TESTS=numerics,fft,ode`，也可以只列出已安装的包。对应的运行测试在 `tests/stdlib_numerics.vyx`、`tests/stdlib_fft.vyx` 和 `tests/stdlib_ode.vyx`。
