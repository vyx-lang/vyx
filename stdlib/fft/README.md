# std:fft · 一维复数变换

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_fft.vyx)

在目标中加入 `std:math` 和 `std:fft`，导入 `std.math` 和 `std.fft`。需要目标平台的双精度 FFTW，链接库名为 `fftw3`。

[ComplexVector](fft.vyx) 用编译期维度指定采样点数。从实数序列开始时，可用 `let x = ComplexVector<4>::from_real(&real);` 将 `Vector<f64,4>` 转换为复数输入。`fft(&x)` 和 `ifft(&spectrum)` 借用输入并返回可选结果，调用方应处理 `None`。逆变换会按长度归一化。

[往返用例](../../tests/stdlib_fft.vyx)同时核对频域分量和逆变换。安装原生库后，设置 `VYX_NUMERIC_TESTS=fft` 再运行 [build.numeric_sdk](../math/README.md#验收)。
