# std:win32

[包索引](../README.md) · [项目清单](Vyx.toml) · [完整用例](../../tests/stdlib_win32.vyx)

[DLL 加载](library.vyx)、[文本转换](text.vyx)和[系统接口](system.vyx)位于同一个包中。

在 `Vyx.toml` 的 `[dependencies]` 中加入 `win32 = "std:win32"`，再把 `"win32"` 加入目标的 `deps`。Windows 目标自动链接 Kernel32，所有系统调用由 Vyx 通过 `extern "system"` 直接绑定。

`supported()` 在 Windows 返回 `true`，在 Linux、Android、Darwin、FreeBSD 和 Wasm 返回 `false`。其他接口仅在 Windows 编译。跨平台程序请用 `@[platform(windows)]` 标记使用 Windows 接口的声明或模块。

## 加载 DLL

下面的 Windows x64 示例从系统 DLL 加载 `MulDiv`，成功时退出码为 42。

```vyx
module windows_client;
use std.win32;

fn run() -> Result<i32,WinError> {
    let lib = Library::system("kernel32.dll")?;
    let mul = lib.symbol::<i32,i32,i32,i32>("MulDiv")?;
    return Ok(mul(7,12,2));
}

fn main() -> i32 {
    return match run() { case Ok(value) => value, case Err(_) => 1 };
}
```

- `Library::system(name)` 只接受文件名，使用 `LOAD_LIBRARY_SEARCH_SYSTEM32`。加载自己的 DLL 时使用 `Library::open(path)` 并提供可信的绝对路径。此时还启用 `LOAD_LIBRARY_SEARCH_DLL_LOAD_DIR` 以便加载同目录依赖。搜索标志的具体语义见 [LoadLibraryExW](https://learn.microsoft.com/en-us/windows/win32/api/libloaderapi/nf-libloaderapi-loadlibraryexw)。
- `lib.path()?` 和 `executable_path()?` 分别取得已加载模块和当前程序的 UTF-8 路径。
- `lib.symbol::<R,Args...>(name)?` 按区分大小写的导出名获取函数。返回值可写作 `f(args...)` 或 `f.call(args...)`。每个 `Library` 拥有一份加载引用，析构时调用 `FreeLibrary`。符号共享借用所属库，最后一次使用前不能移走库，也不能从函数返回指向局部库的符号。
- [GetProcAddress](https://learn.microsoft.com/en-us/windows/win32/api/libloaderapi/nf-libloaderapi-getprocaddress) 不校验签名。调用方须确认导出项是函数，且返回类型、参数、布局和调用约定与 `cfn(Args...) -> R` 完全一致。32 位 x86 Windows 的 `stdcall` 函数应使用静态的 `extern "system"` 声明。

## 文本和错误

`to_utf16(text)?` 返回 `Vec<u16>`，`from_utf16(&units)?` 返回 `String`。转换使用显式长度，保留内嵌和末尾的零字符，不自动添加终止符。无配对的代理项会返回错误。DLL、符号和环境变量名称不能为空或含零字符。

失败通过 `Result<T,WinError>` 传递。用 `err.code` 读取原始错误码。用 `err.message()` 按需取得系统消息，找不到消息时返回包含错误码的文本。消息由 [FormatMessageW](https://learn.microsoft.com/en-us/windows/win32/api/winbase/nf-winbase-formatmessagew) 生成，忽略插入参数。自定义系统调用失败后应立即调用 `WinError::last()` 保存当前线程的错误码。

## 进程、环境和事件

- `process_id()` 和 `thread_id()` 返回当前进程和线程的 ID。`uptime_ms()` 返回系统启动以来的毫秒数，`sleep_ms(ms)` 让当前线程休眠。
- `environment(name)?` 用 `None` 表示变量不存在，用 `Some(s)` 表示存在，`s` 允许为空。`set_environment(name,value)?` 和 `remove_environment(name)?` 修改当前进程的环境，多个线程写入同一变量时请自行同步。
- `WinEvent::manual_reset()?` 创建手动复位事件，调用 `signal()?` 后保持有信号状态，直至 `reset()?`。`WinEvent::auto_reset()?` 创建自动复位事件，一次成功等待后清除信号。两者都可传入 `true` 设置初始信号，离开作用域时释放句柄。
- `event.wait()?` 无限等待。`event.wait_for(ms)?` 返回 `WaitStatus::Signaled` 或 `WaitStatus::Timeout`。传入 0 仅检查状态，传入保留的无限等待值 `0xffffffffu32` 返回参数错误。
