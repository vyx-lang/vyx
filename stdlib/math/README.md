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

## 只使用标准矩阵（不需要额外 BLAS 库）

最小清单中声明依赖并把它添加到目标的 `deps`：

```toml
[dependencies]
math = "std:math"

[targets.app]
kind = "exe"
sources = ["src/main.vyx"]
deps = ["math"]
```

```vyx
module app;
use std.math;

fn main() -> i32 {
    let a = Matrix<f64,2,2>::from([[1,2],[3,4]]);
    let b = Matrix<f64,2,2>::from([[5,6],[7,8]]);
    let c = a.matmul(&b);
    if (c.data[0][0] != 19.0 || c.data[0][1] != 22.0 ||
        c.data[1][0] != 43.0 || c.data[1][1] != 50.0) { return 1; }
    return 0;
}
```

`Matrix<T,R,C>` 是 `std.math` 导出的带尺寸泛型的结构，底层使用内建 `matrix<T,R,C>`。输入 `Ma` 可获得 Matrix 类型及构造补全；如果 `use std.math;` 尚未加入目标的 SDK 依赖，语言服务器明确提示清单缺失。完整的 BLAS、统计和逐元素数学库才需要再声明 `std:numerics`。

### 矩阵实例、关联函数与补全

`Matrix<f32,3,3>::` 提供真实关联函数 `from(...)`、`zeros()`；`mat.` 提供该具体实例的 `data`、`rows()`、`cols()`、`len()`、`at(i,j)`、`index(i)`、`transpose()`、`matmul(&rhs)`、`reshape::<M,N>()`、`norm()` 等。只有可变实例/独占引用或符合语言规则的临时值才允许 `*_mut` 方法。非方矩阵的形状也在方法签名中代入，例如 `Matrix<f32,2,3>` 的 `transpose` 返回 `Matrix<f32,3,2>`，`matmul` 接受 `&Matrix<f32,3,K>` 并返回 `Matrix<f32,2,K>`。

矩阵暂未提供 `print()` 实例方法。控制台可以使用语言真实内建 `print` 与元素插值：

```vyx
let mat = Matrix<f32,3,3>{data:[[1,2,3],[4,5,6],[7,8,9]]};
print("${*mat.at(0,0)} ${*mat.at(0,1)} ${*mat.at(0,2)}\n");
```

在 IDE 中输入 `mat.` 或 `Matrix<f32,3,3>::` 可获具体类型的成员列表；支持 snippet 的客户端可以直接填完 `matmul` 或 `reshape` 调用参数。已有的括号或显式泛型后缀不会重复插入。
### UFCS、整数范围与固定精度格式化

Vyx 的 UFCS 可将自由函数第一参数写为接收者：`fn to_string(m: Matrix<f32,3,3>) -> String` 定义后，可用 `mat.to_string()`；真实同名方法优先。`&mat.to_string()` 借用的是调用返回的临时 String，而不是把 `mat` 自动改成引用；编译器仍检查返回借用不能逃出临时生命周期。

```vyx
use std.math;
fn to_string(m:Matrix<f32,3,3>) -> String {
    var result=String::new();
    for i in 0..3 {
        for j in 0..3 {
            result += &format!("{:.2} ",m.data[i][j]);
        }
        result += "\n";
    }
    return result;
}
```

`a..b` 在 `for ... in` 中是半开整数范围（包含 a，不含 b）；两个端点按顺序仅计算一次，倒序/空范围不执行。`format!` 是受检的格式字面量表达式，返回拥有内存的 String，支持顺序 `{}`、浮点固定小数精度 `{:.N}`（0..32）、`{{` 和 `}}` 转义；非字面量、参数数量或类型不匹配、其他格式指定符直接诊断，不是通用 Rust 宏机制。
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
