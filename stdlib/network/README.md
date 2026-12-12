# std.network

项目加入 `std:network`，按需加上 `std:collections` 和 `std:tasks`。链接 OpenSSL 的 ssl 和 crypto，Windows 使用 libssl 和 libcrypto。支持 Windows Winsock 与 Linux 套接字，主机参数接受 IPv4、IPv6 地址或 DNS 名。DNS 解析是同步的。监听端口 0 由系统分配，用 `local_addr()?.port()` 读取。

```vyx
use std.network;
fn echo(client: TcpStream) -> Result<(),NetError> {
    var socket = client;
    let message = socket.read(4096)?;
    return socket.write_all(&message);
}
fn dispatch(client: TcpStream) -> ConnectionJob {
    return [client]() { echo(client) };
}
fn run() -> Result<(),NetError> {
    let listener = TcpListener::bind("127.0.0.1", 8000)?;
    var jobs = NetworkLoop::new(4, 128)?;
    return jobs.serve(&listener, 100, dispatch);
}
```

`TcpStream::connect(host, port)` 或 `connect_timeout(host, port, ms)` 打开连接。`read(limit)` 返回一段字节，空向量表示 EOF。`read_exact(n)` 提前读到 EOF 会报错。单次读取上限为 16 MiB。`write_str` 接受 UTF-8，`write_all` 接受字节向量。`UdpSocket::bind` 返回数据报套接字，用 `resolve` 取得目的地址，再调用 `send_to`。用 `recv_from` 取得带来源地址的完整数据报，允许空报文。套接字随所有者释放，默认读写超时 30 秒，用 `set_timeout(ms)` 修改。超时可用 `NetError.timeout()` 区分。

同步调用在 poll 或 WSAPoll 上等待。任务内共用非阻塞接口，未就绪时挂起当前任务，约每毫秒复查一次。`NetworkLoop` 用 oneTBB 的任务池并行处理连接。每个作业独占捕获的连接。达到上限后提交方等待可用位置。`serve` 接受指定数量的连接并等待完成，接收或任务失败向调用方返回错误。常驻服务可以自行循环 `accept_timeout` 和 `submit`，用 `reap` 收割完成任务，停止后用 `join` 等待剩余任务。

## TLS

用 `TlsConfig::server("chain.pem", "key.pem")?` 加载证书链和 PEM 私钥，`config.accept(listener.accept()?)?` 得到已握手的 `TcpStream`。客户端用 `TlsConfig::client("")?` 加载 OpenSSL 默认信任路径，或显式提供 CA 文件。用 `config.connect("example.org", 443)?` 连接，或用 `config.wrap(stream, "example.org")?` 给现有连接加密。后者的名字用于验证服务端身份。最低协议版本为 TLS 1.2。调用 `config.require_h2()` 后握手必须协商出 h2。
