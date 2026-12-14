# std:ode · 常微分方程初值问题

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_ode.vyx)

在目标中加入 `std:math` 和 `std:ode`，导入 `std.math` 和 `std.ode`。需要 SUNDIALS 6 的 `sundials_arkode` 和 `sundials_nvecserial`。

[solve_ivp](ode.vyx) 求解非刚性初值问题。调用 `solve_ivp(initial, t0, t1, rhs)`，其中 `initial` 是 `Vector<f64,N>`，回调接收当前时间和状态，返回同一维度的导数向量。回调可以是具名函数或捕获参数的闭包。用 `match` 处理成功状态和错误，检查传入的相对与绝对容差。

[振子和衰减用例](../../tests/stdlib_ode.vyx)演示两种回调与非法容差。安装原生库后，设置 `VYX_NUMERIC_TESTS=ode` 再运行 [build.numeric_sdk](../math/README.md#验收)。
